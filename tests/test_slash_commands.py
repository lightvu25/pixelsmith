"""Validation helpers and unit tests for ps-* slash-command SKILL.md files."""
import argparse
from pathlib import Path
import re
import shlex

import pytest

from conftest import ROOT
from pixelsmith.cli import build_parser
from test_prompts import bad_commands

SLASH_COMMAND_SKILLS = (
    "ps-prepare",
    "ps-draft",
    "ps-build",
    "ps-vfx",
    "ps-comment",
    "ps-review",
    "ps-export",
)

_BLOCK_SCALARS = frozenset({">", ">-", "|", "|-"})
_SHELL_SEPS = frozenset({"&&", "||", ";", "|"})
_FENCED_RE = re.compile(r"```[^\n]*\n(.*?)```", flags=re.S)
_INLINE_RE = re.compile(r"`([^`\n]+)`")
_MD_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
_SLASH_CMD_TOKEN_RE = re.compile(r"^/ps-[a-z]+$")
_BACKTICK_PATH_RE = re.compile(
    r"(?:\.\.(?:/|\\)[^\s`'\"),;>]*)"
    r"|(?:(?<![A-Za-z0-9_])[A-Za-z]:[/\\][^\s`'\"),;>]*)"
    r"|(?:(?<![A-Za-z0-9_])(?i:file:)[^\s`'\"),;>]*)"
    r"|(?:(?<![A-Za-z0-9_.:/\\-])[/\\]+[^\s`'\"),;>/\\][^\s`'\"),;>]*)"
)
_NEG_NUM_RE = re.compile(r"^-\d+(?:\.\d+)?$")


def _parse_block_scalar(lines: list[str], start: int, style: str) -> tuple[str, int]:
    """Collect indented continuation lines for a YAML block scalar."""
    raw: list[str] = []
    i = start
    while i < len(lines):
        ln = lines[i]
        if ln.startswith((" ", "\t")):
            raw.append(ln.rstrip())
            i += 1
        elif ln.strip() == "":
            raw.append("")
            i += 1
        else:
            break
    while raw and raw[-1] == "":
        raw.pop()
    indents = [len(ln) - len(ln.lstrip(" \t")) for ln in raw if ln]
    trim = min(indents) if indents else 0
    dedented = [ln[trim:] if ln else "" for ln in raw]

    if style.startswith(">"):
        paragraphs: list[str] = []
        buf: list[str] = []
        for ln in dedented:
            if ln == "":
                if buf:
                    paragraphs.append(" ".join(buf))
                    buf = []
            else:
                buf.append(ln.strip())
        if buf:
            paragraphs.append(" ".join(buf))
        return "\n".join(paragraphs).strip(), i
    return "\n".join(dedented).strip(), i


def _unquote_scalar(val: str) -> str:
    """Unquote a single- or double-quoted YAML scalar, rejecting unescaped interior quotes."""
    if val[0] == '"':
        if len(val) < 2 or not val.endswith('"'):
            raise ValueError(f"unterminated double-quoted scalar: {val!r}")
        inner = val[1:-1]
        out: list[str] = []
        i = 0
        while i < len(inner):
            ch = inner[i]
            if ch == "\\":
                if i + 1 >= len(inner):
                    raise ValueError(f"dangling escape in double-quoted scalar: {val!r}")
                nxt = inner[i + 1]
                out.append({"\\": "\\", '"': '"', "n": "\n", "t": "\t"}.get(nxt, "\\" + nxt))
                i += 2
            elif ch == '"':
                raise ValueError(f"unescaped interior quote in double-quoted scalar: {val!r}")
            else:
                out.append(ch)
                i += 1
        return "".join(out)
    if len(val) < 2 or not val.endswith("'"):
        raise ValueError(f"unterminated single-quoted scalar: {val!r}")
    inner = val[1:-1]
    out = []
    i = 0
    while i < len(inner):
        if inner[i] == "'":
            if i + 1 < len(inner) and inner[i + 1] == "'":
                out.append("'")
                i += 2
            else:
                raise ValueError(f"unescaped interior quote in single-quoted scalar: {val!r}")
        else:
            out.append(inner[i])
            i += 1
    return "".join(out)


