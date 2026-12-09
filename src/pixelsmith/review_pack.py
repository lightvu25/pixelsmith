"""Wave 4 (WP4.2) — Interactive Self-Contained HTML Look-Round Review Pack & `acceptance.json`.

Generates a zero-dependency, `file://`-openable `review_pack/index.html` with:
  - Pixel-crisp 1x / 3x / 6x live playback at true frame `duration_ms`
  - 0.5x slow-motion loop toggle & frame-by-frame `<` / `>` stepping
  - Contact sheet, standard diff, provenance MC-diff, key-pose silhouette strip
  - Interactive M2 layer visibility toggles composited live on <canvas>
  - Four-Tier Epistemic Verdict Banner (T1/T2/T3/T4) + overrides & INDETERMINATE
  - Provenance defect inspection + NEXT Look-Round diagnosis block
  - Owner Review Form exporting hash-bound `acceptance.json` (`pixelsmith-acceptance/1`)
"""
from __future__ import annotations

import base64
import html
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from .anatomy import (
    SpecError,
    canonical_sha256,
    check_closed_keys,
    is_int_strict,
)
from .anim import AnimSpec, ResolvedFrame, write_contact_sheet, write_diff_sheet
from .choreo import write_silhouette_strip
from .provenance import BuildOpTable, write_mc_diff_sheet

ACCEPTANCE_SCHEMA = "pixelsmith-acceptance/1"

_ACC_REQ = {
    "schema",
    "animation_name",
    "spec_path",
    "build_input_hashes",
    "reviewer",
    "reviewed_at",
    "visual_rating",
    "motion_rating",
    "defect_ticks",
    "verdict",
    "notes",
    "evaluation_scope",
}
_ACC_OPT = {"review_duration_sec"}

KNOWN_DEFECT_TICKS = (
    "stray_pixels",
    "body_frozen",
    "weapon_detached",
    "phase_unclear",
    "frames_too_similar",
    "underpaint_seam",
    "other",
)


class AcceptanceError(SpecError):
    """Invalid acceptance.json contract or hash verification error."""


