# MEGA PROMPT: plan, assess, then implement (pixelsmith)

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
Read this whole block before doing anything else. It is the shared background for every phase.

## What the project is

`pixelsmith` is an open-source Python CLI plus an agent skill (`skills/pixelsmith/SKILL.md`) that lets AI agents make clean,
palette-limited, consistent, animated pixel art for Aseprite and Unity 2D. The idea: LLM agents are bad at placing pixels by
coordinate and good at deciding what should change, so deterministic tools do the mechanical work and the agent edits a small text grid.

The owner is a Unity + Aseprite developer. Their feedback on v0.1: *"the art is good, but the animation is a bit not smooth and a bit
bad"*. They also want (a) a settings file like an AI sprite tool's "Create Image" dialog that the agent fills in or **asks the user
for**, and (b) several animation *types/styles* (for example "sketch").

## What exists today (v1.6.0; run `pytest -q` for the current test count)

| Module | Purpose |
|---|---|
| `anatomy.py` | M1 semantic part/joint specs (`pixelsmith-anatomy/1`), rig locks, containment & SHA-256 helpers |
| `anchors.py` | `pixelsmith-anchors/1` trajectory contract, `@anchor`/`@ground_y` token resolver & Mode-1 extractor |
| `anim.py` | spec loading, frame resolution (key / in-between frames built by patching), sheet/GIF/contact/diff/JSON exports, `keys_only`, `STYLES`, `STYLE_CHECKS`, `--export-scale`, `--split-vfx`, `--combat-events`, `beat-strip` |
| `animlint.py` | animation checks, `reversal_frames`, `ground-plane-penetration`, `lint_png_frames` for loose PNG frames |
| `aseprite_io.py` | binary `.aseprite` writer & importer (`import-aseprite`, `--aseprite`) |
| `blender_bridge.py` | optional Blender `>= 4.2` auto-detector (`backend detect`), 3-pass orthographic ingest (`render3d ingest --joint-shading seamless\|articulated`), pre-outline angle/Lab-gated seamless normal continuity pass, normal/outline quantizer & 4-layer M2 packager (paired with packaged `blender_scripts/render_pixel_rig.py`) |
| `body_lock.py` | 2-Stage Body Lock (`anim lock-body`), SHA-256 Pass-1 body digest guard (`locked-body-layer-mutated`) & collision-free Pass-2 overlay isolation |
| `brief.py` | `brief.json` settings: set/ask/check/show/prompt/fill (`pipeline_mode`, `motion_backend`, `ground_policy`) |
| `choreo.py` | Choreography V1 (`pixelsmith-choreography/1`), action-specific QA & key-pose silhouette strips |
| `clean.py` | noisy image to clean grid: palette snap, `background_mask` (border-connected), `detect_scale`, `downscale_vote` |
| `cli.py` | all CLI subcommands |
| `compositor.py` | declarative scene layer rendering, masking, lighting & particle compositing |
| `dither.py` | Bayer matrix and material-aware ordered dithering helpers |
| `export_layers.py` | M3-A layered export (`manifest.json` `pixelsmith-layer-manifest/1`), atomic `--split-vfx` 3-sheet export & 0px RGBA parity checks |
| `game_workflows.py` | specialized checks for tilesets (`tile`), UI 9-slice (`ui`), parallax backgrounds (`bg`), and VFX (`vfx`) |
| `gate.py` | unified read-only Definition-of-Done gate (`pixelsmith-gate-report/1`, `deliver`/`review` profiles, 12+ frame floor, suite ground parity & body-lock enforcement) |
| `grid.py` | `.pgrid` indexed text format (one char per pixel, `.` transparent), `Grid`, `load_grid`, `region_text` rulers |
| `ground.py` | hard asymmetric `ground_y` floor-plane validator (`ground-plane-penetration`), suite parity (`suite-ground-plane-mismatch`), floor clamp & Unity ground-pivot math |
| `inbetween.py` | eased key-to-key in-between drafter (`pixelsmith anim draft`) with parabolic arc lift & secondary lag |
| `kinematics.py` | diagnostic-only 2-bone kinematics, 3-space foot-plant & half-open `[start, end)` contact helpers |
| `layers.py` | M2 render layers, segments (`pixelsmith-layers/1`), underpainting contracts, isolated replay |
| `lint.py` | static checks on one sprite (orphan pixels, fragments, near-duplicate colors) |
| `masks.py` | `pixelsmith-mask` helpers and morphological masks |
| `motion_ops.py` | Motion Operator System: springs, shear, squash/stretch, ripple, micro-motion & one-way patch bake |
| `motion_plan.py` | `pixelsmith-motion-plan/1` schema loading & validation |
| `normal_map.py` | pure-Python tangent-space normal map synthesis (bounded exact EDT `O(H*W)`, OpenGL/DirectX, `pixelsmith normal-map`), Pass-1/Pass-2 `body_sha256` reconciliation, packing & 0px alpha parity check |
| `output_package.py` | OD-F 3-form output package builder & 9-check `pixelsmith package verify` |
| `palette.py` | presets (`sweetie16`, `pico8`, `gameboy`, `1bit`), Lab nearest-color, palette extraction (heuristic) |
| `patch.py` | patch engine: `at move copy shift set fill replace flip x`, `own` / `own -`, `move_part`, `rotate_part`, `@anchor`/`@ground_y`, `vfx_*`, `deform_clear`, `layer`, `move_segment` |
| `profiles.py` | workflow routing (`pixelsmith plan route`) and complexity/escalation profiles |
| `provenance.py` | per-pixel lineage tracking (`BuildOpTable`, MC-diff sheets, trace queries) |
| `qa.py` | four-tier epistemic QA (`pixelsmith-qa-report/1`: Tier 1..4 + `INDETERMINATE` + overrides, ground/body-lock, anti-stiffness & depth QA) |
| `qa_evidence.py` | annotated visual QA crop and overview generator (`--evidence-dir`) |
| `ref_intel.py` | reference intelligence (`ref analyze`, `ref convert`, `ref pick`) |
| `repair.py` | Level-1 layer scope locks & Level-2 `FrameSpec.base` DAG regression verification (`pixelsmith-repair-scope/1`) |
| `retime.py` | rewrite `duration_ms` only: `--hold-extremes`, `--curve`, `--fps` |
| `review_pack.py` | self-contained HTML look-round & scene review packs + hash-bound `acceptance.json` |
| `rig25d.py` | 2.5D/3D rig schema (`pixelsmith-rig25d/1`), 4 archetype presets, `attachments`/`style_3d` (default `joint_shading: "seamless"` with C¹ 2D-SDF limb fusion, `"articulated"` opt-out), non-clamping IK, `--backend auto|blender|python_25d` M2 emitter (`pixelsmith rig init|check|draft`) |
| `rotate.py` | deterministic palette-locked pixel-art pivot rotation (`method rotsprite`) and joint seam welding (`rotate_part` / `rotate_segment`) |
| `safety.py` | workspace trust-root boundary & isolated export session guards |
| `scene.py` | declarative multi-layer scenes (`pixelsmith-scene/1`) and unified scene QA/build |
| `showcase.py` | built-in verified hero-Frame-0 multi-clip showcase reel builder (`pixelsmith showcase`, `--name`, `--normal-side-by-side`, `--verify`) |
| `spec_compiler.py` | non-blocking EN/VI prompt compiler with Stage-0 Dual-Mode router (`pixelsmith-work-order/1`, `pixelsmith spec compile|resolve`) |
| `templates.py` | animation templates (`idle walk run jump attack attack_hero attack_enemy hurt death power_up custom`), `scaffold()`, 12+ frame defaults |
| `vfx_ops.py` | deterministic anchor-tracked 4-beat VFX primitives (`vfx_smear_arc`, `vfx_smear_fan` with `erode`/`hot_edge`, `vfx_trail`, `vfx_impact_flash`, `vfx_shockwave`, `vfx_sparks`, `vfx_swoosh`, `vfx_impact`, `vfx_dust`, `vfx_clear`) |
| `visual_plan.py` | 9-domain visual coherence plans (`pixelsmith-visual-plan/1`) and master acceptance gate |

