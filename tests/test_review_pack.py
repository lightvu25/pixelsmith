"""Wave 4 tests — Self-Contained HTML Look-Round Review Pack & `acceptance.json` Verification."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from conftest import ROOT
from pixelsmith.anim import load_spec, resolve_frames_with_trace
from pixelsmith.choreo import load_choreography
from pixelsmith.qa import evaluate_anim_qa
from pixelsmith.review_pack import (
    ACCEPTANCE_SCHEMA,
    KEYS_ONLY_EVALUATION_SCOPE,
    AcceptanceError,
    generate_review_pack,
    verify_acceptance,
    write_acceptance,
)

PLAYER_SLASH = ROOT / "examples" / "player_rigged" / "anims" / "sword_slash"


def test_review_pack_is_self_contained_with_all_controls_and_zero_cdn_urls(tmp_path: Path):
    spec = load_spec(str(PLAYER_SLASH / "spec.json"), workspace_root=str(ROOT))
    frames, ops = resolve_frames_with_trace(spec)
    choreo_p = PLAYER_SLASH / "choreography.json"
    choreo = load_choreography(choreo_p, anatomy_spec=spec.anatomy_spec, valid_frame_ids={rf.spec.id for rf in frames})
    qa = evaluate_anim_qa(spec, frames, op_table=ops)

    meta = generate_review_pack(
        spec, frames, tmp_path / "pack",
        qa_report=qa, choreo=choreo, choreo_path=choreo_p, op_table=ops, scale=2,
    )
    html_text = Path(meta["index_html"]).read_text(encoding="utf-8")
    assert Path(meta["contact"]).is_file()
    assert Path(meta["diff"]).is_file()
    assert Path(meta["mc_diff"]).is_file()
    assert Path(meta["silhouettes"]).is_file()
    assert Path(meta["qa_report"]).is_file()

    # Verify required controls, scales, 4-tier verdict banner, and zero external CDN links
    for token in ("1x native", "3x", "6x", "0.5", "btnPrev", "btnNext", "Tier 1 Invariants", "Tier 4 Artistic", "PENDING_HUMAN_REVIEW", "exploratory_gate_q_not_formal_c2"):
        assert token in html_text
    assert "http://" not in html_text
    assert "https://" not in html_text


def test_acceptance_hash_invalidation_and_c2_scope_separation(tmp_path: Path):
    work = tmp_path / "rig"
    shutil.copytree(ROOT / "examples" / "player_rigged", work)
    spec_p = work / "anims" / "idle_breathe" / "spec.json"
    choreo_p = work / "anims" / "idle_breathe" / "choreography.json"
    spec = load_spec(str(spec_p), workspace_root=str(work))

    # Rejects formal_c2 masquerade
    with pytest.raises(AcceptanceError):
        write_acceptance(
            spec, tmp_path / "bad_acc.json",
            reviewer="owner", reviewed_at="2026-12-08T10:00:00Z",
            visual_rating=5, motion_rating=5, defect_ticks=[],
            verdict="accepted", evaluation_scope="formal_c2",
        )

    # Valid acceptance passes
    acc_p = tmp_path / "acceptance.json"
    write_acceptance(
        spec, acc_p,
        reviewer="owner", reviewed_at="2026-12-08T10:00:00Z",
        visual_rating=4, motion_rating=5, defect_ticks=[],
        verdict="accepted", choreo_path=choreo_p,
    )
    ok = verify_acceptance(spec, acc_p, choreo_path=choreo_p)
    assert ok["state"] == "PASS"
    assert ok["evaluation_scope"] == "exploratory_gate_q_not_formal_c2"

    # Tamper 1 byte in f1.patch -> FAIL [acceptance-hash-mismatch]
    f1_p = work / "anims" / "idle_breathe" / "f1.patch"
    f1_p.write_text(f1_p.read_text(encoding="utf-8") + "# drifted\n", encoding="utf-8")
    drifted = verify_acceptance(spec, acc_p, choreo_path=choreo_p)
    assert drifted["state"] == "FAIL"
    assert drifted["code"] == "acceptance-hash-mismatch"
    assert "patch:f1.patch" in drifted["drifted_inputs"]


def test_acceptance_rejects_missing_or_extra_hash_keys_and_escapes_script(tmp_path: Path):
    work = tmp_path / "rig_keys"
    shutil.copytree(ROOT / "examples" / "player_rigged", work)
    spec_p = work / "anims" / "idle_breathe" / "spec.json"
    choreo_p = work / "anims" / "idle_breathe" / "choreography.json"
    spec = load_spec(str(spec_p), workspace_root=str(work))

    acc_p = tmp_path / "acceptance.json"
    write_acceptance(
        spec, acc_p,
        reviewer="owner", reviewed_at="2026-12-09T10:00:00Z",
        visual_rating=4, motion_rating=4, defect_ticks=[],
        verdict="accepted", choreo_path=choreo_p,
    )

    # Removing an expected key (e.g. omitting choreography.json hash) must FAIL!
    raw = json.loads(acc_p.read_text(encoding="utf-8"))
    raw["build_input_hashes"].pop("choreography.json")
    acc_missing = tmp_path / "acceptance_missing.json"
    acc_missing.write_text(json.dumps(raw, indent=2), encoding="utf-8")
    res_m = verify_acceptance(spec, acc_missing, choreo_path=choreo_p)
    assert res_m["state"] == "FAIL"
    assert res_m["code"] == "acceptance-hash-mismatch"
    assert "choreography.json" in res_m["drifted_inputs"]

    # Adding a bogus extra key must also FAIL!
    raw2 = json.loads(acc_p.read_text(encoding="utf-8"))
    raw2["build_input_hashes"]["bogus_extra"] = "0" * 64
    acc_extra = tmp_path / "acceptance_extra.json"
    acc_extra.write_text(json.dumps(raw2, indent=2), encoding="utf-8")
    res_e = verify_acceptance(spec, acc_extra, choreo_path=choreo_p)
    assert res_e["state"] == "FAIL"
    assert "bogus_extra" in res_e["drifted_inputs"]

    # Script breakout payload in spec name / frame note must be escaped inside <script>
    spec.name = "evil</script><img src=x onerror=alert(1)>"
    frames, ops = resolve_frames_with_trace(spec)
    qa = evaluate_anim_qa(spec, frames, op_table=ops)
    meta = generate_review_pack(spec, frames, tmp_path / "pack_xss", qa_report=qa, op_table=ops, scale=1)
    html_text = Path(meta["index_html"]).read_text(encoding="utf-8")
    # Extract inline <script> block and ensure raw </script> cannot terminate it early
    script_idx = html_text.index("<script>")
    script_body = html_text[script_idx + len("<script>") : html_text.rindex("</script>")]
    assert "</script>" not in script_body
    assert "<\\/script>" in script_body


def test_keys_only_gate_scope_separation_conservative_hashes_and_diagnostic_overlay(tmp_path: Path):
    from pixelsmith.anim import keys_only
    from pixelsmith.cli import main as cli_main

    work = tmp_path / "rig_keys_gate"
    shutil.copytree(ROOT / "examples" / "player_rigged", work)
    spec_p = work / "anims" / "sword_slash" / "spec.json"
    choreo_p = work / "anims" / "sword_slash" / "choreography.json"
    spec = load_spec(str(spec_p), workspace_root=str(work))
    all_frames, ops = resolve_frames_with_trace(spec)
    key_frames = keys_only(all_frames)
    assert [rf.spec.id for rf in key_frames] == ["f0", "f2", "f3", "f4"]

    # 1. Generate keys-only review pack with a separate kinematic diagnostic overlay
    overlay = {
        "frames": {
            "f0": {"points": {"p0": [20.0, 25.0]}, "segments": [[[20.0, 25.0], [30.0, 20.0]]], "targets": [{"requested": [31.0, 19.0], "solved": [30.0, 20.0]}], "label": "f0 diag"},
        }
    }
    frames_bytes_before = [rf.grid.data.copy() for rf in key_frames]
    meta = generate_review_pack(
        spec,
        key_frames,
        tmp_path / "pack_keys",
        choreo_path=choreo_p,
        op_table=ops,
        scale=3,
        evaluation_scope=KEYS_ONLY_EVALUATION_SCOPE,
        diagnostic_overlay=overlay,
    )
    assert meta["evaluation_scope"] == "keys_only_gate"
    assert meta["reviewed_frame_ids"] == ["f0", "f2", "f3", "f4"]
    assert meta["kinematic_diag"] is not None and Path(meta["kinematic_diag"]).is_file()
    # Production grid bytes remain strictly untouched
    assert all((rf.grid.data == b).all() for rf, b in zip(key_frames, frames_bytes_before))
    html_text = Path(meta["index_html"]).read_text(encoding="utf-8")
    assert "Key-Pose Review Gate (NOT complete-animation acceptance)" in html_text
    assert "Kinematic &amp; Contact Diagnostic Overlay (Separate from Production Pixels)" in html_text

    # 2. Key-pose acceptance passes when expected_scope='keys_only_gate' and is_complete_animation_acceptance=False,
    #    but MUST FAIL when presented as complete-animation acceptance!
    acc_keys = tmp_path / "acc_keys.json"
    write_acceptance(
        spec,
        acc_keys,
        reviewer="owner",
        reviewed_at="2026-12-14T10:00:00Z",
        visual_rating=4,
        motion_rating=4,
        defect_ticks=[],
        verdict="accepted",
        choreo_path=choreo_p,
        evaluation_scope=KEYS_ONLY_EVALUATION_SCOPE,
    )
    ok_keys = verify_acceptance(spec, acc_keys, choreo_path=choreo_p, expected_scope=KEYS_ONLY_EVALUATION_SCOPE)
    assert ok_keys["state"] == "PASS" and ok_keys["is_complete_animation_acceptance"] is False

    mismatch = verify_acceptance(
        spec, acc_keys, choreo_path=choreo_p, expected_scope="exploratory_gate_q_not_formal_c2"
    )
    assert mismatch["state"] == "FAIL" and mismatch["code"] == "acceptance-scope-mismatch"

    # 3. Editing an inbetween patch (f1.patch) conservatively invalidates key-pose acceptance
    f1_p = work / "anims" / "sword_slash" / "f1.patch"
    f1_p.write_text(f1_p.read_text(encoding="utf-8") + "# drift\n", encoding="utf-8")
    stale = verify_acceptance(spec, acc_keys, choreo_path=choreo_p, expected_scope=KEYS_ONLY_EVALUATION_SCOPE)
    assert stale["state"] == "FAIL" and stale["code"] == "acceptance-hash-mismatch"
    assert "patch:f1.patch" in stale["drifted_inputs"]

    # 4. CLI choreo review-pack --keys-only works cleanly
    rc = cli_main([
        "choreo", "review-pack", str(spec_p),
        "--keys-only", "--workspace-root", str(work),
        "-o", str(tmp_path / "cli_keys_pack"),
    ])
    assert rc == 0
    assert (tmp_path / "cli_keys_pack" / "index.html").is_file()

