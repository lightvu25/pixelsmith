# Prompts for working on pixelsmith with an AI agent

A three-phase workflow: **plan, assess the plan, then implement**. The point of the middle phase is to catch a bad plan before it becomes bad code.

| File | Phase | What the agent does | Changes code? |
|---|---|---|---|
| `context.md` | shared | Project state, constraints, lessons learned, known gaps | no |
| `1-plan.md` | 1 | Reads the repo, runs baselines, tries to break current behavior, writes `docs/plans/PLAN-<topic>.md` | **no** |
| `2-assess-plan.md` | 2 | Hostile review: verifies the plan's claims against the repo, scores it, red-teams it, gives a verdict | **no** |
| `3-implement.md` | 3 | Test-first implementation, one task at a time, progress log, final report | yes, only after approval |
| `new-repo-style-consistency.md` | alt. 1 | Go/no-go decision and plan for the separate style-consistency repo | **no** |
| `MEGA-PROMPT.md` | all | Everything above in one file, with gates | gated |

## Recommended way to run it (three sessions)

1. **Session A, planning.** Open the repo in your agent (for example Claude Code), paste `context.md` and then `1-plan.md`. Read the plan it saves.
2. **Session B, assessment.** Start a **fresh session** (new context; a different model is even better). Paste `context.md` and `2-assess-plan.md`. A reviewer who did not write
   the plan finds much more than the author does.
   - `REVISE`: give the assessment to Session A's agent, have it revise, then re-assess in a fresh session. At most two rounds, then decide yourself.
   - `REJECT`: stop.
   - `APPROVE` or `APPROVE WITH CONDITIONS`: continue.
3. **You approve.** Read the plan and the assessment. If you agree, reply to the agent with exactly: `APPROVED: docs/plans/PLAN-<topic>.md`
4. **Session C, implementation.** Paste `context.md` and `3-implement.md`, then your approval message. Review the final report (`docs/plans/REPORT-<topic>.md`) before merging.

## One-session variant

`MEGA-PROMPT.md` chains all phases with hard stops. It is convenient, but the self-review in Phase 2 is weaker because the same context wrote the plan.
Use the three-session flow for anything important.

## Tips

- Give the agent time to **run commands**; both the plan and the assessment must be grounded in real output.
- You are the judge of *motion quality*. The agent usually cannot watch a GIF. Open the generated GIFs yourself and tell the agent what you see.
- If a phase wanders (adds features not in the plan), say: "Back to the plan. Log the deviation or stop."
- For the separate style-consistency repo, start with `new-repo-style-consistency.md`, in a new empty repository.

`MEGA-PROMPT.md` is generated: edit the parts, then run `python prompts/build_mega.py`. A test fails if it is out of date.
