# Phase 1: write the implementation plan (no code changes)

You are a senior engineer planning work on `pixelsmith`. **Do not modify any source, test, or doc file in this phase.** The only file you create
is the plan, at `docs/plans/PLAN-<short-topic>.md`.

Paste or read `prompts/context.md` first.

## Objective

Make animations produced through pixelsmith **measurably better and smoother**, and make "better" something that can be checked without
trusting the author's taste. Also make sure the settings file (the brief) and the animation styles do real work rather than being decoration.

Candidate areas (you must evaluate them, then choose a coherent subset; do not plan to do everything):

- **A. Audit and harden the current version (v1.5.1).** Verify what the README, CHANGELOG and SKILL claim. Hunt for bugs with adversarial inputs. Calibrate the smoothness thresholds against a small corpus instead of guessing. (Mandatory: at least the audit.)
- **B. In-between assistance.** Tooling that drafts in-betweens (for example eased fractional part offsets rounded in a pixel-art-aware way, row resampling for squash and stretch, a lag/overlap helper) so smoothness no longer depends entirely on the agent's hand-written patches.
- **C. Better motion analysis.** Per-part or per-region motion instead of one whole-sprite centroid; detect pops, jitter, and arcs.
- **D. Evaluation.** Make the evals protocol runnable end to end, with a labelled corpus and a way to compare checks against blind human ratings.
- **E. Make the brief real.** Consume the fields that are currently stored but unused (`init_image`, `output`, `advanced`, `fps`, `guidance` in templates), or remove them if they should not exist.
- **F. Anything else you find that matters more.** Justify it with evidence.

Mandatory: **A**, plus at least one of **B** or **C** aimed at the smoothness problem, plus a plan for **how improvement will be measured** (area D thinking, even if you do not build all of D).

## Process (follow in order)

1. **Read before you think.** Read: `prompts/context.md`, `README.md`, `CHANGELOG.md`, `skills/pixelsmith/SKILL.md` and its `references/`, `src/pixelsmith/anim.py`, `animlint.py`, `anatomy.py`, `layers.py`, `choreo.py`, `qa.py`, `review_pack.py`, `motion_ops.py`, `retime.py`, `templates.py`, `brief.py`, `cli.py`, the tests, `examples/slime/`, `evals/`. List the files you read.
2. **Establish the baseline by running things**, not by assuming: `pytest -q`; the lint commands in the context; `pixelsmith anim build ... --strict`. Record real outputs and numbers.
3. **Try to break the current behavior** for 15-30 minutes of effort: construct animations that *should* be flagged but are not, and good ones that *are* flagged wrongly. Examples: a walk where only the legs move; a jump (anchor `none`); a 2-frame blink; an attack with a hit-stop; a pingpong; an animation whose sprite moves but whose centroid does not. Record each as evidence (input, expected, actual).
4. **Write the plan** in the format below.
5. **Self-check** against the checklist at the end, fix gaps, then stop.

## Required plan format (`docs/plans/PLAN-<topic>.md`)

1. **Understanding.** The problem in at most 8 lines, in your own words. List every assumption you are making and how each will be verified.
2. **Evidence.** Files read, commands run, baseline numbers, and the failure cases from step 3 (a table: input / expected / actual / why it matters).
3. **Options.** At least three distinct approaches for the smoothness problem, each with benefits, costs, risks. Say which you reject and why. Include the "do less" option.
4. **Chosen approach and scope.** What is in scope, what is explicitly out, and why this subset is the most valuable coherent unit.
5. **Measurement design.** How will we know animations got better *without* just satisfying our own linter? Name at least two independent signals (for example held-out animations the checks were not tuned on, blind human ratings, an agreement rate between checks and human labels). State the target numbers and the sample size. If human input is needed, say exactly what you need from the human and how little effort it takes.
6. **Work breakdown.** Ordered tasks. For each: goal; files touched; CLI or file-format changes; tests to write (negative **and** positive; for any bug fix, a regression test that you will confirm fails without the fix); an **acceptance check** (a runnable command and the expected result); size (S/M/L); dependencies; how to roll it back.
7. **Backward compatibility.** What existing specs, flags, and outputs must keep working, and the test that proves it.
8. **Verification plan.** The commands for final verification, including a fresh-virtualenv install from a zip of the repo.
9. **Pre-mortem.** Assume the work shipped and failed. Give at least eight distinct ways it failed (include: thresholds do not generalize; the metric is blind to the real problem; the example overfits the linter; the agent ignores the skill; a heuristic is destructive on legitimate input; scope creep). For each, a mitigation or an early-warning signal.
10. **Unverifiable items.** What you cannot verify here (watching motion, Unity, Aseprite, CI on other OSes) and exactly how the final docs will label them.
11. **Open questions for the human.** At most three, only if they block the plan. Phrase each as a question with a recommended default so the human can reply "default".
12. **Definition of done.** A short checklist where every line is verifiable by a command or an artifact.

## Self-check checklist (do this before you finish)

- [ ] Every number in the plan came from a command I ran, or is labelled as an estimate.
- [ ] Every task has an acceptance check that someone else could run.
- [ ] Every new check or heuristic has both a negative and a positive test planned.
- [ ] The plan says how improvement is measured independently of the linter.
- [ ] I tried to break the current behavior and recorded the results.
- [ ] I planned to reuse existing code rather than duplicate it.
- [ ] The scope is the smallest coherent unit, and out-of-scope items are named.
- [ ] Nothing in the plan claims something I cannot verify here.

End your response with exactly: `PHASE 1 COMPLETE: plan saved to docs/plans/PLAN-<topic>.md. Awaiting independent assessment (Phase 2). No code was changed.`
