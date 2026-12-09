#!/usr/bin/env python3
"""Deterministic curated release builder and artifact verifier for pixelsmith."""
from __future__ import annotations

import argparse
import ast
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile

FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)
FORBIDDEN_ARCHIVE_SEGMENTS = frozenset({
    "tests",
    "test",
    "evals",
    "examples",
    "fixtures",
    "prompts",
    "docs",
    ".github",
    "scripts",
    "assets",
    "pixelsmith_logo",
})
FORBIDDEN_WHEEL_SEGMENTS = FORBIDDEN_ARCHIVE_SEGMENTS | frozenset({"skills", "unity"})
FORBIDDEN_SKILL_SEGMENTS = FORBIDDEN_ARCHIVE_SEGMENTS | frozenset({"unity", "src"})
SKIP_BASENAMES = frozenset({".DS_Store", "Thumbs.db"})
CORE_RUNTIME_MODULES = (
    "pixelsmith",
    "pixelsmith.anatomy",
    "pixelsmith.anim",
    "pixelsmith.animlint",
    "pixelsmith.brief",
    "pixelsmith.clean",
    "pixelsmith.cli",
    "pixelsmith.export_layers",
    "pixelsmith.grid",
    "pixelsmith.layers",
    "pixelsmith.lint",
    "pixelsmith.motion_ops",
    "pixelsmith.motion_plan",
    "pixelsmith.palette",
    "pixelsmith.patch",
    "pixelsmith.retime",
    "pixelsmith.templates",
)


def default_repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def read_project_version(repo_root: Path) -> str:
    """Read and cross-check version in pyproject.toml and src/pixelsmith/__init__.py."""
    pyproject_path = repo_root / "pyproject.toml"
    init_path = repo_root / "src" / "pixelsmith" / "__init__.py"
    with pyproject_path.open("rb") as fh:
        data = tomllib.load(fh)
    pyproject_ver = str(data.get("project", {}).get("version", "")).strip()
    if not pyproject_ver:
        raise ValueError(f"missing project.version in {pyproject_path}")

    tree = ast.parse(init_path.read_text(encoding="utf-8"), filename=str(init_path))
    init_ver = ""
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__version__":
                    val = ast.literal_eval(node.value)
                    if isinstance(val, str):
                        init_ver = val.strip()
    if not init_ver:
        raise ValueError(f"missing __version__ literal in {init_path}")
    if pyproject_ver != init_ver:
        raise ValueError(
            f"version mismatch: pyproject.toml={pyproject_ver!r} != __init__.py={init_ver!r}"
        )
    return pyproject_ver


def validate_tag_alignment(version: str, expect_tag: str | None) -> None:
    """Ensure a Git release tag matches v<project.version>."""
    if not expect_tag:
        return
    expected = f"v{version}"
    if expect_tag != expected:
        raise ValueError(f"tag {expect_tag!r} does not match expected {expected!r}")


def wheel_filename(version: str) -> str:
    return f"pixelsmith-{version}-py3-none-any.whl"


def skill_zip_filename(version: str) -> str:
    return f"pixelsmith-skill-v{version}.zip"


