"""Tests for curated release packaging, checksums, and release workflow guards."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import pytest

import pixelsmith
from conftest import ROOT

SCRIPT_PATH = ROOT / "scripts" / "build_release.py"


def _load_release_mod():
    spec = importlib.util.spec_from_file_location("build_release", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_version_alignment_and_tag_guard():
    mod = _load_release_mod()
    version = mod.read_project_version(ROOT)
    assert version == pixelsmith.__version__
    mod.validate_tag_alignment(version, f"v{version}")
    mod.validate_tag_alignment(version, None)
    with pytest.raises(ValueError, match="does not match"):
        mod.validate_tag_alignment(version, "v9.9.9")


@pytest.fixture(scope="module")
def built_wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    mod = _load_release_mod()
    version = mod.read_project_version(ROOT)
    return mod.build_wheel(ROOT, tmp_path_factory.mktemp("wheel_dist"), version)


def test_wheel_packaging_contents_and_exclusions(built_wheel: Path):
    mod = _load_release_mod()
    version = mod.read_project_version(ROOT)
    assert built_wheel.name == f"pixelsmith-{version}-py3-none-any.whl"
    info = mod.verify_wheel_contents(built_wheel, ROOT, version)
    assert "cli.py" in info["python_modules"]
    assert "export_layers.py" in info["python_modules"]
    assert "anatomy.py" in info["python_modules"]
    assert "layers.py" in info["python_modules"]
    assert "safety.py" in info["python_modules"]
    # Every runtime module under src/pixelsmith/ MUST be listed in CORE_RUNTIME_MODULES
    expected_mods = {"pixelsmith"} | {
        f"pixelsmith.{p.stem}"
        for p in (ROOT / "src" / "pixelsmith").glob("*.py")
        if p.name != "__init__.py"
    }
    assert set(mod.CORE_RUNTIME_MODULES) == expected_mods


def test_skill_zip_structure_references_and_exclusions(tmp_path: Path):
    import zipfile

    mod = _load_release_mod()
    version = mod.read_project_version(ROOT)
    z1 = mod.build_skill_zip(ROOT, tmp_path / "run1", version)
    z2 = mod.build_skill_zip(ROOT, tmp_path / "run2", version)
    assert z1.name == f"pixelsmith-skill-v{version}.zip"
    assert z1.read_bytes() == z2.read_bytes()
    info = mod.verify_skill_zip(z1, ROOT)
    assert "pixelsmith/SKILL.md" in info["files"]
    assert "pixelsmith/INSTALL.txt" in info["files"]
    assert "pixelsmith/references/visual-discipline.md" in info["files"]
    assert "pixelsmith/references/visual-index.md" in info["files"]
    assert "references/anatomy-and-layers.md" in info["referenced_files"]
    assert "references/visual-discipline.md" in info["referenced_files"]
    assert "references/visual-index.md" in info["referenced_files"]
    assert info["slash_commands"] == list(mod.SLASH_COMMAND_SKILLS)
    for cmd in mod.SLASH_COMMAND_SKILLS:
        assert f"{cmd}/SKILL.md" in info["files"]
    with zipfile.ZipFile(z1, "r") as zf:
        install_txt = zf.read("pixelsmith/INSTALL.txt").decode("utf-8")
    assert "ps-prepare" in install_txt
    assert "Expand-Archive" in install_txt
    assert "unzip" in install_txt


def test_skill_zip_supports_visual_references_and_keeps_assets_forbidden(tmp_path: Path):
    import shutil

    mod = _load_release_mod()
    assert "visual" not in mod.FORBIDDEN_SKILL_SEGMENTS
    assert "assets" in mod.FORBIDDEN_SKILL_SEGMENTS
    assert "unity" in mod.FORBIDDEN_SKILL_SEGMENTS

    version = mod.read_project_version(ROOT)
    ignore_visual = shutil.ignore_patterns("visual")
    repo_ok = tmp_path / "repo_ok"
    shutil.copytree(ROOT / "skills" / "pixelsmith", repo_ok / "skills" / "pixelsmith", ignore=ignore_visual)
    sample_rel_paths = [
        "UI/VR-001.png",
        "Background/VR-002.png",
        "Tilemap/VR-003.png",
        "ColorPalette/VR-004.png",
        "Material Rendering/VR-005.png",
        "Pixel Clusters Shading/VR-006.png",
        "Animation Principles/VR-007.gif",
        "VFX/VR-008.png",
    ]
    for rel in sample_rel_paths:
        dst = repo_ok / "skills" / "pixelsmith" / "references" / "visual" / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b"GIF89a" if rel.endswith(".gif") else b"\x89PNG\r\n\x1a\nvisual-ref-test")

    z1 = mod.build_skill_zip(repo_ok, tmp_path / "out1", version)
    z2 = mod.build_skill_zip(repo_ok, tmp_path / "out2", version)
    assert z1.read_bytes() == z2.read_bytes()
    info = mod.verify_skill_zip(z1, repo_ok)
    assert "pixelsmith/references/visual-index.md" in info["files"]
    for rel in sample_rel_paths:
        assert f"pixelsmith/references/visual/{rel}" in info["files"]
    assert "references/visual-index.md" in info["referenced_files"]

    repo_bad = tmp_path / "repo_bad"
    shutil.copytree(ROOT / "skills" / "pixelsmith", repo_bad / "skills" / "pixelsmith", ignore=ignore_visual)
    bad_img = repo_bad / "skills" / "pixelsmith" / "references" / "visual" / "assets" / "bad.png"
    bad_img.parent.mkdir(parents=True, exist_ok=True)
    bad_img.write_bytes(b"\x89PNG\r\n\x1a\n")
    z_bad = mod.build_skill_zip(repo_bad, tmp_path / "out_bad", version)
    with pytest.raises(ValueError, match="forbidden dev path 'assets'"):
        mod.verify_skill_zip(z_bad, repo_bad)

    repo_bad_unity = tmp_path / "repo_bad_unity"
    shutil.copytree(ROOT / "skills" / "pixelsmith", repo_bad_unity / "skills" / "pixelsmith", ignore=ignore_visual)
    bad_unity = repo_bad_unity / "skills" / "pixelsmith" / "references" / "visual" / "VFX" / "pack" / "unity" / "bad.cs"
    bad_unity.parent.mkdir(parents=True, exist_ok=True)
    bad_unity.write_text("// bad", encoding="utf-8")
    z_bad_u = mod.build_skill_zip(repo_bad_unity, tmp_path / "out_bad_u", version)
    with pytest.raises(ValueError, match="forbidden dev path 'unity'"):
        mod.verify_skill_zip(z_bad_u, repo_bad_unity)


def test_checksums_verification_and_tamper_failure(built_wheel: Path, tmp_path: Path):
    import shutil

    mod = _load_release_mod()
    version = mod.read_project_version(ROOT)
    out = tmp_path / "release"
    out.mkdir(parents=True, exist_ok=True)
    whl = shutil.copy2(built_wheel, out / built_wheel.name)
    skill_zip = mod.build_skill_zip(ROOT, out, version)
    mod.write_checksums(out, [whl, skill_zip])

    parsed = mod.verify_checksums(out, [whl.name, skill_zip.name])
    assert len(parsed) == 2

    data = bytearray(skill_zip.read_bytes())
    data[-1] ^= 0xFF
    skill_zip.write_bytes(bytes(data))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        mod.verify_checksums(out, [whl.name, skill_zip.name])


def test_release_workflow_depends_on_ci_and_guards_publish():
    ci_yml = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    rel_yml = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")

    assert "workflow_call:" in ci_yml
    assert "ubuntu-latest" in ci_yml and "windows-latest" in ci_yml and "macos-latest" in ci_yml
    assert "pytest -q" in ci_yml

    assert "uses: ./.github/workflows/ci.yml" in rel_yml
    assert "needs: [ci]" in rel_yml
    assert "needs: [build]" in rel_yml
    assert "needs: [ci, build, verify-artifacts]" in rel_yml
    assert "github.event_name == 'push' && github.ref_type == 'tag'" in rel_yml
    assert "--expect-tag" in rel_yml
    assert "sha256sum -c SHA256SUMS.txt" in rel_yml

    _, publish_section = rel_yml.split("\n  publish:\n", 1)
    assert "uses: actions/checkout@v4" in publish_section
    assert "uses: actions/download-artifact@v4" in publish_section
    assert publish_section.index("uses: actions/checkout@v4") < publish_section.index("uses: actions/download-artifact@v4")
    assert "GH_REPO: ${{ github.repository }}" in publish_section
    assert 'gh release view "$TAG" --repo "$GH_REPO"' in publish_section
    assert 'gh release upload "$TAG" dist/release/* --repo "$GH_REPO" --clobber' in publish_section
    assert 'gh release create "$TAG" dist/release/*' in publish_section
    assert '--repo "$GH_REPO"' in publish_section


def test_skill_zip_handles_crlf_checkout_cross_platform(tmp_path: Path):
    """Ubuntu LF skill ZIP must verify cleanly against a Windows CRLF git checkout and stay tamper-sensitive."""
    import shutil

    mod = _load_release_mod()
    version = mod.read_project_version(ROOT)

    repo_lf = tmp_path / "repo_lf"
    repo_crlf = tmp_path / "repo_crlf"
    shutil.copytree(ROOT / "skills" / "pixelsmith", repo_lf / "skills" / "pixelsmith")
    shutil.copytree(ROOT / "skills" / "pixelsmith", repo_crlf / "skills" / "pixelsmith")

    # Force LF in repo_lf and CRLF in repo_crlf across all markdown skill docs
    for md in (repo_lf / "skills" / "pixelsmith").rglob("*.md"):
        md.write_bytes(md.read_bytes().replace(b"\r\n", b"\n"))
    for md in (repo_crlf / "skills" / "pixelsmith").rglob("*.md"):
        md.write_bytes(md.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))

    zip_lf = mod.build_skill_zip(repo_lf, tmp_path / "out_lf", version)
    zip_crlf = mod.build_skill_zip(repo_crlf, tmp_path / "out_crlf", version)

    # Cross-platform deterministic build: identical bytes regardless of checkout line endings
    assert zip_lf.read_bytes() == zip_crlf.read_bytes()
    # Cross-platform verification: LF-built ZIP passes on CRLF Windows checkout
    mod.verify_skill_zip(zip_lf, repo_crlf)
    mod.verify_skill_zip(zip_crlf, repo_lf)

    # Real content drift MUST still fail verification
    skill_md = repo_crlf / "skills" / "pixelsmith" / "SKILL.md"
    skill_md.write_bytes(skill_md.read_bytes() + b"\r\nextra tampered line\r\n")
    with pytest.raises(ValueError, match="content mismatch for pixelsmith/SKILL.md"):
        mod.verify_skill_zip(zip_lf, repo_crlf)


def test_build_wheel_ignores_stray_local_build_directory(tmp_path: Path, monkeypatch):
    """Namespace `build/` dir in cwd must not fool build_wheel into invoking `python -m build` when uninstalled."""
    import subprocess
    import sys

    mod = _load_release_mod()
    (tmp_path / "build").mkdir()
    monkeypatch.chdir(tmp_path)

    seen_probes: list[list[str]] = []
    real_run = subprocess.run

    def _spy_run(cmd, *args, **kwargs):
        if isinstance(cmd, list) and len(cmd) >= 3 and cmd[1] == "-c":
            seen_probes.append(list(cmd))
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", _spy_run)
    whl = mod.build_wheel(ROOT, tmp_path / "wheel_out", mod.read_project_version(ROOT), no_isolation=False)
    assert whl.is_file()
    assert seen_probes and seen_probes[0][-1] == "import build.__main__"
    isolated_ns = subprocess.run([sys.executable, "-S", "-c", "import build"], cwd=tmp_path)
    isolated_mod = subprocess.run([sys.executable, "-S", "-c", "import build.__main__"], cwd=tmp_path)
    assert isolated_ns.returncode == 0
    assert isolated_mod.returncode != 0


def _copy_all_skills(dst_repo: Path) -> Path:
    import shutil

    dst_skills = dst_repo / "skills"
    shutil.copytree(ROOT / "skills", dst_skills)
    return dst_skills


def _write_custom_zip(dst: Path, entries: list[tuple[str, bytes, int | None]]) -> Path:
    import zipfile

    dst.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, payload, ext_attr in entries:
            zi = zipfile.ZipInfo(filename="placeholder", date_time=(2026, 1, 1, 0, 0, 0))
            zi.filename = arcname
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = (0o100644 << 16) if ext_attr is None else ext_attr
            zf.writestr(zi, payload)
    return dst


def _read_zip_entries(src: Path) -> list[tuple[str, bytes, int | None]]:
    import zipfile

    with zipfile.ZipFile(src, "r") as zf:
        return [(info.filename, zf.read(info.filename), info.external_attr) for info in zf.infolist()]


def test_signal2_detached_extract_and_crlf_determinism_all_skills(tmp_path: Path):
    """All 8 skills build identically under LF/CRLF, cross-verify, and resolve detached from repo."""
    import zipfile

    mod = _load_release_mod()
    version = mod.read_project_version(ROOT)

    repo_lf = tmp_path / "repo_lf"
    repo_crlf = tmp_path / "repo_crlf"
    _copy_all_skills(repo_lf)
    _copy_all_skills(repo_crlf)

    for md in (repo_lf / "skills").rglob("*.md"):
        md.write_bytes(md.read_bytes().replace(b"\r\n", b"\n"))
    for md in (repo_crlf / "skills").rglob("*.md"):
        md.write_bytes(md.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))

    zip_lf = mod.build_skill_zip(repo_lf, tmp_path / "out_lf", version)
    zip_crlf = mod.build_skill_zip(repo_crlf, tmp_path / "out_crlf", version)

    assert zip_lf.read_bytes() == zip_crlf.read_bytes()
    info_a = mod.verify_skill_zip(zip_lf, repo_crlf)
    info_b = mod.verify_skill_zip(zip_crlf, repo_lf)
    assert info_a["slash_commands"] == list(mod.SLASH_COMMAND_SKILLS)
    assert info_b["slash_commands"] == list(mod.SLASH_COMMAND_SKILLS)

    # Detached clean extract outside repo
    extract_root = tmp_path / "detached_skills_root"
    extract_root.mkdir()
    with zipfile.ZipFile(zip_lf, "r") as zf:
        zf.extractall(extract_root)

    pixelsmith_root = (extract_root / "pixelsmith").resolve()
    all_dirs = ["pixelsmith", *mod.SLASH_COMMAND_SKILLS]
    discovered = sorted(p.name for p in extract_root.iterdir() if p.is_dir())
    assert discovered == sorted(all_dirs)

    for name in all_dirs:
        skill_md = extract_root / name / "SKILL.md"
        assert skill_md.is_file()
        text = skill_md.read_text(encoding="utf-8")
        fm = mod._parse_skill_frontmatter(text)
        assert fm["name"] == name
        assert fm["description"].strip()
        if name != "pixelsmith":
            assert len(text.splitlines()) <= mod.MAX_SLASH_SKILL_LINES
            for link in mod._extract_cross_skill_links(text):
                if link.startswith("../pixelsmith/"):
                    target = (extract_root / name / link.split("#", 1)[0]).resolve()
                    assert target.is_relative_to(pixelsmith_root)
                    assert target.is_file()


def test_skill_frontmatter_parser_scalars_and_errors():
    mod = _load_release_mod()
    fm_block = mod._parse_skill_frontmatter(
        "---\nname: ps-demo\ndescription: >-\n  First line\n  second line\n---\nbody\n"
    )
    assert fm_block == {"name": "ps-demo", "description": "First line second line"}

    fm_lit = mod._parse_skill_frontmatter(
        '---\nname: "ps-demo"\ndescription: |\n  Line A\n  Line B\n---\n'
    )
    assert fm_lit == {"name": "ps-demo", "description": "Line A\nLine B"}

    fm_single = mod._parse_skill_frontmatter(
        "---\nname: 'ps-demo'\ndescription: 'It''s fine'\n---\n"
    )
    assert fm_single == {"name": "ps-demo", "description": "It's fine"}

    for bad in (
        "no frontmatter\n",
        "---\nname: ps-demo\ndescription: missing close\n",
        "---\nname: ps-demo\nname: dup\ndescription: ok\n---\n",
        "---\nname: ps-demo\ndescription: 'bad 'quote''\n---\n",
        '---\nname: ps-demo\ndescription: "bad "quote""\n---\n',
        "---\nname: ps-demo\ndescription:   \n---\n",
    ):
        with pytest.raises(ValueError):
            mod._parse_skill_frontmatter(bad)


def test_slash_skill_negative_packaging_and_security(tmp_path: Path):
    import shutil

    mod = _load_release_mod()
    version = mod.read_project_version(ROOT)

    # 1. Forbidden leaf path (no trailing slash) and NUL byte rejection
    with pytest.raises(ValueError, match="forbidden dev path 'assets'"):
        mod._assert_no_forbidden_segments(["pixelsmith/assets"], mod.FORBIDDEN_SKILL_SEGMENTS, "test.zip")
    with pytest.raises(ValueError, match="unsafe archive path"):
        mod._assert_no_forbidden_segments(["pixelsmith/SKILL.md\x00.txt"], mod.FORBIDDEN_SKILL_SEGMENTS, "test.zip")

    # 2. Partial 6/7 ps-* dirs fails build_skill_zip AND verify_skill_zip
    repo_partial = tmp_path / "repo_partial"
    _copy_all_skills(repo_partial)
    shutil.rmtree(repo_partial / "skills" / "ps-export")
    with pytest.raises(ValueError, match="missing slash-command skill"):
        mod.build_skill_zip(repo_partial, tmp_path / "out_partial", version)

    base_repo = tmp_path / "base_repo"
    _copy_all_skills(base_repo)
    base_zip = mod.build_skill_zip(base_repo, tmp_path / "out_base", version)
    base_entries = _read_zip_entries(base_zip)

    partial_zip = _write_custom_zip(
        tmp_path / "partial.zip",
        [e for e in base_entries if not e[0].startswith("ps-export/")],
    )
    with pytest.raises(ValueError, match="missing slash-command skills"):
        mod.verify_skill_zip(partial_zip, base_repo)
    with pytest.raises(ValueError, match="missing slash-command skills"):
        mod.verify_skill_zip(base_zip, repo_partial)

    # 3. Unknown skills/ps-unknown/SKILL.md fails build_skill_zip
    repo_unknown = tmp_path / "repo_unknown"
    _copy_all_skills(repo_unknown)
    unk = repo_unknown / "skills" / "ps-unknown" / "SKILL.md"
    unk.parent.mkdir(parents=True)
    unk.write_text("---\nname: ps-unknown\ndescription: x\n---\n", encoding="utf-8")
    with pytest.raises(ValueError, match="unknown slash-command skill"):
        mod.build_skill_zip(repo_unknown, tmp_path / "out_unk", version)

    # 4. Stray root dir extra_skill/SKILL.md or loose root file stray.txt fails verify_skill_zip
    stray_dir_zip = _write_custom_zip(
        tmp_path / "stray_dir.zip",
        [*base_entries, ("extra_skill/SKILL.md", b"x", None)],
    )
    with pytest.raises(ValueError, match="unexpected top-level directory"):
        mod.verify_skill_zip(stray_dir_zip, base_repo)

    loose_root_zip = _write_custom_zip(
        tmp_path / "loose_root.zip",
        [*base_entries, ("stray.txt", b"x", None)],
    )
    with pytest.raises(ValueError, match="loose root file"):
        mod.verify_skill_zip(loose_root_zip, base_repo)

    # 5. Stray extra file inside skills/ps-prepare/extra.txt fails build_skill_zip and verify_skill_zip
    repo_extra = tmp_path / "repo_extra"
    _copy_all_skills(repo_extra)
    (repo_extra / "skills" / "ps-prepare" / "extra.txt").write_text("nope", encoding="utf-8")
    with pytest.raises(ValueError, match="unexpected extra entry"):
        mod.build_skill_zip(repo_extra, tmp_path / "out_extra", version)
    with pytest.raises(ValueError, match="unexpected extra entry"):
        mod.verify_skill_zip(base_zip, repo_extra)

    extra_in_zip = _write_custom_zip(
        tmp_path / "extra_in_zip.zip",
        [*base_entries, ("ps-prepare/extra.txt", b"nope", None)],
    )
    with pytest.raises(ValueError, match="expected strictly"):
        mod.verify_skill_zip(extra_in_zip, base_repo)

    # 6. Bad frontmatter (name mismatch, empty description) fails verify_skill_zip
    repo_bad_name = tmp_path / "repo_bad_name"
    _copy_all_skills(repo_bad_name)
    (repo_bad_name / "skills" / "ps-prepare" / "SKILL.md").write_text(
        "---\nname: ps-wrong\ndescription: valid desc\n---\n# wrong\n",
        encoding="utf-8",
    )
    z_bad_name = mod.build_skill_zip(repo_bad_name, tmp_path / "out_bad_name", version)
    with pytest.raises(ValueError, match="frontmatter name"):
        mod.verify_skill_zip(z_bad_name, repo_bad_name)

    repo_empty_desc = tmp_path / "repo_empty_desc"
    _copy_all_skills(repo_empty_desc)
    (repo_empty_desc / "skills" / "ps-prepare" / "SKILL.md").write_text(
        "---\nname: ps-prepare\ndescription: ''\n---\n# empty\n",
        encoding="utf-8",
    )
    z_empty_desc = mod.build_skill_zip(repo_empty_desc, tmp_path / "out_empty_desc", version)
    with pytest.raises(ValueError, match="missing or empty required field 'description'"):
        mod.verify_skill_zip(z_empty_desc, repo_empty_desc)

    # 7. ps-prepare/SKILL.md > 65 lines fails verify_skill_zip
    repo_long = tmp_path / "repo_long"
    _copy_all_skills(repo_long)
    long_lines = ["---", "name: ps-prepare", "description: too long", "---"] + ["line"] * 62
    assert len(long_lines) == 66
    (repo_long / "skills" / "ps-prepare" / "SKILL.md").write_text(
        "\n".join(long_lines) + "\n", encoding="utf-8"
    )
    z_long = mod.build_skill_zip(repo_long, tmp_path / "out_long", version)
    with pytest.raises(ValueError, match="exceeds 65 lines"):
        mod.verify_skill_zip(z_long, repo_long)

    # 8. Broken ../pixelsmith/references/missing.md fails verify_skill_zip
    repo_broken_link = tmp_path / "repo_broken_link"
    _copy_all_skills(repo_broken_link)
    (repo_broken_link / "skills" / "ps-prepare" / "SKILL.md").write_text(
        "---\nname: ps-prepare\ndescription: broken\n---\n[missing](../pixelsmith/references/missing.md)\n",
        encoding="utf-8",
    )
    z_broken = mod.build_skill_zip(repo_broken_link, tmp_path / "out_broken", version)
    with pytest.raises(ValueError, match="missing target"):
        mod.verify_skill_zip(z_broken, repo_broken_link)

    # 9. ../../escape.md traversal fails verify_skill_zip
    repo_escape = tmp_path / "repo_escape"
    _copy_all_skills(repo_escape)
    (repo_escape / "skills" / "ps-prepare" / "SKILL.md").write_text(
        "---\nname: ps-prepare\ndescription: escape\n---\n[esc](../../escape.md)\n",
        encoding="utf-8",
    )
    z_escape = mod.build_skill_zip(repo_escape, tmp_path / "out_escape", version)
    with pytest.raises(ValueError, match="escaping link"):
        mod.verify_skill_zip(z_escape, repo_escape)

    # 10. 0o120777 symlink ZIP entry fails verify_skill_zip
    symlink_zip = _write_custom_zip(
        tmp_path / "symlink.zip",
        [*base_entries, ("ps-prepare/link", b"../pixelsmith/SKILL.md", 0o120777 << 16)],
    )
    with pytest.raises(ValueError, match="symlink entry"):
        mod.verify_skill_zip(symlink_zip, base_repo)

    # 11. C:/evil/SKILL.md and backslash ps-prepare\SKILL.md fail verify_skill_zip
    drive_zip = _write_custom_zip(
        tmp_path / "drive.zip",
        [*base_entries, ("C:/evil/SKILL.md", b"x", None)],
    )
    with pytest.raises(ValueError, match="unsafe archive path"):
        mod.verify_skill_zip(drive_zip, base_repo)

    backslash_zip = _write_custom_zip(
        tmp_path / "backslash.zip",
        [*base_entries, (r"ps-prepare\SKILL.md", b"x", None)],
    )
    with pytest.raises(ValueError, match="unsafe archive path"):
        mod.verify_skill_zip(backslash_zip, base_repo)

    # 12. Duplicate ZIP member name fails verify_skill_zip
    with pytest.warns(UserWarning, match="Duplicate name"):
        dup_zip = _write_custom_zip(
            tmp_path / "dup.zip",
            [*base_entries, ("ps-prepare/SKILL.md", b"dup", None)],
        )
    with pytest.raises(ValueError, match="duplicate member names"):
        mod.verify_skill_zip(dup_zip, base_repo)

    # 13. Tampered ps-prepare/SKILL.md bytes fail verify_skill_zip
    tampered_entries = [
        (name, (data + b"\ntampered\n") if name == "ps-prepare/SKILL.md" else data, attr)
        for name, data, attr in base_entries
    ]
    tampered_zip = _write_custom_zip(tmp_path / "tampered.zip", tampered_entries)
    with pytest.raises(ValueError, match="content mismatch for ps-prepare/SKILL.md"):
        mod.verify_skill_zip(tampered_zip, base_repo)


def test_collect_tree_entries_rejects_symlinks(tmp_path: Path, monkeypatch):
    mod = _load_release_mod()
    src = tmp_path / "skills" / "pixelsmith"
    src.mkdir(parents=True)
    target = src / "SKILL.md"
    target.write_text("# skill\n", encoding="utf-8")

    real_is_symlink = Path.is_symlink

    def _fake_is_symlink(self: Path) -> bool:
        if self == target:
            return True
        return real_is_symlink(self)

    monkeypatch.setattr(Path, "is_symlink", _fake_is_symlink)
    with pytest.raises(ValueError, match="refusing to package symlink"):
        mod._collect_tree_entries(src, "pixelsmith")
    with pytest.raises(ValueError, match="refusing to package symlink"):
        mod.verify_skill_zip(tmp_path / "unused.zip", tmp_path)


def test_assert_no_forbidden_segments_rejects_dot_and_double_slash():
    mod = _load_release_mod()
    for bad in ("pixelsmith/./SKILL.md", "pixelsmith//SKILL.md"):
        with pytest.raises(ValueError, match="unsafe archive path"):
            mod._assert_no_forbidden_segments([bad], mod.FORBIDDEN_SKILL_SEGMENTS, "test.zip")
