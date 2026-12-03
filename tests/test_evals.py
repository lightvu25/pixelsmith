import csv
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
import pytest

from conftest import ROOT, SLIME
from pixelsmith.anim import load_spec, resolve_frames
from pixelsmith.animlint import lint_animation
from pixelsmith.grid import load_grid
from pixelsmith.palette import CHARSET

CORPUS = ROOT / "evals" / "corpus"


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


def test_collect_script_honors_style_and_timings_in_task_json(tmp_path):
    from pixelsmith.anim import build

    task = tmp_path / "runs" / "T_smooth"
    task.mkdir(parents=True)
    (task / "task.json").write_text(json.dumps({"loop": True, "anchor": "bottom", "style": "smooth"}))
    for cond, name in (("smooth_ok", "idle"), ("choppy_bad", "idle_choppy")):
        run_dir = task / cond / "run1"
        build(str(SLIME / "anims" / name / "spec.json"), str(run_dir), scale=1)
    out = tmp_path / "r_smooth.csv"
    subprocess.run(
        [sys.executable, str(ROOT / "evals" / "collect.py"), str(tmp_path / "runs"), "-o", str(out)],
        check=True,
        capture_output=True,
    )
    rows = {r["condition"]: r for r in csv.DictReader(out.open())}
    assert int(rows["smooth_ok"]["warnings"]) == 0
    assert int(rows["choppy_bad"]["warnings"]) >= 2



def test_frozen_corpora_and_baseline_exist_and_resolve():
    for split, expected_count in (("calibration", 10), ("held_out", 12), ("blind_extra", 4)):
        exp_file = CORPUS / split / "expected.json"
        assert exp_file.exists(), f"missing {exp_file}"
        entries = json.loads(exp_file.read_text(encoding="utf-8"))
        assert len(entries) == expected_count
        for item in entries:
            spec_path = CORPUS / split / item["id"] / "spec.json"
            assert spec_path.exists(), f"missing {spec_path}"
            spec = load_spec(str(spec_path))
            frames = resolve_frames(spec)
            assert len(frames) >= 2
            rep = lint_animation(spec, frames)
            assert isinstance(rep["findings"], list)

    baseline = json.loads((CORPUS / "baseline_v0_2_0.json").read_text(encoding="utf-8"))
    assert len(baseline["calibration"]) == 10
    assert len(baseline["held_out"]) == 12
    assert "held_out_summary" in baseline


def test_blind_pack_anonymizes_separates_twins_and_adds_repeat(tmp_path):
    out = tmp_path / "pack"
    res = subprocess.run(
        [
            sys.executable,
            str(ROOT / "evals" / "blind_pack.py"),
            str(CORPUS / "calibration"),
            str(CORPUS / "held_out"),
            str(CORPUS / "blind_extra"),
            "-o",
            str(out),
            "--seed",
            "42",
        ],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr
    html = (out / "index.html").read_text(encoding="utf-8")
    key = json.loads((out / "key.json").read_text(encoding="utf-8"))
    clips = key["clips"]
    assert len(clips) == 21  # 8 matched pairs (16) + 4 blind_extra + 1 repeat
    # No original spec names leak into index.html
    for c in clips:
        assert c["name"] not in html
        assert (out / c["gif"]).exists()
    # Exactly 1 repeat clip, non-adjacent to its source
    repeats = [i for i, c in enumerate(clips) if c.get("repeat_of")]
    assert len(repeats) == 1
    r_idx = repeats[0]
    orig_idx = next(i for i, c in enumerate(clips) if c["clip_id"] == clips[r_idx]["repeat_of"])
    assert abs(r_idx - orig_idx) > 1
    # Matched twins never land adjacent
    by_pair = {}
    for i, c in enumerate(clips):
        if c.get("pair") and not c.get("repeat_of"):
            by_pair.setdefault(c["pair"], []).append(i)
    assert len(by_pair) == 8
    for pair_id, idxs in by_pair.items():
        assert len(idxs) == 2 and abs(idxs[0] - idxs[1]) > 1, f"adjacent twins for {pair_id}: {idxs}"


def test_blind_pack_rejects_empty_dir(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    res = subprocess.run(
        [sys.executable, str(ROOT / "evals" / "blind_pack.py"), str(empty), "-o", str(tmp_path / "o")],
        capture_output=True,
        text=True,
    )
    assert res.returncode != 0
    assert "no animation specs" in res.stderr.lower()


def test_score_ratings_computes_counts_tied_spearman_and_validates(tmp_path):
    out = tmp_path / "pack"
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "evals" / "blind_pack.py"),
            str(CORPUS / "calibration"),
            str(CORPUS / "held_out"),
            str(CORPUS / "blind_extra"),
            "-o",
            str(out),
            "--seed",
            "7",
        ],
        check=True,
        capture_output=True,
    )
    key = json.loads((out / "key.json").read_text(encoding="utf-8"))
    ratings_csv = tmp_path / "ratings.csv"
    with ratings_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["clip_id", "score"])
        for c in key["clips"]:
            # Assign tied 5 for clean / 0-warning clips and tied 2 for defective / warned clips
            score = 5 if c.get("variant") == "clean" else (3 if c.get("split") == "blind_extra" else 2)
            w.writerow([c["clip_id"], score])

    res = subprocess.run(
        [sys.executable, str(ROOT / "evals" / "score_ratings.py"), str(out / "key.json"), str(ratings_csv), "--json"],
        check=True,
        capture_output=True,
        text=True,
    )
    summary = json.loads(res.stdout)
    assert summary["pairs_total"] == 8
    assert summary["pair_strict_wins"] == 8
    assert summary["repeat_abs_diff"] == 0
    assert summary["spearman_rho"] is not None

    # Negative: out-of-range rating and missing clip_id fail cleanly
    bad_csv = tmp_path / "bad.csv"
    bad_csv.write_text("clip_id,score\nclip_01,9\n", encoding="utf-8")
    bad_res = subprocess.run(
        [sys.executable, str(ROOT / "evals" / "score_ratings.py"), str(out / "key.json"), str(bad_csv)],
        capture_output=True,
        text=True,
    )
    assert bad_res.returncode != 0


def _meets_targets(exact: int, clean_fp: int, defect_recall: int) -> bool:
    return exact >= 10 and clean_fp <= 1 and defect_recall >= 5


def test_held_out_corpus_improves_over_v0_2_0_baseline():
    baseline = json.loads((CORPUS / "baseline_v0_2_0.json").read_text(encoding="utf-8"))
    b_sum = baseline["held_out_summary"]
    # Negative proof: unchanged v0.2.0 baseline fails the held-out targets (4/12 exact, 3/6 FP, 1/6 recall)
    assert not _meets_targets(b_sum["exact_matches"], b_sum["clean_false_positives"], b_sum["defect_recall"])

    entries = json.loads((CORPUS / "held_out" / "expected.json").read_text(encoding="utf-8"))
    exact = clean_fp = defect_recall = 0
    for item in entries:
        sp = load_spec(str(CORPUS / "held_out" / item["id"] / "spec.json"))
        rep = lint_animation(sp, resolve_frames(sp))
        got = {f["code"] for f in rep["findings"] if f["level"] == "warn"}
        exp_warn = bool(item["expect_warn"])
        req = set(item.get("expect_codes", []))
        if (not exp_warn and not got) or (exp_warn and req.issubset(got)):
            exact += 1
        if not exp_warn and got:
            clean_fp += 1
        if exp_warn and req.issubset(got):
            defect_recall += 1

    assert _meets_targets(exact, clean_fp, defect_recall), (exact, clean_fp, defect_recall)
    assert exact > b_sum["exact_matches"]


# ---------------------------------------------------------------------------
# M1a Validator-Independent Pre-Freeze Preflight (zero anatomy.py import)
# ---------------------------------------------------------------------------

