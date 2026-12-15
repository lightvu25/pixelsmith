"""Wave 5 tests: Reference Intelligence, Confidence-Gated Authoring, `ref pick`, and Knowledge-to-Capability doc checks."""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageFilter

from pixelsmith.anatomy import AnatomyError, PART_UNKNOWN, check_anatomy_f0, load_parts_grid
from pixelsmith.cli import main as cli_main
from pixelsmith.grid import load_grid
from pixelsmith.ref_intel import (
    REF_ANALYSIS_SCHEMA,
    analyze_reference,
    convert_ref_analysis,
    pick_visual_references,
)
from pixelsmith.visual_plan import validate_visual_plan

ROOT = Path(__file__).resolve().parent.parent


def _run_cli(args: list[str], capsys) -> tuple[int, str, str]:
    rc = cli_main(args)
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def test_ref_analyze_clean_pixel_pure(tmp_path: Path):
    """Clean pixel-pure 4x reference produces high confidence, clean_ready verdict, 0 low-conf px, and locked palette."""
    master = load_grid(str(ROOT / "examples" / "player" / "master.pgrid"))
    clean_png = tmp_path / "player_clean_4x.png"
    master.to_image(4).save(str(clean_png))

    out_dir = tmp_path / "analysis_clean"
    rep = analyze_reference(
        clean_png,
        out_dir,
        palette=master.palette,
        size=(master.width, master.height),
    )
    assert rep["schema"] == REF_ANALYSIS_SCHEMA
    assert rep["ingestion_verdict"] == "clean_ready"
    assert rep["output_size"] == [master.width, master.height]
    assert rep["silhouette"]["confidence"] >= 0.85
    assert rep["silhouette"]["review_required"] is False
    # All candidate parts still require naming/review
    assert len(rep["part_hypotheses"]) >= 1
    assert all(p["review_required"] is True for p in rep["part_hypotheses"])
    # Preview 4-panel PNG created and valid
    preview = out_dir / rep["artifacts"]["preview_4panel"]
    assert preview.is_file()
    with Image.open(preview) as im:
        assert im.width > master.width * 4
        assert im.height > master.height
    # Locked palette snapped grid: 0 off-palette indices
    snapped = load_grid(str(out_dir / rep["artifacts"]["snapped_pgrid"]))
    assert snapped.palette == master.palette
    assert int((snapped.data >= len(master.palette)).sum()) == 0
    # Confidence rule: every field with confidence < 0.85 MUST have review_required == True
    for fld in [rep["silhouette"], rep["lighting"], *rep["materials"], *rep["part_hypotheses"]]:
        if fld["confidence"] < 0.85:
            assert fld["review_required"] is True


