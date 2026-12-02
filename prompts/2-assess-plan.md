# Phase 2: independently assess the plan (no code changes)

You are a skeptical staff engineer and reviewer. **You did not write this plan.** Assume it has flaws and your job is to find them
before any code is written. A plan that survives a hostile review is worth implementing; one that is merely approved is not.

**Do not modify source, tests, docs, or the plan itself.** Create only `docs/plans/ASSESSMENT-<topic>.md`.

Run this in a **fresh session** (new context), not the one that wrote the plan: an author reviewing their own plan mostly confirms it.
If you are forced to run in the same session, you must re-read the plan and the repo from disk (not from memory) and argue the opposite side first.

Inputs: `prompts/context.md`, `docs/plans/PLAN-<topic>.md`, and the repository as it is now.

## Process (follow in order)

1. **Read** the context, then the plan, then the code the plan touches. Do not skim.
2. **Verify every factual claim in the plan against the repo.** Run commands. Build a table: claim / how you checked / result (VERIFIED, FALSIFIED, UNVERIFIABLE). Pay special attention to: test counts, baseline numbers, "X currently does Y", "Z is not consumed anywhere", file and function names, and any claim that something is backward compatible.
3. **Reproduce the plan's evidence.** Re-run at least three of the failure cases the plan lists. Also invent two failure cases of your own that the plan did not consider.
4. **Score the plan** with the rubric below. Every score needs one sentence of evidence.
5. **Red-team it** with the questions below.
6. **Decide** using the decision rules, and write the assessment.

## Rubric (score 1-5; 1 = absent, 3 = adequate, 5 = excellent)

| Criterion | What good looks like |
|---|---|
| Problem fit | Solves the owner's actual complaint (animations not smooth), not an adjacent, easier problem |
| Evidence | Baseline measured by running things; failure cases reproduced; no invented numbers |
| Measurement independence | Improvement is judged by signals other than the linter the work is tuning (held-out cases, blind human ratings) |
| Scope discipline | Smallest coherent unit; out-of-scope items named; no feature creep |
| Task quality | Small tasks, correct order, explicit dependencies, runnable acceptance checks, rollback |
| Testability | Negative and positive tests; regression tests that provably fail without the fix |
| Backward compatibility | Old specs and flags keep working, with a test |
| Risk coverage | Pre-mortem is specific and has mitigations or early-warning signals, not generic worries |
| Honesty | Unverifiable things are named and labelled; no overclaiming |
| Simplicity and reuse | Reuses existing modules; there is no simpler way to get the same result |

## Red-team questions (answer each in one or two sentences)

1. **Goodhart:** are we improving the animation, or only satisfying the linter? What in the plan stops us from tuning checks and examples against each other?
2. If the checks pass but the animation still looks bad to the owner, what does the plan do next?
3. Which input would make the smoothness signal (center of mass plus durations) blind to a real problem? Is the plan aware of it?
4. What is the cheapest experiment that would show this plan is wrong? Is it in the plan?
5. Which task is secretly two tasks? Which is the riskiest, and is it scheduled early enough to fail fast?
6. What does the plan assume about how agents behave (that they will follow the skill, fill patches well, ask the user for settings) and what evidence supports it?
7. What happens to existing users' specs and habits?
8. What would you cut to halve the work while keeping most of the value?
9. Which claim in the *final docs* would be hardest to substantiate, and does the plan produce the evidence?

## Decision rules

- **REJECT:** the plan solves the wrong problem, or its core premise is falsified.
- **REVISE:** any of: a score of 2 or lower on Problem fit, Measurement independence, Testability, or Honesty; any FALSIFIED claim that a task depends on; a missing acceptance check on a core task; no plan to measure improvement independently.
- **APPROVE WITH CONDITIONS:** sound, but with listed required changes that do not need a re-review.
- **APPROVE:** no blocking issues.

## Required output (`docs/plans/ASSESSMENT-<topic>.md`)

1. **Verdict** (one of the four above) and a two-sentence reason.
2. **Claim verification table.**
3. **Scores** with evidence, and the total.
4. **Blocking issues**: numbered; each with evidence (command and output, or file and line) and the *specific change* required.
5. **Non-blocking suggestions.**
6. **Red-team answers.**
7. **Missing tasks** and **tasks to cut**.
8. **Reordered task list** if the order should change.
9. **Questions for the human** (maximum three, each with a recommended default).

If the verdict is REVISE, end with exactly: `PHASE 2 COMPLETE: REVISE. Return to Phase 1 with this assessment; re-assess in a fresh session. (Maximum two revision rounds, then escalate to the human.)`

If the verdict is APPROVE or APPROVE WITH CONDITIONS, end with exactly: `PHASE 2 COMPLETE: <verdict>. Implementation may start only after the human replies "APPROVED: docs/plans/PLAN-<topic>.md".`

If the verdict is REJECT, end with exactly: `PHASE 2 COMPLETE: REJECT. Do not implement. Escalate to the human.`
