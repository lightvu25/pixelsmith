# Assessment: PLAN-smoothness-and-brief

Reviewer scope: I did not write the plan. I verified its claims against a copy of the repo at v0.2.0 (same baseline as the plan: 185 tests, same line numbers). I did **not** run on Windows, and I did not reproduce C1, C9, C10 or C12 (reasons in the table).

## 1. Verdict

**APPROVE WITH CONDITIONS.** The plan is unusually well grounded: it found a real Windows bug, its evidence reproduces, and it freezes a held-out set before tuning. But five issues (two are internal contradictions) must be fixed in the plan before implementation, because they change what gets built and what the results will mean.

If conditions 1 and 2 cannot be resolved by editing the plan (not by improvising in code), treat this as REVISE.

## 2. Claim verification

| Claim | How I checked | Result |
|---|---|---|
| 185 tests (184 pass, 1 fail on Windows) | Suite size in my copy | VERIFIED (185); Windows failure UNVERIFIABLE here |
| `templates.py:191` calls `os.path.relpath` and fails across drives | Read line; `ntpath.relpath("D:\\..","C:\\..")` | VERIFIED: line 191, same error text |
| `tests/test_anim.py:14` uses `.split("/")[-1]` | Read line | VERIFIED |
| C5: `--keys-only` lints key poses under smooth rules | Linted `keys_only(idle)` | VERIFIED: `no-ease, redraw-suspected, too-few-frames` |
| C6: snappy `walk`/`run` scaffold uniform durations | Scaffolded both | VERIFIED: 6 frames, all equal |
| C8: `hurt --style smooth` scaffolds 5 frames (< 6) | Scaffolded | VERIFIED |
| C13: 2-frame blink fails `limited` | Built one | VERIFIED: `too-few-frames` |
| C7: rigid `shift` jump trips `redraw-suspected` | Built a slime jump, `anchor none` | VERIFIED |
| C2: symmetric squash/stretch gives no reversals | Built centered pulse | VERIFIED: `reversals == []` |
| C3: internal (eye) motion gives no reversals | Eye pixel moving in a body | VERIFIED: `reversals == []` |
| C4: pingpong skips endpoints; GIF not expanded | 4-frame pingpong | VERIFIED: `reversals == []`, GIF has 4 frames |
| 1-frame build lists a nonexistent diff file | Built one | VERIFIED |
| `idle` reversals `[2,4]`, `idle_choppy` `[1,3]`, `SKILL.md` 69 lines | Ran / counted | VERIFIED |
| README overstates `make_dirty.py` ("opaque background") | Read output alpha | VERIFIED: output is transparent; only the demo composites it on white |
| `animation.fps` and `advanced.*` are unused; no `--no-remove-bg` | grep `src/` | VERIFIED |
| `lint_png_frames` has no style and hardcodes 100 ms | Read signature (C12 cause) | VERIFIED (the symptom itself not re-run) |
| C1 (limb pops), C9 (detached head), C10 (lunge 62.9%) | Not reproduced; consistent with the centroid-only design | UNVERIFIED |

No claim was falsified.

## 3. Scores (1-5)

| Criterion | Score | Evidence |
|---|---|---|
| Problem fit | 4 | Targets real smoothness blind spots. All effort is detection and timing; agents still hand-write in-betweens (acknowledged, out of scope) |
| Evidence | 5 | New-OS baseline, 14 probes, 12 of them reproduced by me |
| Measurement independence | 3 | Only Signal 2 is independent, and it is pending and single-rater (see B5) |
| Scope discipline | 3 | Tasks 5 and 6 are labelled S but bundle about 6 and 8 changes |
| Task quality | 4 | Runnable acceptance checks, rollback, risky task early |
| Testability | 4 | Negative and positive tests everywhere; gaps listed below |
| Backward compatibility | 3 | `detached-part` is default-on (B2); styled pingpong specs gain warnings |
| Risk coverage | 4 | Specific pre-mortem; misses B1, B3, B4 |
| Honesty | 4 | Strong unverifiable table; Signal 3 mislabeled as independent |
| Simplicity and reuse | 3 | Good reuse, but three interacting new heuristics plus `general.output` plumbing nobody consumes |
| **Total** | **37 / 50** | |