def _strip_frontmatter(text: str) -> str:
    """Return document body after leading YAML frontmatter, if closed."""
    lines = text.splitlines()
    if not lines or lines[0].rstrip() != "---":
        return text
    close = next((idx for idx in range(1, len(lines)) if lines[idx].rstrip() == "---"), None)
    if close is None:
        return text
    return "\n".join(lines[close + 1 :])


def parse_skill_frontmatter(text: str) -> dict[str, str]:
    """Parse leading YAML frontmatter from a SKILL.md document."""
    lines = text.splitlines()
    if not lines or lines[0].rstrip() != "---":
        raise ValueError("missing leading '---' frontmatter delimiter")
    close = next((idx for idx in range(1, len(lines)) if lines[idx].rstrip() == "---"), None)
    if close is None:
        raise ValueError("unclosed frontmatter (missing closing '---')")

    data: dict[str, str] = {}
    i = 1
    while i < close:
        line = lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        m = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_-]*):(.*)", line)
        if not m:
            raise ValueError(f"malformed frontmatter line {i + 1}: {line!r}")
        key, rest = m.group(1), m.group(2)
        if rest and not rest[0].isspace():
            raise ValueError(f"missing space after ':' on line {i + 1}: {line!r}")
        if key in data:
            raise ValueError(f"duplicate frontmatter key {key!r}")
        val = rest.strip()
        if val in _BLOCK_SCALARS:
            parsed, i = _parse_block_scalar(lines[:close], i + 1, val)
            data[key] = parsed
        elif val.startswith(('"', "'")):
            data[key] = _unquote_scalar(val)
            i += 1
        else:
            data[key] = val
            i += 1

    for req in ("name", "description"):
        if req not in data:
            raise ValueError(f"missing required frontmatter field {req!r}")
        if not data[req].strip():
            raise ValueError(f"empty required frontmatter field {req!r}")
    return data


def _resolve_command_parser(tokens: list[str]) -> tuple[argparse.ArgumentParser | None, int, str]:
    """Walk argparse subparsers from `tokens[1:]` and return (parser, next_idx, label)."""
    parser = build_parser()
    idx = 1
    parts = ["pixelsmith"]
    while idx < len(tokens) and getattr(parser, "_subparsers", None):
        choices = parser._subparsers._group_actions[0].choices
        tok = tokens[idx]
        if tok in choices:
            parser = choices[tok]
            parts.append(tok)
            idx += 1
        elif tok.startswith("-") and tok != "-":
            # Let option validation check flags passed directly to this parser level.
            return parser, idx, " ".join(parts)
        else:
            return None, idx, " ".join(parts)
    return parser, idx, " ".join(parts)


def _split_shell_segments(tokens: list[str]) -> list[list[str]]:
    segments: list[list[str]] = []
    cur: list[str] = []
    for tok in tokens:
        if tok in _SHELL_SEPS:
            if cur:
                segments.append(cur)
                cur = []
        else:
            cur.append(tok)
    if cur:
        segments.append(cur)
    return segments


def _is_placeholder(tok: str) -> bool:
    return tok.startswith("<") and tok.endswith(">")


def _looks_like_option(tok: str) -> bool:
    return tok.startswith("-") and tok != "-" and not _NEG_NUM_RE.match(tok)