_MAX_LEGEND_ENTRIES = 62
_ANAT_TOP_REQ = {"schema", "master", "parts_grid", "handedness", "parts", "joints"}
_ANAT_TOP_OPT = {"groups", "overlaps", "separations", "occlusions", "cavities"}
_ANAT_GROUP_KEYS = {"members"}
_ANAT_PART_REQ = {"parent", "topology", "connectivity"}
_ANAT_PART_OPT = {"mirror_of", "is_attachment_unit", "area_tolerance", "forbidden_contacts", "allowed_contacts"}
_ANAT_JOINT_REQ = {"child", "connectivity", "min_contact_edges"}
_ANAT_JOINT_OPT = {"anchor_box", "allowed_contact", "pin_policy"}
_ANAT_PIN_REQ = {"mode"}
_ANAT_PIN_OPT = {"frames", "anchor_region", "coordinate_space"}
_ANAT_OVERLAP_REQ = {"id", "occluder", "behind", "region", "coordinate_space"}
_ANAT_OVERLAP_OPT = {"frames"}
_ANAT_SEP_REQ = {"id", "child", "frames", "min_gap_px"}
_ANAT_SEP_OPT = {"max_distance_px"}
_ANAT_OCC_REQ = {"id", "part", "occluded_by", "frames", "region", "coordinate_space"}
_ANAT_OCC_OPT = {"complete_occlusion", "bridges_parent_joint", "bridges_topology"}
_ANAT_CAV_REQ = {"id", "part", "frames", "region", "coordinate_space"}
_EXPECTED_REQ = {"id", "sprite", "category", "expect_warn", "expect_codes", "notes"}
_EXPECTED_OPT = {"expect_frames"}
_FREEZE_KEYS = {"schema", "canonicalization", "files"}
_KNOWN_SPEC_CHECKS = {
    "max_changed_ratio", "silhouette_tolerance", "baseline_tolerance", "centroid_tolerance",
    "seam_factor", "min_frames", "ease_check", "ease_hold_factor", "uniform_check",
    "reversal_min_px", "reversal_min_range", "detached_check", "detached_tolerance",
    "pop_check", "max_step_px", "min_socket_retain",
}
_HELD_OUT_FORBIDDEN_CHECKS = {
    "min_socket_retain", "hole_fwd_cov", "hole_recip_cov", "hole_thin_shift_overlap",
    "hole_resize_min", "hole_resize_max", "hole_resize_abs_pad",
    "hole_max_centroid_shift", "hole_merge_absorb", "default_area_tolerance",
}
_VALID_WARNING_CODES = {
    # v0.2.0 codes
    "empty-frame", "too-few-frames", "no-ease", "uniform-timing", "flat-silhouette",
    "baseline-drift", "centroid-drift", "loop-seam", "redraw-suspected", "flicker",
    "new-orphans", "detached-part", "part-pop",
    # M1 anatomy codes
    "missing-frame-parts", "unowned-pixels", "unowned-segments",
    "missing-attachment-unit", "missing-separated-part", "part-area-drift",
    "new-part-hole", "joint-gap", "wrong-contact-zone", "separation-gap-too-small",
    "separation-distance-exceeded", "wrong-parent", "forbidden-contact",
    "left-behind", "partial-left-behind", "topology-change", "invalid-occlusion",
    "unrestored-vacated", "restore-ambiguous", "split-part-move",
}


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_symlink_or_junction(p: Path) -> bool:
    if p.is_symlink():
        return True
    if os.name == "nt" and hasattr(os.path, "isjunction"):
        return bool(os.path.isjunction(p))
    return False


def _canonical_sha256(path: Path) -> str:
    raw = path.read_bytes()
    text = raw.decode("utf-8")
    if path.suffix.lower() == ".json":
        obj = json.loads(text)
        payload = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    else:
        payload = text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _check_no_approval_keys(obj: Any) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            if kl == "approved" or kl.startswith("approval"):
                raise ValueError(f"ai-approval-field-forbidden: {k}")
            _check_no_approval_keys(v)
    elif isinstance(obj, list):
        for item in obj:
            _check_no_approval_keys(item)


def _check_closed_keys(obj: Any, required: Set[str], optional: Set[str], ctx: str) -> Dict[str, Any]:
    if not isinstance(obj, dict):
        raise ValueError(f"invalid-field-type: {ctx} must be an object")
    allowed = required | optional
    extra = set(obj.keys()) - allowed
    if extra:
        raise ValueError(f"unknown-schema-field: {ctx} unknown key(s) {sorted(extra)}")
    missing = required - set(obj.keys())
    if missing:
        raise ValueError(f"invalid-spec-field: {ctx} missing required key(s) {sorted(missing)}")
    return obj


def _establish_trusted_workspace_root(entry_path: Path, workspace_root: Optional[Path] = None) -> Path:
    if workspace_root is not None:
        if not workspace_root.exists() or not workspace_root.is_dir() or _is_symlink_or_junction(workspace_root):
            if _is_symlink_or_junction(workspace_root):
                raise ValueError("path-escapes-trusted-root: workspace_root is symlink/junction")
            raise ValueError("untrusted-workspace-root: workspace_root missing or not directory")
        w_root = workspace_root.resolve(strict=True)
        if w_root == w_root.parent:
            raise ValueError("untrusted-workspace-root: filesystem root forbidden")
        return w_root

    cur = Path(os.path.abspath(entry_path)).parent
    while cur != cur.parent:
        if (cur / ".git").exists() or (cur / "pyproject.toml").exists():
            if _is_symlink_or_junction(cur):
                raise ValueError("path-escapes-trusted-root: workspace ancestor is symlink/junction")
            w_root = cur.resolve(strict=True)
            if w_root == w_root.parent:
                raise ValueError("untrusted-workspace-root: filesystem root forbidden")
            return w_root
        cur = cur.parent
    raise ValueError("untrusted-workspace-root: no enclosing .git or pyproject.toml found")


def _validate_rel_posix_syntax(rel: Any, max_leading_up: int = 0) -> List[str]:
    if not isinstance(rel, str) or not rel:
        raise ValueError("invalid-relative-path: empty or non-string path")
    if "\x00" in rel or "\\" in rel or rel.startswith("/") or ":" in rel or "//" in rel:
        raise ValueError(f"invalid-relative-path: {rel!r}")
    segs = rel.split("/")
    if "." in segs:
        raise ValueError(f"invalid-relative-path: '.' segment in {rel!r}")
    leading_up = 0
    for s in segs:
        if s == "..":
            leading_up += 1
        else:
            break
    if any(s == ".." for s in segs[leading_up:]):
        raise ValueError(f"invalid-relative-path: embedded '..' in {rel!r}")
    if leading_up > max_leading_up:
        raise ValueError(f"invalid-relative-path: too many '..' in {rel!r}")
    return segs


def _verify_entry_contained(entry_path: Path, workspace_root: Path) -> Tuple[Path, Path]:
    entry_abs = Path(os.path.abspath(entry_path))
    parent_abs = entry_abs.parent
    # Longest lexical prefix P_0 resolving to workspace_root (handles macOS /tmp & Windows 8.3 above W)
    prefix_chain: List[Path] = []
    cur = parent_abs
    while True:
        prefix_chain.append(cur)
        if cur == cur.parent:
            break
        cur = cur.parent
    prefix_chain.reverse()
    p0: Optional[Path] = None
    for cand in reversed(prefix_chain):
        if cand.exists() and not _is_symlink_or_junction(cand):
            try:
                if cand.resolve(strict=True) == workspace_root:
                    p0 = cand
                    break
            except OSError:
                continue
    if p0 is None:
        raise ValueError(f"path-escapes-trusted-root: entry {entry_path} outside {workspace_root}")

    rel_parts = parent_abs.relative_to(p0).parts
    walk = p0
    for seg in rel_parts:
        walk = walk / seg
        if _is_symlink_or_junction(walk):
            raise ValueError(f"path-escapes-trusted-root: symlink/junction ancestor {walk}")
        if not walk.exists():
            raise ValueError(f"missing-referenced-file: {walk}")
        if not walk.resolve(strict=True).is_relative_to(workspace_root):
            raise ValueError(f"path-escapes-trusted-root: {walk} escapes root")
    if _is_symlink_or_junction(entry_abs):
        raise ValueError(f"path-escapes-trusted-root: symlink/junction entry {entry_abs}")
    if not entry_abs.exists():
        raise ValueError(f"missing-referenced-file: {entry_abs}")
    if not entry_abs.is_file():
        raise ValueError(f"missing-referenced-file: {entry_abs} is not a file")
    resolved_dir = parent_abs.resolve(strict=True)
    resolved_entry = entry_abs.resolve(strict=True)
    if not resolved_entry.is_relative_to(resolved_dir) or not resolved_entry.is_relative_to(workspace_root):
        raise ValueError(f"path-escapes-trusted-root: {resolved_entry}")
    return resolved_entry, resolved_dir


