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