def _validate_invocation_tokens(tokens: list[str]) -> list[str]:
    """Check one tokenized `pixelsmith ...` command for unknown or missing required flags."""
    if not tokens or tokens[0] != "pixelsmith":
        return []
    parser, idx, label = _resolve_command_parser(tokens)
    if parser is None:
        return []
    args = tokens[idx:]
    if not args:
        return []

    valid_opts: set[str] = set()
    opt_nargs: dict[str, int | str | None] = {}
    required_groups: list[tuple[str, ...]] = []
    for action in parser._actions:
        if action.option_strings:
            opts = tuple(action.option_strings)
            valid_opts.update(opts)
            for opt in opts:
                opt_nargs[opt] = action.nargs
            if action.required:
                required_groups.append(opts)

    errors: list[str] = []
    seen_opts: set[str] = set()
    flag_count = 0
    has_positional = False

    i = 0
    after_double_dash = False
    while i < len(args):
        tok = args[i]
        if not after_double_dash and tok == "--":
            after_double_dash = True
            i += 1
            continue
        if after_double_dash or _is_placeholder(tok):
            has_positional = True
            i += 1
            continue
        if tok.startswith("-") and tok != "-":
            if tok.startswith("--"):
                opt_name, has_eq, _ = tok.partition("=")
            else:
                opt_name, has_eq = tok, False
            if _is_placeholder(opt_name) or "<" in opt_name or ">" in opt_name:
                i += 1
                continue
            flag_count += 1
            seen_opts.add(opt_name)
            if opt_name not in valid_opts:
                errors.append(f"{label}: unknown flag {opt_name}")
            elif not has_eq:
                nargs = opt_nargs.get(opt_name)
                if nargs is None:
                    nxt = args[i + 1] if i + 1 < len(args) else None
                    if nxt is not None and not _looks_like_option(nxt):
                        i += 1
                    elif nxt is not None or len(args) > 1:
                        errors.append(f"{label}: option {opt_name} missing value")
                elif isinstance(nargs, int) and nargs > 0:
                    consumed = 0
                    for k in range(1, nargs + 1):
                        nxt = args[i + k] if i + k < len(args) else None
                        if nxt is None or _looks_like_option(nxt):
                            if nxt is not None or len(args) > 1:
                                errors.append(f"{label}: option {opt_name} missing value")
                            break
                        consumed += 1
                    i += consumed
            i += 1
            continue
        has_positional = True
        i += 1

    # Skip required-option checks for help queries or abstract prose snippets
    # (only require them when there is a positional arg or at least two flags).
    if ("-h" not in seen_opts and "--help" not in seen_opts) and (has_positional or flag_count >= 2):
        for group in required_groups:
            if not any(opt in seen_opts for opt in group):
                errors.append(f"{label}: missing required option {'/'.join(group)}")
    return errors


def _validate_command_line(line: str) -> list[str]:
    cleaned = line.strip()
    if not cleaned or cleaned.startswith("#") or "pixelsmith" not in cleaned:
        return []
    if cleaned.startswith("$ "):
        cleaned = cleaned[2:].strip()
    try:
        lexer = shlex.shlex(cleaned, posix=True, punctuation_chars=";&|")
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return []
    errors: list[str] = []
    for seg in _split_shell_segments(tokens):
        if seg and seg[0] == "pixelsmith":
            errors.extend(_validate_invocation_tokens(seg))
    return errors


def validate_cli_flags_and_required(body: str) -> list[str]:
    """Validate pixelsmith commands, flags, and required options in fenced and inline code."""
    errors: list[str] = list(bad_commands(body))
    for block in _FENCED_RE.findall(body):
        joined = re.sub(r"\\[ \t]*\r?\n[ \t]*", " ", block)
        for line in joined.splitlines():
            errors.extend(_validate_command_line(line))
    without_fences = _FENCED_RE.sub("", body)
    for span in _INLINE_RE.findall(without_fences):
        errors.extend(_validate_command_line(span))
    return errors