## 4. Blocking issues (required plan changes)

**B1. The motion-tier rule contradicts the plan's own C1 coverage.**
Evidence: C1 in section 2 records `reversals=[4]` from the centroid tier. Pre-mortem 6 says the internal tier activates only when lower tiers find nothing, and section 7 says "tier 1 runs first". Signal 3 (section 5) then claims `retime --hold-extremes` holds C1's leg extremes. If tiers are gated, C1 never reaches the shape tier (the centroid already found a reversal), so that claim fails. If tiers are unioned, the phantom-reversal problem from `idle` frame `f0_1` returns. The combination rule is never actually defined.
Required: define the rule precisely. I suggest a union across channels with a per-channel amplitude floor (a channel counts only if its total range exceeds a minimum, which also screens out background-refill noise). Add C1 to Task 3's negative tests. Make the **first step of Task 3 a spike** that runs the chosen rule over `calibration/` and must show: C1-C4 detected, `idle` still `[2,4]`, no phantom reversal at `f0_1`. If the spike fails, stop and ask.

**B2. `detached-part` is default-on, which breaks assumption A5 and the project's own rule that new checks are opt-in.**
Evidence: plan lines 198 and 247-248 give `pop_check` an off-by-default flag but `detached-part` only a tolerance (default 0) and no enable flag. Any existing unstyled spec whose frame splits into more parts than frame 0 (a projectile, a smear, a shatter) would newly warn, while A5 promises identical codes.
Required: add `detached_check` (default 0), enabled by styles that ask for it. Add backward-compat tests with an unstyled **and** a styled spec that splits parts. State in the CHANGELOG that styled pingpong specs gain endpoint `no-ease` warnings.

**B3. The one-shot held-out evaluation runs before the changes that alter lint outcomes, and there is no fallback if targets are missed.**
Evidence: Task 4 evaluates, then Task 5 changes `STYLE_CHECKS` (`limited` min_frames), the `hurt` scaffold, the `--keys-only` profile and (Task 6) `camera_view` anchoring. The reported number would describe an intermediate linter, not the shipped one. Also, `smooth` is the *default* scaffold style, so enabling `pop_check` there puts an unproven heuristic in every new spec. The 42% baseline is an estimate although it could be measured.
Required: (a) In Task 2, run the unchanged v0.2.0 linter over both corpora and commit the measured baseline (replaces the 42% estimate). (b) Split Task 4: implement in 4a; do the one-shot evaluation (4b) after Task 5, with all lint semantics frozen. (c) Pre-register the fallback: if clean false positives exceed 1/6 or defect recall falls under 5/6, `pop_check` and `detached_check` ship opt-in only, and the README says so.

**B4. `animation.fps` conflicts with the `no-ease` check, and the specified test cannot pass.**
Evidence: constant durations make any reversing motion fail `no-ease` (existing test `test_no_ease_when_motion_reverses_at_constant_timing`). Pre-mortem 8 disables only `uniform_check`. The Task 6 positive test ("`fps=10` lints clean under smooth") passes only if the animation never reverses.
Required: decide the semantics. Recommended: an explicit fps also disables `ease_check` and prints a note saying so. Rewrite the test to match.

**B5. Two of the three "independent" signals are not independent; relabel and add one genuinely blind input.**
Evidence: Signal 3 asserts that `retime` extremes last at least 1.4x a typical frame, which is the lint's own constant, so it is satisfied by construction. Signal 1's defect classes are exactly C1-C13 (the ones the checks were designed for) and its labels are author-assigned, so passing 10/12 is close to guaranteed. Only Signal 2 (the human rating) can show improvement, and it is pending with one rater.
Required: retitle section 5 (it says "Independent of Linter Self-Satisfaction"); describe Signal 1 as a generalization/regression test and Signal 3 as a behavior test. Add to the Definition of Done: no README or CHANGELOG claim that animations are smoother until Signal 2 ratings exist. Add at least 3-4 clips whose defects the author did **not** design a check for (made by another agent session or by you, without seeing the check list).

## 5. Non-blocking suggestions

