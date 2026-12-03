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
    assert "references/anatomy-and-layers.md" in info["referenced_files"]


def test_unity_experimental_zip_structure_and_status(tmp_path: Path):
    mod = _load_release_mod()
    version = mod.read_project_version(ROOT)
    u1 = mod.build_unity_experimental_zip(ROOT, tmp_path / "u1", version)
    u2 = mod.build_unity_experimental_zip(ROOT, tmp_path / "u2", version)
    assert u1.name == f"pixelsmith-unity-experimental-v{version}.zip"
    assert u1.read_bytes() == u2.read_bytes()
    info = mod.verify_unity_zip(u1, ROOT)
    assert "pixelsmith-unity/package.json" in info["files"]
    assert "pixelsmith-unity/Editor/PixelsmithPostprocessor.cs" in info["files"]
    assert "pixelsmith-unity/INSTALL.txt" in info["files"]


def test_checksums_verification_and_tamper_failure(built_wheel: Path, tmp_path: Path):
    import shutil

    mod = _load_release_mod()
    version = mod.read_project_version(ROOT)
    out = tmp_path / "release"
    out.mkdir(parents=True, exist_ok=True)
    whl = shutil.copy2(built_wheel, out / built_wheel.name)
    skill_zip = mod.build_skill_zip(ROOT, out, version)
    unity_zip = mod.build_unity_experimental_zip(ROOT, out, version)
    mod.write_checksums(out, [whl, skill_zip, unity_zip])

    parsed = mod.verify_checksums(out, [whl.name, skill_zip.name, unity_zip.name])
    assert len(parsed) == 3

    data = bytearray(skill_zip.read_bytes())
    data[-1] ^= 0xFF
    skill_zip.write_bytes(bytes(data))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        mod.verify_checksums(out, [whl.name, skill_zip.name, unity_zip.name])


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