def validate_cross_skill_links(text: str, skill_dir: Path, pixelsmith_dir: Path) -> list[str]:
    """Validate that any relative cross-skill link targets an existing file in skills/pixelsmith/."""
    candidates: list[str] = []
    for raw in _MD_LINK_RE.findall(text):
        target = raw.strip().split()[0].strip("<>")
        if target and target not in candidates:
            candidates.append(target)
    for span in _INLINE_RE.findall(text):
        for match in _BACKTICK_PATH_RE.findall(span):
            cleaned = match.rstrip(".,;:")
            if _SLASH_CMD_TOKEN_RE.match(cleaned):
                continue
            if cleaned and cleaned not in candidates:
                candidates.append(cleaned)

    pm_root = pixelsmith_dir.resolve()
    errors: list[str] = []
    for raw in candidates:
        lower = raw.lower()
        if lower.startswith(("http://", "https://", "mailto:")) or raw.startswith("#"):
            continue
        if lower.startswith("file:"):
            errors.append(f"file:// URL disallowed in cross-skill link: {raw}")
            continue
        if raw.startswith(("/", "\\")) or bool(re.match(r"^[A-Za-z]:", raw)):
            errors.append(f"absolute path or drive letter disallowed in cross-skill link: {raw}")
            continue
        has_dotdot = ".." in raw
        if "\\" in raw and (has_dotdot or "pixelsmith" in lower):
            errors.append(f"non-POSIX backslash in cross-skill link: {raw}")
            continue
        if not has_dotdot:
            continue

        target = raw.split("#", 1)[0]
        if not target:
            continue
        if not target.startswith("../pixelsmith/"):
            errors.append(f"disallowed relative link (must start with ../pixelsmith/): {raw}")
            continue

        rest = target[len("../pixelsmith/"):]
        if not rest or rest.startswith("/") or bool(re.match(r"^[A-Za-z]:", rest)):
            errors.append(f"invalid ../pixelsmith/ link: {raw}")
            continue

        resolved = (skill_dir / target).resolve()
        if not resolved.is_relative_to(pm_root):
            errors.append(f"cross-skill link escapes pixelsmith directory: {raw}")
            continue
        if not resolved.is_file():
            errors.append(f"missing cross-skill link target: {raw}")
    return errors


def validate_slash_skill_doc(
    skill_md: Path,
    expected_name: str,
    pixelsmith_dir: Path,
    *,
    max_lines: int = 65,
) -> list[str]:
    """Validate line cap, frontmatter, CLI usage, and cross-skill links for a ps-* SKILL.md."""
    text = skill_md.read_text(encoding="utf-8")
    errors: list[str] = []

    line_count = len(text.splitlines())
    if line_count > max_lines:
        errors.append(f"line count {line_count} exceeds max_lines {max_lines}")

    try:
        fm = parse_skill_frontmatter(text)
    except ValueError as exc:
        errors.append(f"frontmatter error: {exc}")
    else:
        name = fm["name"]
        if name != expected_name:
            errors.append(f"frontmatter name {name!r} does not match expected {expected_name!r}")
        if not re.fullmatch(r"ps-[a-z]+", name):
            errors.append(f"frontmatter name {name!r} must match ps-[a-z]+")
        if not fm["description"].strip():
            errors.append("frontmatter description must be non-empty")

    body = _strip_frontmatter(text)
    errors.extend(validate_cli_flags_and_required(body))
    errors.extend(validate_cross_skill_links(body, skill_md.parent, pixelsmith_dir))
    return errors


# ---------------------------------------------------------------------------
# Unit tests for the validators
# ---------------------------------------------------------------------------


def test_validator_frontmatter_positive_and_negative():
    plain = "---\nname: ps-prepare\ndescription: Prepare a sprite brief\n---\n# Body\n"
    assert parse_skill_frontmatter(plain) == {
        "name": "ps-prepare",
        "description": "Prepare a sprite brief",
    }

    single = "---\nname: 'ps-draft'\ndescription: 'Draft ''key'' frames'\n---\n"
    assert parse_skill_frontmatter(single) == {
        "name": "ps-draft",
        "description": "Draft 'key' frames",
    }

    double = '---\nname: "ps-build"\ndescription: "Build \\"final\\" scene"\n---\n'
    assert parse_skill_frontmatter(double) == {
        "name": "ps-build",
        "description": 'Build "final" scene',
    }

    folded = "---\nname: ps-vfx\ndescription: >-\n  Build VFX layers\n  and verify frames.\n---\n"
    assert parse_skill_frontmatter(folded) == {
        "name": "ps-vfx",
        "description": "Build VFX layers and verify frames.",
    }

    literal = "---\nname: ps-review\ndescription: |\n  Line one.\n  Line two.\n---\n"
    assert parse_skill_frontmatter(literal) == {
        "name": "ps-review",
        "description": "Line one.\nLine two.",
    }

    bad_cases = [
        "name: ps-prepare\ndescription: missing opening\n---\n",
        "---\nname: ps-prepare\ndescription: unclosed\n",
        "---\ndescription: no name field\n---\n",
        "---\nname: ps-prepare\n---\n",
        "---\nname: ps-prepare\ndescription: ''\n---\n",
        "---\nname: ps-prepare\ndescription: >-\n  \n  \n---\n",
        "---\nname: ps-prepare\nnot-a-kv-line\ndescription: ok\n---\n",
        "---\nname: ps-prepare\ndescription: first\ndescription: second\n---\n",
        '---\nname: ps-prepare\ndescription: "foo"bar"\n---\n',
        "---\nname: ps-prepare\ndescription: 'foo'bar'\n---\n",
    ]
    for raw in bad_cases:
        with pytest.raises(ValueError):
            parse_skill_frontmatter(raw)


