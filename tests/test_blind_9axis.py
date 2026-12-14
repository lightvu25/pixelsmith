"""Tests for native-1x 9-axis blind pack & Rev 2.2.1 §10.6 visual-quality aggregation rules."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from conftest import ROOT

EVALS = ROOT / "evals"
sys.path.insert(0, str(EVALS))
try:
    from blind_pack_9axis import build_9axis_blind_pack
    from score_9axis import ALL_NINE_AXES, aggregate_9axis_scores
finally:
    if str(EVALS) in sys.path:
        sys.path.remove(str(EVALS))


def _make_manifest():
    return [
        {
            "id": "CAND_A_r1",
            "spec_path": str(ROOT / "examples" / "player_rigged" / "anims" / "sword_slash" / "spec.json"),
            "workspace_root": str(ROOT),
            "candidate": "A",
            "role": "candidate",
            "run_id": "A1",
        },
        {
            "id": "CAND_B_r1",
            "spec_path": str(ROOT / "examples" / "player_rigged" / "anims" / "idle_breathe" / "spec.json"),
            "workspace_root": str(ROOT),
            "candidate": "B",
            "role": "candidate",
            "run_id": "B1",
        },
        {
            "id": "CAND_B_r2",
            "spec_path": str(ROOT / "examples" / "slime" / "anims" / "idle" / "spec.json"),
            "workspace_root": str(ROOT),
            "candidate": "B",
            "role": "candidate",
            "run_id": "B2",
        },
        {
            "id": "ANCHOR_B20",
            "spec_path": str(ROOT / "examples" / "player_rigged" / "anims" / "sword_slash" / "spec.json"),
            "workspace_root": str(ROOT),
            "candidate": "INCUMBENT_B20",
            "role": "calibration_anchor",
            "run_id": "B20_ANCHOR",
        },
    ]


def _rev(rid: str, scores_by_clip: dict, *, author: bool = False) -> dict:
    ratings = {}
    for cid, vq in scores_by_clip.items():
        ratings[cid] = {
            "visual_quality": vq,
            "silhouette_recognizability": vq,
            "anatomy_attachment": vq,
            "pixel_cleanliness": vq,
            "animation_readability": vq,
        }
    return {"reviewer_id": rid, "is_author_of_b_or_c": author, "ratings": ratings}


def test_blind_pack_9axis_separates_private_key_zero_leaks_and_native_1x(tmp_path: Path):
    pack_dir = tmp_path / "reviewer_pack"
    key_p = tmp_path / "private" / "key.json"
    meta = build_9axis_blind_pack(_make_manifest(), pack_dir, seed=123, diag_scale=4, private_key_out=key_p)

    html = Path(meta["index_html"]).read_text(encoding="utf-8")
    assert not (pack_dir / "key.json").exists()
    assert key_p.is_file()
    assert "http://" not in html and "https://" not in html
    assert "Native 1x" in html
    assert "Diagnostic Only" in html
    for secret in ("CAND_A_r1", "CAND_B_r1", "ANCHOR_B20", "INCUMBENT_B20", "calibration_anchor"):
        assert secret not in html


def test_score_9axis_approved_median_floor_anchor_exclusion_and_indeterminate(tmp_path: Path):
    pack_dir = tmp_path / "pack"
    key_p = tmp_path / "priv" / "key.json"
    build_9axis_blind_pack(_make_manifest(), pack_dir, seed=77, private_key_out=key_p)
    key_data = json.loads(key_p.read_text(encoding="utf-8"))

    by_entry = {c["entry_id"]: c["clip_id"] for c in key_data["clips"]}
    cid_a = by_entry["CAND_A_r1"]
    cid_b1 = by_entry["CAND_B_r1"]
    cid_b2 = by_entry["CAND_B_r2"]
    cid_anc = by_entry["ANCHOR_B20"]

    # 0 reviewers -> PENDING_HUMAN_REVIEW
    s0 = aggregate_9axis_scores(key_data, [])
    assert s0["candidates"]["A"]["visual_quality_summary"]["status"] == "PENDING_HUMAN_REVIEW"
    assert set(ALL_NINE_AXES) == set(s0["candidates"]["A"]["clips"][0]["axes"].keys())

    # Valid 3 independent reviewers: B1 median=5, B2 median=3 -> candidate median=4.0 (meets floor 4.0, 1/2 proportion);
    # Anchor B20 scored 1 MUST NOT pull B's median down or enter denominator!
    r1 = _rev("rev1", {cid_a: 3, cid_b1: 5, cid_b2: 3, cid_anc: 1})
    r2 = _rev("rev2", {cid_a: 3, cid_b1: 5, cid_b2: 3, cid_anc: 1})
    r3 = _rev("rev3", {cid_a: 4, cid_b1: 4, cid_b2: 4, cid_anc: 2})
    s_ok = aggregate_9axis_scores(key_data, [r1, r2, r3])
    b_sum = s_ok["candidates"]["B"]["visual_quality_summary"]
    assert b_sum["status"] == "COMPLETE"
    assert b_sum["candidate_median"] == 4.0
    assert b_sum["meets_floor"] is True
    assert b_sum["clips_ge_floor_count"] == 1
    assert b_sum["clips_total"] == 2
    assert b_sum["clips_ge_floor_proportion"] == 0.5
    assert [c["clip_id"] for c in b_sum["clips_below_floor"]] == [cid_b2]
    assert len(s_ok["calibration_anchors"]) == 1
    assert s_ok["calibration_anchors"][0]["axes"]["visual_quality"]["clip_median"] == 1.0

    # Candidate A has median 3.0 < 4.0 -> fails visual quality floor
    a_sum = s_ok["candidates"]["A"]["visual_quality_summary"]
    assert a_sum["candidate_median"] == 3.0 and a_sum["meets_floor"] is False

    # ABSTAIN or <3 reviewers -> INDETERMINATE (never silently passes or imputes)
    r3_abs = _rev("rev3", {cid_a: 4, cid_b1: 4, cid_b2: "ABSTAIN", cid_anc: 2})
    s_abs = aggregate_9axis_scores(key_data, [r1, r2, r3_abs])
    assert s_abs["candidates"]["B"]["visual_quality_summary"]["status"] == "INDETERMINATE"
    assert cid_b2 in s_abs["candidates"]["B"]["visual_quality_summary"]["incomplete_or_indeterminate_clips"]

    s_2rev = aggregate_9axis_scores(key_data, [r1, r2])
    assert s_2rev["candidates"]["A"]["visual_quality_summary"]["status"] == "INDETERMINATE"

    # Author of B/C or duplicate reviewer ID rejected
    with pytest.raises(ValueError, match="independent"):
        aggregate_9axis_scores(key_data, [r1, r2, _rev("rev4", {}, author=True)])
    with pytest.raises(ValueError, match="duplicate"):
        aggregate_9axis_scores(key_data, [r1, r2, r2])