def test_ref_analyze_adversarial_blurry_halo_and_strict_anatomy_gate(tmp_path: Path):
    """Blurry/anti-aliased halo reference emits low-confidence `?` pixels that `anatomy check` rejects until resolved."""
    master = load_grid(str(ROOT / "examples" / "player" / "master.pgrid"))
    # Create adversarial reference: 4x render -> Gaussian blur -> semi-alpha halo
    img_4x = master.to_image(4).convert("RGBA")
    blurred = img_4x.filter(ImageFilter.GaussianBlur(radius=2.2))
    adv_png = tmp_path / "player_blurry_halo.png"
    blurred.save(str(adv_png))

    out_dir = tmp_path / "analysis_adv"
    rep = analyze_reference(
        adv_png,
        out_dir,
        palette=master.palette,
        size=(master.width, master.height),
    )
    assert rep["schema"] == REF_ANALYSIS_SCHEMA
    assert rep["ingestion"]["semi_alpha_halo_ratio"] > 0.10
    assert rep["silhouette"]["review_required"] is True
    assert rep["low_confidence_pixels"] > 0

    # Convert to editable workspace
    conv_dir = tmp_path / "converted_rig"
    conv = convert_ref_analysis(out_dir / "ref_analysis.json", conv_dir, subject="blurry_knight")
    assert conv["low_confidence_pixels"] == rep["low_confidence_pixels"]
    assert conv["todo_count"] >= 1

    # Verify master.pgrid respects locked palette strictly (0 off-palette pixels)
    out_master = load_grid(conv["master_pgrid"])
    assert out_master.palette == master.palette
    assert int((out_master.data >= len(master.palette)).sum()) == 0

    # Verify visual_plan.json passes schema validation
    vp_raw = json.loads(Path(conv["visual_plan"]).read_text(encoding="utf-8"))
    assert vp_raw["source_ref_analysis"] == "ref_analysis.json"
    assert validate_visual_plan(vp_raw)["schema"] == "pixelsmith-visual-plan/1"

    # Verify repair_todo.json flags unresolved_part_ownership
    todo_raw = json.loads(Path(conv["repair_todo"]).read_text(encoding="utf-8"))
    cats = {it["category"] for it in todo_raw["items"]}
    assert "unresolved_part_ownership" in cats

    # Verify master.parts contains `?` (PART_UNKNOWN)
    pgrid, pnames = load_parts_grid(conv["draft_parts"])
    assert int((pgrid == PART_UNKNOWN).sum()) == rep["low_confidence_pixels"]

    # Wire valid anatomy.json referencing the converted master.pgrid + master.parts
    # and verify `check_anatomy_f0` REFUSES to pass while `?` pixels exist!
    parts_map = {}
    joints_map = {}
    for i, nm in enumerate(pnames):
        parts_map[nm] = {
            "parent": None if i == 0 else pnames[0],
            "topology": {"mode": "multi", "max_components": 64},
            "connectivity": 8,
        }
        if i > 0:
            joints_map[f"j_{i}"] = {"child": nm, "connectivity": 8, "min_contact_edges": 1}
    anat_obj = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "parts": parts_map,
        "joints": joints_map,
    }
    anat_path = conv_dir / "anatomy.json"
    anat_path.write_text(json.dumps(anat_obj, indent=2), encoding="utf-8")

    with pytest.raises(AnatomyError) as exc_info:
        check_anatomy_f0(str(anat_path), workspace_root=conv_dir)
    assert exc_info.value.code == "frame0-ownership-mismatch"

    # Once every '?' in the grid body is resolved to a valid part char ('0'), check_anatomy_f0 loads cleanly!
    head, body = Path(conv["draft_parts"]).read_text(encoding="utf-8").split("---\n", 1)
    Path(conv["draft_parts"]).write_text(head + "---\n" + body.replace("?", "0"), encoding="utf-8")
    res_f0 = check_anatomy_f0(str(anat_path), workspace_root=conv_dir)
    assert "findings" in res_f0
    assert res_f0["parts"] == len(pnames)


def test_ref_cli_analyze_convert_and_pick(tmp_path: Path, capsys):
    """CLI `ref analyze`, `ref convert`, and `ref pick` work end-to-end with strict <=3 cap and honest empty-index status."""
    master = load_grid(str(ROOT / "examples" / "slime" / "master.pgrid"))
    png = tmp_path / "slime_4x.png"
    master.to_image(4).save(str(png))

    a_dir = tmp_path / "cli_a"
    rc, out, _ = _run_cli(
        [
            "ref", "analyze", str(png),
            "-o", str(a_dir),
            "--palette", str(ROOT / "examples" / "slime" / "master.pgrid"),
            "--size", f"{master.width}x{master.height}",
        ],
        capsys,
    )
    assert rc == 0
    assert "ref analyze" in out
    assert (a_dir / "ref_analysis.json").is_file()
    assert (a_dir / "ref_analysis_4panel.png").is_file()

    c_dir = tmp_path / "cli_c"
    rc, out, _ = _run_cli(["ref", "convert", str(a_dir / "ref_analysis.json"), "-o", str(c_dir)], capsys)
    assert rc == 0
    assert "ref convert" in out
    assert (c_dir / "master.pgrid").is_file()
    assert (c_dir / "visual_plan.json").is_file()

    # Test `ref pick` against a populated temp visual-index.md (with 5 matching rows -> must cap at 3!)
    idx = tmp_path / "visual-index.md"
    idx.write_text(
        "# Visual Reference Index\n\n"
        "## Catalog\n\n"
        "| ID | Image | Category | Applicable tasks | Visual lessons | Cautions | Source / License | Permission Evidence | Redistribution |\n"
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
        "| V01 | a.png | sword attack | slash melee attack | crisp smear arc | no blur | CC0 | file | allowed |\n"
        "| V02 | b.png | sword slash | sword attack swing | torso twist | solid grip | CC0 | file | allowed |\n"
        "| V03 | c.png | melee attack | sword idle combat | weight shift | keep glow | CC0 | file | allowed |\n"
        "| V04 | d.png | attack pose | sword thrust | silhouette read | 3px grip | CC0 | file | allowed |\n"
        "| V05 | e.png | idle breathing | sword idle | subtle chest lift | no flicker | CC0 | file | allowed |\n",
        encoding="utf-8",
    )
    picked = pick_visual_references("sword attack", index_path=idx, max_results=10)
    assert picked["status"] == "OK"
    assert len(picked["matches"]) == 3  # Hard cap at 3 even when max_results=10
    assert picked["matches"][0]["id"] in ("V01", "V02")

    rc, out, _ = _run_cli(
        ["ref", "pick", "--task", "sword attack", "--index", str(idx), "--max", "3", "--json"],
        capsys,
    )
    assert rc == 0
    parsed = json.loads(out)
    assert parsed["status"] == "OK"
    assert len(parsed["matches"]) <= 3

    # Test honest INDEX_EMPTY on a synthetic empty visual-index.md fixture
    empty_idx = tmp_path / "empty-visual-index.md"
    empty_idx.write_text(
        "# Visual Reference Index\n\n## Catalog\n\n"
        "| ID | Image | Category | Visual lessons | Applicable tasks | Cautions | Source / Creator | License | Redistribution | Permission Evidence |\n"
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n",
        encoding="utf-8",
    )
    empty_res = pick_visual_references("sword slash", index_path=empty_idx)
    assert empty_res["status"] == "INDEX_EMPTY"
    assert empty_res["matches"] == []

    # Test live repo visual-index.md with curated MIT owner-original references (VR-001..VR-005)
    from test_prompts import validate_visual_reference_library

    skill_dir = ROOT / "skills" / "pixelsmith"
    assert validate_visual_reference_library(skill_dir) == []
    real_idx = skill_dir / "references" / "visual-index.md"
    real_res = pick_visual_references("attack run jump 3d depth", index_path=real_idx)
    assert real_res["status"] == "OK"
    assert 1 <= len(real_res["matches"]) <= 3
    for match in real_res["matches"]:
        assert match["redistribution"] == "Explicitly confirmed"
        assert str(match["permission_evidence"]).startswith("owner-original:")