def test_validator_line_cap(tmp_path: Path):
    pm_dir = tmp_path / "pixelsmith"
    pm_dir.mkdir()
    skill_dir = tmp_path / "ps-sample"
    skill_dir.mkdir()
    skill_md = skill_dir / "SKILL.md"

    header = "---\nname: ps-sample\ndescription: Sample skill\n---\n"
    ok_lines = header + "\n".join(f"line {i}" for i in range(61)) + "\n"
    assert len(ok_lines.splitlines()) == 65
    skill_md.write_text(ok_lines, encoding="utf-8")
    assert validate_slash_skill_doc(skill_md, "ps-sample", pm_dir) == []

    too_long = header + "\n".join(f"line {i}" for i in range(62)) + "\n"
    assert len(too_long.splitlines()) == 66
    skill_md.write_text(too_long, encoding="utf-8")
    errs = validate_slash_skill_doc(skill_md, "ps-sample", pm_dir)
    assert any("line count 66" in e for e in errs), errs


def test_validator_cli_commands_flags_and_required():
    valid_doc = """
Use `pixelsmith anim beat-strip` or `pixelsmith anim beat-strip --scale` in prose.

```bash
pixelsmith scene build scene.json -o out --qa
pixelsmith anim beat-strip SPEC --output=out/strip.png --scale=3 --max-frames=12
pixelsmith anim beat-strip SPEC -o out/strip.png --scale 3 --max-frames 12
pixelsmith rig draft rig.json \\
  --action attack \\
  --out anims/attack \\
  --backend auto \\
  --normal-maps
pixelsmith scene build --help
pixelsmith anim --help
pixelsmith scene build scene.json -o out;pixelsmith anim beat-strip SPEC -o s.png
pixelsmith scene build scene.json -o out&&pixelsmith anim beat-strip SPEC -o s.png
pixelsmith scene build scene.json -o out|pixelsmith anim beat-strip SPEC -o s.png
```
"""
    assert validate_cli_flags_and_required(valid_doc) == []

    assert any("frobnicate" in e for e in validate_cli_flags_and_required("`pixelsmith frobnicate x`"))
    assert any("anim wobble" in e for e in validate_cli_flags_and_required("`pixelsmith anim wobble spec.json`"))
    assert any(
        "--bogus-flag" in e
        for e in validate_cli_flags_and_required("`pixelsmith anim beat-strip spec.json --bogus-flag`")
    )
    assert any(
        "missing required option" in e and "-o/--out" in e
        for e in validate_cli_flags_and_required("`pixelsmith scene build scene.json --qa`")
    )
    missing_val_errs = validate_cli_flags_and_required("`pixelsmith scene build scene.json --out --qa`")
    assert any("option --out missing value" in e for e in missing_val_errs), missing_val_errs
    assert any("missing required option" in e or "option --out missing value" in e for e in missing_val_errs)

    bogus_after_o = validate_cli_flags_and_required("`pixelsmith scene build scene.json -o --bogus-after-o`")
    assert any("option -o missing value" in e for e in bogus_after_o), bogus_after_o
    assert any("unknown flag --bogus-after-o" in e for e in bogus_after_o), bogus_after_o

    assert any(
        "unknown flag --bogus" in e
        for e in validate_cli_flags_and_required("`pixelsmith --bogus`")
    )
    assert any(
        "unknown flag --bogus" in e
        for e in validate_cli_flags_and_required("`pixelsmith anim --bogus`")
    )

    chained_bad = "`pixelsmith scene build scene.json -o out;pixelsmith anim beat-strip spec.json --bad-semi`"
    assert any("--bad-semi" in e for e in validate_cli_flags_and_required(chained_bad))
    chained_and_bad = "`pixelsmith scene build scene.json -o out&&pixelsmith anim beat-strip spec.json --bad-and`"
    assert any("--bad-and" in e for e in validate_cli_flags_and_required(chained_and_bad))
    chained_pipe_bad = "`pixelsmith scene build scene.json -o out|pixelsmith anim beat-strip spec.json --bad-pipe`"
    assert any("--bad-pipe" in e for e in validate_cli_flags_and_required(chained_pipe_bad))

    multiline_bad = """
```bash
pixelsmith anim beat-strip spec.json -o out.png \\   
  --bad-multiline-flag
```
"""
    assert any("--bad-multiline-flag" in e for e in validate_cli_flags_and_required(multiline_bad))