- **Task 1 fallback:** an absolute master path in `spec.json` is machine-specific. Print a note, or copy the master beside the spec.
- **Sizing:** split Task 5 and Task 6, or call them M.
- **`general.output`:** the plan only plumbs it into metadata and a printed line; nothing consumes it. Either define a consumer (the skill text) or cut it. `guidance.direction` is promised in the Task 6 intro but never given behavior.
- **Missing negative test:** shift-aligned `redraw-suspected` must still flag a frame that is translated **and reshaped**, not only recolored.
- **`part-pop` false-positive tests:** add legitimate fast motion (a 32x32 walk with 4-5 px leg swing between keys, a sword swing on a non-event frame, a run cycle). If any false-positives, keep it opt-in.
- **Rating pack:** use average ranks for Spearman (1-5 scores tie heavily); report counts, not percentages, at N=16; add one repeated clip to measure rater consistency; keep matched twins from landing adjacent.
- **Docs:** fix the README `make_dirty.py` wording (already noted as C14). The plan's Windows run is the project's first non-Linux evidence; update the "developed on Linux" statement.

## 6. Red-team answers

1. **Goodhart:** the plan has the right instinct (frozen split) but self-authored labels and a circular Signal 3 weaken it. See B5.
2. **Checks pass, owner still dislikes the motion:** the plan queues a parts/tween follow-up but sets no rule. Add one: if lint-clean/human-low disagreements exceed about 25%, label the smoothness checks experimental and keep new heuristics opt-in.
3. **Blind to:** arcs and straight-line limb paths; occlusion (an arm moving in front of the torso changes no silhouette); palette-cycling; rotation. The plan names arcs only.
4. **Cheapest falsifying experiment:** run v0.2.0 on the frozen corpora and prototype the channel rule over `calibration/`. About an hour; only the `idle` prototype exists today.
5. **Secretly two tasks:** Task 5 (about 4-6 independent fixes) and Task 6 (about 7). Riskiest is Task 3, correctly early.
6. **Assumes agents follow the skill:** no evidence either way, and live agent runs are out of scope. Say so in the README.
7. **Existing users:** unstyled specs are covered; styled v0.2.0 specs (smooth + pingpong, default-on `detached-part`) are not. See B2.
8. **Halve the work:** keep Tasks 1-3, the verified false-positive fixes from Task 5, and the small Task 6 items (`fps`, `advanced.colors`, `--no-remove-bg`); make `part-pop` opt-in; cut `general.output` plumbing and the stub-comment summary.
9. **Hardest final claim:** "smoother". Evidence arrives only if you complete the rating pack.

## 7. Missing tasks and tasks to cut

**Add:** measured v0.2.0 baseline on both corpora (Task 2); a spike gate at the start of Task 3; a note recording Windows as the first tested platform.
**Cut or defer:** `general.output` plumbing; `guidance` stub comments; `part-pop` as a default-on check.

## 8. Reordered task list

1. Task 1 (path and 1-frame fixes)
2. Task 2 (corpora, rating tools, **measured baseline**)
3. Task 3 (**spike gate first**, then reversals and shift alignment)
4. Task 4a (implement `detached-part` and `part-pop`, both opt-in)
5. Task 5 (style, keys-only, pingpong GIF, `lint-frames` parity)
6. Task 4b (**one-shot held-out evaluation**, all lint semantics frozen)
7. Task 6 (trimmed brief wiring)
8. Task 7 (docs, honesty audit, fresh-venv check)

## 9. Questions for the human (reply `default` to accept all)

1. **Fallback:** if the held-out result misses its targets, may `part-pop` and `detached-part` ship opt-in only? *Default: yes.*
2. **Blind clips:** will you make or label 3-4 animations without seeing the check list, for the rating pack? *Default: yes (labels only, no drawing).*
3. **`fps` semantics:** an explicit `fps` also disables the ease check, with a printed note? *Default: yes.*

Your plan's three questions: pingpong GIF expansion (yes), size-scaled `max_step_px` (yes, applied to an opt-in `part-pop`), 16-clip rating pack (yes). My defaults agree with them.

---

PHASE 2 COMPLETE: APPROVE WITH CONDITIONS. Implementation may start only after the human replies "APPROVED: docs/plans/PLAN-smoothness-and-brief.md". Per `3-implement.md`, the implementer applies conditions B1-B5 to the plan first and logs them.