def test_knowledge_to_capability_doc_check_linkage():
    """Every check code cited in Wave 5 reference guides must map to an implemented validator in qa/choreo/repair."""
    pal_doc = (ROOT / "skills" / "pixelsmith" / "references" / "palette-and-shading.md").read_text(encoding="utf-8")
    fail_doc = (ROOT / "skills" / "pixelsmith" / "references" / "pixel-art-failure-modes.md").read_text(encoding="utf-8")
    combined_docs = pal_doc + "\n" + fail_doc

    src_corpus = "\n".join(
        (ROOT / "src" / "pixelsmith" / mod).read_text(encoding="utf-8")
        for mod in ("qa.py", "choreo.py", "repair.py", "anatomy.py")
    )

    required_codes = [
        "material-color-violation",
        "shading-direction",
        "pillow-shading",
        "cluster-anomaly",
        "part-local-orphan",
        "underpaint-boundary-orphan",
        "repair-scope-violation",
        "downstream-base-regression",
        "pose-distinctness",
        "body-participation",
        "arc-continuity",
        "grip-contact-insufficient",
        "material-color-conservation",
    ]
    for code in required_codes:
        assert code in combined_docs, f"Expected check code {code!r} documented in Wave 5 reference guides"
        assert code in src_corpus, f"Documented check code {code!r} not implemented in source validators"

    # Also verify SKILL.md stays <= 110 lines
    skill_lines = (ROOT / "skills" / "pixelsmith" / "SKILL.md").read_text(encoding="utf-8").splitlines()
    assert len(skill_lines) <= 110, f"SKILL.md exceeded 110-line cap ({len(skill_lines)} lines)"


def test_default_visual_index_path_cwd_fallback_for_non_editable_installs(tmp_path: Path, monkeypatch):
    """Non-editable wheel installs in site-packages resolve skills/pixelsmith/references/visual-index.md from cwd ancestors."""
    import pixelsmith.ref_intel as ref_intel_mod

    fake_pkg = tmp_path / "venv" / "Lib" / "site-packages" / "pixelsmith" / "ref_intel.py"
    fake_pkg.parent.mkdir(parents=True, exist_ok=True)
    fake_pkg.write_text("# stub\n", encoding="utf-8")

    monkeypatch.setattr(ref_intel_mod, "__file__", str(fake_pkg))
    monkeypatch.chdir(ROOT / "tests")
    resolved = ref_intel_mod._default_visual_index_path()
    assert resolved == (ROOT / "skills" / "pixelsmith" / "references" / "visual-index.md").resolve()