def test_validator_cross_skill_links(tmp_path: Path):
    pm_dir = tmp_path / "pixelsmith"
    (pm_dir / "references").mkdir(parents=True)
    (pm_dir / "SKILL.md").write_text("# Pixelsmith\n", encoding="utf-8")
    (pm_dir / "references" / "brief.md").write_text("# Brief\n", encoding="utf-8")
    skill_dir = tmp_path / "ps-sample"
    skill_dir.mkdir()

    ok_text = (
        "Read [core](../pixelsmith/SKILL.md) and "
        "[brief](../pixelsmith/references/brief.md#top), or "
        "`../pixelsmith/SKILL.md`. External [site](https://example.com) and [sec](#local). "
        "Run `/ps-prepare` or `/ps-vfx`; ignore `makefile:all` and `profile:name`."
    )
    assert validate_cross_skill_links(ok_text, skill_dir, pm_dir) == []

    # Also verify against the real skills/pixelsmith directory using a virtual sibling path.
    real_pm = ROOT / "skills" / "pixelsmith"
    virtual_sibling = ROOT / "skills" / "ps-prepare"
    assert validate_cross_skill_links(
        "See [core](../pixelsmith/SKILL.md) and [brief](../pixelsmith/references/brief.md).",
        virtual_sibling,
        real_pm,
    ) == []

    assert any(
        "missing cross-skill link target" in e
        for e in validate_cross_skill_links("See [x](../pixelsmith/references/missing.md).", skill_dir, pm_dir)
    )
    assert any(
        "disallowed relative link" in e
        for e in validate_cross_skill_links("See [r](../../README.md).", skill_dir, pm_dir)
    )
    assert any(
        "disallowed relative link" in e
        for e in validate_cross_skill_links("See [o](../other/SKILL.md).", skill_dir, pm_dir)
    )
    assert any(
        "backslash" in e
        for e in validate_cross_skill_links(r"See [b](..\pixelsmith\SKILL.md).", skill_dir, pm_dir)
    )
    assert any(
        "absolute path" in e
        for e in validate_cross_skill_links("See [a](C:/skills/pixelsmith/SKILL.md).", skill_dir, pm_dir)
    )
    assert any(
        "absolute path" in e
        for e in validate_cross_skill_links("See [u](/etc/passwd).", skill_dir, pm_dir)
    )
    assert any(
        "absolute path" in e
        for e in validate_cross_skill_links(r"See `C:\skills\pixelsmith\SKILL.md`.", skill_dir, pm_dir)
    )
    assert any(
        "absolute path" in e
        for e in validate_cross_skill_links("See `/etc/passwd`.", skill_dir, pm_dir)
    )
    assert any(
        "file:// URL disallowed" in e
        for e in validate_cross_skill_links("See [f](file:///etc/passwd).", skill_dir, pm_dir)
    )
    assert any(
        "file:// URL disallowed" in e
        for e in validate_cross_skill_links("See `file:///tmp/secret.txt`.", skill_dir, pm_dir)
    )
    assert any(
        "file:// URL disallowed" in e
        for e in validate_cross_skill_links("See `FILE:///tmp/a`.", skill_dir, pm_dir)
    )
    assert any(
        "absolute path" in e
        for e in validate_cross_skill_links("See `//etc/passwd`.", skill_dir, pm_dir)
    )
    assert any(
        "absolute path" in e
        for e in validate_cross_skill_links(r"See `\\server\share\file.md`.", skill_dir, pm_dir)
    )
    assert any(
        "absolute path" in e
        for e in validate_cross_skill_links("See `/ps-prepare/../../x`.", skill_dir, pm_dir)
    )
    assert any(
        "escapes pixelsmith directory" in e
        for e in validate_cross_skill_links("See [e](../pixelsmith/../ps-sample/SKILL.md).", skill_dir, pm_dir)
    )