def _img_to_b64(img) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _file_to_b64(path: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def compute_build_input_hashes(
    spec: AnimSpec,
    *,
    choreo_path: Optional[Path] = None,
) -> Dict[str, str]:
    """Compute canonical SHA-256 hashes of all authoring inputs defining this animation."""
    hashes: Dict[str, str] = {}
    if spec.path.is_file():
        hashes["spec.json"] = canonical_sha256(spec.path)
    master_p = (spec.dir / spec.master).resolve()
    if master_p.is_file():
        hashes["master.pgrid"] = canonical_sha256(master_p)
    if spec.anatomy_spec is not None:
        lock_p = spec.anatomy_spec.path.parent / "anatomy.lock.json"
        if lock_p.is_file():
            hashes["anatomy.lock.json"] = canonical_sha256(lock_p)
    if choreo_path is not None and choreo_path.is_file():
        hashes["choreography.json"] = canonical_sha256(choreo_path)
    for fs in spec.frames:
        if fs.patch:
            pp = (spec.dir / fs.patch).resolve()
            if pp.is_file():
                hashes[f"patch:{fs.patch}"] = canonical_sha256(pp)
        ov_p = getattr(fs, "override_patch", None)
        if ov_p:
            op_file = (spec.dir / ov_p).resolve()
            if op_file.is_file():
                hashes[f"override_patch:{ov_p}"] = canonical_sha256(op_file)
    mp_rel = getattr(spec, "motion_plan", None)
    if mp_rel:
        mp_file = (spec.dir / mp_rel).resolve()
        if mp_file.is_file():
            hashes["motion_plan.json"] = canonical_sha256(mp_file)
    return hashes


def write_acceptance(
    spec: AnimSpec,
    out_path: str | Path,
    *,
    reviewer: str,
    reviewed_at: str,
    visual_rating: int,
    motion_rating: int,
    defect_ticks: Sequence[str],
    verdict: str,
    notes: str = "",
    choreo_path: Optional[Path] = None,
    evaluation_scope: str = "exploratory_gate_q_not_formal_c2",
    review_duration_sec: Optional[int] = None,
) -> Path:
    if not is_int_strict(visual_rating) or not (1 <= visual_rating <= 5):
        raise AcceptanceError("visual_rating must be integer 1..5", code="invalid-field-type")
    if not is_int_strict(motion_rating) or not (1 <= motion_rating <= 5):
        raise AcceptanceError("motion_rating must be integer 1..5", code="invalid-field-type")
    if verdict not in ("accepted", "rejected"):
        raise AcceptanceError("verdict must be 'accepted' or 'rejected'", code="invalid-spec-field")
    if evaluation_scope == "formal_c2":
        raise AcceptanceError(
            "exploratory review packs must never claim evaluation_scope='formal_c2'",
            code="invalid-spec-field",
        )
    payload: Dict[str, Any] = {
        "schema": ACCEPTANCE_SCHEMA,
        "animation_name": spec.name,
        "spec_path": spec.path.name,
        "build_input_hashes": compute_build_input_hashes(spec, choreo_path=choreo_path),
        "reviewer": reviewer.strip(),
        "reviewed_at": reviewed_at,
        "visual_rating": int(visual_rating),
        "motion_rating": int(motion_rating),
        "defect_ticks": list(defect_ticks),
        "verdict": verdict,
        "notes": notes,
        "evaluation_scope": evaluation_scope,
    }
    if review_duration_sec is not None:
        payload["review_duration_sec"] = int(review_duration_sec)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return out


def escape_json_for_html_script(data: Any) -> str:
    """Serialize JSON safely for inline HTML `<script>` embedding.

    Escapes `</` (preventing premature `</script>` termination), `<!--`, and
    JS line-terminator code points U+2028/U+2029 without altering parsed values.
    """
    raw = json.dumps(data)
    return (
        raw.replace("</", "<\\/")
        .replace("<!--", "<\\!--")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def verify_acceptance(
    spec: AnimSpec,
    acceptance_path: str | Path,
    *,
    choreo_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Verify hash-bound `pixelsmith-acceptance/1` record; detects any input drift."""
    p = Path(acceptance_path)
    if not p.is_file():
        return {
            "state": "PENDING_HUMAN_REVIEW",
            "code": "missing-acceptance",
            "message": f"no acceptance.json at {p}; live human visual review required.",
        }
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AcceptanceError(f"{p}: invalid JSON ({exc})", code="invalid-spec-field") from exc
    obj = check_closed_keys(raw, _ACC_REQ, _ACC_OPT, "acceptance.json", err_cls=AcceptanceError)
    if obj["schema"] != ACCEPTANCE_SCHEMA:
        raise AcceptanceError(f"invalid acceptance schema {obj['schema']!r}", code="invalid-spec-field")
    if obj["evaluation_scope"] == "formal_c2":
        raise AcceptanceError("invalid-spec-field: review pack acceptance cannot masquerade as formal_c2", code="invalid-spec-field")

    expected = obj["build_input_hashes"]
    if not isinstance(expected, dict):
        raise AcceptanceError("build_input_hashes must be a JSON object", code="invalid-spec-field")
    actual = compute_build_input_hashes(spec, choreo_path=choreo_path)
    expected_keys = set(expected.keys())
    actual_keys = set(actual.keys())
    missing_keys = sorted(actual_keys - expected_keys)
    extra_keys = sorted(expected_keys - actual_keys)
    changed_keys = sorted(k for k in (expected_keys & actual_keys) if expected[k] != actual[k])
    drifted = sorted(set(missing_keys) | set(extra_keys) | set(changed_keys))
    if drifted:
        return {
            "state": "FAIL",
            "code": "acceptance-hash-mismatch",
            "drifted_inputs": drifted,
            "missing_inputs": missing_keys,
            "extra_inputs": extra_keys,
            "message": f"inputs changed since acceptance review: {', '.join(drifted)}.",
        }
    if obj["verdict"] != "accepted":
        return {
            "state": "FAIL",
            "code": "human-rejected",
            "message": f"animation rejected by {obj['reviewer']} (visual={obj['visual_rating']}/5, motion={obj['motion_rating']}/5).",
        }
    return {
        "state": "PASS",
        "code": "human-accepted",
        "reviewer": obj["reviewer"],
        "visual_rating": obj["visual_rating"],
        "motion_rating": obj["motion_rating"],
        "defect_ticks": obj["defect_ticks"],
        "evaluation_scope": obj["evaluation_scope"],
        "message": f"accepted by {obj['reviewer']} (visual={obj['visual_rating']}/5, motion={obj['motion_rating']}/5).",
    }


def generate_review_pack(
    spec: AnimSpec,
    frames: Sequence[ResolvedFrame],
    out_dir: str | Path,
    *,
    qa_report: Optional[Dict[str, Any]] = None,
    choreo: Optional[Dict[str, Any]] = None,
    choreo_path: Optional[Path] = None,
    op_table: Optional[BuildOpTable] = None,
    scale: int = 4,
) -> Dict[str, Any]:
    """Build self-contained HTML Look-Round Review Pack (`index.html` + supporting PNGs)."""
    pack_dir = Path(out_dir)
    pack_dir.mkdir(parents=True, exist_ok=True)
    g0 = frames[0].grid

    # Render diagnostic sheets into pack_dir
    safe_stem = "".join(c if c.isalnum() or c in "-_." else "_" for c in str(spec.name)).strip("._") or "anim"
    contact_p = pack_dir / f"{safe_stem}_contact.png"
    diff_p = pack_dir / f"{safe_stem}_diff.png"
    mcdiff_p = pack_dir / f"{safe_stem}_mcdiff.png"
    sil_p = pack_dir / f"{safe_stem}_silhouettes.png"

    write_contact_sheet(list(frames), contact_p, scale)
    if len(frames) >= 2:
        write_diff_sheet(list(frames), diff_p, scale)
        write_mc_diff_sheet(frames, mcdiff_p, scale)
    write_silhouette_strip(frames, sil_p, scale=scale, choreo=choreo)

    if qa_report is not None:
        (pack_dir / "qa_report.json").write_text(json.dumps(qa_report, indent=2) + "\n", encoding="utf-8")

    # Encode per-frame composite PNGs + per-layer PNGs (for M2 live toggling)
    phase_map = {str(b["frame_id"]): str(b["phase"]) for b in (choreo or {}).get("beats", [])}
    layer_ids: List[str] = [ld.id for ld in spec.layers_spec.layers] if spec.layers_spec is not None else []
    frames_payload: List[Dict[str, Any]] = []
    for rf in frames:
        layer_imgs: Dict[str, str] = {}
        if rf.m2_state is not None and spec.layers_spec is not None:
            from .grid import Grid as _Grid
            for ld in spec.layers_spec.layers:
                lg = _Grid(rf.m2_state.layer_colors[ld.id], list(rf.grid.palette))
                layer_imgs[ld.id] = _img_to_b64(lg.to_image(1))
        frames_payload.append({
            "id": rf.spec.id,
            "phase": phase_map.get(rf.spec.id, rf.spec.kind),
            "duration_ms": rf.spec.duration_ms,
            "events": list(rf.spec.events),
            "composite": _img_to_b64(rf.grid.to_image(1)),
            "layers": layer_imgs,
        })

    # Compact QA summary + NEXT Look-Round diagnosis block
    qa = qa_report or {
        "tier1_invariants": {"state": "PASS", "count": 0},
        "tier2_contracts": {"state": "INDETERMINATE", "count": 0},
        "tier3_heuristics": {"state": "INDETERMINATE", "count": 0},
        "tier4_artistic": {"state": "PENDING_HUMAN_REVIEW", "message": "Live human visual review required."},
        "indeterminate_checks": [],
        "overridden_checks": [],
        "findings": [],
    }
    input_hashes = compute_build_input_hashes(spec, choreo_path=choreo_path)
    defects_list = [f for f in qa.get("findings", []) if f.get("level") in ("fail", "warn")]
    next_round_block = {
        "OBSERVED_DEFECTS": [f"[{f.get('code')}] {f.get('message')}" for f in defects_list[:10]] or ["none_automated"],
        "DIAGNOSED_SCOPE": sorted({f.get("frame") for f in defects_list if f.get("frame")}) or ["none"],
        "NEXT_REPAIR_ACTION": "apply bounded W3 RepairScope patch on listed defects" if defects_list else "ready_for_human_live_playback_review",
        "HANDOVER_READY": "no" if qa["tier1_invariants"]["state"] == "FAIL" or qa["tier2_contracts"]["state"] == "FAIL" else "yes",
    }

    pack_data = {
        "name": spec.name,
        "spec_path": spec.path.name,
        "width": g0.width,
        "height": g0.height,
        "direction": spec.direction,
        "loop": spec.loop,
        "layer_ids": layer_ids,
        "frames": frames_payload,
        "input_hashes": input_hashes,
        "evaluation_scope": "exploratory_gate_q_not_formal_c2",
        "qa": qa,
        "next_round": next_round_block,
        "ops_count": len(op_table.ops) if op_table else 0,
    }

    contact_b64 = _file_to_b64(contact_p)
    diff_b64 = _file_to_b64(diff_p) if diff_p.is_file() else ""
    mcdiff_b64 = _file_to_b64(mcdiff_p) if mcdiff_p.is_file() else ""
    sil_b64 = _file_to_b64(sil_p)

    t1 = qa["tier1_invariants"]["state"]
    t2 = qa["tier2_contracts"]["state"]
    t3 = qa["tier3_heuristics"]["state"]
    t4 = qa["tier4_artistic"]["state"]

    def _badge(state: str) -> str:
        cls = "ok" if state == "PASS" else ("fail" if state == "FAIL" else "warn")
        return f'<span class="badge {cls}">{html.escape(state)}</span>'

    layer_toggles_html = "".join(
        f'<label><input type="checkbox" class="layer-toggle" data-layer="{html.escape(lid)}" checked> {html.escape(lid)}</label> '
        for lid in layer_ids
    ) or "<em>Flat / single-layer animation</em>"

    findings_html = "".join(
        f"<li><strong>[{html.escape(str(f.get('tier', '')))}:{html.escape(str(f.get('code', '')))}]</strong> "
        f"{html.escape(str(f.get('message', '')))}</li>"
        for f in qa.get("findings", [])
    ) or "<li>No automated defects flagged.</li>"

    ind_html = "".join(
        f"<li><strong>INDETERMINATE [{html.escape(str(x.get('check', '')))}]</strong>: {html.escape(str(x.get('reason', '')))}</li>"
        for x in qa.get("indeterminate_checks", [])
    )

    ov_html = "".join(
        f"<li><strong>AUDIT OVERRIDE</strong>: {html.escape(str(x.get('message', '')))}</li>"
        for x in qa.get("overridden_checks", [])
    )

    ticks_html = "".join(
        f'<label><input type="checkbox" name="defect_tick" value="{t}"> {t}</label>'
        for t in KNOWN_DEFECT_TICKS
    )

    # Zero external CDN URLs — completely self-contained HTML/CSS/JS
    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Pixelsmith Look-Round Review Pack — {html.escape(spec.name)}</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 16px; background: #14161f; color: #e8ebf5; }}
  h1, h2, h3 {{ margin: 8px 0; }}
  .banner {{ display: flex; flex-wrap: wrap; gap: 10px; padding: 12px; background: #1f2333; border-radius: 8px; margin-bottom: 14px; }}
  .badge {{ padding: 3px 8px; border-radius: 4px; font-weight: 700; font-size: 12px; }}
  .badge.ok {{ background: #266b43; color: #eafff2; }}
  .badge.warn {{ background: #8c6218; color: #fff6dc; }}
  .badge.fail {{ background: #9b2632; color: #ffeaea; }}
  .panel {{ background: #1c202e; border: 1px solid #2e344b; border-radius: 8px; padding: 12px; margin-bottom: 14px; }}
  .stage-row {{ display: flex; flex-wrap: wrap; gap: 20px; align-items: flex-end; }}
  canvas {{ image-rendering: pixelated; background: #2c3144; border: 1px solid #454e6b; }}
  .controls button {{ padding: 6px 12px; margin-right: 6px; background: #334066; color: #fff; border: 0; border-radius: 4px; cursor: pointer; }}
  .controls button:hover {{ background: #47598d; }}
  .sheet-img {{ max-width: 100%; image-rendering: pixelated; border: 1px solid #3c435c; background: #ececf2; }}
  .grid-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 12px; }}
  .form-row {{ margin: 8px 0; display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }}
  textarea, input[type=text], select {{ background: #12141c; color: #fff; border: 1px solid #3c435c; padding: 6px; border-radius: 4px; }}
  pre {{ background: #11131b; padding: 10px; border-radius: 6px; overflow-x: auto; font-size: 12px; }}
</style>
</head>
<body>
<h1>Look-Round Review Pack: {html.escape(spec.name)} ({g0.width}x{g0.height}, {len(frames)} frames)</h1>
<div class="banner">
  <div>Tier 1 Invariants: {_badge(t1)}</div>
  <div>Tier 2 Contracts: {_badge(t2)}</div>
  <div>Tier 3 Heuristics: {_badge(t3)}</div>
  <div>Tier 4 Artistic: {_badge(t4)}</div>
  <div style="margin-left:auto;font-size:12px;opacity:.8;">Scope: exploratory_gate_q_not_formal_c2 | Ops traced: {pack_data['ops_count']}</div>
</div>

<div class="panel">
  <h2>Live Playback (1x / 3x / 6x + 0.5x Slow-Mo + Frame Step)</h2>
  <div class="controls" style="margin-bottom:10px;">
    <button id="btnPlay">Pause</button>
    <button id="btnSlow">Speed: 1.0x</button>
    <button id="btnPrev">&lt; Prev</button>
    <button id="btnNext">Next &gt;</button>
    <span id="frameLabel" style="margin-left:10px;font-weight:700;"></span>
  </div>
  <div style="margin-bottom:10px;">Layers: {layer_toggles_html}</div>
  <div class="stage-row">
    <div><div>1x native</div><canvas id="cv1" width="{g0.width}" height="{g0.height}"></canvas></div>
    <div><div>3x</div><canvas id="cv3" width="{g0.width * 3}" height="{g0.height * 3}"></canvas></div>
    <div><div>6x</div><canvas id="cv6" width="{g0.width * 6}" height="{g0.height * 6}"></canvas></div>
  </div>
</div>

<div class="grid-2">
  <div class="panel"><h3>Contact Sheet</h3><img class="sheet-img" src="{contact_b64}" alt="contact sheet"></div>
  <div class="panel"><h3>Key-Pose Silhouette Strip (1x + Zoomed)</h3><img class="sheet-img" src="{sil_b64}" alt="silhouettes"></div>
  <div class="panel"><h3>Standard Frame Diff</h3>{f'<img class="sheet-img" src="{diff_b64}" alt="diff">' if diff_b64 else '<em>Single frame</em>'}</div>
  <div class="panel"><h3>Provenance Motion-Compensated Diff</h3><div style="font-size:11px;opacity:.8;margin-bottom:4px;">gray=rigid | blue=LOCAL_DEFORM | magenta=PAINT/COPY | yellow=RECOLOR | teal=UNDERPAINT_REVEAL | orange=VFX | red=UNKNOWN</div>{f'<img class="sheet-img" src="{mcdiff_b64}" alt="mc diff">' if mcdiff_b64 else '<em>Single frame</em>'}</div>
</div>

<div class="grid-2">
  <div class="panel">
    <h3>Four-Tier QA Findings &amp; Audit</h3>
    <ul>{ov_html}{ind_html}{findings_html}</ul>
  </div>
  <div class="panel">
    <h3>NEXT Look-Round Diagnosis</h3>
    <pre>{html.escape(json.dumps(next_round_block, indent=2))}</pre>
  </div>
</div>

<div class="panel">
  <h2>Owner Visual Acceptance Form (&lt;= 3 min)</h2>
  <div class="form-row">
    <label>Reviewer: <input id="revName" type="text" value="owner"></label>
    <label>Visual Quality (1-5): <select id="visRating"><option>5</option><option selected>4</option><option>3</option><option>2</option><option>1</option></select></label>
    <label>Motion Quality (1-5): <select id="motRating"><option>5</option><option selected>4</option><option>3</option><option>2</option><option>1</option></select></label>
    <label>Verdict: <select id="verdict"><option value="accepted">accepted</option><option value="rejected">rejected</option></select></label>
  </div>
  <div class="form-row">Defects observed: {ticks_html}</div>
  <div class="form-row"><textarea id="revNotes" rows="3" cols="70" placeholder="Notes on silhouette, timing, readability, or required fixes..."></textarea></div>
  <button id="btnDownload" style="padding:8px 16px;background:#266b43;color:#fff;border:0;border-radius:4px;cursor:pointer;">Download acceptance.json</button>
</div>

<script>
const PACK = {escape_json_for_html_script(pack_data)};
const W = PACK.width, H = PACK.height;
const cv1 = document.getElementById("cv1"), cv3 = document.getElementById("cv3"), cv6 = document.getElementById("cv6");
const ctxs = [[cv1.getContext("2d"), 1], [cv3.getContext("2d"), 3], [cv6.getContext("2d"), 6]];
ctxs.forEach(([c]) => {{ c.imageSmoothingEnabled = false; }});

const imgCache = {{}};
function loadImg(src) {{
  if (imgCache[src]) return imgCache[src];
  const im = new Image(); im.src = src; imgCache[src] = im; return im;
}}
PACK.frames.forEach(f => {{
  loadImg(f.composite);
  Object.values(f.layers || {{}}).forEach(loadImg);
}});

let idx = 0, playing = true, speedMult = 1.0, timer = null;
function activeLayers() {{
  return Array.from(document.querySelectorAll(".layer-toggle")).filter(cb => cb.checked).map(cb => cb.dataset.layer);
}}
function render() {{
  const f = PACK.frames[idx];
  document.getElementById("frameLabel").textContent = `Frame ${{idx+1}}/${{PACK.frames.length}} — ${{f.id}} [${{f.phase}}] ${{f.duration_ms}}ms ${{f.events.length ? 'events:' + f.events.join(',') : ''}}`;
  const useLayers = PACK.layer_ids.length > 0;
  const visible = useLayers ? activeLayers() : [];
  ctxs.forEach(([ctx, sc]) => {{
    ctx.clearRect(0, 0, W * sc, H * sc);
    if (useLayers) {{
      visible.forEach(lid => {{
        const src = f.layers[lid];
        if (src) ctx.drawImage(loadImg(src), 0, 0, W * sc, H * sc);
      }});
    }} else {{
      ctx.drawImage(loadImg(f.composite), 0, 0, W * sc, H * sc);
    }}
  }});
}}
function scheduleNext() {{
  if (timer) clearTimeout(timer);
  if (!playing) return;
  const ms = Math.max(20, Math.round(PACK.frames[idx].duration_ms / speedMult));
  timer = setTimeout(() => {{ idx = (idx + 1) % PACK.frames.length; render(); scheduleNext(); }}, ms);
}}
document.getElementById("btnPlay").onclick = (e) => {{ playing = !playing; e.target.textContent = playing ? "Pause" : "Play"; scheduleNext(); }};
document.getElementById("btnSlow").onclick = (e) => {{ speedMult = speedMult === 1.0 ? 0.5 : 1.0; e.target.textContent = `Speed: ${{speedMult.toFixed(1)}}x`; scheduleNext(); }};
document.getElementById("btnPrev").onclick = () => {{ playing = false; document.getElementById("btnPlay").textContent = "Play"; idx = (idx - 1 + PACK.frames.length) % PACK.frames.length; render(); }};
document.getElementById("btnNext").onclick = () => {{ playing = false; document.getElementById("btnPlay").textContent = "Play"; idx = (idx + 1) % PACK.frames.length; render(); }};
document.querySelectorAll(".layer-toggle").forEach(cb => cb.addEventListener("change", render));
document.getElementById("btnDownload").onclick = () => {{
  const ticks = Array.from(document.querySelectorAll("input[name=defect_tick]:checked")).map(x => x.value);
  const acc = {{
    schema: "{ACCEPTANCE_SCHEMA}",
    animation_name: PACK.name,
    spec_path: PACK.spec_path,
    build_input_hashes: PACK.input_hashes,
    reviewer: document.getElementById("revName").value.trim() || "owner",
    reviewed_at: new Date().toISOString(),
    visual_rating: parseInt(document.getElementById("visRating").value, 10),
    motion_rating: parseInt(document.getElementById("motRating").value, 10),
    defect_ticks: ticks,
    verdict: document.getElementById("verdict").value,
    notes: document.getElementById("revNotes").value,
    evaluation_scope: PACK.evaluation_scope
  }};
  const blob = new Blob([JSON.stringify(acc, null, 2) + "\\n"], {{type: "application/json"}});
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "acceptance.json"; a.click();
}};
setTimeout(() => {{ render(); scheduleNext(); }}, 80);
</script>
</body>
</html>
"""
    index_p = pack_dir / "index.html"
    index_p.write_text(html_doc, encoding="utf-8")
    return {
        "index_html": str(index_p),
        "contact": str(contact_p),
        "diff": str(diff_p) if diff_p.is_file() else None,
        "mc_diff": str(mcdiff_p) if mcdiff_p.is_file() else None,
        "silhouettes": str(sil_p),
        "qa_report": str(pack_dir / "qa_report.json") if qa_report is not None else None,
    }
