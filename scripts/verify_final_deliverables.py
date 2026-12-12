#!/usr/bin/env python3
"""Final Validation Runner — Runs Checks 1, 3, 4, 5, 6, 7 after all final edits."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from pixelsmith.output_package import verify_output_package
from pixelsmith.visual_plan import canonical_sha256

ROOT = Path("d:/pixelsmith")
ASEPRITE_EXE = Path("D:/Aseprite-v1.3.16.1/build/bin/aseprite.exe")


def main() -> None:
    env = dict(os.environ)
    env["PIXELSMITH_ASEPRITE_CLI"] = str(ASEPRITE_EXE)
    results: dict = {}

    # 1. Focused canopy regression tests
    r1 = subprocess.run(
        [sys.executable, "-m", "pytest", str(ROOT / "tests" / "test_canopy_frame16_regression.py"), "-q"],
        capture_output=True, text=True, env=env,
    )
    results["1_focused_canopy_tests"] = {"exit_code": r1.returncode, "output": (r1.stdout + r1.stderr).strip()}

    # 3. Release packaging verification
    r3 = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_release.py"), "--out", str(ROOT / "out" / "wave3_release_check"), "--verify", "--skip-venv"],
        capture_output=True, text=True, env=env,
    )
    results["3_release_packaging"] = {"exit_code": r3.returncode, "output": (r3.stdout + r3.stderr).strip()}

    # 4. OD-F package verification (real Aseprite CLI)
    odf_out = {}
    for rel in [
        "out/morning_park_v2_final/package",
        "out/wave3_heldout_benchmark/lantern_pier/arm_A_baseline_pkg",
        "out/wave3_heldout_benchmark/lantern_pier/arm_B_upgraded_pkg",
    ]:
        v = verify_output_package(ROOT / rel, aseprite_exe=ASEPRITE_EXE)
        checks_obj = v["checks"]
        if isinstance(checks_obj, dict):
            failed_c = [k for k, info in checks_obj.items() if not (info.get("passed", info.get("ok", True)) if isinstance(info, dict) else bool(info))]
        else:
            failed_c = [str(c) for c in checks_obj if isinstance(c, dict) and not c.get("passed", True)]
        odf_out[rel] = {
            "passed": bool(v["passed"]),
            "checks": len(checks_obj),
            "failed_checks": failed_c,
        }
    results["4_odf_package_verify"] = odf_out

    # 5. Frozen held-out corpora canonical_sha256 verification
    frozen_out = {}
    for mf_rel in [
        "evals/benchmark_v3/pilot_held_out_freeze_manifest.json",
        "evals/corpus/anatomy_held_out/freeze_manifest.json",
    ]:
        mf_path = ROOT / mf_rel
        mf = json.loads(mf_path.read_text(encoding="utf-8"))
        files = mf.get("files") or mf.get("entries") or {}
        items = list(files.items()) if isinstance(files, dict) else [
            (e.get("path") or e.get("rel_path"), e.get("canonical_sha256") or e.get("sha256")) for e in files
        ]
        ok = 0
        mismatches = []
        for rel_p, exp in items:
            exp_h = exp.get("canonical_sha256") if isinstance(exp, dict) else exp
            fp = ROOT / rel_p if (ROOT / rel_p).exists() else (mf_path.parent / rel_p)
            got = canonical_sha256(fp)
            if got == exp_h:
                ok += 1
            else:
                mismatches.append(rel_p)
        frozen_out[mf_rel] = {"matched": ok, "total": ok + len(mismatches), "mismatches": mismatches}
    results["5_frozen_corpora"] = frozen_out

    # 6. Pixelcore Arm C verification & reproducibility check
    c_pkg = ROOT / "out" / "wave3_pixelcore_benchmark" / "arm_C_pixelcore_pkg"
    rec = json.loads((c_pkg / "record.json").read_text(encoding="utf-8"))
    seam = json.loads((c_pkg / "seam_check_report.json").read_text(encoding="utf-8"))
    c_frames = sorted((c_pkg / "composite_frames").glob("*.png"))
    results["6_pixelcore_arm_c"] = {
        "frames_count": len(c_frames),
        "gif_exists": (c_pkg / "lantern_pier_armC_pixelcore.gif").exists(),
        "apng_exists": (c_pkg / "lantern_pier_armC_pixelcore.apng").exists(),
        "twice_verified": rec.get("twice"),
        "seam_verdict": seam.get("seam"),
        "seam_check_identical": seam.get("check", {}).get("identical") if isinstance(seam.get("check"), dict) else None,
        "record_frames": rec.get("frames") if isinstance(rec.get("frames"), int) else len(rec.get("frames") or []),
    }

    # 7. Review pack & blind kit integrity verification
    html_checks = {}
    for hp in [
        "out/morning_park_v2_final/package/review_pack/index.html",
        "out/wave3_pixelcore_benchmark/comparison_viewer.html",
        "out/wave3_pixelcore_benchmark/owner_visual_acceptance/index.html",
        "out/wave3_human_review/share_with_reviewers/reviewer_01.html",
        "out/wave3_human_review/share_with_reviewers/reviewer_02.html",
        "out/wave3_human_review/share_with_reviewers/reviewer_03.html",
        "out/wave3_human_review/share_with_reviewers/reviewer_04.html",
        "out/wave3_human_review/share_with_reviewers/reviewer_05.html",
    ]:
        fp = ROOT / hp
        txt = fp.read_text(encoding="utf-8")
        ext_cdn = re.findall(r"<(?:script|link)[^>]+(?:http://|https://)", txt, re.I)
        html_checks[hp] = {"exists": fp.exists(), "bytes": len(txt), "external_cdn": len(ext_cdn)}

    owner_dir = ROOT / "out" / "wave3_pixelcore_benchmark" / "owner_visual_acceptance"
    oh_txt = (owner_dir / "index.html").read_text(encoding="utf-8")
    hrefs = re.findall(r'href="([^"]+)"', oh_txt)
    broken_links = [h for h in hrefs if not (owner_dir / h).exists()]

    share_dir = ROOT / "out" / "wave3_human_review" / "share_with_reviewers"
    key_in_share = [p.name for p in share_dir.rglob("*") if "key" in p.name.lower()]
    sealed_key_ok = (ROOT / "out" / "wave3_human_review" / "SEALED_DO_NOT_SHARE" / "SEALED_BLIND_KEY.json").exists()

    results["7_review_pack_integrity"] = {
        "html_files": html_checks,
        "owner_hub_links_total": len(hrefs),
        "owner_hub_broken_links": broken_links,
        "blind_key_in_share_dir": key_in_share,
        "sealed_key_isolated_exists": sealed_key_ok,
    }

    out_path = ROOT / "out" / "wave3_pixelcore_benchmark" / "final_validation_summary.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