def test_validator_cross_skill_links_rejects_escaping_symlink(tmp_path: Path, monkeypatch):
    outside = tmp_path / "outside.md"
    outside.write_text("# Outside\n", encoding="utf-8")
    pm_dir = tmp_path / "pixelsmith"
    pm_dir.mkdir()
    skill_dir = tmp_path / "ps-sample"
    skill_dir.mkdir()
    link = pm_dir / "escape.md"
    try:
        link.symlink_to(outside)
    except OSError:
        link.write_text("# Placeholder\n", encoding="utf-8")
        orig = Path.resolve
        monkeypatch.setattr(
            Path,
            "resolve",
            lambda self, strict=False: outside if self == (skill_dir / "../pixelsmith/escape.md") else orig(self, strict=strict),
        )
    errs = validate_cross_skill_links("See [s](../pixelsmith/escape.md).", skill_dir, pm_dir)
    assert any("escapes pixelsmith directory" in e for e in errs), errs


def test_validator_slash_skill_doc_end_to_end(tmp_path: Path):
    pm_dir = tmp_path / "pixelsmith"
    (pm_dir / "references").mkdir(parents=True)
    (pm_dir / "SKILL.md").write_text("# Core\n", encoding="utf-8")
    (pm_dir / "references" / "brief.md").write_text("# Brief\n", encoding="utf-8")
    skill_dir = tmp_path / "ps-sample"
    skill_dir.mkdir()
    skill_md = skill_dir / "SKILL.md"

    good = (
        "---\n"
        "name: ps-sample\n"
        "description: >-\n"
        "  Valid sample slash command skill.\n"
        "---\n\n"
        "Read [core](../pixelsmith/SKILL.md) and [brief](../pixelsmith/references/brief.md).\n\n"
        "```bash\n"
        "pixelsmith scene build scene.json -o out --qa\n"
        "```\n"
    )
    skill_md.write_text(good, encoding="utf-8")
    assert validate_slash_skill_doc(skill_md, "ps-sample", pm_dir) == []

    bad = (
        "---\n"
        "name: ps-wrong\n"
        "description: Bad sample.\n"
        "---\n"
        "Read [missing](../pixelsmith/references/nope.md).\n"
        "`pixelsmith anim beat-strip spec.json --bogus-flag`\n"
        + "\n".join(f"filler {i}" for i in range(60))
        + "\n"
    )
    assert len(bad.splitlines()) == 66
    skill_md.write_text(bad, encoding="utf-8")
    errs = validate_slash_skill_doc(skill_md, "ps-sample", pm_dir)
    assert any("line count 66" in e for e in errs), errs
    assert any("does not match expected 'ps-sample'" in e for e in errs), errs
    assert any("--bogus-flag" in e for e in errs), errs
    assert any("missing cross-skill link target" in e for e in errs), errs

    # Frontmatter name must match ps-[a-z]+ even when expected_name matches it.
    bad_name = "---\nname: ps-bad_1\ndescription: Invalid name format.\n---\n"
    skill_md.write_text(bad_name, encoding="utf-8")
    name_errs = validate_slash_skill_doc(skill_md, "ps-bad_1", pm_dir)
    assert any("must match ps-[a-z]+" in e for e in name_errs), name_errs

    # Frontmatter text must not trigger CLI/link validators.
    fm_with_examples = (
        "---\n"
        "name: ps-sample\n"
        "description: Mention `pixelsmith frobnicate x` and `/etc/passwd` safely.\n"
        "---\n"
        "Read [core](../pixelsmith/SKILL.md).\n"
    )
    skill_md.write_text(fm_with_examples, encoding="utf-8")
    assert validate_slash_skill_doc(skill_md, "ps-sample", pm_dir) == []
