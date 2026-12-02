"""Assemble MEGA-PROMPT.md from the separate prompt files so they cannot drift apart.

    python prompts/build_mega.py
"""
from pathlib import Path

HERE = Path(__file__).resolve().parent

HEADER = """# MEGA PROMPT: plan, assess, then implement (pixelsmith)

You will work in **three gated phases**. The gates are not suggestions.

## Operating contract

1. Do the phases in order: **PART 1 (context) -> PART 2 (plan) -> PART 3 (assess) -> STOP for the human -> PART 4 (implement)**.
2. Phases 2 and 3 change **no code**. They write only files under `docs/plans/`.
3. After each phase print its exact completion line. Do not start the next phase in the same message.
4. **Never start implementation** until the human has replied with the exact text `APPROVED: docs/plans/PLAN-<topic>.md` *after* seeing the assessment.
5. Everything must be grounded in commands you actually ran. If you did not run it, say it is an estimate.
6. Self-review is weaker than independent review. In PART 3, re-read the plan and repo from disk (not from memory), argue the **opposite** side first, and recommend that
   the human re-run PART 3 in a fresh session if the stakes are high.

---

# PART 1: CONTEXT
"""


def body(name: str) -> str:
    text = (HERE / name).read_text(encoding="utf-8").rstrip() + "\n"
    # demote the part's own top-level title so the PART markers stay the top level
    lines = text.splitlines()
    if lines and lines[0].startswith("# "):
        lines = lines[1:]
        while lines and not lines[0].strip():
            lines = lines[1:]
    return "\n".join(lines) + "\n"


def build() -> str:
    parts = [
        HEADER,
        body("context.md"),
        "\n---\n\n# PART 2: PLAN (Phase 1, no code changes)\n\n",
        body("1-plan.md"),
        "\n---\n\n# PART 3: ASSESS THE PLAN (Phase 2, no code changes)\n\n",
        body("2-assess-plan.md"),
        "\n---\n\n# GATE: STOP HERE\n\nPrint the Phase 2 completion line and **wait**. Do not continue until the human replies with the approval text.\n",
        "\n---\n\n# PART 4: IMPLEMENT (Phase 3, only after approval)\n\n",
        body("3-implement.md"),
    ]
    return "".join(parts)


def main() -> None:
    (HERE / "MEGA-PROMPT.md").write_text(build(), encoding="utf-8")
    print("wrote prompts/MEGA-PROMPT.md")


if __name__ == "__main__":
    main()
