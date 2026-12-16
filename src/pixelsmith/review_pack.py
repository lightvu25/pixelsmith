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
KEYS_ONLY_EVALUATION_SCOPE = "keys_only_gate"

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
    mold_rel = getattr(spec, "mold", None)
    if mold_rel:
        mold_file = (spec.dir / mold_rel).resolve()
        if mold_file.is_file():
            hashes["mold.json"] = canonical_sha256(mold_file)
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
    expected_scope: Optional[str] = None,
) -> Dict[str, Any]:
    """Verify hash-bound `pixelsmith-acceptance/1` record; detects any input drift and optional scope mismatch."""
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
    if expected_scope is not None and obj["evaluation_scope"] != expected_scope:
        return {
            "state": "FAIL",
            "code": "acceptance-scope-mismatch",
            "expected_scope": expected_scope,
            "actual_scope": obj["evaluation_scope"],
            "message": (
                f"acceptance evaluation_scope={obj['evaluation_scope']!r} does not satisfy expected "
                f"scope {expected_scope!r} (key-pose acceptance is not complete-animation acceptance)."
            ),
        }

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
        "is_complete_animation_acceptance": obj["evaluation_scope"] != KEYS_ONLY_EVALUATION_SCOPE,
        "message": f"accepted by {obj['reviewer']} (visual={obj['visual_rating']}/5, motion={obj['motion_rating']}/5).",
    }


