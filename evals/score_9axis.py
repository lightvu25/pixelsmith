"""Aggregate blind 9-axis ratings strictly under Rev 2.2.1 §10.6 rules.

Enforces:
  - All 9 scorecard axes preserved independently (never collapsed/averaged into a single score).
  - Minimum 3 distinct non-author reviewers (`is_author_of_b_or_c == False`).
  - Missing or `ABSTAIN` visual_quality ratings keep that clip & candidate `INDETERMINATE` (never imputed).
  - When 0 human reviewer files are supplied, marks Tier-4 `visual_quality` `PENDING_HUMAN_REVIEW`.
  - Computes per-clip median, candidate-level median, comparison against `gate_q_min = 4.0`,
    and descriptive count & proportion reaching `4.0` plus every below-floor clip (NO invented pass-% cutoff).
  - Calibration anchors (e.g. incumbent B20) are scored separately and excluded from candidate medians/denominators.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

ALL_NINE_AXES = (
    "visual_quality",
    "silhouette_recognizability",
    "anatomy_attachment",
    "pixel_cleanliness",
    "editability_provenance",
    "repair_safety",
    "animation_readability",
    "regression_fault_rates",
    "reproducibility",
)
VISUAL_FLOOR = 4.0
MIN_REVIEWERS = 3


def aggregate_9axis_scores(
    key_data: Dict[str, Any],
    reviewer_payloads: Sequence[Dict[str, Any]],
    *,
    automated_axes: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Aggregate raw reviewer ratings and automated axes without collapsing the 9 dimensions."""
    clips = list(key_data.get("clips") or [])
    seen_reviewers: set[str] = set()
    valid_reviewers: List[Dict[str, Any]] = []
    for rp in reviewer_payloads:
        rid = str(rp.get("reviewer_id") or "").strip()
        if not rid:
            raise ValueError("reviewer payload missing reviewer_id")
        if rp.get("is_author_of_b_or_c", True) is not False:
            raise ValueError(f"reviewer {rid!r} is not confirmed independent of Candidate B/C authoring")
        if rid in seen_reviewers:
            raise ValueError(f"duplicate reviewer_id {rid!r}")
        seen_reviewers.add(rid)
        valid_reviewers.append(rp)

    auto_map = automated_axes or {}

    def _score_clip_vq(cid: str) -> Dict[str, Any]:
        raw_entries: List[Dict[str, Any]] = []
        valid_scores: List[int] = []
        missing_or_abstained: List[str] = []
        for rp in valid_reviewers:
            rid = str(rp["reviewer_id"]).strip()
            crow = (rp.get("ratings") or {}).get(cid)
            val = crow.get("visual_quality") if isinstance(crow, dict) else None
            raw_entries.append({"reviewer_id": rid, "value": val if val is not None else "MISSING"})
            if isinstance(val, int) and not isinstance(val, bool) and 1 <= val <= 5:
                valid_scores.append(val)
            else:
                missing_or_abstained.append(rid)

        n_rev = len(valid_reviewers)
        if n_rev == 0:
            return {
                "status": "PENDING_HUMAN_REVIEW",
                "clip_median": None,
                "valid_count": 0,
                "required_reviewers": MIN_REVIEWERS,
                "raw_ratings": raw_entries,
                "missing_or_abstained": [],
                "disagreement": None,
            }
        complete = (n_rev >= MIN_REVIEWERS) and (len(valid_scores) == n_rev) and (len(missing_or_abstained) == 0)
        med = float(statistics.median(valid_scores)) if valid_scores else None
        disagreement = (
            {
                "min": min(valid_scores),
                "max": max(valid_scores),
                "range": max(valid_scores) - min(valid_scores),
                "stdev": round(statistics.pstdev(valid_scores), 4),
            }
            if valid_scores
            else None
        )
        return {
            "status": "COMPLETE" if complete else "INDETERMINATE",
            "clip_median": med if complete else None,
            "partial_median": med if (not complete and valid_scores) else None,
            "valid_count": len(valid_scores),
            "required_reviewers": MIN_REVIEWERS,
            "raw_ratings": raw_entries,
            "missing_or_abstained": missing_or_abstained,
            "disagreement": disagreement,
        }

    # Partition candidate runs vs unlabeled calibration anchors
    cand_groups: Dict[str, List[Dict[str, Any]]] = {}
    anchors: List[Dict[str, Any]] = []

    for clip in clips:
        cid = clip["clip_id"]
        vq = _score_clip_vq(cid)
        entry_id = clip.get("entry_id", cid)
        clip_kind = str(clip.get("kind") or "animation").strip().lower()
        is_static_scene = (clip_kind == "scene") and bool(clip.get("is_static", True))
        auto = dict(auto_map.get(entry_id, {}))
        human_other = {}
        for ax in ("silhouette_recognizability", "anatomy_attachment", "pixel_cleanliness", "animation_readability"):
            if ax == "animation_readability" and is_static_scene:
                human_other[ax] = {"status": "NOT_APPLICABLE", "median": None}
                continue
            vals = []
            for rp in valid_reviewers:
                crow = (rp.get("ratings") or {}).get(cid)
                v = crow.get(ax) if isinstance(crow, dict) else None
                if isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 5:
                    vals.append(v)
            if len(valid_reviewers) == 0:
                human_other[ax] = {"status": "PENDING_HUMAN_REVIEW", "median": None}
            elif len(vals) == len(valid_reviewers) and len(valid_reviewers) >= MIN_REVIEWERS:
                human_other[ax] = {"status": "COMPLETE", "median": float(statistics.median(vals)), "raw": vals}
            else:
                human_other[ax] = {"status": "INDETERMINATE", "median": None, "raw": vals}

        per_axis_independent = {}
        for ax in ALL_NINE_AXES:
            if ax == "visual_quality":
                per_axis_independent[ax] = vq
            elif ax == "animation_readability" and is_static_scene:
                per_axis_independent[ax] = {
                    "automated": auto.get(ax, "NOT_APPLICABLE"),
                    "human_review": human_other.get(ax),
                }
            else:
                per_axis_independent[ax] = {
                    "automated": auto.get(ax, "UNAVAILABLE"),
                    "human_review": human_other.get(ax),
                }

        clip_rec = {
            "clip_id": cid,
            "entry_id": entry_id,
            "kind": clip_kind,
            "run_id": clip.get("run_id"),
            "candidate": clip.get("candidate"),
            "role": clip.get("role", "candidate"),
            "axes": per_axis_independent,
        }
        if clip.get("role") == "calibration_anchor":
            anchors.append(clip_rec)
        else:
            cand_groups.setdefault(str(clip.get("candidate", "unknown")), []).append(clip_rec)

    candidate_summaries: Dict[str, Any] = {}
    for cand, crecs in sorted(cand_groups.items()):
        vqs = [r["axes"]["visual_quality"] for r in crecs]
        if len(valid_reviewers) == 0:
            vq_summary: Dict[str, Any] = {
                "status": "PENDING_HUMAN_REVIEW",
                "floor": VISUAL_FLOOR,
                "candidate_median": None,
                "meets_floor": None,
                "clips_ge_floor_count": 0,
                "clips_total": len(crecs),
                "clips_ge_floor_proportion": None,
                "clips_below_floor": [],
                "incomplete_or_indeterminate_clips": [r["clip_id"] for r in crecs],
            }
        elif all(v["status"] == "COMPLETE" for v in vqs):
            medians = [float(v["clip_median"]) for v in vqs]
            cand_med = float(statistics.median(medians))
            ge_count = sum(1 for m in medians if m >= VISUAL_FLOOR)
            below = [
                {"clip_id": r["clip_id"], "run_id": r["run_id"], "clip_median": r["axes"]["visual_quality"]["clip_median"]}
                for r in crecs
                if float(r["axes"]["visual_quality"]["clip_median"]) < VISUAL_FLOOR
            ]
            vq_summary = {
                "status": "COMPLETE",
                "floor": VISUAL_FLOOR,
                "candidate_median": cand_med,
                "meets_floor": cand_med >= VISUAL_FLOOR,
                "clips_ge_floor_count": ge_count,
                "clips_total": len(crecs),
                "clips_ge_floor_proportion": round(ge_count / len(crecs), 4),
                "clips_below_floor": below,
                "incomplete_or_indeterminate_clips": [],
            }
        else:
            indet_cids = [r["clip_id"] for r in crecs if r["axes"]["visual_quality"]["status"] != "COMPLETE"]
            vq_summary = {
                "status": "INDETERMINATE",
                "floor": VISUAL_FLOOR,
                "candidate_median": None,
                "meets_floor": None,
                "clips_ge_floor_count": None,
                "clips_total": len(crecs),
                "clips_ge_floor_proportion": None,
                "clips_below_floor": [],
                "incomplete_or_indeterminate_clips": indet_cids,
            }

        candidate_summaries[cand] = {
            "runs_count": len(crecs),
            "visual_quality_summary": vq_summary,
            "clips": crecs,
        }

    return {
        "schema": "pixelsmith-9axis-evaluation/1",
        "non_collapsing_policy": "All 9 scorecard axes are preserved independently; no composite scalar score.",
        "reviewer_count": len(valid_reviewers),
        "required_reviewers": MIN_REVIEWERS,
        "visual_quality_floor": VISUAL_FLOOR,
        "candidates": candidate_summaries,
        "calibration_anchors": anchors,
    }


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Score 9-axis blind review ratings under Rev 2.2.1 §10.6.")
    ap.add_argument("key_json", help="private key.json from blind_pack_9axis.py")
    ap.add_argument("reviewer_jsons", nargs="*", help="reviewer_*_ratings.json files (>=3 required for complete gate)")
    ap.add_argument("--automated-axes", help="optional JSON mapping entry_id -> automated axis values")
    ap.add_argument("-o", "--out", help="optional output summary JSON path")
    args = ap.parse_args(argv)

    key_data = json.loads(Path(args.key_json).read_text(encoding="utf-8"))
    revs = [json.loads(Path(p).read_text(encoding="utf-8")) for p in args.reviewer_jsons]
    auto = json.loads(Path(args.automated_axes).read_text(encoding="utf-8")) if args.automated_axes else None
    summary = aggregate_9axis_scores(key_data, revs, automated_axes=auto)
    rendered = json.dumps(summary, indent=2) + "\n"
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(rendered, encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
