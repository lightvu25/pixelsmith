#!/usr/bin/env python3
"""Deterministic curated release builder and artifact verifier for pixelsmith."""
from __future__ import annotations

import argparse
import ast
import hashlib
import os
from pathlib import Path
import posixpath
import re
import shutil
import stat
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
TEXT_SKILL_SUFFIXES = frozenset({".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".hex", ".pgrid", ".patch"})
SLASH_COMMAND_SKILLS = (
    "ps-prepare",
    "ps-draft",
    "ps-build",
    "ps-vfx",
    "ps-comment",
    "ps-review",
    "ps-export",
)
MAX_SLASH_SKILL_LINES = 65
CORE_RUNTIME_MODULES = (
    "pixelsmith",
    "pixelsmith.anatomy",
    "pixelsmith.anchors",
    "pixelsmith.anim",
    "pixelsmith.animlint",
    "pixelsmith.aseprite_io",
    "pixelsmith.blender_bridge",
    "pixelsmith.body_lock",
    "pixelsmith.brief",
    "pixelsmith.choreo",
    "pixelsmith.clean",
    "pixelsmith.cli",
    "pixelsmith.compositor",
    "pixelsmith.dither",
    "pixelsmith.export_layers",
    "pixelsmith.game_workflows",
    "pixelsmith.gate",
    "pixelsmith.grid",
    "pixelsmith.ground",
    "pixelsmith.inbetween",
    "pixelsmith.kinematics",
    "pixelsmith.layers",
    "pixelsmith.lint",
    "pixelsmith.masks",
    "pixelsmith.motion_ops",
    "pixelsmith.motion_plan",
    "pixelsmith.normal_map",
    "pixelsmith.output_package",
    "pixelsmith.palette",
    "pixelsmith.patch",
    "pixelsmith.profiles",
    "pixelsmith.provenance",
    "pixelsmith.qa",
    "pixelsmith.qa_evidence",
    "pixelsmith.ref_intel",
    "pixelsmith.repair",
    "pixelsmith.retime",
    "pixelsmith.review_pack",
    "pixelsmith.rig25d",
    "pixelsmith.rotate",
    "pixelsmith.safety",
    "pixelsmith.scene",
    "pixelsmith.showcase",
    "pixelsmith.spec_compiler",
    "pixelsmith.templates",
    "pixelsmith.vfx_ops",
    "pixelsmith.visual_plan",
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


def _canonical_skill_bytes(path: Path) -> bytes:
    """Read skill file bytes with canonical LF line endings for text files (exact bytes for binaries)."""
    raw = path.read_bytes()
    if path.suffix.lower() in TEXT_SKILL_SUFFIXES:
        return raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return raw


def _collect_tree_entries(src_root: Path, arc_prefix: str) -> list[tuple[str, bytes]]:
    if src_root.is_symlink():
        raise ValueError(f"refusing to package symlink: {src_root}")
    entries: list[tuple[str, bytes]] = []
    for dirpath, dirnames, filenames in os.walk(src_root, followlinks=False):
        dp = Path(dirpath)
        kept_dirs: list[str] = []
        for d in sorted(dirnames):
            dpath = dp / d
            if dpath.is_symlink():
                raise ValueError(f"refusing to package symlink: {dpath}")
            if d == "__pycache__":
                continue
            kept_dirs.append(d)
        dirnames[:] = kept_dirs
        for fname in sorted(filenames):
            fpath = dp / fname
            if fpath.is_symlink():
                raise ValueError(f"refusing to package symlink: {fpath}")
            if fname in SKIP_BASENAMES or not fpath.is_file():
                continue
            rel_parts = fpath.relative_to(src_root).parts
            arcname = f"{arc_prefix}/{'/'.join(rel_parts)}"
            entries.append((arcname, _canonical_skill_bytes(fpath)))
    return sorted(entries, key=lambda item: item[0])


def _parse_yaml_quoted(raw: str, quote: str) -> str:
    if len(raw) < 2 or not raw.endswith(quote):
        raise ValueError(f"unterminated quoted frontmatter scalar: {raw!r}")
    inner = raw[1:-1]
    out: list[str] = []
    i = 0
    n = len(inner)
    while i < n:
        ch = inner[i]
        if quote == "'":
            if ch == "'":
                if i + 1 < n and inner[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                raise ValueError(f"unescaped single quote in frontmatter scalar: {raw!r}")
            out.append(ch)
            i += 1
        else:
            if ch == "\\":
                if i + 1 >= n:
                    raise ValueError(f"dangling escape in frontmatter scalar: {raw!r}")
                nxt = inner[i + 1]
                out.append({"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}.get(nxt, nxt))
                i += 2
            elif ch == '"':
                raise ValueError(f"unescaped double quote in frontmatter scalar: {raw!r}")
            else:
                out.append(ch)
                i += 1
    return "".join(out)


def _parse_skill_frontmatter(text: str) -> dict[str, str]:
    """Parse minimal YAML frontmatter for SKILL.md and require non-empty name/description."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("SKILL.md missing opening frontmatter delimiter '---'")
    end_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        raise ValueError("SKILL.md missing closing frontmatter delimiter '---'")

    data: dict[str, str] = {}
    i = 1
    while i < end_idx:
        line = lines[i]
        i += 1
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[0].isspace():
            raise ValueError(f"unexpected indented line in SKILL.md frontmatter: {line!r}")
        m = re.match(r"^([A-Za-z0-9_-]+):(.*)$", line)
        if not m:
            raise ValueError(f"invalid SKILL.md frontmatter line: {line!r}")
        key = m.group(1)
        if key in data:
            raise ValueError(f"duplicate frontmatter key: {key!r}")
        raw_val = m.group(2).strip()
        if raw_val in {">", ">-", "|", "|-"}:
            block_lines: list[str] = []
            while i < end_idx:
                nxt = lines[i]
                if not nxt.strip():
                    block_lines.append("")
                    i += 1
                    continue
                if nxt[0].isspace():
                    block_lines.append(nxt)
                    i += 1
                    continue
                break
            non_empty = [bl for bl in block_lines if bl.strip()]
            if non_empty:
                indent = min(len(bl) - len(bl.lstrip(" \t")) for bl in non_empty)
                stripped = [bl[indent:] if bl.strip() else "" for bl in block_lines]
            else:
                stripped = []
            if raw_val.startswith(">"):
                val = " ".join(s.strip() for s in stripped if s.strip())
            else:
                val = "\n".join(stripped).strip()
            data[key] = val
        elif raw_val.startswith("'") or raw_val.startswith('"'):
            data[key] = _parse_yaml_quoted(raw_val, raw_val[0])
        else:
            data[key] = raw_val

    for req_key in ("name", "description"):
        if not data.get(req_key, "").strip():
            raise ValueError(f"SKILL.md frontmatter missing or empty required field {req_key!r}")
    return data


def _extract_cross_skill_links(text: str) -> list[str]:
    """Extract markdown link targets and suspicious backticked relative/local paths."""
    links: list[str] = []
    seen: set[str] = set()

    def _add(target: str) -> None:
        cleaned = target.strip().strip("<>")
        if not cleaned or cleaned.startswith("#"):
            return
        lower = cleaned.lower()
        if lower.startswith(("http://", "https://", "mailto:")):
            return
        if cleaned not in seen:
            seen.add(cleaned)
            links.append(cleaned)

    for m in re.finditer(r"\[[^\]]*\]\(([^)\r\n]+)\)", text):
        _add(m.group(1))

    for m in re.finditer(r"`([^`\r\n]+)`", text):
        span = m.group(1).strip()
        if not span or re.fullmatch(r"/ps-[a-z]+", span):
            continue
        lower = span.lower()
        if lower.startswith(("http://", "https://", "mailto:", "#")):
            continue
        if (
            "../" in span
            or "..\\" in span
            or lower.startswith("file:")
            or re.match(r"^[A-Za-z]:[\\/]", span)
        ):
            _add(span)

    return links


def _inspect_slash_skill_dir(cmd_dir: Path, cmd: str) -> Path:
    """Validate a single skills/ps-* directory has only SKILL.md (no symlinks or stray extras)."""
    if cmd_dir.is_symlink():
        raise ValueError(f"refusing to package symlink: {cmd_dir}")
    if not cmd_dir.is_dir():
        raise ValueError(f"missing slash-command skill directory: {cmd_dir}")
    skill_md: Path | None = None
    for child in sorted(cmd_dir.iterdir()):
        if child.is_symlink():
            raise ValueError(f"refusing to package symlink: {child}")
        if child.name in SKIP_BASENAMES:
            continue
        if child.name == "SKILL.md" and child.is_file():
            skill_md = child
            continue
        raise ValueError(f"unexpected extra entry in slash skill {cmd!r}: {child}")
    if skill_md is None:
        raise ValueError(f"missing slash-command skill entrypoint: {cmd_dir / 'SKILL.md'}")
    return skill_md


def _validate_cross_skill_link(cmd: str, link: str, names_set: set[str]) -> tuple[str, str, str]:
    """Validate a cross-skill link target syntax and presence inside the ZIP."""
    if "\\" in link:
        raise ValueError(f"{cmd}/SKILL.md contains backslash link: {link!r}")
    if link.lower().startswith("file:"):
        raise ValueError(f"{cmd}/SKILL.md contains forbidden file: link: {link!r}")
    if re.match(r"^[A-Za-z]:", link):
        raise ValueError(f"{cmd}/SKILL.md contains drive-letter link: {link!r}")
    if link.startswith("/"):
        raise ValueError(f"{cmd}/SKILL.md contains absolute link: {link!r}")
    target_rel = link.split("#", 1)[0].split("?", 1)[0]
    if not target_rel:
        raise ValueError(f"{cmd}/SKILL.md contains empty link target: {link!r}")
    if ".." in target_rel.split("/") and not target_rel.startswith("../pixelsmith/"):
        raise ValueError(f"{cmd}/SKILL.md contains escaping link: {link!r}")
    norm = posixpath.normpath(f"{cmd}/{target_rel}")
    if target_rel.startswith("../pixelsmith/") and not norm.startswith("pixelsmith/"):
        raise ValueError(f"{cmd}/SKILL.md contains escaping link: {link!r}")
    if norm not in names_set:
        raise ValueError(f"{cmd}/SKILL.md references missing target {norm!r} (from {link!r})")
    return (cmd, target_rel, norm)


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
        [sys.executable, "-c", "import build.__main__"],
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
    """Package skills/pixelsmith/, optional all-or-none sibling /ps-* skills, and INSTALL.txt."""
    skills_dir = repo_root / "skills"
    skill_dir = skills_dir / "pixelsmith"
    if not (skill_dir / "SKILL.md").is_file():
        raise FileNotFoundError(f"missing skill entrypoint: {skill_dir / 'SKILL.md'}")

    entries = _collect_tree_entries(skill_dir, "pixelsmith")

    ps_entries = sorted(p for p in skills_dir.iterdir() if p.name.startswith("ps-"))
    if ps_entries:
        for entry in ps_entries:
            if entry.name not in SLASH_COMMAND_SKILLS:
                raise ValueError(f"unknown slash-command skill directory: {entry.name!r}")
            if entry.is_symlink():
                raise ValueError(f"refusing to package symlink: {entry}")
        for cmd in SLASH_COMMAND_SKILLS:
            skill_md = _inspect_slash_skill_dir(skills_dir / cmd, cmd)
            entries.append((f"{cmd}/SKILL.md", _canonical_skill_bytes(skill_md)))

    zip_name = skill_zip_filename(version)
    if ps_entries:
        sibling_list = ", ".join(SLASH_COMMAND_SKILLS)
        install_step_2 = (
            "2. Extract this ZIP ONCE into your agent's skills directory. Extracting installs\n"
            "   pixelsmith/ and all 7 sibling /ps-* slash-command skill folders side by side:\n"
            f"   {sibling_list}\n"
            "   Keep all sibling folders together in the same <skills-root>/ directory so\n"
            "   relative ../pixelsmith/ links resolve correctly.\n\n"
        )
    else:
        install_step_2 = (
            "2. Install this skill into your agent's skills directory so it resolves as\n"
            "   <skills-root>/pixelsmith/SKILL.md and <skills-root>/pixelsmith/references/:\n\n"
        )
    install_txt = (
        f"Pixelsmith AI Agent Skill Pack (v{version})\n"
        "==========================================\n\n"
        "IMPORTANT: The pixelsmith Python CLI is NOT bundled in this ZIP.\n"
        "You must install the Python CLI separately before the agent can execute\n"
        "pixelsmith commands.\n\n"
        "1. Install the Python CLI (requires Python >=3.12, Pillow>=10.0, numpy>=1.24):\n"
        f"     pip install {wheel_filename(version)}\n"
        "   Verify:\n"
        "     pixelsmith --version\n\n"
        f"{install_step_2}"
        "   POSIX / macOS:\n"
        f"     unzip -o {zip_name} -d ~/.claude/skills\n"
        f"     unzip -o {zip_name} -d .agent/skills\n\n"
        "   Windows PowerShell:\n"
        f"     Expand-Archive -Path {zip_name} -DestinationPath \"$HOME\\.claude\\skills\" -Force\n"
        f"     Expand-Archive -Path {zip_name} -DestinationPath \".agent\\skills\" -Force\n"
    ).encode("utf-8")
    entries.append(("pixelsmith/INSTALL.txt", install_txt))
    return _write_deterministic_zip(out_dir / zip_name, entries)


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
        if (
            not name
            or "\x00" in name
            or name.startswith("/")
            or name.startswith("\\")
            or "\\" in name
            or re.match(r"^[A-Za-z]:", name)
        ):
            raise ValueError(f"{label} contains unsafe archive path: {name!r}")
        parts = name.split("/")
        if ".." in parts or "." in parts or any(seg == "" for seg in parts[:-1]):
            raise ValueError(f"{label} contains unsafe archive path: {name!r}")
        for seg in parts:
            if seg and seg.lower() in forbidden:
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

        for req_blender in (
            "pixelsmith/blender_scripts/__init__.py",
            "pixelsmith/blender_scripts/render_pixel_rig.py",
        ):
            if req_blender not in names:
                raise ValueError(f"wheel missing packaged Blender worker script: {req_blender}")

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
    """Verify Skill ZIP contents, SKILL.md references, sibling /ps-* skills, exclusions, and extraction layout."""
    skills_dir = repo_root / "skills"
    skill_src = skills_dir / "pixelsmith"
    expected_entries = _collect_tree_entries(skill_src, "pixelsmith")

    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        orig_names = [info.orig_filename for info in infos]
        raw_names = zf.namelist()
        _assert_no_forbidden_segments(orig_names, FORBIDDEN_SKILL_SEGMENTS, zip_path.name)
        if len(raw_names) != len(set(raw_names)) or len(orig_names) != len(set(orig_names)):
            raise ValueError(f"{zip_path.name} contains duplicate member names")
        for info in infos:
            if info.is_dir():
                raise ValueError(f"{zip_path.name} contains directory entry: {info.filename!r}")
            if stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError(f"{zip_path.name} contains symlink entry: {info.filename!r}")

        names = sorted(raw_names)
        names_set = set(names)
        _assert_no_forbidden_segments(names, FORBIDDEN_SKILL_SEGMENTS, zip_path.name)

        allowed_roots = {"pixelsmith", *SLASH_COMMAND_SKILLS}
        for name in names:
            if "/" not in name:
                raise ValueError(f"{zip_path.name} contains loose root file: {name!r}")
            top = name.split("/", 1)[0]
            if top not in allowed_roots:
                raise ValueError(f"{zip_path.name} contains unexpected top-level directory {top!r}: {name!r}")

        for arcname, expected_bytes in expected_entries:
            if arcname not in names_set:
                raise ValueError(f"{zip_path.name} missing {arcname}")
            if zf.read(arcname) != expected_bytes:
                raise ValueError(f"{zip_path.name} content mismatch for {arcname}")

        if "pixelsmith/INSTALL.txt" not in names_set:
            raise ValueError(f"{zip_path.name} missing pixelsmith/INSTALL.txt")

        skill_md = zf.read("pixelsmith/SKILL.md").decode("utf-8")
        install_txt = zf.read("pixelsmith/INSTALL.txt").decode("utf-8")
        refs = sorted(set(re.findall(r"references/[\w.\-]+", skill_md)))
        for ref in refs:
            if f"pixelsmith/{ref}" not in names_set:
                raise ValueError(f"{zip_path.name} missing SKILL.md reference: {ref}")

        if "not bundled" not in install_txt.lower() or "pixelsmith --version" not in install_txt:
            raise ValueError("pixelsmith/INSTALL.txt missing separate CLI install instructions")

        src_ps = sorted(p for p in skills_dir.iterdir() if p.name.startswith("ps-"))
        zip_ps_roots = sorted({n.split("/", 1)[0] for n in names if n.split("/", 1)[0].startswith("ps-")})

        verified_slash: list[str] = []
        cross_links: list[tuple[str, str, str]] = []
        if src_ps or zip_ps_roots:
            for entry in src_ps:
                if entry.name not in SLASH_COMMAND_SKILLS:
                    raise ValueError(f"unknown slash-command skill directory: {entry.name!r}")
                if entry.is_symlink():
                    raise ValueError(f"refusing to verify symlink: {entry}")
            src_ps_names = {p.name for p in src_ps}
            missing_src = set(SLASH_COMMAND_SKILLS) - src_ps_names
            if missing_src:
                raise ValueError(f"source skills/ missing slash-command skills: {sorted(missing_src)}")
            missing_zip = set(SLASH_COMMAND_SKILLS) - set(zip_ps_roots)
            if missing_zip:
                raise ValueError(f"{zip_path.name} missing slash-command skills: {sorted(missing_zip)}")

            for cmd in SLASH_COMMAND_SKILLS:
                src_md = _inspect_slash_skill_dir(skills_dir / cmd, cmd)
                cmd_entries = [n for n in names if n.startswith(f"{cmd}/")]
                expected_entry = f"{cmd}/SKILL.md"
                if cmd_entries != [expected_entry]:
                    raise ValueError(
                        f"{zip_path.name} expected strictly [{expected_entry!r}] under {cmd}/, got {cmd_entries!r}"
                    )
                zip_bytes = zf.read(expected_entry)
                if zip_bytes != _canonical_skill_bytes(src_md):
                    raise ValueError(f"{zip_path.name} content mismatch for {expected_entry}")
                text = zip_bytes.decode("utf-8")
                line_count = len(text.splitlines())
                if line_count > MAX_SLASH_SKILL_LINES:
                    raise ValueError(
                        f"{expected_entry} exceeds {MAX_SLASH_SKILL_LINES} lines ({line_count})"
                    )
                fm = _parse_skill_frontmatter(text)
                if fm["name"] != cmd:
                    raise ValueError(
                        f"{expected_entry} frontmatter name {fm['name']!r} != {cmd!r}"
                    )
                for link in _extract_cross_skill_links(text):
                    cross_links.append(_validate_cross_skill_link(cmd, link, names_set))
                verified_slash.append(cmd)

        with tempfile.TemporaryDirectory(prefix="pixelsmith-skill-verify-") as tmp:
            zf.extractall(tmp)
            tmp_root = Path(tmp).resolve()
            extracted = tmp_root / "pixelsmith"
            if not (extracted / "SKILL.md").is_file():
                raise ValueError("extracted skill missing pixelsmith/SKILL.md")
            for ref in refs:
                if not (extracted / ref).is_file():
                    raise ValueError(f"extracted skill missing {ref}")
            for cmd in verified_slash:
                if not (tmp_root / cmd / "SKILL.md").is_file():
                    raise ValueError(f"extracted skill missing {cmd}/SKILL.md")
            for cmd, target_rel, _norm in cross_links:
                resolved = (tmp_root / cmd / target_rel).resolve()
                if target_rel.startswith("../pixelsmith/") and not resolved.is_relative_to(extracted):
                    raise ValueError(
                        f"extracted link escapes pixelsmith/: {cmd}/SKILL.md -> {target_rel!r}"
                    )
                if not resolved.is_file():
                    raise ValueError(
                        f"extracted link target missing: {cmd}/SKILL.md -> {target_rel!r}"
                    )

    return {"files": names, "referenced_files": refs, "slash_commands": verified_slash}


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

    if not verify_only:
        out_dir.mkdir(parents=True, exist_ok=True)
        for stale_zip in out_dir.glob("pixelsmith-*.zip"):
            stale_zip.unlink()
        wheel_path = build_wheel(repo_root, out_dir, version, no_isolation=no_isolation)
        skill_path = build_skill_zip(repo_root, out_dir, version)
        write_checksums(out_dir, [wheel_path, skill_path])

    result: dict = {
        "version": version,
        "out_dir": str(out_dir),
        "artifacts": [wheel_path.name, skill_path.name],
    }
    if verify or verify_only:
        result["checksums"] = verify_checksums(out_dir, result["artifacts"])
        result["wheel_contents"] = verify_wheel_contents(wheel_path, repo_root, version)
        result["skill_zip"] = verify_skill_zip(skill_path, repo_root)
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