def _render_kinematic_diagnostic_sheet(
    frames: Sequence[ResolvedFrame],
    overlay: Dict[str, Any],
    path: Path,
    scale: int,
) -> Path:
    """Render separate enlarged diagnostic overlay sheet without modifying production pixels."""
    from PIL import Image, ImageDraw

    sc = max(2, int(scale))
    g0 = frames[0].grid
    fw, fh = g0.width * sc, g0.height * sc
    pad = 8
    header_h = 18
    total_w = max(1, len(frames)) * (fw + pad) + pad
    total_h = fh + pad * 2 + header_h
    sheet = Image.new("RGBA", (total_w, total_h), (20, 22, 32, 255))
    draw = ImageDraw.Draw(sheet)
    frames_map = overlay.get("frames", {}) if isinstance(overlay, dict) else {}

    for idx, rf in enumerate(frames):
        ox = pad + idx * (fw + pad)
        oy = pad + header_h
        frame_img = rf.grid.to_image(sc).convert("RGBA")
        sheet.paste(frame_img, (ox, oy), frame_img)
        draw.rectangle([ox - 1, oy - 1, ox + fw, oy + fh], outline=(70, 82, 110, 255), width=1)
        f_ov = frames_map.get(rf.spec.id, {}) if isinstance(frames_map, dict) else {}
        for seg in f_ov.get("segments", []) or []:
            if isinstance(seg, (list, tuple)) and len(seg) >= 2:
                p0, p1 = seg[0], seg[1]
                draw.line(
                    [ox + p0[0] * sc, oy + p0[1] * sc, ox + p1[0] * sc, oy + p1[1] * sc],
                    fill=(65, 195, 255, 230),
                    width=max(2, sc // 2),
                )
        for tgt in f_ov.get("targets", []) or []:
            req = tgt.get("requested")
            sol = tgt.get("solved")
            if req is not None:
                rx, ry = ox + req[0] * sc, oy + req[1] * sc
                draw.ellipse([rx - 3, ry - 3, rx + 3, ry + 3], outline=(255, 175, 45, 255), width=2)
            if sol is not None:
                sx, sy = ox + sol[0] * sc, oy + sol[1] * sc
                draw.ellipse([sx - 2, sy - 2, sx + 2, sy + 2], fill=(80, 240, 120, 255))
        for _name, pt in (f_ov.get("points") or {}).items():
            px, py = ox + pt[0] * sc, oy + pt[1] * sc
            draw.rectangle([px - 2, py - 2, px + 2, py + 2], fill=(255, 240, 90, 255))
        lbl = f_ov.get("label") or rf.spec.id
        draw.text((ox, pad), str(lbl), fill=(225, 230, 245, 255))

    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path, format="PNG")
    return path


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
    evaluation_scope: str = "exploratory_gate_q_not_formal_c2",
    diagnostic_overlay: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build self-contained HTML Look-Round Review Pack (`index.html` + supporting PNGs)."""
    if evaluation_scope == "formal_c2":
        raise AcceptanceError(
            "exploratory review packs must never claim evaluation_scope='formal_c2'",
            code="invalid-spec-field",
        )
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
    diag_p: Optional[Path] = None
    if diagnostic_overlay is not None:
        diag_p = pack_dir / f"{safe_stem}_kinematic_diag.png"
        _render_kinematic_diagnostic_sheet(frames, diagnostic_overlay, diag_p, scale)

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
        "reviewed_frame_ids": [rf.spec.id for rf in frames],
        "evaluation_scope": evaluation_scope,
        "qa": qa,
        "next_round": next_round_block,
        "ops_count": len(op_table.ops) if op_table else 0,
    }

    contact_b64 = _file_to_b64(contact_p)
    diff_b64 = _file_to_b64(diff_p) if diff_p.is_file() else ""
    mcdiff_b64 = _file_to_b64(mcdiff_p) if mcdiff_p.is_file() else ""
    sil_b64 = _file_to_b64(sil_p)
    diag_b64 = _file_to_b64(diag_p) if (diag_p is not None and diag_p.is_file()) else ""
    diag_panel_html = (
        f'<div class="panel"><h3>Kinematic &amp; Contact Diagnostic Overlay (Separate from Production Pixels)</h3>'
        f'<img class="sheet-img" src="{diag_b64}" alt="kinematic diagnostic"></div>'
        if diag_b64
        else ""
    )
    scope_banner_note = (
        "Key-Pose Review Gate (NOT complete-animation acceptance)"
        if evaluation_scope == KEYS_ONLY_EVALUATION_SCOPE
        else evaluation_scope
    )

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
  <div style="margin-left:auto;font-size:12px;opacity:.8;">Scope: {html.escape(scope_banner_note)} | Frames: {html.escape(','.join(pack_data['reviewed_frame_ids']))} | Ops traced: {pack_data['ops_count']}</div>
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
  {diag_panel_html}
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
        "kinematic_diag": str(diag_p) if diag_p is not None else None,
        "qa_report": str(pack_dir / "qa_report.json") if qa_report is not None else None,
        "evaluation_scope": evaluation_scope,
        "reviewed_frame_ids": pack_data["reviewed_frame_ids"],
    }


# ---------------------------------------------------------------------------
# Wave 3 (Rev 1.4.2 §8.1): Scene Review Pack (`pixelsmith-scene/1`)
# ---------------------------------------------------------------------------

SCENE_ACCEPTANCE_SCHEMA = "pixelsmith-scene-acceptance/1"

_SCENE_ACC_REQ = {
    "schema",
    "scene_name",
    "scene_path",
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
_SCENE_ACC_OPT = {"review_duration_sec"}

SCENE_DEFECT_TICKS = (
    "canopy_tear",
    "aba_flicker",
    "dither_crawl",
    "loop_seam_jump",
    "occlusion_bleed",
    "shadow_mismatch",
    "reflection_mismatch",
    "focal_competition",
    "palette_drift",
    "other",
)


def compute_scene_build_input_hashes(
    scene_path: str | Path,
    spec: Dict[str, Any],
    base_dir: Optional[str | Path] = None,
    *,
    visual_plan_path: Optional[str | Path] = None,
) -> Dict[str, str]:
    """Compute canonical SHA-256 hashes of `scene.json`, optional `visual_plan.json`, and referenced assets."""
    sp = Path(scene_path).resolve()
    bdir = Path(base_dir).resolve() if base_dir is not None else sp.parent
    hashes: Dict[str, str] = {}
    if sp.is_file():
        hashes["scene.json"] = canonical_sha256(sp)
    if visual_plan_path is not None:
        vp = Path(visual_plan_path).resolve()
        if vp.is_file():
            hashes["visual_plan.json"] = canonical_sha256(vp)

    def _file_hash(fp: Path) -> str:
        if fp.suffix.lower() in (".json", ".pgrid", ".patch", ".txt", ".md"):
            return canonical_sha256(fp)
        import hashlib
        return hashlib.sha256(fp.read_bytes()).hexdigest()

    def _add_rel(rel: Any, prefix: str = "asset") -> None:
        if not isinstance(rel, str) or not rel.strip():
            return
        fp = (bdir / rel).resolve()
        if fp.is_file():
            hashes[f"{prefix}:{rel}"] = _file_hash(fp)

    def _walk_mask(mspec: Any) -> None:
        if not isinstance(mspec, dict):
            return
        if mspec.get("kind") in ("png", "pgrid"):
            _add_rel(mspec.get("path"), "mask")
        for sub in (mspec.get("items") or []):
            _walk_mask(sub)

    for ld in spec.get("layers") or []:
        _add_rel(ld.get("source"), "source")
        for srel in (ld.get("sources") or []):
            _add_rel(srel, "source")
        _walk_mask(ld.get("mask"))
        _walk_mask(ld.get("receiver_mask"))
        cc = ld.get("coverage_contract") or {}
        _walk_mask(cc.get("protected_mask"))
        _walk_mask(cc.get("intentional_void_mask"))
        for dd in ld.get("details") or []:
            _add_rel(dd.get("source"), "detail")
            _add_rel(dd.get("underpaint_source"), "underpaint")
            _walk_mask(dd.get("mask"))
    return dict(sorted(hashes.items()))


def write_scene_acceptance(
    scene_path: str | Path,
    spec: Dict[str, Any],
    out_path: str | Path,
    *,
    reviewer: str,
    reviewed_at: str,
    visual_rating: int,
    motion_rating: int,
    defect_ticks: Sequence[str],
    verdict: str,
    notes: str = "",
    base_dir: Optional[str | Path] = None,
    visual_plan_path: Optional[str | Path] = None,
    evaluation_scope: str = "scene_review_pack",
    review_duration_sec: Optional[int] = None,
) -> Path:
    if not is_int_strict(visual_rating) or not (1 <= visual_rating <= 5):
        raise AcceptanceError("visual_rating must be integer 1..5", code="invalid-field-type")
    if not is_int_strict(motion_rating) or not (1 <= motion_rating <= 5):
        raise AcceptanceError("motion_rating must be integer 1..5", code="invalid-field-type")
    if verdict not in ("accepted", "rejected"):
        raise AcceptanceError("verdict must be 'accepted' or 'rejected'", code="invalid-spec-field")
    if evaluation_scope == "formal_c2":
        raise AcceptanceError("scene review packs must never claim evaluation_scope='formal_c2'", code="invalid-spec-field")
    sp = Path(scene_path).resolve()
    payload: Dict[str, Any] = {
        "schema": SCENE_ACCEPTANCE_SCHEMA,
        "scene_name": str(spec.get("name", sp.stem)),
        "scene_path": sp.name,
        "build_input_hashes": compute_scene_build_input_hashes(sp, spec, base_dir=base_dir, visual_plan_path=visual_plan_path),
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


def verify_scene_acceptance(
    scene_path: str | Path,
    spec: Dict[str, Any],
    acceptance_path: str | Path,
    *,
    base_dir: Optional[str | Path] = None,
    visual_plan_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Verify hash-bound `pixelsmith-scene-acceptance/1` JSON; catches any input drift."""
    p = Path(acceptance_path)
    if not p.is_file():
        return {
            "state": "PENDING_HUMAN_REVIEW",
            "code": "missing-acceptance",
            "message": f"no scene acceptance JSON at {p}; live human visual review required.",
        }
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AcceptanceError(f"{p}: invalid JSON ({exc})", code="invalid-spec-field") from exc
    obj = check_closed_keys(raw, _SCENE_ACC_REQ, _SCENE_ACC_OPT, "scene_acceptance.json", err_cls=AcceptanceError)
    if obj["schema"] != SCENE_ACCEPTANCE_SCHEMA:
        raise AcceptanceError(f"invalid scene acceptance schema {obj['schema']!r}", code="invalid-spec-field")
    if obj["evaluation_scope"] == "formal_c2":
        raise AcceptanceError("invalid-spec-field: scene review pack acceptance cannot masquerade as formal_c2", code="invalid-spec-field")

    expected = obj["build_input_hashes"]
    if not isinstance(expected, dict):
        raise AcceptanceError("build_input_hashes must be a JSON object", code="invalid-spec-field")
    actual = compute_scene_build_input_hashes(scene_path, spec, base_dir=base_dir, visual_plan_path=visual_plan_path)
    ek, ak = set(expected.keys()), set(actual.keys())
    missing = sorted(ak - ek)
    extra = sorted(ek - ak)
    changed = sorted(k for k in (ek & ak) if expected[k] != actual[k])
    drifted = sorted(set(missing) | set(extra) | set(changed))
    if drifted:
        return {
            "state": "FAIL",
            "code": "acceptance-hash-mismatch",
            "drifted_inputs": drifted,
            "missing_inputs": missing,
            "extra_inputs": extra,
            "message": f"scene inputs changed since acceptance review: {', '.join(drifted)}.",
        }
    if obj["verdict"] != "accepted":
        return {
            "state": "FAIL",
            "code": "human-rejected",
            "message": f"scene rejected by {obj['reviewer']} (visual={obj['visual_rating']}/5, motion={obj['motion_rating']}/5).",
        }
    return {
        "state": "PASS",
        "code": "human-accepted",
        "reviewer": obj["reviewer"],
        "visual_rating": obj["visual_rating"],
        "motion_rating": obj["motion_rating"],
        "defect_ticks": obj["defect_ticks"],
        "evaluation_scope": obj["evaluation_scope"],
        "message": f"scene accepted by {obj['reviewer']} (visual={obj['visual_rating']}/5, motion={obj['motion_rating']}/5).",
    }