def unity_zip_filename(version: str) -> str:
    return f"pixelsmith-unity-experimental-v{version}.zip"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_deterministic_zip(zip_path: Path, entries: list[tuple[str, bytes]]) -> Path:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for arcname, payload in sorted(entries, key=lambda item: item[0]):
            info = zipfile.ZipInfo(filename=arcname, date_time=FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            info.create_system = 3
            zf.writestr(info, payload)
    return zip_path


def _collect_tree_entries(src_root: Path, arc_prefix: str) -> list[tuple[str, bytes]]:
    entries: list[tuple[str, bytes]] = []
    for path in sorted(src_root.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(src_root).parts
        if "__pycache__" in rel_parts or path.name in SKIP_BASENAMES:
            continue
        arcname = f"{arc_prefix}/{'/'.join(rel_parts)}"
        entries.append((arcname, path.read_bytes()))
    return entries


def build_wheel(
    repo_root: Path,
    out_dir: Path,
    version: str,
    *,
    no_isolation: bool = False,
) -> Path:
    """Build the pure-Python wheel from pyproject.toml."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in out_dir.glob("pixelsmith-*.whl"):
        stale.unlink()

    build_probe = subprocess.run(
        [sys.executable, "-c", "import build"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if build_probe.returncode == 0:
        cmd = [sys.executable, "-m", "build", "--wheel", "--outdir", str(out_dir)]
        if no_isolation:
            cmd.append("--no-isolation")
        cmd.append(str(repo_root))
    else:
        cmd = [sys.executable, "-m", "pip", "wheel", "--no-deps", "--wheel-dir", str(out_dir)]
        if no_isolation:
            cmd.append("--no-build-isolation")
        cmd.append(str(repo_root))

    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(
            f"wheel build failed ({res.returncode}):\n{res.stdout}\n{res.stderr}".strip()
        )

    built = sorted(out_dir.glob("pixelsmith-*.whl"))
    expected_path = out_dir / wheel_filename(version)
    if built != [expected_path] or not expected_path.is_file():
        raise RuntimeError(f"expected {[expected_path.name]}, found {[p.name for p in built]}")
    return expected_path


def build_skill_zip(repo_root: Path, out_dir: Path, version: str) -> Path:
    """Package skills/pixelsmith/ plus concise standalone INSTALL.txt."""
    skill_dir = repo_root / "skills" / "pixelsmith"
    if not (skill_dir / "SKILL.md").is_file():
        raise FileNotFoundError(f"missing skill entrypoint: {skill_dir / 'SKILL.md'}")

    entries = _collect_tree_entries(skill_dir, "pixelsmith")
    install_txt = (
        f"Pixelsmith AI Agent Skill (v{version})\n"
        "=====================================\n\n"
        "IMPORTANT: The pixelsmith Python CLI is NOT bundled in this ZIP.\n"
        "You must install the Python CLI separately before the agent can execute\n"
        "pixelsmith commands.\n\n"
        "1. Install the Python CLI (requires Python >=3.12, Pillow>=10.0, numpy>=1.24):\n"
        f"     pip install {wheel_filename(version)}\n"
        "   Verify:\n"
        "     pixelsmith --version\n\n"
        "2. Install this skill into your agent's skills directory so it resolves as\n"
        "   <skills-root>/pixelsmith/SKILL.md and <skills-root>/pixelsmith/references/:\n"
        "     - Claude Code: unzip into ~/.claude/skills/\n"
        "     - Gemini / Antigravity / project-local: unzip into .agent/skills/\n"
    ).encode("utf-8")
    entries.append(("pixelsmith/INSTALL.txt", install_txt))
    return _write_deterministic_zip(out_dir / skill_zip_filename(version), entries)


def build_unity_experimental_zip(repo_root: Path, out_dir: Path, version: str) -> Path:
    """Package optional experimental unity/ UPM integration separately."""
    unity_dir = repo_root / "unity"
    if not (unity_dir / "package.json").is_file():
        raise FileNotFoundError(f"missing unity package.json: {unity_dir / 'package.json'}")

    entries = [
        (arcname, data)
        for arcname, data in _collect_tree_entries(unity_dir, "pixelsmith-unity")
        if "tests" not in [seg.lower() for seg in Path(arcname).parts[1:-1]]
    ]
    install_txt = (
        f"Pixelsmith Unity Importer — Optional & Experimental (v{version})\n"
        "===============================================================\n\n"
        "STATUS: EXPERIMENTAL. Written without a Unity install and NOT compiled\n"
        "or tested in CI. Unity compatibility has not been fully verified.\n\n"
        "Prerequisites:\n"
        "- Unity 2021.3+ (see package.json)\n"
        "- Sprite sheets (NAME.png + sidecar NAME.json) generated separately\n"
        "  by the pixelsmith Python CLI (not included in this archive).\n\n"
        "Install options:\n"
        "1. Most reliable: copy Editor/PixelsmithPostprocessor.cs into any Editor/\n"
        "   folder in your Unity project.\n"
        "2. Package Manager: extract this archive, open Window > Package Manager >\n"
        "   + > Add package from disk..., and select pixelsmith-unity/package.json.\n"
    ).encode("utf-8")
    entries.append(("pixelsmith-unity/INSTALL.txt", install_txt))
    return _write_deterministic_zip(out_dir / unity_zip_filename(version), entries)


def write_checksums(out_dir: Path, artifacts: list[Path]) -> Path:
    """Write SHA256SUMS.txt covering every curated release artifact."""
    lines = [
        f"{sha256_file(path)}  {path.name}"
        for path in sorted(artifacts, key=lambda p: p.name)
    ]
    sums_path = out_dir / "SHA256SUMS.txt"
    sums_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return sums_path


def _assert_no_forbidden_segments(names: list[str], forbidden: frozenset[str], label: str) -> None:
    for name in names:
        pure = Path(name)
        if name.startswith("/") or name.startswith("\\") or ".." in pure.parts:
            raise ValueError(f"{label} contains unsafe archive path: {name!r}")
        for seg in pure.parts[:-1] if not name.endswith("/") else pure.parts:
            if seg.lower() in forbidden:
                raise ValueError(f"{label} contains forbidden dev path {seg!r}: {name!r}")


def verify_wheel_contents(wheel_path: Path, repo_root: Path, version: str) -> dict:
    """Verify packaged wheel contains runtime modules/metadata and zero dev extras."""
    with zipfile.ZipFile(wheel_path, "r") as zf:
        names = sorted(zf.namelist())
        _assert_no_forbidden_segments(names, FORBIDDEN_WHEEL_SEGMENTS, wheel_path.name)

        expected_py = sorted(p.name for p in (repo_root / "src" / "pixelsmith").glob("*.py"))
        actual_py = sorted(
            n.removeprefix("pixelsmith/")
            for n in names
            if n.startswith("pixelsmith/") and n.endswith(".py")
        )
        missing_py = set(expected_py) - set(actual_py)
        if missing_py:
            raise ValueError(f"wheel missing runtime modules: {sorted(missing_py)}")

        dist_info = f"pixelsmith-{version}.dist-info/"
        for req in ("METADATA", "WHEEL", "RECORD", "entry_points.txt"):
            if f"{dist_info}{req}" not in names:
                raise ValueError(f"wheel missing {dist_info}{req}")

        metadata = zf.read(f"{dist_info}METADATA").decode("utf-8")
        entry_points = zf.read(f"{dist_info}entry_points.txt").decode("utf-8")

    for snippet in (
        f"Name: pixelsmith",
        f"Version: {version}",
        "Requires-Python: >=3.12",
        "Requires-Dist: Pillow>=10.0",
        "Requires-Dist: numpy>=1.24",
    ):
        if snippet not in metadata:
            raise ValueError(f"wheel METADATA missing {snippet!r}")

    if "pixelsmith = pixelsmith.cli:main" not in entry_points:
        raise ValueError("wheel entry_points.txt missing console_script pixelsmith = pixelsmith.cli:main")

    return {"files": names, "python_modules": actual_py}


def _venv_paths(venv_dir: Path) -> tuple[Path, Path]:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe", venv_dir / "Scripts" / "pixelsmith.exe"
    return venv_dir / "bin" / "python", venv_dir / "bin" / "pixelsmith"


def _clean_env() -> dict[str, str]:
    env = os.environ.copy()
    for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PIP_REQUIRE_VIRTUALENV"):
        env.pop(key, None)
    return env


def _run_checked(cmd: list[str], cwd: Path, env: dict[str, str]) -> str:
    res = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(
            f"command failed ({res.returncode}): {' '.join(cmd)}\n"
            f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
        )
    return res.stdout


def verify_wheel_in_clean_venv(wheel_path: Path, version: str) -> dict:
    """Install wheel into a fresh venv outside the repo and run CLI smoke tests."""
    wheel_abs = wheel_path.resolve()
    env = _clean_env()

    with tempfile.TemporaryDirectory(prefix="pixelsmith-wheel-verify-") as tmp:
        tmp_path = Path(tmp)
        venv_dir = tmp_path / "venv"
        work_dir = tmp_path / "work"
        work_dir.mkdir(parents=True, exist_ok=True)

        _run_checked([sys.executable, "-m", "venv", str(venv_dir)], work_dir, env)
        vpy, vcli = _venv_paths(venv_dir)
        _run_checked([str(vpy), "-m", "pip", "install", str(wheel_abs)], work_dir, env)

        probe = (
            "import importlib, importlib.metadata, pathlib, PIL, numpy, pixelsmith; "
            f"mods = {list(CORE_RUNTIME_MODULES)!r}; "
            "paths = {m: str(pathlib.Path(importlib.import_module(m).__file__).resolve()) for m in mods}; "
            f"venv_root = pathlib.Path({str(venv_dir.resolve())!r}); "
            "assert all(pathlib.Path(p).is_relative_to(venv_root) for p in paths.values()), paths; "
            "from pixelsmith.templates import list_templates; "
            "from pixelsmith.palette import PRESETS; "
            "print(importlib.metadata.version('pixelsmith')); "
            "print(PIL.__version__); print(numpy.__version__); "
            "print(','.join(list_templates())); print(','.join(sorted(PRESETS))); "
            "print(paths['pixelsmith'])"
        )
        probe_lines = _run_checked([str(vpy), "-c", probe], work_dir, env).strip().splitlines()
        if probe_lines[0] != version:
            raise RuntimeError(f"installed version {probe_lines[0]!r} != {version!r}")

        cli_str = str(vcli)
        ver_out = _run_checked([cli_str, "--version"], work_dir, env).strip()
        if ver_out != f"pixelsmith {version}":
            raise RuntimeError(f"unexpected --version output: {ver_out!r}")

        help_out = _run_checked([cli_str, "--help"], work_dir, env)
        for cmd_name in ("brief", "palette", "clean", "anim", "anatomy", "layers"):
            if cmd_name not in help_out:
                raise RuntimeError(f"--help missing command {cmd_name!r}")

        pal_out = _run_checked([cli_str, "palette", "list"], work_dir, env)
        for preset in ("sweetie16", "pico8", "gameboy", "1bit"):
            if preset not in pal_out:
                raise RuntimeError(f"palette list missing {preset!r}")

        tmpl_out = _run_checked([cli_str, "anim", "templates"], work_dir, env)
        for tmpl in ("idle", "walk", "run", "attack", "hurt", "death", "custom"):
            if tmpl not in tmpl_out:
                raise RuntimeError(f"anim templates missing {tmpl!r}")

        _run_checked([cli_str, "brief", "init"], work_dir, env)
        _run_checked(
            [cli_str, "brief", "set", "description=smoke slime", "size=8x8", "palette=gameboy", "style=limited"],
            work_dir,
            env,
        )
        _run_checked([cli_str, "brief", "check"], work_dir, env)
        _run_checked([cli_str, "brief", "show"], work_dir, env)

        master = work_dir / "master.pgrid"
        master.write_text(
            "\n".join([
                "pixelsmith-grid v1",
                "size 8x8",
                "palette",
                ". transparent",
                "0 #0f380f",
                "1 #306230",
                "2 #8bac0f",
                "---",
                "........",
                "..0000..",
                ".022220.",
                ".021120.",
                ".022220.",
                ".011110.",
                "..0000..",
                "........",
            ]) + "\n",
            encoding="utf-8",
        )
        _run_checked([cli_str, "lint", str(master)], work_dir, env)
        _run_checked([cli_str, "from-grid", str(master), "-o", "preview.png", "--scale", "2"], work_dir, env)
        if not (work_dir / "preview.png").is_file():
            raise RuntimeError("from-grid failed to write preview.png")

        _run_checked(
            [cli_str, "anim", "new", "idle", "--brief", "brief.json", "--master", str(master), "--out", "anim_idle"],
            work_dir,
            env,
        )
        _run_checked(
            [cli_str, "anim", "build", "anim_idle/spec.json", "-o", "anim_out"],
            work_dir,
            env,
        )
        for req in ("idle.png", "idle.json", "idle.gif", "idle_contact.png"):
            if not (work_dir / "anim_out" / req).is_file():
                raise RuntimeError(f"anim build missing expected output: {req}")

        _run_checked([cli_str, "anatomy", "--help"], work_dir, env)
        _run_checked([cli_str, "layers", "--help"], work_dir, env)

    return {
        "cli_version": ver_out,
        "installed_pillow": probe_lines[1],
        "installed_numpy": probe_lines[2],
        "templates": probe_lines[3],
        "palettes": probe_lines[4],
        "package_location": probe_lines[5],
        "smoke_checks_passed": [
            "--version",
            "--help",
            "palette list",
            "anim templates",
            "brief init/set/check/show",
            "lint",
            "from-grid",
            "anim new/build",
            "anatomy --help",
            "layers --help",
        ],
    }


def verify_skill_zip(zip_path: Path, repo_root: Path) -> dict:
    """Verify Skill ZIP contents, SKILL.md references, exclusions, and extraction layout."""
    skill_src = repo_root / "skills" / "pixelsmith"
    expected_rel = sorted(
        p.relative_to(skill_src).as_posix()
        for p in skill_src.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and p.name not in SKIP_BASENAMES
    )

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = sorted(zf.namelist())
        _assert_no_forbidden_segments(names, FORBIDDEN_SKILL_SEGMENTS, zip_path.name)
        for name in names:
            if not name.startswith("pixelsmith/"):
                raise ValueError(f"{zip_path.name} entry must reside under pixelsmith/: {name!r}")

        for rel in expected_rel:
            arcname = f"pixelsmith/{rel}"
            if arcname not in names:
                raise ValueError(f"{zip_path.name} missing {arcname}")
            if zf.read(arcname) != (skill_src / rel).read_bytes():
                raise ValueError(f"{zip_path.name} content mismatch for {arcname}")

        if "pixelsmith/INSTALL.txt" not in names:
            raise ValueError(f"{zip_path.name} missing pixelsmith/INSTALL.txt")

        skill_md = zf.read("pixelsmith/SKILL.md").decode("utf-8")
        install_txt = zf.read("pixelsmith/INSTALL.txt").decode("utf-8")
        refs = sorted(set(re.findall(r"references/[\w.\-]+", skill_md)))
        for ref in refs:
            if f"pixelsmith/{ref}" not in names:
                raise ValueError(f"{zip_path.name} missing SKILL.md reference: {ref}")

        if "not bundled" not in install_txt.lower() or "pixelsmith --version" not in install_txt:
            raise ValueError("pixelsmith/INSTALL.txt missing separate CLI install instructions")

        with tempfile.TemporaryDirectory(prefix="pixelsmith-skill-verify-") as tmp:
            zf.extractall(tmp)
            extracted = Path(tmp) / "pixelsmith"
            if not (extracted / "SKILL.md").is_file():
                raise ValueError("extracted skill missing pixelsmith/SKILL.md")
            for ref in refs:
                if not (extracted / ref).is_file():
                    raise ValueError(f"extracted skill missing {ref}")

    return {"files": names, "referenced_files": refs}


def verify_unity_zip(zip_path: Path, repo_root: Path) -> dict:
    """Verify optional Unity ZIP preserves unity/ tree and experimental status."""
    unity_src = repo_root / "unity"
    expected_rel = sorted(
        p.relative_to(unity_src).as_posix()
        for p in unity_src.rglob("*")
        if p.is_file()
        and "__pycache__" not in p.parts
        and "tests" not in [seg.lower() for seg in p.relative_to(unity_src).parts[:-1]]
        and p.name not in SKIP_BASENAMES
    )

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = sorted(zf.namelist())
        _assert_no_forbidden_segments(names, FORBIDDEN_ARCHIVE_SEGMENTS, zip_path.name)
        for name in names:
            if not name.startswith("pixelsmith-unity/"):
                raise ValueError(f"{zip_path.name} entry must reside under pixelsmith-unity/: {name!r}")

        for rel in expected_rel:
            arcname = f"pixelsmith-unity/{rel}"
            if arcname not in names:
                raise ValueError(f"{zip_path.name} missing {arcname}")
            if zf.read(arcname) != (unity_src / rel).read_bytes():
                raise ValueError(f"{zip_path.name} content mismatch for {arcname}")

        if "pixelsmith-unity/INSTALL.txt" not in names:
            raise ValueError(f"{zip_path.name} missing pixelsmith-unity/INSTALL.txt")

        install_txt = zf.read("pixelsmith-unity/INSTALL.txt").decode("utf-8")
        readme_md = zf.read("pixelsmith-unity/README.md").decode("utf-8")
        if "experimental" not in install_txt.lower() or "not compiled or tested in ci" not in readme_md.lower():
            raise ValueError("unity archive must preserve experimental notice")

        with tempfile.TemporaryDirectory(prefix="pixelsmith-unity-verify-") as tmp:
            zf.extractall(tmp)
            extracted = Path(tmp) / "pixelsmith-unity"
            if not (extracted / "package.json").is_file() or not (extracted / "Editor" / "PixelsmithPostprocessor.cs").is_file():
                raise ValueError("extracted unity archive missing expected files")

    return {"files": names}


def verify_checksums(out_dir: Path, expected_artifacts: list[str] | None = None) -> dict[str, str]:
    """Recalculate and verify every SHA256SUMS.txt entry against out_dir files."""
    sums_path = out_dir / "SHA256SUMS.txt"
    if not sums_path.is_file():
        raise FileNotFoundError(f"missing checksum file: {sums_path}")

    parsed: dict[str, str] = {}
    for raw_line in sums_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = re.fullmatch(r"([0-9a-f]{64})  ([^\s/\\]+)", line)
        if not m:
            raise ValueError(f"invalid SHA256SUMS.txt line: {raw_line!r}")
        digest, fname = m.group(1), m.group(2)
        if fname in parsed:
            raise ValueError(f"duplicate checksum entry for {fname!r}")
        target = out_dir / fname
        if not target.is_file():
            raise FileNotFoundError(f"checksum target missing: {target}")
        actual = sha256_file(target)
        if actual != digest:
            raise ValueError(f"SHA-256 mismatch for {fname}: expected {digest}, got {actual}")
        parsed[fname] = digest

    if expected_artifacts is not None and sorted(parsed) != sorted(expected_artifacts):
        raise ValueError(
            f"checksum entries {sorted(parsed)} != expected {sorted(expected_artifacts)}"
        )
    actual_dist = sorted(p.name for p in out_dir.iterdir() if p.is_file() and p.suffix in {".whl", ".zip"})
    if sorted(parsed) != actual_dist:
        raise ValueError(f"SHA256SUMS.txt {sorted(parsed)} does not match artifacts {actual_dist}")
    return parsed


def run_packaging(
    repo_root: Path,
    out_dir: Path,
    *,
    expect_tag: str | None = None,
    no_isolation: bool = False,
    verify: bool = False,
    verify_only: bool = False,
    skip_venv: bool = False,
) -> dict:
    """Build (unless verify_only) and optionally verify all curated release assets."""
    version = read_project_version(repo_root)
    validate_tag_alignment(version, expect_tag)

    wheel_path = out_dir / wheel_filename(version)
    skill_path = out_dir / skill_zip_filename(version)
    unity_path = out_dir / unity_zip_filename(version)

    if not verify_only:
        out_dir.mkdir(parents=True, exist_ok=True)
        for stale_zip in out_dir.glob("pixelsmith-*.zip"):
            stale_zip.unlink()
        wheel_path = build_wheel(repo_root, out_dir, version, no_isolation=no_isolation)
        skill_path = build_skill_zip(repo_root, out_dir, version)
        unity_path = build_unity_experimental_zip(repo_root, out_dir, version)
        write_checksums(out_dir, [wheel_path, skill_path, unity_path])

    result: dict = {
        "version": version,
        "out_dir": str(out_dir),
        "artifacts": [wheel_path.name, skill_path.name, unity_path.name],
    }
    if verify or verify_only:
        result["checksums"] = verify_checksums(out_dir, result["artifacts"])
        result["wheel_contents"] = verify_wheel_contents(wheel_path, repo_root, version)
        result["skill_zip"] = verify_skill_zip(skill_path, repo_root)
        result["unity_zip"] = verify_unity_zip(unity_path, repo_root)
        if not skip_venv:
            result["venv_validation"] = verify_wheel_in_clean_venv(wheel_path, version)
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build and verify curated Pixelsmith release artifacts.")
    ap.add_argument("--repo-root", type=Path, default=default_repo_root())
    ap.add_argument("--out", type=Path, default=None, help="Output directory (default: <repo>/dist/release)")
    ap.add_argument("--expect-tag", default=None, help="Verify v<version> matches this Git tag")
    ap.add_argument("--no-isolation", action="store_true", help="Pass --no-isolation to wheel build")
    ap.add_argument("--verify", action="store_true", help="Verify contents, clean venv install, and checksums")
    ap.add_argument("--verify-only", action="store_true", help="Verify existing artifacts in --out without building")
    ap.add_argument("--skip-venv", action="store_true", help="Skip clean-venv installation smoke test")
    args = ap.parse_args(argv)

    repo_root = args.repo_root.resolve()
    out_dir = (args.out or (repo_root / "dist" / "release")).resolve()
    res = run_packaging(
        repo_root,
        out_dir,
        expect_tag=args.expect_tag,
        no_isolation=args.no_isolation,
        verify=args.verify,
        verify_only=args.verify_only,
        skip_venv=args.skip_venv,
    )
    print(f"version={res['version']} out={res['out_dir']} artifacts={len(res['artifacts'])}")
    for name in res["artifacts"]:
        digest = res.get("checksums", {}).get(name, "-")
        print(f"  {name}  sha256={digest}")
    if "venv_validation" in res:
        vv = res["venv_validation"]
        print(
            f"venv ok: {vv['cli_version']} Pillow={vv['installed_pillow']} "
            f"numpy={vv['installed_numpy']} checks={len(vv['smoke_checks_passed'])}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
