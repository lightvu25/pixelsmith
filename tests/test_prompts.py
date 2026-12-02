"""The agent prompts describe this repo; they must not drift from it."""
import importlib.util
import re

import pytest

from conftest import ROOT
from pixelsmith.cli import build_parser

PROMPTS = ROOT / "prompts"
FILES = ["context.md", "1-plan.md", "2-assess-plan.md", "3-implement.md", "new-repo-style-consistency.md", "README.md", "MEGA-PROMPT.md"]


def text(name):
    return (PROMPTS / name).read_text(encoding="utf-8")


def test_all_prompt_files_exist():
    for name in FILES + ["build_mega.py"]:
        assert (PROMPTS / name).exists(), name


def test_mega_prompt_is_up_to_date():
    spec = importlib.util.spec_from_file_location("build_mega", PROMPTS / "build_mega.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert text("MEGA-PROMPT.md") == mod.build(), "run: python prompts/build_mega.py"


def test_mega_prompt_contains_every_phase_gate():
    mega = text("MEGA-PROMPT.md")
    for phrase in (
        "PHASE 1 COMPLETE",
        "PHASE 2 COMPLETE: REVISE",
        "PHASE 2 COMPLETE: REJECT",
        "PHASE 3 COMPLETE",
        'APPROVED: docs/plans/PLAN-<topic>.md',
        "GATE: STOP HERE",
    ):
        assert phrase in mega, phrase
    assert mega.index("PART 2: PLAN") < mega.index("PART 3: ASSESS") < mega.index("GATE: STOP HERE") < mega.index("PART 4: IMPLEMENT")


@pytest.mark.parametrize("name", FILES)
def test_paths_mentioned_in_prompts_exist(name):
    body = text(name)
    for path in set(re.findall(r"(?:examples/slime[\w/.\-]*|src/pixelsmith/\w+\.py|skills/pixelsmith/[\w/.\-]*)", body)):
        path = path.rstrip(".")
        if "<" in path:
            continue
        assert (ROOT / path).exists(), f"{name} mentions missing path {path}"


def test_modules_in_context_table_exist():
    for mod in re.findall(r"^\| `(\w+\.py)` \|", text("context.md"), flags=re.M):
        assert (ROOT / "src" / "pixelsmith" / mod).exists(), mod


def _code_text(body):
    """Text inside `inline code` and fenced blocks: where commands are written."""
    fenced = re.findall(r"```[^\n]*\n(.*?)```", body, flags=re.S)
    inline = re.findall(r"`([^`\n]+)`", re.sub(r"```.*?```", "", body, flags=re.S))
    return "\n".join(fenced + inline)


def bad_commands(body):
    """Commands written as `pixelsmith <cmd> [sub]` that the real CLI does not have."""
    top = build_parser()._subparsers._group_actions[0].choices
    subs = {
        name: set(p._subparsers._group_actions[0].choices)
        for name, p in top.items()
        if getattr(p, "_subparsers", None)
    }
    bad = []
    for m in re.finditer(r"pixelsmith ([a-z][\w-]*)(?: ([a-z][\w-]*))?", _code_text(body)):
        cmd, sub = m.group(1), m.group(2)
        if cmd not in top:
            bad.append(f"pixelsmith {cmd}")
        elif cmd in subs and sub and not sub.startswith("-") and sub not in subs[cmd]:
            # `sub` may be a positional (a path), which is fine; flag only word-like unknown subcommands
            if re.fullmatch(r"[a-z][a-z-]*", sub) and sub not in ("a",) and "/" not in sub and "." not in sub:
                bad.append(f"pixelsmith {cmd} {sub}")
    return bad


def test_command_checker_can_fail():
    assert bad_commands("run `pixelsmith frobnicate x`") == ["pixelsmith frobnicate"]
    assert bad_commands("run `pixelsmith anim wobble spec.json`") == ["pixelsmith anim wobble"]
    assert bad_commands("run `pixelsmith anim retime spec.json --fps 12` and `pixelsmith brief ask`") == []


@pytest.mark.parametrize("name", FILES)
def test_cli_commands_mentioned_in_prompts_exist(name):
    assert bad_commands(text(name)) == []


def test_approval_phrase_is_consistent_across_prompts():
    for name in ("2-assess-plan.md", "3-implement.md", "README.md"):
        assert "APPROVED: docs/plans/PLAN-<topic>.md" in text(name), name