def _resolve_contained_file(
    base_dir: Path, rel: Any, bound_root: Path, workspace_root: Path, max_leading_up: int = 0
) -> Path:
    segs = _validate_rel_posix_syntax(rel, max_leading_up=max_leading_up)
    cur = base_dir
    for seg in segs:
        if seg == "..":
            cur = cur.parent
            if _is_symlink_or_junction(cur) or not cur.resolve(strict=True).is_relative_to(workspace_root):
                raise ValueError(f"path-escapes-trusted-root: '..' escape on {rel!r}")
        else:
            cur = cur / seg
            if _is_symlink_or_junction(cur):
                raise ValueError(f"path-escapes-trusted-root: symlink/junction in {rel!r}")
    if not cur.exists():
        raise ValueError(f"missing-referenced-file: {rel!r}")
    if not cur.is_file():
        raise ValueError(f"missing-referenced-file: {rel!r} is not a file")
    resolved = cur.resolve(strict=True)
    if not resolved.is_relative_to(bound_root) or not resolved.is_relative_to(workspace_root):
        raise ValueError(f"path-escapes-trusted-root: {resolved}")
    return resolved


def _preflight_load_parts(
    parts_path: Path, expected_wh: Tuple[int, int], declared_parts: Set[str]
) -> Dict[str, np.ndarray]:
    text = parts_path.read_text(encoding="utf-8")
    if text.endswith("\r\n"):
        text = text[:-2]
    elif text.endswith("\n"):
        text = text[:-1]
    lines = [ln[:-1] if ln.endswith("\r") else ln for ln in text.split("\n")]
    idx = 0
    if idx >= len(lines) or lines[idx].strip() != "pixelsmith-parts v1":
        raise ValueError("invalid-spec-field: bad parts header")
    idx += 1
    size: Optional[Tuple[int, int]] = None
    in_parts = False
    sep: Optional[int] = None
    glyph_to_part: Dict[str, str] = {}
    saw_none = False
    for j in range(idx, len(lines)):
        s = lines[j].strip()
        if s == "---":
            sep = j
            break
        if not s or s.startswith("#"):
            continue
        if s.startswith("size "):
            try:
                w_s, h_s = s[5:].lower().split("x")
                size = (int(w_s), int(h_s))
            except ValueError as exc:
                raise ValueError("invalid-spec-field: malformed parts size") from exc
            continue
        if s == "parts":
            in_parts = True
            continue
        if in_parts:
            toks = s.split()
            if len(toks) != 2:
                raise ValueError(f"invalid-spec-field: malformed parts legend row {s!r}")
            ch, pid = toks
            if ch == "." and pid == "none":
                saw_none = True
            elif ch == "?" and pid == "unknown":
                continue
            else:
                if ch not in CHARSET:
                    raise ValueError(f"unknown-part-in-parts-grid: bad glyph {ch!r}")
                if pid not in declared_parts:
                    raise ValueError(f"unknown-part-in-parts-grid: {pid!r}")
                glyph_to_part[ch] = pid
    if size is None or not in_parts or not saw_none or sep is None:
        raise ValueError("invalid-spec-field: incomplete .parts header")
    if size != expected_wh:
        raise ValueError(f"grid-dimension-mismatch: parts {size} != master {expected_wh}")
    if len(glyph_to_part) > _MAX_LEGEND_ENTRIES:
        raise ValueError("legend-capacity-exceeded: >62 part entries")
    w, h = size
    rows = lines[sep + 1 :]
    if len(rows) != h:
        raise ValueError(f"grid-dimension-mismatch: expected {h} rows, got {len(rows)}")
    masks: Dict[str, np.ndarray] = {pid: np.zeros((h, w), dtype=bool) for pid in declared_parts}
    opaque = np.zeros((h, w), dtype=bool)
    for y, row in enumerate(rows):
        if len(row) != w:
            raise ValueError(f"grid-dimension-mismatch: row {y} length {len(row)} != {w}")
        for x, ch in enumerate(row):
            if ch == ".":
                continue
            if ch == "?":
                raise ValueError("frame0-ownership-mismatch: '?' UNKNOWN forbidden at Frame 0")
            if ch not in glyph_to_part:
                raise ValueError(f"unknown-part-in-parts-grid: undeclared glyph {ch!r}")
            opaque[y, x] = True
            masks[glyph_to_part[ch]][y, x] = True
    masks["__opaque__"] = opaque
    return masks


def _check_rect_bounds(rect: Any, w: int, h: int, ctx: str) -> Tuple[int, int, int, int]:
    if not isinstance(rect, list) or len(rect) != 4 or not all(_is_int(v) for v in rect):
        raise ValueError(f"invalid-field-type: {ctx} must be 4 ints")
    rx, ry, rw, rh = rect
    if rw < 1 or rh < 1 or rx < 0 or ry < 0 or rx + rw > w or ry + rh > h:
        raise ValueError(f"rect-out-of-bounds: {ctx}={rect} outside {w}x{h}")
    return rx, ry, rw, rh