def _render_aba_heatmap_png(composite_frames: Sequence[Any], *, include_seam: bool = True):
    """Render visible-state A-B-A flicker heatmap over darkened frame-0 backdrop."""
    import numpy as np
    from PIL import Image
    from .compositor import _mul_un8

    n = len(composite_frames)
    f0 = np.asarray(composite_frames[0], dtype=np.uint8)
    h, w = f0.shape[:2]
    # Darkened base reference
    bg = np.clip(np.rint(f0[..., :3].astype(np.float64) * 0.35), 0, 255).astype(np.uint8)
    out = np.empty((h, w, 4), dtype=np.uint8)
    out[..., :3] = bg
    out[..., 3] = 255
    if n < 3:
        return Image.fromarray(out, "RGBA")

    arr = np.stack([np.asarray(f, dtype=np.uint8) for f in composite_frames], axis=0)
    a = arr[..., 3]
    vis = a > 0
    pm = _mul_un8(arr[..., :3].astype(np.int32), a[..., None].astype(np.int32)).astype(np.uint8)
    pm = np.where(vis[..., None], pm, np.uint8(0))
    packed = (
        pm[..., 0].astype(np.uint32)
        | (pm[..., 1].astype(np.uint32) << 8)
        | (pm[..., 2].astype(np.uint32) << 16)
        | (a.astype(np.uint32) << 24)
    )
    if include_seam:
        p_prev, p_curr, p_next = np.roll(packed, 1, axis=0), packed, np.roll(packed, -1, axis=0)
    else:
        p_prev, p_curr, p_next = packed[:-2], packed[1:-1], packed[2:]
    counts = ((p_curr != p_prev) & (p_prev == p_next)).sum(axis=0)
    # 1 toggle = cyan/amber, 2 toggles = orange, >=3 toggles = bright crimson red
    out[counts == 1] = (255, 215, 64, 255)
    out[counts == 2] = (255, 130, 32, 255)
    out[counts >= 3] = (255, 42, 64, 255)
    return Image.fromarray(out, "RGBA")


