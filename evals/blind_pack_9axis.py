"""Build an anonymized native-1x HTML + PNG/GIF blind nine-axis review pack (Rev 2.2.1 §10.6).

Preserves `evals/blind_pack.py` unchanged for backwards compatibility while providing:
  - Native 1x <canvas> playback at true spec frame durations as primary aesthetic view
  - Toggleable enlarged diagnostic view + contact/silhouette strips explicitly labeled diagnostic-only
  - Complete stripping of candidate labels, paths, anchor status, and generation order from reviewer HTML
  - Private `key.json` optionally written outside the reviewer-facing directory via `--private-key-out`
  - Five human-scored scorecard axes (1..5 or ABSTAIN) + reviewer non-author attestation JSON export
"""
from __future__ import annotations

import argparse
import base64
import html
import io
import json
import random
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
from PIL import Image

from pixelsmith.anim import load_spec, resolve_frames, write_contact_sheet
from pixelsmith.choreo import write_silhouette_strip
from pixelsmith.review_pack import escape_json_for_html_script
from pixelsmith.scene import composite_scene_frames, load_scene_spec, render_scene_layers

HUMAN_AXES = (
    ("visual_quality", "Visual Quality (1-5, overall fidelity & appeal at 1x)"),
    ("silhouette_recognizability", "Silhouette Recognizability (1-5 at 1x)"),
    ("anatomy_attachment", "Anatomy & Attachment Integrity (1-5)"),
    ("pixel_cleanliness", "Pixel Cleanliness & Craft (1-5)"),
    ("animation_readability", "Animation Readability & Motion Clarity (1-5)"),
)