def _preflight_validate_anatomy(
    anatomy_path: Path,
    workspace_root: Optional[Path] = None,
    valid_frame_ids: Optional[Set[str]] = None,
    bound_root: Optional[Path] = None,
) -> Dict[str, Any]:
    w_root = _establish_trusted_workspace_root(anatomy_path, workspace_root)
    resolved_anat, resolved_dir = _verify_entry_contained(anatomy_path, w_root)
    b_root = bound_root if bound_root is not None else resolved_dir
    if not resolved_anat.is_relative_to(b_root):
        raise ValueError("path-escapes-trusted-root: anatomy outside bound_root")

    raw = json.loads(resolved_anat.read_text(encoding="utf-8"))
    _check_no_approval_keys(raw)
    _check_closed_keys(raw, _ANAT_TOP_REQ, _ANAT_TOP_OPT, "anatomy.json")
    if raw["schema"] != "pixelsmith-anatomy/1":
        raise ValueError("invalid-spec-field: bad anatomy schema")
    if raw["handedness"] not in {"character", "viewer", "none"}:
        raise ValueError("invalid-handedness")

    parts = raw["parts"]
    if not isinstance(parts, dict) or not (1 <= len(parts) <= _MAX_LEGEND_ENTRIES):
        if isinstance(parts, dict) and len(parts) > _MAX_LEGEND_ENTRIES:
            raise ValueError("legend-capacity-exceeded")
        raise ValueError("invalid-field-type: parts must be 1..62 dict")

    groups = raw.get("groups", {})
    if not isinstance(groups, dict):
        raise ValueError("invalid-field-type: groups must be dict")
    part_names = set(parts.keys())
    group_members: Dict[str, List[str]] = {}
    seen_grouped: Set[str] = set()
    for gid, gobj in groups.items():
        _check_closed_keys(gobj, _ANAT_GROUP_KEYS, set(), f"groups.{gid}")
        members = gobj["members"]
        if not isinstance(members, list) or not members:
            raise ValueError(f"invalid-field-type: groups.{gid}.members")
        for m in members:
            if m not in part_names:
                raise ValueError(f"unknown-reference-id: {m} in groups.{gid}")
            if m in seen_grouped:
                raise ValueError(f"part-in-multiple-groups: {m}")
            seen_grouped.add(m)
        group_members[gid] = list(members)

    def _expand_ref(ref: Any, ctx: str) -> List[str]:
        if not isinstance(ref, str):
            raise ValueError(f"invalid-field-type: {ctx}")
        if ref.startswith("group:"):
            gid = ref[6:]
            if gid not in group_members:
                raise ValueError(f"unknown-reference-id: {ref} in {ctx}")
            return list(group_members[gid])
        if ref not in part_names:
            raise ValueError(f"unknown-reference-id: {ref} in {ctx}")
        return [ref]

    for pid, pobj in parts.items():
        if isinstance(pobj, dict) and "group" in pobj:
            raise ValueError(f"duplicate-relationship-field: parts.{pid}.group")
        _check_closed_keys(pobj, _ANAT_PART_REQ, _ANAT_PART_OPT, f"parts.{pid}")
        parent = pobj["parent"]
        if parent is not None and parent not in part_names:
            raise ValueError(f"unknown-reference-id: parts.{pid}.parent={parent}")
        if pobj.get("mirror_of") is not None and pobj["mirror_of"] not in part_names:
            raise ValueError(f"unknown-reference-id: parts.{pid}.mirror_of")
        if not _is_int(pobj["connectivity"]) or pobj["connectivity"] not in (4, 8):
            raise ValueError(f"invalid-field-type: parts.{pid}.connectivity")
        if "is_attachment_unit" in pobj and not isinstance(pobj["is_attachment_unit"], bool):
            raise ValueError(f"invalid-field-type: parts.{pid}.is_attachment_unit")
        if "area_tolerance" in pobj and pobj["area_tolerance"] is not None:
            if not _is_num(pobj["area_tolerance"]) or float(pobj["area_tolerance"]) < 0.0:
                raise ValueError(f"invalid-field-type: parts.{pid}.area_tolerance")
        topo = pobj["topology"]
        if topo != "single":
            if not isinstance(topo, dict) or topo.get("mode") != "multi" or not _is_int(topo.get("max_components")) or topo["max_components"] < 2:
                raise ValueError(f"invalid-field-type: parts.{pid}.topology")
        forb: Set[str] = set()
        for r in pobj.get("forbidden_contacts", []):
            for t in _expand_ref(r, f"parts.{pid}.forbidden_contacts"):
                if t == pid or t == parent:
                    raise ValueError(f"invalid-self-reference: parts.{pid}.forbidden_contacts")
                forb.add(t)
        allow: Set[str] = set()
        for r in pobj.get("allowed_contacts", []):
            for t in _expand_ref(r, f"parts.{pid}.allowed_contacts"):
                if t == pid:
                    raise ValueError(f"invalid-self-reference: parts.{pid}.allowed_contacts")
                allow.add(t)
        if forb & allow:
            raise ValueError(f"conflicting-allowed-and-forbidden-contact: {pid}")

    # Acyclic DAG check
    for pid in part_names:
        cur = pid
        seen_chain: Set[str] = set()
        while parts[cur]["parent"] is not None:
            if cur in seen_chain:
                raise ValueError(f"invalid-self-reference: cycle at {pid}")
            seen_chain.add(cur)
            cur = parts[cur]["parent"]

    joints = raw["joints"]
    if not isinstance(joints, dict):
        raise ValueError("invalid-field-type: joints must be dict")
    joint_by_child: Dict[str, Dict[str, Any]] = {}
    for jid, jobj in joints.items():
        if isinstance(jobj, dict) and "parent" in jobj:
            raise ValueError(f"duplicate-relationship-field: joints.{jid}.parent")
        _check_closed_keys(jobj, _ANAT_JOINT_REQ, _ANAT_JOINT_OPT, f"joints.{jid}")
        child = jobj["child"]
        if child not in part_names:
            raise ValueError(f"unknown-reference-id: joints.{jid}.child={child}")
        if parts[child]["parent"] is None:
            raise ValueError(f"root-part-cannot-have-parent-joint: {child}")
        if child in joint_by_child:
            raise ValueError(f"duplicate-child-joint: {child}")
        if not _is_int(jobj["connectivity"]) or jobj["connectivity"] not in (4, 8):
            raise ValueError(f"invalid-field-type: joints.{jid}.connectivity")
        if not _is_int(jobj["min_contact_edges"]) or jobj["min_contact_edges"] < 1:
            raise ValueError(f"invalid-field-type: joints.{jid}.min_contact_edges")
        if "pin_policy" in jobj and jobj["pin_policy"] is not None:
            pp = _check_closed_keys(jobj["pin_policy"], _ANAT_PIN_REQ, _ANAT_PIN_OPT, f"joints.{jid}.pin_policy")
            if pp["mode"] not in {"none", "whole_unit", "tip_contact"}:
                raise ValueError("invalid-pin-policy")
            if pp["mode"] != "none" and not parts[child].get("is_attachment_unit", False):
                raise ValueError("pin-policy-requires-attachment-unit")
            if pp["mode"] == "tip_contact" and pp.get("anchor_region") is None:
                raise ValueError("invalid-pin-policy: tip_contact requires anchor_region")
            if pp.get("coordinate_space", "world_master") != "world_master":
                raise ValueError("invalid-coordinate-space: pin_policy")
            if "frames" in pp:
                _validate_frames_field(pp["frames"], valid_frame_ids, allow_all=True)
        joint_by_child[child] = jobj

    # Mirror symmetry (Group A)
    def _mu(x: Optional[str]) -> Optional[str]:
        if x is None:
            return None
        return parts[x].get("mirror_of") or x

    for pid, pobj in parts.items():
        m = pobj.get("mirror_of")
        if m is not None:
            if m == pid or parts[m].get("mirror_of") != pid:
                raise ValueError(f"asymmetric-mirror-of: {pid}")
            if _mu(pobj["parent"]) != parts[m]["parent"]:
                raise ValueError(f"asymmetric-mirror-hierarchy: {pid}")
            if (pid in joint_by_child) != (m in joint_by_child):
                raise ValueError(f"asymmetric-mirror-contract: joint presence {pid}")
            if (pobj.get("is_attachment_unit", False) != parts[m].get("is_attachment_unit", False)
                or pobj["connectivity"] != parts[m]["connectivity"]
                or pobj["topology"] != parts[m]["topology"]):
                raise ValueError(f"asymmetric-mirror-contract: part attrs {pid}")

    # Load master & .parts strictly contained (0 '..')
    master_p = _resolve_contained_file(resolved_dir, raw["master"], resolved_dir, w_root, max_leading_up=0)
    parts_p = _resolve_contained_file(resolved_dir, raw["parts_grid"], resolved_dir, w_root, max_leading_up=0)
    master_grid = load_grid(str(master_p))
    w, h = master_grid.width, master_grid.height
    part_masks = _preflight_load_parts(parts_p, (w, h), part_names)
    if not np.array_equal(master_grid.data >= 0, part_masks["__opaque__"]):
        raise ValueError("frame0-ownership-mismatch: master opaque != .parts opaque")

    # Joint boxes
    for jid, jobj in joints.items():
        if jobj.get("anchor_box") is not None:
            ax, ay, aw, ah = _check_rect_bounds(jobj["anchor_box"], w, h, f"joints.{jid}.anchor_box")
            par_mask = part_masks[parts[jobj["child"]]["parent"]]
            if not par_mask[ay : ay + ah, ax : ax + aw].any():
                raise ValueError(f"empty-joint-anchor: {jid}")
        if jobj.get("allowed_contact") is not None:
            _check_rect_bounds(jobj["allowed_contact"], w, h, f"joints.{jid}.allowed_contact")
        pp = jobj.get("pin_policy")
        if pp and pp.get("anchor_region") is not None:
            _check_rect_bounds(pp["anchor_region"], w, h, f"joints.{jid}.pin_policy.anchor_region")

    # Optional arrays: overlaps, separations, occlusions, cavities
    overlaps = raw.get("overlaps", [])
    separations = raw.get("separations", [])
    occlusions = raw.get("occlusions", [])
    cavities = raw.get("cavities", [])
    for arr_name, arr, req_k, opt_k, spaces, allow_all in (
        ("overlaps", overlaps, _ANAT_OVERLAP_REQ, _ANAT_OVERLAP_OPT, {"behind_master", "occluder_master", "world_master"}, True),
        ("separations", separations, _ANAT_SEP_REQ, _ANAT_SEP_OPT, None, True),
        ("occlusions", occlusions, _ANAT_OCC_REQ, _ANAT_OCC_OPT, {"occluder_master", "part_master", "world_master"}, False),
        ("cavities", cavities, _ANAT_CAV_REQ, set(), {"part_master", "world_master"}, False),
    ):
        if not isinstance(arr, list):
            raise ValueError(f"invalid-field-type: {arr_name}")
        seen_ids: Set[str] = set()
        for idx_r, rule in enumerate(arr):
            _check_closed_keys(rule, req_k, opt_k, f"{arr_name}[{idx_r}]")
            rid = rule["id"]
            if rid in seen_ids:
                raise ValueError(f"duplicate-rule-id: {arr_name}.{rid}")
            seen_ids.add(rid)
            _validate_frames_field(rule.get("frames", "all"), valid_frame_ids, allow_all=allow_all, err_no_all=(not allow_all))
            if "region" in rule:
                _check_rect_bounds(rule["region"], w, h, f"{arr_name}[{idx_r}].region")
            if spaces is not None and rule["coordinate_space"] not in spaces:
                raise ValueError(f"invalid-coordinate-space: {arr_name}[{idx_r}]")
            if arr_name == "overlaps":
                occs = _expand_ref(rule["occluder"], f"{arr_name}[{idx_r}].occluder")
                if rule["behind"] not in part_names:
                    raise ValueError(f"unknown-reference-id: {rule['behind']}")
                if rule["behind"] in occs:
                    raise ValueError(f"invalid-self-reference: overlaps.{rid}")
                if rule["coordinate_space"] == "occluder_master" and str(rule["occluder"]).startswith("group:"):
                    raise ValueError("invalid-coordinate-space: occluder_master forbids group")
            elif arr_name == "separations":
                if rule["child"] not in part_names or parts[rule["child"]]["parent"] is None:
                    raise ValueError(f"unknown-reference-id: separations.{rid}")
                if not _is_num(rule["min_gap_px"]) or float(rule["min_gap_px"]) < 0.0:
                    raise ValueError("invalid-separation-bounds")
                if rule.get("max_distance_px") is not None and (not _is_num(rule["max_distance_px"]) or float(rule["max_distance_px"]) < float(rule["min_gap_px"])):
                    raise ValueError("invalid-separation-bounds")
            elif arr_name == "occlusions":
                if rule["part"] not in part_names or rule["occluded_by"] not in part_names:
                    raise ValueError("unknown-reference-id")
                if rule["part"] == rule["occluded_by"]:
                    raise ValueError("invalid-self-reference")
            elif arr_name == "cavities":
                if rule["part"] not in part_names:
                    raise ValueError("unknown-reference-id")

    sep_all_children = {r["child"] for r in separations if r["frames"] == "all"}
    for pid, pobj in parts.items():
        if pobj["parent"] is not None and pid not in joint_by_child and pid not in sep_all_children:
            raise ValueError(f"missing-joint-or-separation: {pid}")
    return raw