def generate_scene_review_pack(
    spec: Dict[str, Any],
    composite_frames: Sequence[Any],
    out_dir: str | Path,
    *,
    scene_path: Optional[str | Path] = None,
    base_dir: Optional[str | Path] = None,
    layer_frames: Optional[Dict[str, List[Any]]] = None,
    layer_meta: Optional[Sequence[Dict[str, Any]]] = None,
    qa_report: Optional[Dict[str, Any]] = None,
    visual_plan_path: Optional[str | Path] = None,
    include_layer_frames: bool = True,
) -> Dict[str, Any]:
    """Build self-contained HTML Scene Review Pack for `pixelsmith-scene/1` (Rev 1.4.2 §8.1)."""
    import hashlib
    import numpy as np
    from PIL import Image

    pack_dir = Path(out_dir)
    pack_dir.mkdir(parents=True, exist_ok=True)
    n_frames = len(composite_frames)
    f0 = np.asarray(composite_frames[0], dtype=np.uint8)
    h, w = f0.shape[:2]
    durs = [int(d) for d in (spec.get("frame_durations_ms") or ([125] * n_frames))]
    is_loop = bool(spec.get("loop", True))
    direction = str(spec.get("direction", "forward"))
    include_seam = is_loop and direction != "pingpong"
    scene_name = str(spec.get("name", "scene"))

    # 1. Save diagnostic PNGs (A-B-A heatmap + sampled contact strip)
    aba_img = _render_aba_heatmap_png(composite_frames, include_seam=include_seam)
    aba_p = pack_dir / "aba_heatmap.png"
    aba_img.save(aba_p)

    sample_idxs = sorted({int(round(i * (n_frames - 1) / max(1, min(5, n_frames - 1)))) for i in range(min(6, n_frames))}) if n_frames > 1 else [0]
    cols_c = min(3, len(sample_idxs))
    rows_c = (len(sample_idxs) + cols_c - 1) // cols_c
    thumb_w = min(320, w)
    thumb_h = max(1, int(round(h * (thumb_w / float(w)))))
    contact_img = Image.new("RGBA", (cols_c * (thumb_w + 4) + 4, rows_c * (thumb_h + 4) + 4), (20, 22, 30, 255))
    for ci, fi in enumerate(sample_idxs):
        im_f = Image.fromarray(np.asarray(composite_frames[fi], dtype=np.uint8), "RGBA")
        if (thumb_w, thumb_h) != (w, h):
            im_f = im_f.resize((thumb_w, thumb_h), Image.Resampling.NEAREST)
        r_i, c_i = divmod(ci, cols_c)
        contact_img.paste(im_f, (4 + c_i * (thumb_w + 4), 4 + r_i * (thumb_h + 4)))
    contact_p = pack_dir / "contact_sheet.png"
    contact_img.save(contact_p)

    if qa_report is not None:
        (pack_dir / "qa_report.json").write_text(json.dumps(qa_report, indent=2) + "\n", encoding="utf-8")

    # 2. Deduplicated base64 asset store so static layers aren't repeated 24x inside HTML
    assets: Dict[str, str] = {}

    def _put_arr(arr_u8: np.ndarray) -> str:
        raw_b = np.ascontiguousarray(arr_u8, dtype=np.uint8).tobytes()
        key = hashlib.sha256(raw_b).hexdigest()[:16]
        if key not in assets:
            assets[key] = _img_to_b64(Image.fromarray(arr_u8, "RGBA"))
        return key

    lmeta_list = list(layer_meta or [])
    layer_ids = [str(m["id"]) for m in lmeta_list] if lmeta_list else list((layer_frames or {}).keys())
    frames_payload: List[Dict[str, Any]] = []
    for fi in range(n_frames):
        comp_key = _put_arr(np.asarray(composite_frames[fi], dtype=np.uint8))
        l_keys: Dict[str, str] = {}
        if include_layer_frames and layer_frames:
            for lid in layer_ids:
                lfl = layer_frames.get(lid)
                if lfl:
                    l_keys[lid] = _put_arr(np.asarray(lfl[fi % len(lfl)], dtype=np.uint8))
        frames_payload.append({
            "index": fi,
            "duration_ms": durs[fi] if fi < len(durs) else 125,
            "composite": comp_key,
            "layers": l_keys,
        })

    qa = qa_report or {
        "tier1_invariants": {"state": "PASS", "count": 0},
        "tier2_contracts": {"state": "INDETERMINATE", "count": 0},
        "tier3_heuristics": {"state": "INDETERMINATE", "count": 0},
        "tier4_artistic": {"state": "PENDING_HUMAN_REVIEW", "message": "Live human visual review required."},
        "indeterminate_checks": [],
        "overridden_checks": [],
        "findings": [],
        "metrics": {},
    }
    metrics = qa.get("metrics") or {}
    t_churn = metrics.get("temporal_churn") or {}
    t_aba = metrics.get("temporal_aba") or {}
    cov_m = metrics.get("motion_coverage_integrity") or {}
    mh_m = metrics.get("motion_hierarchy") or {}

    input_hashes = (
        compute_scene_build_input_hashes(scene_path, spec, base_dir=base_dir, visual_plan_path=visual_plan_path)
        if scene_path is not None
        else {}
    )

    t1 = qa["tier1_invariants"]["state"]
    t2 = qa["tier2_contracts"]["state"]
    t3 = qa["tier3_heuristics"]["state"]
    t4 = qa["tier4_artistic"]["state"]

    def _badge(state: str) -> str:
        cls = "ok" if state == "PASS" else ("fail" if state == "FAIL" else "warn")
        return f'<span class="badge {cls}">{html.escape(str(state))}</span>'

    # Build Temporal Churn & A-B-A table rows
    t_rows = []
    if t_churn.get("composite"):
        cc = t_churn["composite"]["screen_space_churn"]
        ca = (t_aba.get("composite") or {}).get("visible_combined") or {}
        t_rows.append(
            f"<tr><td><strong>composite</strong></td><td>composite</td>"
            f"<td>{cc.get('visible_combined_churn_mean_px', 0)}</td>"
            f"<td>{cc.get('legacy_raw_rgba_mean_px', 0)}</td>"
            f"<td>{ca.get('event_occurrences', 0)} ({ca.get('unique_coords', 0)} px)</td>"
            f"<td>-</td><td>report_only</td></tr>"
        )
    for lid, lc in (t_churn.get("layers") or {}).items():
        sc = lc.get("screen_space_churn") or {}
        la = ((t_aba.get("layers") or {}).get(lid) or {}).get("screen_space_aba") or {}
        lv = la.get("visible_combined") or {}
        mc = lc.get("motion_compensation") or {}
        mc_str = f"{mc.get('status')} (res={mc.get('residual_churn_mean_px')})"
        t_rows.append(
            f"<tr><td>{html.escape(lid)}</td><td>{html.escape(str(lc.get('effect_class', '')))}</td>"
            f"<td>{sc.get('visible_combined_churn_mean_px', 0)}</td>"
            f"<td>{sc.get('legacy_raw_rgba_mean_px', 0)}</td>"
            f"<td>{lv.get('event_occurrences', 0)} ({lv.get('unique_coords', 0)} px)</td>"
            f"<td>{lc.get('cel_opacity_step_changes', 0)}</td>"
            f"<td>{html.escape(mc_str)}</td></tr>"
        )
    temporal_table_html = "".join(t_rows) or "<tr><td colspan='7'>No temporal metrics (static or QA not supplied)</td></tr>"

    # Motion Coverage Integrity table
    cov_rows = []
    for lid, cm in cov_m.items():
        cov_rows.append(
            f"<tr><td>{html.escape(lid)}</td><td>{html.escape(str(cm.get('oracle_kind', '')))}</td>"
            f"<td>{html.escape(', '.join(cm.get('backing_layers') or []))}</td>"
            f"<td>{cm.get('worst_unintended_exposure_px', 0)} (f{cm.get('worst_frame', 0)})</td>"
            f"<td>{_badge(str(cm.get('status', 'INDETERMINATE')))}</td></tr>"
        )
    cov_table_html = "".join(cov_rows) or "<tr><td colspan='5'>No layers declared coverage_contract</td></tr>"

    # DAG / Lighting / Spatial Field inspection table
    dag_rows = []
    for m in lmeta_list:
        srcs = ", ".join(m.get("source_layers") or []) or "-"
        occs = ", ".join(m.get("occlude_by_layers") or []) or "-"
        fids = ", ".join(sorted({str(op.get("field_id")) for op in (m.get("operators_raw") or []) if op.get("field_id")})) or "-"
        d_anc = (m.get("dither") or {}).get("anchor_space") or (("object" if (m.get("dither") or {}).get("anchor_uv", True) else "screen") if m.get("dither") else "-")
        dag_rows.append(
            f"<tr><td>{html.escape(str(m['id']))}</td><td>{html.escape(str(m.get('kind', '')))}</td>"
            f"<td>z={m.get('z', 0)} | {html.escape(str(m.get('blend_mode', 'normal')))} | op={m.get('opacity', 255)}</td>"
            f"<td>{html.escape(fids)}</td><td>{html.escape(srcs)}</td><td>{html.escape(occs)}</td><td>{html.escape(str(d_anc))}</td></tr>"
        )
    dag_table_html = "".join(dag_rows) or "<tr><td colspan='7'>No layer metadata supplied</td></tr>"

    layer_toggles_html = "".join(
        f'<label style="margin-right:8px;"><input type="checkbox" class="layer-toggle" data-layer="{html.escape(lid)}" checked> {html.escape(lid)}</label>'
        for lid in layer_ids
    ) or "<em>Composite only</em>"

    ticks_html = "".join(
        f'<label style="margin-right:10px;"><input type="checkbox" name="defect_tick" value="{t}"> {t}</label>'
        for t in SCENE_DEFECT_TICKS
    )

    findings_html = "".join(
        f"<li><strong>[{html.escape(str(f.get('tier', '')))}:{html.escape(str(f.get('code', '')))}]</strong> "
        f"{html.escape(str(f.get('message', '')))}</li>"
        for f in (qa.get("findings") or [])[:60]
    ) or "<li>No automated defects flagged.</li>"

    zoom_scale = 2 if w >= 320 else 3
    pack_data = {
        "name": scene_name,
        "scene_path": Path(scene_path).name if scene_path else "scene.json",
        "width": w,
        "height": h,
        "direction": direction,
        "loop": is_loop,
        "layer_ids": layer_ids,
        "layer_blend": {str(m["id"]): str(m.get("blend_mode", "normal")) for m in lmeta_list},
        "layer_opacity": {str(m["id"]): int(m.get("opacity", 255)) for m in lmeta_list},
        "frames": frames_payload,
        "assets": assets,
        "input_hashes": input_hashes,
        "evaluation_scope": "scene_review_pack",
        "motion_hierarchy": mh_m,
    }

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Pixelsmith Scene Review Pack — {html.escape(scene_name)}</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 16px; background: #14161f; color: #e8ebf5; }}
  h1, h2, h3 {{ margin: 8px 0; }}
  .banner {{ display: flex; flex-wrap: wrap; gap: 10px; padding: 12px; background: #1f2333; border-radius: 8px; margin-bottom: 14px; }}
  .badge {{ padding: 3px 8px; border-radius: 4px; font-weight: 700; font-size: 12px; }}
  .badge.ok {{ background: #266b43; color: #eafff2; }}
  .badge.warn {{ background: #8c6218; color: #fff6dc; }}
  .badge.fail {{ background: #9b2632; color: #ffeaea; }}
  .panel {{ background: #1c202e; border: 1px solid #2e344b; border-radius: 8px; padding: 12px; margin-bottom: 14px; }}
  .stage-row {{ display: flex; flex-wrap: wrap; gap: 16px; align-items: flex-start; }}
  canvas {{ image-rendering: pixelated; background: #12141c; border: 1px solid #454e6b; }}
  .controls button {{ padding: 6px 12px; margin-right: 6px; background: #334066; color: #fff; border: 0; border-radius: 4px; cursor: pointer; }}
  .sheet-img {{ max-width: 100%; image-rendering: pixelated; border: 1px solid #3c435c; }}
  table {{ border-collapse: collapse; width: 100%; font-size: 12px; }}
  th, td {{ border: 1px solid #2e344b; padding: 5px 8px; text-align: left; }}
  th {{ background: #252b3d; }}
  .form-row {{ margin: 8px 0; display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }}
  textarea, input[type=text], select {{ background: #12141c; color: #fff; border: 1px solid #3c435c; padding: 6px; border-radius: 4px; }}
</style>
</head>
<body>
<h1>Scene Review Pack: {html.escape(scene_name)} ({w}x{h}, {n_frames}F, {len(layer_ids)}L)</h1>
<div class="banner">
  <div>Tier 1 Invariants: {_badge(t1)}</div>
  <div>Tier 2 Contracts: {_badge(t2)}</div>
  <div>Tier 3 Heuristics: {_badge(t3)} ({qa['tier3_heuristics'].get('count', 0)})</div>
  <div>Tier 4 Artistic: {_badge(t4)}</div>
  <div style="margin-left:auto;font-size:12px;opacity:.85;">Schema: pixelsmith-scene/1 | Loop: {is_loop} ({direction})</div>
</div>

<div class="panel">
  <h2>Live Scene Playback (Native 1x First, {zoom_scale}x Nearest-Neighbor Second)</h2>
  <div class="controls" style="margin-bottom:10px;">
    <button id="btnPlay">Pause</button>
    <button id="btnSlow">Speed: 1.0x</button>
    <button id="btnPrev">&lt; Prev</button>
    <button id="btnNext">Next &gt;</button>
    <button id="btnMode">Mode: Composite</button>
    <span id="frameLabel" style="margin-left:10px;font-weight:700;"></span>
  </div>
  <div style="margin-bottom:10px;line-height:1.8;">Layers (toggle in Layer Stack mode): {layer_toggles_html}</div>
  <div class="stage-row">
    <div><div><strong>1x Native</strong></div><canvas id="cv1" width="{w}" height="{h}"></canvas></div>
    <div><div>{zoom_scale}x Nearest-Neighbor</div><canvas id="cvZ" width="{w * zoom_scale}" height="{h * zoom_scale}" style="max-width:100%;height:auto;"></canvas></div>
  </div>
</div>

<div class="panel">
  <h2>Visible-State A-B-A Flicker Heatmap &amp; Key-Frame Contact Strip</h2>
  <div class="stage-row">
    <div><div>A-B-A Heatmap (amber=1, orange=2, red=&gt;=3 toggles)</div><img class="sheet-img" src="{_file_to_b64(aba_p)}" alt="aba heatmap"></div>
    <div><div>Sampled Contact Strip</div><img class="sheet-img" src="{_file_to_b64(contact_p)}" alt="contact sheet"></div>
  </div>
</div>

<div class="panel">
  <h2>Motion Coverage Integrity (Contract-Driven)</h2>
  <table>
    <thead><tr><th>Layer</th><th>Oracle</th><th>Linked Backing</th><th>Worst Unintended Exposure</th><th>Status</th></tr></thead>
    <tbody>{cov_table_html}</tbody>
  </table>
</div>

<div class="panel">
  <h2>Temporal Pixel Churn &amp; Unified Visible-State A-B-A (Report-Only)</h2>
  <table>
    <thead><tr><th>Layer</th><th>Role</th><th>Visible Churn (px/f)</th><th>Legacy Raw RGBA (px/f)</th><th>Visible A-B-A (events / unique)</th><th>Cel Opacity Steps</th><th>Motion Compensation</th></tr></thead>
    <tbody>{temporal_table_html}</tbody>
  </table>
</div>

<div class="panel">
  <h2>Scene Motion Fields, Dither Anchoring, Occlusion, Shadows &amp; Reflections DAG</h2>
  <table>
    <thead><tr><th>Layer</th><th>Kind</th><th>Stack / Blend</th><th>Spatial Fields</th><th>Source Layers</th><th>Occluded By</th><th>Dither Anchor</th></tr></thead>
    <tbody>{dag_table_html}</tbody>
  </table>
</div>

<div class="panel">
  <h2>QA Findings (First 60)</h2>
  <ul>{findings_html}</ul>
</div>

<div class="panel">
  <h2>Owner Scene Visual Acceptance Form</h2>
  <div class="form-row">
    <label>Reviewer: <input id="revName" type="text" value="owner"></label>
    <label>Visual Quality (1-5): <select id="visRating"><option>5</option><option selected>4</option><option>3</option><option>2</option><option>1</option></select></label>
    <label>Motion Quality (1-5): <select id="motRating"><option>5</option><option selected>4</option><option>3</option><option>2</option><option>1</option></select></label>
    <label>Verdict: <select id="verdict"><option value="accepted">accepted</option><option value="rejected">rejected</option></select></label>
  </div>
  <div class="form-row">Defects observed: {ticks_html}</div>
  <div class="form-row"><textarea id="revNotes" rows="3" cols="70" placeholder="Notes on native-1x readability, spatial wind, occlusion, shadows, reflections, loop seam..."></textarea></div>
  <button id="btnDownload" style="padding:8px 16px;background:#266b43;color:#fff;border:0;border-radius:4px;cursor:pointer;">Download scene_acceptance.json</button>
</div>

<script>
const PACK = {escape_json_for_html_script(pack_data)};
const W = PACK.width, H = PACK.height, Z = {zoom_scale};
const cv1 = document.getElementById("cv1"), cvZ = document.getElementById("cvZ");
const c1 = cv1.getContext("2d"), cZ = cvZ.getContext("2d");
c1.imageSmoothingEnabled = false; cZ.imageSmoothingEnabled = false;
const imgs = {{}};
Object.entries(PACK.assets).forEach(([k, src]) => {{ const im = new Image(); im.src = src; imgs[k] = im; }});
let idx = 0, playing = true, speedMult = 1.0, layerMode = false, timer = null;
function activeLayers() {{
  return Array.from(document.querySelectorAll(".layer-toggle")).filter(cb => cb.checked).map(cb => cb.dataset.layer);
}}
function render() {{
  const f = PACK.frames[idx];
  document.getElementById("frameLabel").textContent = `Frame ${{idx+1}}/${{PACK.frames.length}} (${{f.duration_ms}}ms)`;
  [[c1, 1], [cZ, Z]].forEach(([ctx, sc]) => {{
    ctx.clearRect(0, 0, W * sc, H * sc);
    if (layerMode && Object.keys(f.layers || {{}}).length > 0) {{
      activeLayers().forEach(lid => {{
        const k = f.layers[lid];
        if (!k || !imgs[k]) return;
        ctx.save();
        const op = (PACK.layer_opacity[lid] ?? 255) / 255.0;
        ctx.globalAlpha = op;
        const bm = PACK.layer_blend[lid] || "normal";
        ctx.globalCompositeOperation = bm === "screen" ? "screen" : (bm === "multiply" ? "multiply" : (bm === "addition" ? "lighter" : "source-over"));
        ctx.drawImage(imgs[k], 0, 0, W * sc, H * sc);
        ctx.restore();
      }});
    }} else {{
      const im = imgs[f.composite];
      if (im) ctx.drawImage(im, 0, 0, W * sc, H * sc);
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
document.getElementById("btnMode").onclick = (e) => {{ layerMode = !layerMode; e.target.textContent = layerMode ? "Mode: Layer Stack" : "Mode: Composite"; render(); }};
document.querySelectorAll(".layer-toggle").forEach(cb => cb.addEventListener("change", () => {{ if (!layerMode) {{ layerMode = true; document.getElementById("btnMode").textContent = "Mode: Layer Stack"; }} render(); }}));
document.getElementById("btnDownload").onclick = () => {{
  const ticks = Array.from(document.querySelectorAll("input[name=defect_tick]:checked")).map(x => x.value);
  const acc = {{
    schema: "{SCENE_ACCEPTANCE_SCHEMA}",
    scene_name: PACK.name,
    scene_path: PACK.scene_path,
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
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "scene_acceptance.json"; a.click();
}};
setTimeout(() => {{ render(); scheduleNext(); }}, 100);
</script>
</body>
</html>
"""
    index_p = pack_dir / "index.html"
    index_p.write_text(html_doc, encoding="utf-8")
    return {
        "index_html": str(index_p),
        "aba_heatmap": str(aba_p),
        "contact_sheet": str(contact_p),
        "qa_report": str(pack_dir / "qa_report.json") if qa_report is not None else None,
        "input_hashes_count": len(input_hashes),
        "unique_embedded_assets": len(assets),
    }
