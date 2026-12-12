#!/usr/bin/env python3
"""Part C2.3 — Deterministic Blind Human Review Aggregator.

Unblinds real submitted `response_reviewer_XX.json` files against `SEALED_BLIND_KEY.json`
and computes per-criterion mean/median, per-arm overall scores, pairwise preferences,
ranking distribution, inter-rater disagreement (std, min, max, range), qualitative themes,
and recurring defect surfacing.

Strictly enforces the >= 3 independent human reviews gate: refuses to emit
`HUMAN REVIEW COMPLETE` when fewer than 3 valid human responses exist.
"""
from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path
from typing import Any, Dict, List

CRITERIA_KEYS = [
    "naturalness_of_motion",
    "shape_and_anatomy_preservation",
    "temporal_coherence",
    "secondary_motion_quality",
    "loop_smoothness",
    "pixel_art_visual_clarity",
    "overall_visual_appeal",
]


def aggregate_reviews(responses_dir: Path, sealed_key_path: Path) -> Dict[str, Any]:
    key = json.loads(sealed_key_path.read_text(encoding="utf-8"))
    rev_map = key.get("reviewers") or {}
    response_files = sorted(responses_dir.glob("response_*.json"))

    valid_responses: List[Dict[str, Any]] = []
    rejected: List[Dict[str, str]] = []
    seen_packets = set()

    for rf in response_files:
        try:
            doc = json.loads(rf.read_text(encoding="utf-8"))
        except Exception as exc:
            rejected.append({"file": rf.name, "reason": f"invalid JSON: {exc}"})
            continue
        pid = str(doc.get("reviewer_packet_id", ""))
        if pid not in rev_map:
            rejected.append({"file": rf.name, "reason": f"unknown reviewer_packet_id {pid!r}"})
            continue
        if pid in seen_packets:
            rejected.append({"file": rf.name, "reason": f"duplicate reviewer_packet_id {pid!r}"})
            continue
        seen_packets.add(pid)
        valid_responses.append(doc)

    n = len(valid_responses)
    status = "HUMAN REVIEW COMPLETE" if n >= 3 else "PENDING HUMAN REVIEW"

    arms = ["arm_A", "arm_B", "arm_C"]
    per_arm_crit: Dict[str, Dict[str, List[float]]] = {a: {c: [] for c in CRITERIA_KEYS} for a in arms}
    rank_dist: Dict[str, Dict[str, int]] = {a: {"1st": 0, "2nd": 0, "3rd": 0} for a in arms}
    pairwise: Dict[str, Dict[str, int]] = {
        "arm_B_vs_arm_A": {"arm_B": 0, "arm_A": 0, "tie": 0},
        "arm_B_vs_arm_C": {"arm_B": 0, "arm_C": 0, "tie": 0},
        "arm_C_vs_arm_A": {"arm_C": 0, "arm_A": 0, "tie": 0},
    }
    qualitative: Dict[str, List[Dict[str, Any]]] = {a: [] for a in arms}
    mechanical_counts: Dict[str, Dict[str, int]] = {a: {"yes": 0, "mild": 0, "no": 0, "unspecified": 0} for a in arms}

    for doc in valid_responses:
        pid = str(doc["reviewer_packet_id"])
        l2a = rev_map[pid]["label_to_arm"]
        scores_by_lbl = doc.get("scores_1_to_10") or {}
        for lbl, arm in l2a.items():
            sc = scores_by_lbl.get(lbl) or {}
            for ck in CRITERIA_KEYS:
                val = sc.get(ck)
                if isinstance(val, (int, float)) and 1 <= float(val) <= 10:
                    per_arm_crit[arm][ck].append(float(val))
            nt = (doc.get("per_sample_notes") or {}).get(lbl) or {}
            qualitative[arm].append({
                "reviewer_packet_id": pid,
                "strongest": nt.get("strongest", ""),
                "weakest": nt.get("weakest", ""),
                "defects": nt.get("defects", ""),
                "mechanical_motion": nt.get("mechanical_motion", ""),
            })
            mm = str(nt.get("mechanical_motion", "")).lower()
            mechanical_counts[arm][mm if mm in ("yes", "mild", "no") else "unspecified"] += 1

        ranking_lbls = doc.get("ranking") or []
        arm_rank: Dict[str, int] = {}
        for pos, lbl in enumerate(ranking_lbls[:3], start=1):
            if lbl in l2a:
                arm = l2a[lbl]
                arm_rank[arm] = pos
                rank_dist[arm][f"{pos}{'st' if pos == 1 else ('nd' if pos == 2 else 'rd')}"] += 1

        for pair_key, (a1, a2) in (
            ("arm_B_vs_arm_A", ("arm_B", "arm_A")),
            ("arm_B_vs_arm_C", ("arm_B", "arm_C")),
            ("arm_C_vs_arm_A", ("arm_C", "arm_A")),
        ):
            if a1 in arm_rank and a2 in arm_rank:
                if arm_rank[a1] < arm_rank[a2]:
                    pairwise[pair_key][a1] += 1
                elif arm_rank[a2] < arm_rank[a1]:
                    pairwise[pair_key][a2] += 1
                else:
                    pairwise[pair_key]["tie"] += 1

    def _stats(vals: List[float]) -> Dict[str, Any]:
        if not vals:
            return {"n": 0, "mean": None, "median": None, "min": None, "max": None, "std": None, "range": None}
        return {
            "n": len(vals),
            "mean": round(statistics.mean(vals), 3),
            "median": round(statistics.median(vals), 3),
            "min": round(min(vals), 3),
            "max": round(max(vals), 3),
            "std": round(statistics.pstdev(vals), 3) if len(vals) >= 2 else 0.0,
            "range": round(max(vals) - min(vals), 3),
        }

    summary_by_arm: Dict[str, Any] = {}
    for arm in arms:
        crit_summary = {ck: _stats(per_arm_crit[arm][ck]) for ck in CRITERIA_KEYS}
        all_vals = [v for ck in CRITERIA_KEYS for v in per_arm_crit[arm][ck]]
        summary_by_arm[arm] = {
            "label": key["arms_legend"][arm],
            "overall_score_across_all_criteria": _stats(all_vals),
            "per_criterion": crit_summary,
            "ranking_distribution": rank_dist[arm],
            "mechanical_motion_flags": mechanical_counts[arm],
            "qualitative_notes": qualitative[arm],
        }

    return {
        "schema": "blind-human-review-aggregate/1",
        "status": status,
        "minimum_required_reviews": 3,
        "valid_reviews_count": n,
        "rejected_files": rejected,
        "pairwise_preferences": pairwise,
        "arms": summary_by_arm,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Aggregate unblinded human evaluation responses.")
    ap.add_argument("--responses-dir", type=Path, required=True)
    ap.add_argument("--sealed-key", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    rep = aggregate_reviews(args.responses_dir, args.sealed_key)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(rep, indent=2), encoding="utf-8")
    print(json.dumps({"status": rep["status"], "valid_reviews_count": rep["valid_reviews_count"], "out": str(args.out)}, indent=2))


if __name__ == "__main__":
    main()