Other pieces: `src/pixelsmith/blender_scripts/render_pixel_rig.py` (packaged zero-compositor Blender `4.2+`/`5.x` 3-pass worker with welded smooth limb tubes, non-swimming clamped anisotropic cel shaders, and `< 55°` `.glb` ingest smoothing), `skills/pixelsmith/` (`SKILL.md` <= 110 lines plus `references/` and `VR-001..VR-008`) and sibling slash-command skills `skills/ps-*/` (`ps-prepare` .. `ps-export`), `unity/` (gitignored local C# importer files),
`examples/` (`slime/`, `player/`, `player_rigged/`, `tree_enemy/`, `tree_enemy_remediated/`, `cyberpunk_neon_background/`, `golden_hour_valley/`, `greenhouse_demo/`, `clockwork_console_demo/`, `golden_pure_2d_slash/`, `golden_hybrid_combat/`),
`evals/` (synthetic corpora `corpus/` including `held_out/`, `held_out_v15/`, `held_out_v16/`, `short_prompt_cases.json`, `short_prompt_bench.py`, `blind_pack.py`, `blind_pack_9axis.py`, `score_9axis.py`, `collect.py`, `score_ratings.py`, `benchmark_v3/`),
`tests/`, `.github/workflows/ci.yml` and `release.yml`.

Animation lint codes: `redraw-suspected baseline-moved sliding silhouette-drift flicker duplicate-frame loop-duplicate loop-seam
new-orphans unfilled-patch no-op-patch palette-drift` and the smoothness checks `no-ease too-few-frames uniform-timing`
(the last three apply only when the spec's `style` enables them: `smooth` and `snappy`).

Useful commands (run these to see current behavior):

```
pip install -e ".[dev]" && pytest -q
pixelsmith anim lint examples/slime/anims/idle/spec.json          # clean
pixelsmith anim lint examples/slime/anims/idle_choppy/spec.json   # too-few-frames, no-ease x2
pixelsmith anim lint examples/slime/anims/idle_broken/spec.json   # 5 warnings
pixelsmith anim build examples/slime/anims/idle/spec.json -o /tmp/out --strict
pixelsmith brief ask        # (in a folder with a brief.json made by `brief init`)
```

## What the smoothness diagnosis found (measured, not guessed)

The v0.1 example idle had 4 frames; the sprite's center of mass moved about 0.5px per frame at constant speed, reversed direction
instantly at the top and bottom, every frame lasted 140ms, and the neutral pose was repeated. v0.2 added checks for exactly those
symptoms and rebuilt the example. **That is a risk as well as a fix:** the new example was designed to pass the new checks, which
proves little about whether it looks better (Goodhart's law). Nobody has yet watched the motion.

## Hard constraints

- Dependencies stay Pillow + numpy (plus pytest for dev). Python 3.12+ syntax.
- CLI output is read by LLMs: short, actionable first, names coordinates / line numbers / frame ids.
- Every new check or command needs a **negative test** (a bad input it must flag) and a **positive test** (the good example stays quiet).
- Specs written for older versions must keep working. New checks are opt-in (via `style` or explicit `checks`).
- `SKILL.md` stays lean (aim for 110 lines or fewer). Detail goes in `references/`.
- Never state something in README, CHANGELOG or SKILL that has not been verified. Label what cannot be verified here:
  you usually cannot watch an animation (only stills and numbers), cannot compile C#, cannot run Aseprite or Unity.
- Synthetic demo data must be labelled synthetic.

## Lessons from building this (do not repeat these mistakes)

1. **A regression test must fail without the fix.** The first pupil-survives-blur test passed even with the fix disabled (the noise was too mild). It was only meaningful after the test also asserted that the old behavior fails.
2. **A reference statistic must not include the thing being measured.** The ease check compared an extreme frame's duration to the median of *all* frames; in a short cycle half the frames are extremes, so the check could never be satisfied. The reference became the median of non-extreme frames.
3. **Validate input before using it.** `ids.index(x)` raised a raw `ValueError` before the friendly "not a frame id" message could fire.
4. **Decide whether a failing test is a test bug or a code bug before changing either**, and say which in writing. Several failures were wrong tests (a sequence that ended on the master frame so the loop duplicated it); one was a real weakness (loop-seam threshold too lax).
5. **Search before claiming uniqueness.** An early claim that nothing combined these ideas was too strong; `spritebox` and `game-art-mcp` overlap. Claims about novelty need evidence and hedges.
6. **"Helpful" flags can be destructive.** `--despeckle` erased intentional 1px pupils. Test heuristics on legitimate small details.
7. **Palette extraction and block voting are heuristics** and failed in specific, reproducible ways (median-cut splitting flat areas; blur turning 1px details into mid-tones). Find failures by constructing adversarial inputs, not by running the happy path.
8. **A script that crashes halfway can leave files half-updated.** Check which writes happened before re-running.

## Known gaps and open problems

- No published blind human 9-axis visual evaluation of live agent runs yet (`evals/corpus/` including `held_out_v15/` and `held_out_v16/` holds synthetic calibration/held-out fixtures, `evals/short_prompt_bench.py` is offline deterministic, live 60Hz feel stays `PENDING_HUMAN_REVIEW`, and `evals/benchmark_v3/` holds partially unmaterialized stubs).
- Procedural motion operators (`motion_ops.py`), Choreo V1 (`choreo.py`), derived offline kinematic/contact diagnostics (`kinematics.py`), optional Blender `>= 4.2` bridge (`blender_bridge.py`), and 2.5D Z-buffered rig presets (`rig25d.py`) exist, while automatic whole-body IK solving across arbitrary custom rigs and interval-scoped contacts remain outside closed V1 schemas.
- `--despeckle` is blunt; palette extraction is heuristic; Unity 2D URP C# / shader wiring is not compiled in Unity Editor in Python-only CI; interactive Aseprite GUI editing and live `--aseprite-cli` round-trip verification require an external Aseprite installation; non-Windows CI (`ubuntu-latest`/`macos-latest`) is external to local Windows verification.
- Thresholds (`max_changed_ratio`, `silhouette_tolerance`, `ease_hold_factor`, etc.) should be tested with positive and negative fixtures before hardening into gates.
- Brief fields `init_image.*`, `general.output`, `general.advanced.*` and `animation.fps` are advisory/metadata unless explicitly consumed by the command invoked.

## Repo hygiene

Work on a branch, commit in small steps, keep `out/` and caches untracked, rebuild examples instead of committing outputs.

---

# PART 2: PLAN (Phase 1, no code changes)

You are a senior engineer planning work on `pixelsmith`. **Do not modify any source, test, or doc file in this phase.** The only file you create
is the plan, at `docs/plans/PLAN-<short-topic>.md`.

Paste or read `prompts/context.md` first.

## Objective

Make animations produced through pixelsmith **measurably better and smoother**, and make "better" something that can be checked without
trusting the author's taste. Also make sure the settings file (the brief) and the animation styles do real work rather than being decoration.

Candidate areas (you must evaluate them, then choose a coherent subset; do not plan to do everything):

- **A. Audit and harden the current version (v1.6.0).** Verify what the README, CHANGELOG and SKILL claim. Hunt for bugs with adversarial inputs. Calibrate the smoothness thresholds against a small corpus instead of guessing. (Mandatory: at least the audit.)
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

---

# PART 3: ASSESS THE PLAN (Phase 2, no code changes)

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

---

# GATE: STOP HERE

Print the Phase 2 completion line and **wait**. Do not continue until the human replies with the approval text.

---

# PART 4: IMPLEMENT (Phase 3, only after approval)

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