def _validate_frames_field(
    val: Any, valid_frame_ids: Optional[Set[str]], allow_all: bool, err_no_all: bool = False
) -> None:
    if val == "all":
        if not allow_all:
            raise ValueError("invalid-occlusion-or-cavity-frames: 'all' forbidden")
        return
    if not isinstance(val, list) or len(val) == 0:
        raise ValueError("invalid-occlusion-or-cavity-frames" if err_no_all else "empty-frame-list")
    if valid_frame_ids is not None:
        allowed = valid_frame_ids | {"f0", "master"}
        for fid in val:
            if not isinstance(fid, str) or fid not in allowed:
                raise ValueError(f"unknown-frame-in-anatomy-rule: {fid}")


def _preflight_validate_spec(
    spec_path: Path, workspace_root: Optional[Path] = None, is_held_out: bool = False
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    w_root = _establish_trusted_workspace_root(spec_path, workspace_root)
    resolved_spec, resolved_dir = _verify_entry_contained(spec_path, w_root)
    raw = json.loads(resolved_spec.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("invalid-spec-field: spec must be JSON object")
    for req in ("name", "master", "frames"):
        if req not in raw:
            raise ValueError(f"invalid-spec-field: missing {req}")
    if not isinstance(raw["frames"], list) or not raw["frames"]:
        raise ValueError("invalid-spec-field: empty frames")

    has_anat = raw.get("anatomy") is not None
    has_layers = raw.get("layers") is not None
    if has_layers and not has_anat:
        raise ValueError("layers-requires-anatomy")
    if has_anat or has_layers:
        _check_no_approval_keys(raw)

    if "checks" in raw and raw["checks"] is not None:
        if not isinstance(raw["checks"], dict):
            raise ValueError("invalid-field-type: checks must be object")
        for ck, cv in raw["checks"].items():
            if not _is_num(cv):
                raise ValueError(f"invalid-field-type: checks.{ck}")
            if ck == "min_socket_retain" and not (0.0 < float(cv) <= 1.0):
                raise ValueError("invalid-spec-field: min_socket_retain out of (0,1]")
            if is_held_out and ck in _HELD_OUT_FORBIDDEN_CHECKS:
                raise ValueError(f"invalid-spec-field: held-out forbids {ck}")
            if (has_anat or has_layers) and ck not in _KNOWN_SPEC_CHECKS:
                raise ValueError(f"invalid-spec-field: unknown check {ck}")

    # Stage 3..5: lexical & resolved sprite_root and master
    _validate_rel_posix_syntax(raw["master"], max_leading_up=2)
    lexical_master = Path(os.path.normpath(str(resolved_dir / raw["master"])))
    if not lexical_master.resolve(strict=False).is_relative_to(w_root):
        raise ValueError("path-escapes-trusted-root: lexical master")
    master_p = _resolve_contained_file(resolved_dir, raw["master"], w_root, w_root, max_leading_up=2)
    sprite_root = master_p.parent.resolve(strict=True)
    master_grid = load_grid(str(master_p))
    exp_wh = (master_grid.width, master_grid.height)

    frame_ids: Set[str] = set()
    for fobj in raw["frames"]:
        if not isinstance(fobj, dict) or not isinstance(fobj.get("id"), str):
            raise ValueError("invalid-spec-field: frame missing str id")
        frame_ids.add(fobj["id"])
        for ref_key in ("patch", "grid", "parts"):
            if fobj.get(ref_key) is not None:
                p_ref = _resolve_contained_file(resolved_dir, fobj[ref_key], sprite_root, w_root, max_leading_up=2)
                if ref_key == "grid":
                    fg = load_grid(str(p_ref))
                    if (fg.width, fg.height) != exp_wh:
                        raise ValueError("grid-dimension-mismatch")

    anat_raw: Optional[Dict[str, Any]] = None
    if has_anat:
        anat_p = _resolve_contained_file(resolved_dir, raw["anatomy"], sprite_root, w_root, max_leading_up=2)
        anat_raw = _preflight_validate_anatomy(
            anat_p, workspace_root=w_root, valid_frame_ids=frame_ids, bound_root=sprite_root
        )
    return raw, anat_raw


def _preflight_validate_corpus(
    corpus_dir: Path, expected_count: int, is_held_out: bool, require_freeze_manifest: bool
) -> Tuple[List[Dict[str, Any]], Set[str]]:
    w_root = _establish_trusted_workspace_root(corpus_dir / "expected.json")
    exp_path, resolved_corpus_dir = _verify_entry_contained(corpus_dir / "expected.json", w_root)
    entries = json.loads(exp_path.read_text(encoding="utf-8"))
    _check_no_approval_keys(entries)
    if not isinstance(entries, list) or len(entries) != expected_count:
        raise AssertionError(f"{corpus_dir}: expected {expected_count} entries, got {len(entries) if isinstance(entries, list) else type(entries)}")

    sprites: Set[str] = set()
    for i, item in enumerate(entries):
        _check_closed_keys(item, _EXPECTED_REQ, _EXPECTED_OPT, f"expected[{i}]")
        cid = item["id"]
        _validate_rel_posix_syntax(cid, max_leading_up=0)
        cat = item["category"]
        if cat not in {"clean_deformation", "defect"}:
            raise AssertionError(f"bad category {cat!r}")
        if item["expect_warn"] is not (cat == "defect"):
            raise AssertionError(f"expect_warn mismatch on {cid}")
        if item["expect_warn"]:
            if not isinstance(item["expect_codes"], list) or not item["expect_codes"]:
                raise AssertionError(f"defect missing expect_codes: {cid}")
            for code in item["expect_codes"]:
                if code not in _VALID_WARNING_CODES:
                    raise AssertionError(f"unknown warning code {code!r} in {cid}")
        else:
            if item["expect_codes"] != []:
                raise AssertionError(f"clean clip has expect_codes: {cid}")
        sprites.add(item["sprite"])

        case_spec_path = resolved_corpus_dir / cid / "spec.json"
        spec_raw, anat_raw = _preflight_validate_spec(case_spec_path, workspace_root=w_root, is_held_out=is_held_out)
        if anat_raw is None:
            raise AssertionError(f"{cid}: spec.json must enable anatomy")
        if "expect_frames" in item:
            fids = {f["id"] for f in spec_raw["frames"]}
            if not set(item["expect_frames"]).issubset(fids):
                raise AssertionError(f"{cid}: unknown expect_frames")

        # Also confirm legacy anim resolver runs cleanly with zero errors
        sp = load_spec(str(case_spec_path), ignore_anatomy=True)
        frames = resolve_frames(sp)
        assert len(frames) >= 2

    if require_freeze_manifest:
        fm_path, _ = _verify_entry_contained(resolved_corpus_dir / "freeze_manifest.json", w_root)
        fm = json.loads(fm_path.read_text(encoding="utf-8"))
        _check_no_approval_keys(fm)
        _check_closed_keys(fm, _FREEZE_KEYS, set(), "freeze_manifest.json")
        if fm["schema"] != "pixelsmith-corpus-freeze/1":
            raise ValueError("invalid-spec-field: bad freeze_manifest schema")
        if fm["canonicalization"] != {"text": "utf8-lf", "json": "utf8-sorted-keys-compact"}:
            raise ValueError("invalid-spec-field: bad freeze canonicalization")
        files_map = fm["files"]
        if not isinstance(files_map, dict) or not files_map:
            raise ValueError("invalid-field-type: freeze_manifest.files")
        actual_rels = {
            p.relative_to(resolved_corpus_dir).as_posix()
            for p in resolved_corpus_dir.rglob("*")
            if p.is_file() and p.name != "freeze_manifest.json"
        }
        assert actual_rels == set(files_map.keys()), (
            f"freeze_manifest coverage mismatch: missing={sorted(actual_rels - set(files_map.keys()))}, "
            f"extra={sorted(set(files_map.keys()) - actual_rels)}"
        )
        for rel, digest in files_map.items():
            f_path = _resolve_contained_file(resolved_corpus_dir, rel, resolved_corpus_dir, w_root, max_leading_up=0)
            assert _canonical_sha256(f_path) == digest, f"freeze digest mismatch on {rel}"

    return entries, sprites


def _assert_preflight_independent() -> None:
    src = Path(__file__).read_text(encoding="utf-8")
    top_section = src.split("def test_m1b_", 1)[0]
    assert "pixelsmith.anatomy" not in top_section


def test_m1a_preflight_negative_and_containment_guards(tmp_path):
    _assert_preflight_independent()

    # 1. Fail-closed trusted_workspace_root outside any repo/pyproject without explicit workspace_root
    iso = tmp_path / "isolated"
    iso.mkdir()
    bad_spec = iso / "spec.json"
    bad_spec.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="untrusted-workspace-root"):
        _establish_trusted_workspace_root(bad_spec)

    # Set up valid self-contained synthetic sprite inside an explicit workspace root
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "pyproject.toml").write_text('[project]\nname="x"\n', encoding="utf-8")
    case = ws / "case"
    case.mkdir()
    (case / "master.pgrid").write_text(
        "pixelsmith-grid v1\nsize 2x2\npalette\n. transparent\n0 #ffffff\n---\n00\n00\n",
        encoding="utf-8",
    )
    (case / "master.parts").write_text(
        "pixelsmith-parts v1\nsize 2x2\nparts\n. none\na body\n---\naa\naa\n",
        encoding="utf-8",
    )
    anat_obj = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "parts": {"body": {"parent": None, "topology": "single", "connectivity": 4}},
        "joints": {},
    }
    (case / "anatomy.json").write_text(json.dumps(anat_obj), encoding="utf-8")
    # Open spec.json metadata passes (R55-11)
    spec_obj = {
        "name": "ok",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "custom_author": "m1a",
        "frames": [{"id": "f0", "base": "master", "custom_tag": 1}],
    }
    (case / "spec.json").write_text(json.dumps(spec_obj), encoding="utf-8")
    _preflight_validate_spec(case / "spec.json")

    # 2. Closed anatomy.json rejects unknown key (R55-11)
    bad_anat = dict(anat_obj, extra_key=1)
    (case / "anatomy.json").write_text(json.dumps(bad_anat), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown-schema-field"):
        _preflight_validate_spec(case / "spec.json")

    # 3. Recursive AI approval ban in anatomy-enabled spec.json (R55-12)
    (case / "anatomy.json").write_text(json.dumps(anat_obj), encoding="utf-8")
    bad_spec_app = dict(spec_obj, frames=[{"id": "f0", "base": "master", "meta": {"approval_status": "ok"}}])
    (case / "spec.json").write_text(json.dumps(bad_spec_app), encoding="utf-8")
    with pytest.raises(ValueError, match="ai-approval-field-forbidden"):
        _preflight_validate_spec(case / "spec.json")
    (case / "spec.json").write_text(json.dumps(spec_obj), encoding="utf-8")

    # 4. Syntax / '..' / backslash / missing / dimension mismatch / unknown-reference-id / bool-as-int
    for bad_rel in ("../evil.pgrid", "sub/../master.pgrid", "a\\b.pgrid", "/abs.pgrid"):
        with pytest.raises(ValueError, match="invalid-relative-path"):
            _validate_rel_posix_syntax(bad_rel, max_leading_up=0)

    (case / "master.parts").write_text(
        "pixelsmith-parts v1\nsize 2x2\nparts\n. none\na body\n---\na.\naa\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="frame0-ownership-mismatch"):
        _preflight_validate_anatomy(case / "anatomy.json")

    (case / "master.parts").write_text(
        "pixelsmith-parts v1\nsize 2x2\nparts\n. none\na ghost\n---\naa\naa\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="unknown-part-in-parts-grid"):
        _preflight_validate_anatomy(case / "anatomy.json")

    (case / "master.parts").write_text(
        "pixelsmith-parts v1\nsize 2x2\nparts\n. none\na body\n---\naa\naa\n", encoding="utf-8"
    )
    bad_conn = dict(anat_obj, parts={"body": {"parent": "missing_parent", "topology": "single", "connectivity": 4}})
    (case / "anatomy.json").write_text(json.dumps(bad_conn), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown-reference-id"):
        _preflight_validate_anatomy(case / "anatomy.json")

    bad_bool = dict(anat_obj, parts={"body": {"parent": None, "topology": "single", "connectivity": True}})
    (case / "anatomy.json").write_text(json.dumps(bad_bool), encoding="utf-8")
    with pytest.raises(ValueError, match="invalid-field-type"):
        _preflight_validate_anatomy(case / "anatomy.json")

    # 5. CRLF vs LF canonical SHA-256 invariance & unhashed file freeze detection
    (case / "anatomy.json").write_text(json.dumps(anat_obj), encoding="utf-8")
    f_lf = tmp_path / "t_lf.pgrid"
    f_crlf = tmp_path / "t_crlf.pgrid"
    f_lf.write_bytes(b"pixelsmith-grid v1\nsize 1x1\npalette\n. transparent\n---\n.\n")
    f_crlf.write_bytes(b"pixelsmith-grid v1\r\nsize 1x1\r\npalette\r\n. transparent\r\n---\r\n.\r\n")
    assert _canonical_sha256(f_lf) == _canonical_sha256(f_crlf)

    # 6. Mocked symlink escape containment check (portable on unprivileged Windows)
    old_islink = Path.is_symlink
    try:
        Path.is_symlink = lambda self: self.name == "anatomy.json"  # type: ignore[method-assign]
        with pytest.raises(ValueError, match="path-escapes-trusted-root"):
            _preflight_validate_anatomy(case / "anatomy.json")
    finally:
        Path.is_symlink = old_islink  # type: ignore[method-assign]

    # 7. Unhashed extra file & tampered digest in freeze_manifest.json must fail
    fc = ws / "freeze_corpus"
    fc_c = fc / "c1"
    fc_c.mkdir(parents=True)
    for fname in ("master.pgrid", "master.parts", "anatomy.json"):
        (fc_c / fname).write_text((case / fname).read_text(encoding="utf-8"), encoding="utf-8")
    (fc_c / "f1.patch").write_text("shift 0,0\n", encoding="utf-8")
    (fc_c / "spec.json").write_text(
        json.dumps({"name": "c1", "master": "master.pgrid", "anatomy": "anatomy.json", "frames": [{"id": "f0", "base": "master"}, {"id": "f1", "base": "f0", "patch": "f1.patch"}]}),
        encoding="utf-8",
    )
    (fc / "expected.json").write_text(
        json.dumps([{"id": "c1", "sprite": "s1", "category": "clean_deformation", "expect_warn": False, "expect_codes": [], "notes": "ok"}]),
        encoding="utf-8",
    )
    valid_files = {
        p.relative_to(fc).as_posix(): _canonical_sha256(p)
        for p in sorted(fc.rglob("*")) if p.is_file() and p.name != "freeze_manifest.json"
    }
    fm_obj = {
        "schema": "pixelsmith-corpus-freeze/1",
        "canonicalization": {"text": "utf8-lf", "json": "utf8-sorted-keys-compact"},
        "files": valid_files,
    }
    (fc / "freeze_manifest.json").write_text(json.dumps(fm_obj), encoding="utf-8")
    _preflight_validate_corpus(fc, expected_count=1, is_held_out=True, require_freeze_manifest=True)

    (fc_c / "unhashed_extra.txt").write_text("oops", encoding="utf-8")
    with pytest.raises(AssertionError, match="freeze_manifest coverage mismatch"):
        _preflight_validate_corpus(fc, expected_count=1, is_held_out=True, require_freeze_manifest=True)
    (fc_c / "unhashed_extra.txt").unlink()
    fm_obj["files"]["c1/master.pgrid"] = "0" * 64
    (fc / "freeze_manifest.json").write_text(json.dumps(fm_obj), encoding="utf-8")
    with pytest.raises(AssertionError, match="freeze digest mismatch"):
        _preflight_validate_corpus(fc, expected_count=1, is_held_out=True, require_freeze_manifest=True)


def _assert_master_x4_untracked() -> None:
    """Verify master_x4.png is untracked in git or absent in a clean git-archive extract."""
    if (ROOT / ".git").exists():
        tracked_check = subprocess.run(
            ["git", "ls-files", "examples/tree_enemy/master_x4.png"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        assert tracked_check.stdout.strip() == ""
    else:
        assert not (ROOT / "examples" / "tree_enemy" / "master_x4.png").exists()


def _raw_eol_sha256_variants(path: Path) -> Set[str]:
    """Return raw, LF, and CRLF SHA-256 variants so autocrlf git-archive exports still verify exact content."""
    raw = path.read_bytes()
    lf = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    crlf = lf.replace(b"\n", b"\r\n")
    return {
        hashlib.sha256(raw).hexdigest(),
        hashlib.sha256(lf).hexdigest(),
        hashlib.sha256(crlf).hexdigest(),
    }


def test_m1a_anatomy_corpora_freeze_manifest_and_baseline():
    _assert_preflight_independent()

    # 1. Tracked base Tree Enemy idle files + master_x4.png strictly untracked
    tree_idle = ROOT / "examples" / "tree_enemy" / "anims" / "idle" / "spec.json"
    assert tree_idle.exists()
    sp_tree = load_spec(str(tree_idle))
    fr_tree = resolve_frames(sp_tree)
    assert len(fr_tree) == 8
    assert (fr_tree[0].grid.width, fr_tree[0].grid.height) == (128, 128)
    assert lint_animation(sp_tree, fr_tree)["findings"] == []
    _assert_master_x4_untracked()

    # 2. Synthetic calibration corpus (anatomy_calibration/)
    cal_entries, _ = _preflight_validate_corpus(
        CORPUS / "anatomy_calibration", expected_count=10, is_held_out=False, require_freeze_manifest=False
    )
    assert sum(1 for e in cal_entries if not e["expect_warn"]) == 5
    assert sum(1 for e in cal_entries if e["expect_warn"]) == 5

    # 3. Blind held-out corpus + 100%-coverage freeze_manifest.json (zero leaked contents)
    ho_entries, ho_sprites = _preflight_validate_corpus(
        CORPUS / "anatomy_held_out", expected_count=8, is_held_out=True, require_freeze_manifest=True
    )
    assert sum(1 for e in ho_entries if not e["expect_warn"]) == 4
    assert sum(1 for e in ho_entries if e["expect_warn"]) == 4
    assert len(ho_sprites) >= 3

    # Negative proof on freeze_manifest tampering (copy held_out to tmp dir & test unhashed extra file + modified digest)
    # 4. v0.2.0 baseline verification against real lint_animation
    baseline = json.loads((CORPUS / "baseline_anatomy_v0_2_0.json").read_text(encoding="utf-8"))
    assert baseline["version"] == "0.2.0"
    assert len(baseline["clips"]) == 8
    base_by_id = {c["id"]: c for c in baseline["clips"]}
    exact = clean_fp = defect_recall = 0
    for item in ho_entries:
        cid = item["id"]
        assert cid in base_by_id
        sp = load_spec(str(CORPUS / "anatomy_held_out" / cid / "spec.json"), ignore_anatomy=True)
        rep = lint_animation(sp, resolve_frames(sp))
        got_codes = sorted({f["code"] for f in rep["findings"] if f["level"] == "warn"})
        assert base_by_id[cid]["v0_2_0_codes"] == got_codes
        req = set(item["expect_codes"])
        if item["expect_warn"]:
            matched = req.issubset(got_codes) and len(got_codes) > 0
            if matched:
                defect_recall += 1
        else:
            matched = len(got_codes) == 0
            if not matched:
                clean_fp += 1
        if matched:
            exact += 1
        assert base_by_id[cid]["matched_expected"] is matched
    assert baseline["summary"] == {
        "total": 8,
        "exact_matches": exact,
        "clean_false_positives": clean_fp,
        "defect_recall": defect_recall,
    }
    # Negative proof: unchanged v0.2.0 misses the M1 semantic defects (below >=7/8 target)
    assert exact < 7
    assert defect_recall <= 1


def test_m1b_frozen_params_runtime_parity_and_calibration(tmp_path):
    """M1b gate: 10/10 calibration accuracy + exact parity between anatomy.py defaults and frozen JSON."""
    from pixelsmith import anatomy as anat

    params_path = CORPUS / "anatomy_params_frozen.json"
    log_path = CORPUS / "anatomy_calibration_log.json"
    assert params_path.exists(), f"missing {params_path}"
    assert log_path.exists(), f"missing {log_path}"

    raw_params = json.loads(params_path.read_text(encoding="utf-8"))
    expected_keys = {
        "schema",
        "min_socket_retain",
        "hole_fwd_cov",
        "hole_recip_cov",
        "hole_thin_shift_overlap",
        "hole_resize_min",
        "hole_resize_max",
        "hole_resize_abs_pad",
        "hole_max_centroid_shift",
        "hole_merge_absorb",
        "default_area_tolerance",
        "calibration_log_sha256",
    }
    assert set(raw_params.keys()) == expected_keys
    assert raw_params["schema"] == "pixelsmith-anatomy-params/1"
    assert 0.0 < float(raw_params["hole_max_centroid_shift"]) < 2.0
    assert raw_params["calibration_log_sha256"] == _canonical_sha256(log_path)

    runtime_map = {
        "min_socket_retain": anat.DEFAULT_MIN_SOCKET_RETAIN,
        "hole_fwd_cov": anat.DEFAULT_HOLE_FWD_COV,
        "hole_recip_cov": anat.DEFAULT_HOLE_RECIP_COV,
        "hole_thin_shift_overlap": anat.DEFAULT_HOLE_THIN_SHIFT_OVERLAP,
        "hole_resize_min": anat.DEFAULT_HOLE_RESIZE_MIN,
        "hole_resize_max": anat.DEFAULT_HOLE_RESIZE_MAX,
        "hole_resize_abs_pad": anat.DEFAULT_HOLE_RESIZE_ABS_PAD,
        "hole_max_centroid_shift": anat.DEFAULT_HOLE_MAX_CENTROID_SHIFT,
        "hole_merge_absorb": anat.DEFAULT_HOLE_MERGE_ABSORB,
        "default_area_tolerance": anat.DEFAULT_AREA_TOLERANCE,
    }
    for key, val in runtime_map.items():
        assert raw_params[key] == val, f"frozen/runtime mismatch on {key}: {raw_params[key]} != {val}"
    assert anat.FROZEN_PARAM_DEFAULTS == runtime_map

    # Negative check: closed-schema validation rejects unknown field or drifted centroid bound >= 2.0
    bad_params = tmp_path / "bad_params.json"
    bad_params.write_text(json.dumps(dict(raw_params, hole_max_centroid_shift=2.0)), encoding="utf-8")
    with pytest.raises(anat.AnatomyError, match="hole_max_centroid_shift"):
        anat.load_frozen_params(str(bad_params))
    bad_extra = tmp_path / "bad_extra.json"
    bad_extra.write_text(json.dumps(dict(raw_params, extra=1)), encoding="utf-8")
    with pytest.raises(anat.AnatomyError, match="unknown-schema-field"):
        anat.load_frozen_params(str(bad_extra))

    # Calibrated accuracy gate strictly on anatomy_calibration/ (zero held-out inspection in M1b)
    entries = json.loads((CORPUS / "anatomy_calibration" / "expected.json").read_text(encoding="utf-8"))
    assert len(entries) == 10
    exact = clean_fp = defect_recall = 0
    for item in entries:
        cid = item["id"]
        sp = load_spec(str(CORPUS / "anatomy_calibration" / cid / "spec.json"), workspace_root=str(ROOT))
        rep = lint_animation(sp, resolve_frames(sp))
        got = {f["code"] for f in rep["findings"] if f["level"] == "warn"}
        req = set(item["expect_codes"])
        if item["expect_warn"]:
            if req.issubset(got) and got:
                defect_recall += 1
                exact += 1
        else:
            if not got:
                exact += 1
            else:
                clean_fp += 1
        if "expect_frames" in item and item["expect_warn"]:
            msg_blob = "\n".join(f["message"] for f in rep["findings"] if f["level"] == "warn")
            for ef in item["expect_frames"]:
                assert ef in msg_blob, f"{cid}: expected frame {ef} in {msg_blob}"
    assert (exact, clean_fp, defect_recall) == (10, 0, 5), (exact, clean_fp, defect_recall)


def test_m1c_held_out_one_shot_and_tree_enemy_rig(tmp_path):
    """M1c gate: untuned one-shot held-out evaluation integrity + canonical Tree Enemy R55-04 & claw_reach."""
    from pixelsmith import anatomy as anat

    pred_path = CORPUS / "m1c_held_out_predictions.json"
    rep_path = CORPUS / "m1c_held_out_eval_report.json"
    params_path = CORPUS / "anatomy_params_frozen.json"
    fm_path = CORPUS / "anatomy_held_out" / "freeze_manifest.json"
    assert pred_path.exists(), f"missing {pred_path}"
    assert rep_path.exists(), f"missing {rep_path}"

    preds = json.loads(pred_path.read_text(encoding="utf-8"))
    report = json.loads(rep_path.read_text(encoding="utf-8"))
    _check_no_approval_keys(preds)
    _check_no_approval_keys(report)

    assert preds["schema"] == "pixelsmith-m1c-predictions/1"
    assert report["schema"] == "pixelsmith-m1c-eval-report/1"
    assert report["override_audit"] == {
        "forbidden_spec_overrides": 0,
        "runtime_param_overrides": 0,
        "cli_ignore_flags": 0,
        "cases_audited": [f"aho_0{i}" for i in range(1, 9)],
    }

    assert preds["freeze_manifest_sha256"] in _raw_eol_sha256_variants(fm_path)
    assert preds["frozen_params_sha256"] in _raw_eol_sha256_variants(params_path)
    assert report["hashes"]["freeze_manifest_sha256"] == preds["freeze_manifest_sha256"]
    assert report["hashes"]["frozen_params_sha256"] == preds["frozen_params_sha256"]
    assert report["hashes"]["frozen_params_canonical_sha256"] == _canonical_sha256(params_path)
    assert report["hashes"]["predictions_file_sha256"] in _raw_eol_sha256_variants(pred_path)
    assert report["hashes"]["predictions_canonical_sha256"] == _canonical_sha256(pred_path)
    assert "provenance_limitation" in report and "baseline_anatomy_v0_2_0.json" in report["provenance_limitation"]

    # Live reproducibility against frozen M1 defaults
    pred_by_id = {c["id"]: c for c in preds["cases"]}
    entries = json.loads((CORPUS / "anatomy_held_out" / "expected.json").read_text(encoding="utf-8"))
    assert len(entries) == 8
    exact = clean_fp = defect_recall = 0
    for item in entries:
        cid = item["id"]
        sp = load_spec(str(CORPUS / "anatomy_held_out" / cid / "spec.json"), workspace_root=str(ROOT))
        rep = lint_animation(sp, resolve_frames(sp))
        got = sorted({f["code"] for f in rep["findings"] if f["level"] == "warn"})
        assert pred_by_id[cid]["predicted_codes"] == got
        req = set(item["expect_codes"])
        if item["expect_warn"]:
            if req.issubset(got) and got:
                defect_recall += 1
                exact += 1
        else:
            if not got:
                exact += 1
            else:
                clean_fp += 1
    assert exact >= 7 and clean_fp <= 1, (exact, clean_fp, defect_recall)
    assert report["summary"]["exact_matches"] == exact
    assert report["summary"]["clean_false_positives"] == clean_fp
    assert report["summary"]["defect_recall"] == defect_recall
    assert report["summary"]["meets_m1_4_targets"] is True

    # R55-04(a): canonical Tree Enemy anatomy check --strict passes with 0 warnings
    tree_anat = ROOT / "examples" / "tree_enemy" / "anatomy.json"
    f0_rep = anat.check_anatomy_f0(str(tree_anat), workspace_root=str(ROOT))
    assert f0_rep["ok"] is True
    assert f0_rep["parts"] == 18
    assert f0_rep["joints"] == 17
    assert [f for f in f0_rep["findings"] if f["level"] == "warn"] == []

    # R55-04(b): 1 stray claw pixel touching trunk at (50, 92) outside ov_right_claw_inner_trunk [45,93,6,4] fails
    ws_neg = tmp_path / "r55_04b"
    ws_neg.mkdir()
    (ws_neg / ".git").mkdir()
    for fname in ("master.pgrid", "anatomy.json"):
        (ws_neg / fname).write_bytes((ROOT / "examples" / "tree_enemy" / fname).read_bytes())
    anat_loaded = anat.load_anatomy(str(tree_anat), workspace_root=str(ROOT))
    bad_pg = anat_loaded.parts_grid.copy()
    bad_pg[92, 50] = anat_loaded.part_to_idx["right_claw_inner"]
    anat.save_parts_grid(str(ws_neg / "master.parts"), bad_pg, anat_loaded.part_names)
    bad_rep = anat.check_anatomy_f0(str(ws_neg / "anatomy.json"), workspace_root=ws_neg)
    assert bad_rep["ok"] is False
    bad_codes = {f["code"] for f in bad_rep["findings"] if f["level"] == "warn"}
    assert {"wrong-parent", "forbidden-contact"}.issubset(bad_codes), bad_codes

    # Canonical Tree Enemy claw_reach: lock passes + 0 lint warnings + master_x4.png remains untracked
    claw_spec_path = ROOT / "examples" / "tree_enemy" / "anims" / "claw_reach" / "spec.json"
    anat.verify_anatomy_lock(str(claw_spec_path), workspace_root=str(ROOT))
    sp_claw = load_spec(str(claw_spec_path), workspace_root=str(ROOT))
    claw_rep = lint_animation(sp_claw, resolve_frames(sp_claw))
    assert [f for f in claw_rep["findings"] if f["level"] == "warn"] == []
    _assert_master_x4_untracked()