def _img_to_b64(img) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _file_to_b64(path: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def _write_rgba_diag_strips(
    rgba_frames: Sequence[np.ndarray],
    contact_path: Path,
    sil_path: Path,
    dscale: int,
) -> None:
    """Render nearest-neighbor contact & alpha-silhouette strips for static PNG or scene entries."""
    h, w = rgba_frames[0].shape[:2]
    n = len(rgba_frames)
    cw, ch = w * dscale, h * dscale
    bg_rgba = (236, 236, 242, 255)
    contact = Image.new("RGBA", (cw * n, ch), bg_rgba)
    sil = Image.new("RGBA", (cw * n, ch), bg_rgba)
    for i, arr in enumerate(rgba_frames):
        im = Image.fromarray(arr.astype(np.uint8), "RGBA")
        zoomed = im.resize((cw, ch), Image.Resampling.NEAREST)
        contact.alpha_composite(zoomed, dest=(i * cw, 0))

        alpha_mask = (arr[..., 3] > 0)
        s_arr = np.zeros((h, w, 4), dtype=np.uint8)
        s_arr[..., :3] = (236, 236, 242)
        s_arr[..., 3] = 255
        s_arr[alpha_mask] = (28, 32, 48, 255)
        s_img = Image.fromarray(s_arr, "RGBA").resize((cw, ch), Image.Resampling.NEAREST)
        sil.paste(s_img, (i * cw, 0))
    contact.save(contact_path)
    sil.save(sil_path)


def build_9axis_blind_pack(
    entries: List[Dict[str, Any]],
    out_dir: str | Path,
    *,
    seed: int = 90421,
    diag_scale: int = 4,
    private_key_out: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Build anonymized native-1x blind pack from manifest entries without leaking treatment identity."""
    if not entries:
        raise ValueError("manifest entries must be non-empty")

    rng = random.Random(seed)
    pool = [dict(e) for e in entries]
    rng.shuffle(pool)

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    dscale = max(2, int(diag_scale))

    key_clips: List[Dict[str, Any]] = []
    reviewer_clips: List[Dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for idx, entry in enumerate(pool):
            cid = f"clip_{idx + 1:02d}"
            contact_p = tmp / f"{cid}_contact.png"
            sil_p = tmp / f"{cid}_silhouettes.png"

            img_ref = entry.get("image_path") or entry.get("png_path")
            scene_ref = entry.get("scene_path")
            spec_ref = entry.get("spec_path")
            raw_kind = entry.get("kind")

            if img_ref and not spec_ref:
                entry_kind = str(raw_kind or "scene").strip().lower()
                src_p = Path(img_ref).resolve()
                with Image.open(src_p) as raw_im:
                    im = raw_im.convert("RGBA")
                    w, h = im.size
                    arr = np.asarray(im, dtype=np.uint8)
                _write_rgba_diag_strips([arr], contact_p, sil_p, dscale)
                frame_payload = [{"duration_ms": 1000, "img_1x": _img_to_b64(im)}]
                is_loop = False
                direction = "static"
            elif scene_ref and not spec_ref:
                src_p = Path(scene_ref).resolve()
                sc, bdir = load_scene_spec(str(src_p))
                rendered = render_scene_layers(sc, base_dir=bdir)
                comp_frames, _ = composite_scene_frames(sc, rendered)
                h, w = comp_frames[0].shape[:2]
                _write_rgba_diag_strips(comp_frames, contact_p, sil_p, dscale)
                dur_ms = int(sc.get("duration_ms", 100))
                frame_payload = [
                    {
                        "duration_ms": dur_ms,
                        "img_1x": _img_to_b64(Image.fromarray(cf.astype(np.uint8), "RGBA")),
                    }
                    for cf in comp_frames
                ]
                is_loop = bool(sc.get("loop", False)) if len(frame_payload) > 1 else False
                direction = "static" if len(frame_payload) <= 1 else "forward"
                entry_kind = str(raw_kind or "scene").strip().lower()
            else:
                if not spec_ref:
                    raise ValueError(f"manifest entry {entry.get('id', cid)!r} missing spec_path, scene_path, or image_path")
                entry_kind = str(raw_kind or "animation").strip().lower()
                src_p = Path(spec_ref).resolve()
                ws_root = entry.get("workspace_root")
                spec = load_spec(str(src_p), workspace_root=ws_root)
                frames = resolve_frames(spec)
                g0 = frames[0].grid
                w, h = g0.width, g0.height
                write_contact_sheet(list(frames), contact_p, dscale)
                write_silhouette_strip(frames, sil_p, scale=dscale)
                frame_payload = [
                    {
                        "duration_ms": int(rf.spec.duration_ms),
                        "img_1x": _img_to_b64(rf.grid.to_image(1)),
                    }
                    for rf in frames
                ]
                is_loop = bool(spec.loop)
                direction = spec.direction

            is_static = len(frame_payload) <= 1
            reviewer_clips.append({
                "clip_id": cid,
                "kind": entry_kind,
                "is_static": is_static,
                "width": w,
                "height": h,
                "loop": is_loop,
                "direction": direction,
                "frames": frame_payload,
                "contact_diag": _file_to_b64(contact_p),
                "silhouettes_diag": _file_to_b64(sil_p),
            })

            key_clips.append({
                "clip_id": cid,
                "presentation_index": idx + 1,
                "entry_id": entry.get("id", cid),
                "kind": entry_kind,
                "is_static": is_static,
                "candidate": entry.get("candidate", "unknown"),
                "role": entry.get("role", "candidate"),
                "run_id": entry.get("run_id", cid),
                "spec_path": str(src_p),
            })

    cards_html: List[str] = []
    for rc in reviewer_clips:
        cid = rc["clip_id"]
        w, h = rc["width"], rc["height"]
        is_static_scene = rc["kind"] == "scene" and rc["is_static"]
        axes_rows = []
        for ax_key, ax_label in HUMAN_AXES:
            if ax_key == "animation_readability" and is_static_scene:
                axes_rows.append(
                    f'<label class="ax-row"><span>{html.escape(ax_label)} (Static Scene)</span>'
                    f'<select class="score-sel" data-clip="{cid}" data-axis="{ax_key}" disabled>'
                    f'<option value="NOT_APPLICABLE" selected>NOT_APPLICABLE</option></select></label>'
                )
            else:
                opts = (
                    '<option value="">-- select --</option>'
                    '<option value="5">5</option><option value="4">4</option>'
                    '<option value="3">3</option><option value="2">2</option>'
                    '<option value="1">1</option><option value="ABSTAIN">ABSTAIN</option>'
                )
                axes_rows.append(
                    f'<label class="ax-row"><span>{html.escape(ax_label)}</span>'
                    f'<select class="score-sel" data-clip="{cid}" data-axis="{ax_key}">{opts}</select></label>'
                )
        controls_html = (
            '<div class="controls"><span class="flbl">static scene (1f)</span></div>'
            if is_static_scene
            else f"""<div class="controls">
      <button onclick="togglePlay('{cid}', this)">Pause</button>
      <button onclick="toggleSlow('{cid}', this)">1.0x</button>
      <button onclick="stepFrame('{cid}', -1)">&lt;</button>
      <button onclick="stepFrame('{cid}', 1)">&gt;</button>
      <span class="flbl" id="lbl_{cid}"></span>
    </div>"""
        )
        cards_html.append(f"""
<div class="card" id="card_{cid}">
  <div class="card-head">
    <h2>{cid}</h2>
    {controls_html}
  </div>
  <div class="stages">
    <div>
      <div class="stage-lbl">Primary Review: Native 1x ({w}x{h})</div>
      <canvas id="cv1_{cid}" width="{w}" height="{h}"></canvas>
    </div>
    <div>
      <div class="stage-lbl">Diagnostic Only ({dscale}x zoom — do NOT score visual appeal from zoom alone)</div>
      <canvas id="cvd_{cid}" width="{w * dscale}" height="{h * dscale}"></canvas>
    </div>
  </div>
  <details class="diag-sheets">
    <summary>Diagnostic Strips (Contact &amp; Silhouettes — Diagnostic Only)</summary>
    <div class="sheets-grid">
      <img src="{rc['contact_diag']}" alt="{cid} contact">
      <img src="{rc['silhouettes_diag']}" alt="{cid} silhouettes">
    </div>
  </details>
  <div class="axes">{''.join(axes_rows)}</div>
  <textarea class="notes-in" data-clip="{cid}" rows="2" placeholder="Optional visual/motion observations for {cid}..."></textarea>
</div>""")

    payload = {
        "diag_scale": dscale,
        "axes": [ax[0] for ax in HUMAN_AXES],
        "clips": [
            {
                "clip_id": rc["clip_id"],
                "width": rc["width"],
                "height": rc["height"],
                "frames": rc["frames"],
            }
            for rc in reviewer_clips
        ],
    }

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Pixelsmith Blind 9-Axis Visual Quality Review (Native 1x)</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; max-width: 1120px; margin: 1.5rem auto; padding: 0 1rem; background: #14161f; color: #eceef6; }}
  .hdr {{ background: #1d2233; border: 1px solid #323a55; border-radius: 8px; padding: 14px; margin-bottom: 16px; }}
  .row {{ display: flex; flex-wrap: wrap; gap: 14px; align-items: center; margin-top: 8px; }}
  .card {{ background: #1b1f2e; border: 1px solid #2e354d; border-radius: 8px; padding: 14px; margin-bottom: 16px; }}
  .card-head {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; }}
  .controls button {{ padding: 4px 10px; background: #334066; color: #fff; border: 0; border-radius: 4px; cursor: pointer; }}
  .stages {{ display: flex; flex-wrap: wrap; gap: 22px; align-items: flex-end; margin: 12px 0; }}
  .stage-lbl {{ font-size: 12px; opacity: .82; margin-bottom: 4px; }}
  canvas {{ image-rendering: pixelated; background: #2c3144; border: 1px solid #485272; }}
  .diag-sheets summary {{ cursor: pointer; font-size: 13px; color: #9db4e8; margin: 6px 0; }}
  .sheets-grid {{ display: flex; flex-direction: column; gap: 8px; margin-top: 8px; }}
  .sheets-grid img {{ max-width: 100%; image-rendering: pixelated; border: 1px solid #3c435c; background: #ececf2; }}
  .axes {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 8px; margin: 10px 0; }}
  .ax-row {{ display: flex; justify-content: space-between; align-items: center; background: #141724; padding: 6px 10px; border-radius: 4px; font-size: 13px; gap: 8px; }}
  select, input[type=text], textarea {{ background: #10131d; color: #fff; border: 1px solid #3c435c; border-radius: 4px; padding: 5px; }}
  .notes-in {{ width: 100%; box-sizing: border-box; }}
  #dlBtn {{ padding: 9px 16px; background: #2d7a4f; color: #fff; border: 0; border-radius: 6px; font-weight: 700; cursor: pointer; }}
</style>
</head>
<body>
<div class="hdr">
  <h1>Blind Visual Quality &amp; Motion Review (Native 1x Primary)</h1>
  <p>Score each clip independently on native 1x playback first. Use enlarged zoom and strips only to inspect suspected defects. Missing ratings or <code>ABSTAIN</code> keep that clip indeterminate.</p>
  <div class="row">
    <label>Reviewer ID: <input id="revId" type="text" placeholder="reviewer_01"></label>
    <label><input id="nonAuthorChk" type="checkbox"> I confirm I did not author Candidate B or Candidate C prompts, interventions, or runs</label>
    <button id="dlBtn" onclick="exportRatings()">Download reviewer_ratings.json (<span id="doneCnt">0</span>/{len(reviewer_clips)} complete)</button>
  </div>
</div>
{''.join(cards_html)}
<script>
const DATA = {escape_json_for_html_script(payload)};
const state = {{}};
DATA.clips.forEach(c => {{
  const ims = c.frames.map(f => {{ const i = new Image(); i.src = f.img_1x; return i; }});
  state[c.clip_id] = {{ clip: c, ims, idx: 0, playing: true, slow: 1.0, timer: null }};
}});
function drawClip(cid) {{
  const s = state[cid], c = s.clip, im = s.ims[s.idx];
  const cv1 = document.getElementById('cv1_' + cid).getContext('2d');
  const cvd = document.getElementById('cvd_' + cid).getContext('2d');
  cv1.imageSmoothingEnabled = false; cvd.imageSmoothingEnabled = false;
  cv1.clearRect(0, 0, c.width, c.height); cv1.drawImage(im, 0, 0, c.width, c.height);
  cvd.clearRect(0, 0, c.width * DATA.diag_scale, c.height * DATA.diag_scale);
  cvd.drawImage(im, 0, 0, c.width * DATA.diag_scale, c.height * DATA.diag_scale);
  const lbl = document.getElementById('lbl_' + cid);
  if (lbl) lbl.textContent = `f${{s.idx+1}}/${{c.frames.length}} (${{c.frames[s.idx].duration_ms}}ms)`;
}}
function tickClip(cid) {{
  const s = state[cid];
  if (s.timer) clearTimeout(s.timer);
  if (!s.playing || s.clip.frames.length <= 1) return;
  const ms = Math.max(20, Math.round(s.clip.frames[s.idx].duration_ms / s.slow));
  s.timer = setTimeout(() => {{ s.idx = (s.idx + 1) % s.clip.frames.length; drawClip(cid); tickClip(cid); }}, ms);
}}
function togglePlay(cid, btn) {{ const s = state[cid]; s.playing = !s.playing; btn.textContent = s.playing ? 'Pause' : 'Play'; tickClip(cid); }}
function toggleSlow(cid, btn) {{ const s = state[cid]; s.slow = s.slow === 1.0 ? 0.5 : 1.0; btn.textContent = s.slow.toFixed(1) + 'x'; tickClip(cid); }}
function stepFrame(cid, d) {{ const s = state[cid]; s.playing = false; s.idx = (s.idx + d + s.clip.frames.length) % s.clip.frames.length; drawClip(cid); }}
function updateDoneCount() {{
  let ok = 0;
  DATA.clips.forEach(c => {{
    const sels = Array.from(document.querySelectorAll(`.score-sel[data-clip="${{c.clip_id}}"]`));
    if (sels.every(el => el.value !== '')) ok += 1;
  }});
  document.getElementById('doneCnt').textContent = ok;
}}
document.querySelectorAll('.score-sel').forEach(el => el.addEventListener('change', updateDoneCount));
function exportRatings() {{
  const rid = document.getElementById('revId').value.trim();
  const nonAuth = document.getElementById('nonAuthorChk').checked;
  if (!rid) {{ alert('Enter a non-empty Reviewer ID.'); return; }}
  if (!nonAuth) {{ alert('Non-author confirmation is required for independent scoring.'); return; }}
  const ratings = {{}};
  DATA.clips.forEach(c => {{
    const row = {{}};
    DATA.axes.forEach(ax => {{
      const v = document.querySelector(`.score-sel[data-clip="${{c.clip_id}}"][data-axis="${{ax}}"]`).value;
      if (v === 'ABSTAIN' || v === 'NOT_APPLICABLE') row[ax] = v;
      else if (v !== '') row[ax] = parseInt(v, 10);
    }});
    row.notes = document.querySelector(`.notes-in[data-clip="${{c.clip_id}}"]`).value;
    ratings[c.clip_id] = row;
  }});
  const out = {{ reviewer_id: rid, is_author_of_b_or_c: false, reviewed_at: new Date().toISOString(), ratings }};
  const blob = new Blob([JSON.stringify(out, null, 2) + '\\n'], {{type: 'application/json'}});
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = `reviewer_${{rid}}_ratings.json`; a.click();
}}
setTimeout(() => {{ DATA.clips.forEach(c => {{ drawClip(c.clip_id); tickClip(c.clip_id); }}); }}, 80);
</script>
</body>
</html>
"""

    index_p = out / "index.html"
    index_p.write_text(html_doc, encoding="utf-8")

    key_payload = {
        "schema": "pixelsmith-blind-9axis-key/1",
        "seed": seed,
        "diag_scale": dscale,
        "clips": key_clips,
    }
    key_path = Path(private_key_out) if private_key_out else (out / "key.json")
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.write_text(json.dumps(key_payload, indent=2) + "\n", encoding="utf-8")

    return {"index_html": str(index_p), "key_json": str(key_path), "clip_count": len(key_clips)}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Build native-1x blind 9-axis review pack.")
    ap.add_argument("manifest", help="JSON list (or {entries: [...]}) with {id, spec_path, candidate, role, run_id}")
    ap.add_argument("-o", "--out", required=True, help="reviewer-facing HTML output directory")
    ap.add_argument("--private-key-out", help="optional separate path for private key.json outside reviewer dir")
    ap.add_argument("--seed", type=int, default=90421)
    ap.add_argument("--diag-scale", type=int, default=4)
    args = ap.parse_args(argv)

    raw = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    entries = raw["entries"] if isinstance(raw, dict) else raw
    meta = build_9axis_blind_pack(
        entries, args.out, seed=args.seed, diag_scale=args.diag_scale, private_key_out=args.private_key_out
    )
    print(f"wrote {meta['clip_count']} blinded native-1x clips -> {meta['index_html']} (key: {meta['key_json']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
