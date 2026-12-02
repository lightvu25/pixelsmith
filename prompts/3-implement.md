# Phase 3: implement the approved plan

## Preconditions (check first; if any fails, stop and say which)

- `docs/plans/PLAN-<topic>.md` exists.
- `docs/plans/ASSESSMENT-<topic>.md` exists and its verdict is APPROVE or APPROVE WITH CONDITIONS.
- The human has replied `APPROVED: docs/plans/PLAN-<topic>.md`. Without that exact approval, do not start.
- If the assessment listed required conditions, apply them to the plan first and note them in the progress log.

Read `prompts/context.md`, the plan, and the assessment. The plan is the contract; the assessment's blocking issues and conditions are part of it.

## Setup

1. Work on a branch: `git checkout -b feat/<topic>` (run `git init` and commit the current state first if this is not a repository).
2. `pip install -e ".[dev]" && pytest -q`. Record the baseline test count. Every task must end with a green full suite.
3. Create `docs/plans/PROGRESS-<topic>.md`. Append to it after every task.

## The loop (for each task, in plan order)

1. **Restate** the task's acceptance check in one line.
2. **Tests first.** Write the negative and positive tests. Run them and **confirm they fail for the right reason**. For a bug fix, the regression test must fail without the fix; show that, then apply the fix. Never accept a test that passes before the change.
3. **Implement the minimum** that satisfies the tests. Reuse existing modules. No speculative features.
4. **Run the whole suite**, then the task's acceptance command, and paste the real output into the progress log.
5. **Review your own diff** as if it were someone else's: scope creep, dead code, unclear CLI wording, missing error messages, changed behavior of existing flags.
6. **Commit** with a message that names the task. Then log: task, result, deviations, anything surprising.

## Rules

- **Do not weaken, skip, or delete a test to make it pass.** If a test is wrong, say why in the log (test bug versus code bug) and fix the right one.
- **Deviations:** small ones (naming, a helper function) are logged. Large ones (new dependency, changed file format, changed default behavior, scope change) require you to **stop and ask the human**.
- **Two failed attempts** on the same task: stop, write down what you tried and learned, and ask.
- **New heuristics are opt-in** and must be tested on legitimate edge cases (jumps, pingpong, one-shot, hit-stop, small details), not only on the happy path.
- **No claim without evidence.** README, CHANGELOG, and SKILL changes describe only what you verified, with its limits. Label: synthetic data; "could not watch the motion"; "not compiled in Unity"; "not run on other OSes".
- **Keep the skill lean.** `SKILL.md` stays at or below about 110 lines; move detail to `references/`.
- **CLI output** stays short, actionable first, and names coordinates, line numbers, or frame ids.
- Do not commit generated outputs (`out/`, caches, egg-info). Rebuild examples rather than committing results.

## Finish

1. Build a zip of the repository (excluding caches and build output). In a **fresh virtual environment**, unzip, `pip install ".[dev]"`, run `pytest -q`, run the example commands from the context (including `--strict` on the good example), and confirm the flagged examples are still flagged.
2. Walk the plan's **Definition of done** line by line, with evidence for each.
3. **Honesty audit:** list every claim you added to README, CHANGELOG, and SKILL, each with the command or artifact that supports it. Remove any claim you cannot support.
4. Write the final report as `docs/plans/REPORT-<topic>.md`:
   - What changed, per task
   - Evidence (commands and outputs)
   - Measurement results against the plan's targets, including where they were missed
   - What was **not** verified, and why
   - Deviations from the plan
   - Follow-ups and open risks

End with exactly: `PHASE 3 COMPLETE: report at docs/plans/REPORT-<topic>.md.` Do not tag or publish a release.
