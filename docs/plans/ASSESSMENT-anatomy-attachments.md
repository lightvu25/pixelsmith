# Assessment: PLAN-anatomy-attachments

**Reviewer provenance:** Phase 2 independent adversarial review, run in a fresh session with no prior context, on a different model family (Claude) from the plan author (Gemini 4 Carbon High). I did not write the plan. Every claim below was re-checked against `d:\pixelsmith` on `main` (HEAD `6d8ff80`), Windows, Python 3.14.2. All reproductions ran inside `tempfile.TemporaryDirectory()`, and no scratch files were written to the repo. I could not run Aseprite or Unity, or compile C#.

## 1. Verdict

**REVISE.** The core premise holds: I independently reproduced that v0.2.0 reports **0 warnings** for a severed forearm on the real Tree Enemy (E3) and for stranded, wrong-parent, wrist-gap and torso-hole defects on my own synthetic fixture (S1-S4). Anatomy ownership is therefore needed. But the plan has design contradictions that change what gets built (`flip x` relabelling vs the M2 segment-to-layer map; layer `opacity < 255` vs the M2/M3 equivalence invariants; contacts between overlapping multi-layer masks are undefined). It also has a falsified dependency (the backward-compatibility suite names a gitignored folder), no detector for the "0 holes" it promises, and canvas-space contracts that will raise false positives on every bobbing frame. These need a revised plan, not improvisation during coding.

## 2. Claim verification table

### 2a. Verified

| # | Plan claim | How I checked | Result |
|---|---|---|---|
| V1 | Baseline `217 passed` (Windows, Py 3.14.2) | `$env:PYTHONPATH="src"; python -m pytest -q` | VERIFIED: `217 passed in 15.84s` |
| V2 | Branch `main`, clean tracked tree, only `?? examples/player/`, `?? examples/tree_enemy/` untracked (before the plan) | `git status --short`, `git branch --show-current` | VERIFIED (the plan file itself is now also `??`) |
| V3 | A1: deps are `Pillow>=10.0`, `numpy>=1.24`, Python `>=3.12` | `pyproject.toml` lines 11-12 | VERIFIED (the plan cites lines 9-11, off by about 1 line) |
| V4 | A2: `load_spec()` ignores unknown top-level keys; `apply_patch` raises on unknown directives | `anim.py:109-172` (only `raw.get` on known keys; only `checks` keys are validated); `patch.py:199-202` | VERIFIED |
| V5 | `resolve_frames()` at `anim.py:175-220` | Read file | VERIFIED (ends at 219) |
| V6 | `detached-part` at `animlint.py:316-328` | Read file | VERIFIED (comment on 315) |
| V7 | Transparent copy source is a no-op (`patch.py:82`) | `_paste`: `write = block >= 0` at line 82 | VERIFIED |
| V8 | `move` unconditionally clears its source to `-1` | `patch.py:136-138` | VERIFIED |
| V9 | `tests/test_prompts.py:106` caps `SKILL.md` at 110 lines; SKILL is 70 lines | Read; `(Get-Content SKILL.md).Count` = 70 | VERIFIED |
| V10 | `prompts/3-implement.md:14` (feature branch), `:40` (zip / fresh venv); `prompts/README.md:27`; `context.md:60,67` | Read | VERIFIED |
| V11 | Tree Enemy: 128x128, 16 colors, 6655 opaque px, 1 global 8-connected component | `load_grid` + `lint.components` | VERIFIED |
| V12 | Tree Enemy idle: 8 frames, `codes=[]`, checks `max_changed_ratio 0.72, ease_check 0`; 2,511 commands (`1973 set`, `531 fill`, `7 at`, `0 move`) | Lint + command count over `anims/idle/*.patch` | VERIFIED exactly |
| V13 | Slime baselines: `idle []`; `idle_choppy [too-few-frames, no-ease, no-ease]`; `idle_broken` 5 codes | `lint_animation` | VERIFIED exactly |
| V14 | E3: `fill 31,74,13,2 .` on `f2` gives `findings=[]`, 1 component, 6657 px, with `detached_check=1, pop_check=1` | Reproduced in tempdir (25 px removed) | VERIFIED |
| V15 | S1-S4 classes produce `findings == []` | Reproduced on **my own** 24x24 3-claw fixture (section 4) | VERIFIED as a class (the plan's own fixture is not committed) |
| V16 | A6: `aseprite` not installed | `Get-Command aseprite` is empty | VERIFIED |
| V17 | Unity importer reads only a same-name sidecar `NAME.json` with `meta.app == "pixelsmith"` | `PixelsmithPostprocessor.cs:28-34` | VERIFIED: `layers/**/frame_NNN.png` (no sidecar) will be ignored, and `manifest.json` cannot collide unless `spec.name == "manifest"` |
| V18 | CLI has `anim build --strict/--no-lint/--ignore`; no anatomy or layers commands yet | `cli.py:582-608` | VERIFIED |

### 2b. Falsified

| # | Plan claim | How I checked | Result |
|---|---|---|---|
| F1 | Section 14 / Issue 12: `test_backward_compat_legacy_suite` runs on `pixelsmith_logo/anims/forge_logo` (named as a repo corpus) | `git ls-files` (only `assets/forge_logo*` are tracked); `git check-ignore -v` → `.gitignore:22:pixelsmith_logo/` | **FALSIFIED** as a repo asset. The folder exists only locally and is **gitignored**. The plan's own fresh-zip gate ("zip tracked repo") will not contain it, so this test cannot pass in CI or a fresh venv. |
| F2 | E5: `move 35,11,60,8 by 0,1` "on `examples/tree_enemy/master.pgrid`" triggers `new-orphans` x5 + `detached-part` x2 | Applied to master in a 2-frame spec: **`codes=[]`** (orphans 10→12, under the +2 threshold; the crown starts at row 16, so the rect mostly covers air). Appended to every idle patch: `new-orphans x4, detached-part x2, flicker x1` | **FALSIFIED as stated** (only loosely reproducible in a different setup, with different counts). |

### 2c. Unverified / unverifiable

| # | Claim | Why |
|---|---|---|
| U1 | A4: colors `[0,1,2,3]` appear in canopy, trunk, arms and roots | No ownership map exists in the repo; plausible from inspection but not measurable. |
| U2 | S1/S2 `reversals=[2,4]` and "area drift 3.8%" | The plan's synthetic fixture is not committed. Mine gives drift 4.1% and the same 0 findings. |
| U3 | The 2,511 commands were needed "because rectangular `move` could not move irregular limbs" | Causal claim. The idle's own frame notes describe **squash/stretch deformation** ("trunk compresses wide", "elongates tall"), which a rigid `move_part` cannot express either. |
| U4 | "Explicit user Git Workflow Constraints" override `3-implement.md:14` and `context.md` ("Work on a branch") | This lives in the author's prompt, not the repo. My Phase 2 brief is consistent with it; the human should restate it in the APPROVED message. |
| U5 | `.aseprite` spec details (empty cels must be omitted; a `0x0` cel "crashes Aseprite") | Needs the spec and a real Aseprite. The crash claim is a guess presented as a pre-mortem fact. |
| U6 | LOC estimates; 18 parts / 17 joints / 6 attachment units for Tree Enemy | Estimates. Consistent with A5's list, but section 7.1's example has 14 segments while M2 acceptance expects 18. |

## 3. Scores

### 3a. Rubric from `2-assess-plan.md` (1-5)

| Criterion | Score | Evidence |
|---|---|---|
| Problem fit | 4 | Targets a real blind spot (per-part motion integrity) that I reproduced. It does not show that `move_part` would have reduced the 2,511-command deformation idle (U3). |
| Evidence | 3 | V1-V18 hold, but F1 and F2 are wrong and the S-fixture is not committed. |
| Measurement independence | 2 | Signal 1's 8 held-out clips have no stated author, no freeze/hash before implementation, and no v0.2.0 baseline on them. Signal 2 is the implementation checking itself. Only Signal 3 (human) is independent, and it is pending. |
| Scope discipline | 2 | Three milestones, about 2,300 source LOC, 31 fixture pairs, 9+ new commands/flags, a binary file writer, a Lua importer and a lock system, all in one approval. |
| Task quality | 3 | Runnable per-milestone acceptance checks and rollback, but L-sized milestones whose sub-steps (M1.1-M1.4) have no individual acceptance checks, and no early spike for the riskiest premise (U3). |
| Testability | 4 | Paired negative/positive tests with a "fail before wiring" rule. Missing: holes/area, translated contact boxes, flip in multi-layer mode, opacity. |
| Backward compatibility | 4 | Legacy `apply_patch` is untouched and all features are opt-in, but the proof test depends on a gitignored folder (F1). |
| Risk coverage | 3 | Ten specific pre-mortems, but it misses B1-B6 below (box drift under `shift`, `--under` erosion, cross-layer contacts, opacity, verifier common mode). |
| Honesty | 3 | Exemplary SHA-256 and Aseprite labelling. But E5 is overclaimed, S4 is called "deterministic" although detection depends on author-declared `overlaps`, and the generated `import_aseprite.lua` is untested and missing from the section 13 labels. |
| Simplicity and reuse | 2 | `VacatedLedger` + `PartLineage` + `history_under` + 4-state classification + staleness rules is heavy, and `restore` is unusable after any body `shift` (section 6, Q2). Cheaper per-part area/hole checks are not considered. |
| **Total** | **30 / 50** | |

### 3b. Per-area architectural scores (1-5)

| # | Area | Score | Evidence |
|---|---|---|---|
| 1 | Data model / four-way separation | 3 | The group/part/joint/segment tables are clean and render segments never create joints (I1.2). Remaining contradictions: `flip x` relabels `right_*`↔`left_*` while segments map those parts to *different* layers (N4); `char` is defined both in `anatomy.json` and in the `.parts` legend with no precedence (section 6.1 says trunk=`0`, right_forearm=`2`; the section 6.2 legend says right_forearm=`1`); the section 6.1 example violates its own rules 3-4 (`mirror_of` points to undefined `left_*` parts; `group:roots` is undefined). |
| 2 | Patch semantics (`own`, `move_part`, `replace`, `set/fill/at`, `flip`) | 3 | Precise table. But: (a) the default collision `error` fires on nearly every realistic child move, because limbs are adjacent to their parent, which pushes authors to `--over`, and that silently destroys parent pixels; (b) `--under` clipping is inherited permanently (N2); (c) `left-behind`'s "parent moved" is undefined (mask inequality vs rigid op), giving both a false positive (hand deformation) and an evasion (N3). |
| 3 | `copy` 5-case contract and duplicate guard | 4 | Coherent and complete. The duplicate guard correctly allows only initialising an absent attachment unit. Minor: when the source contains `UNKNOWN`, define whether `as T` may launder it. |
| 4 | Flat-mode occlusion and restoration | 2 | `E(p)` comes only from author-declared `overlaps` or `history_under` (which is populated only by `--over`), so an undeclared master overlap (S4) classifies as `VALID_TRANSPARENT`, a silent miss. `restore` becomes `restore-stale` after **any** `shift`/`move_part` of the body, and almost every idle bobs. The ledger is per patch. |
| 5 | Flat/multi-layer consistency and segment mapping | 2 | Contacts and `forbidden_contacts` are undefined when masks overlap across layers with underpaint (N6). `flip x` contradicts the segment map (N4). There are no rules for rectangular `move`/`copy` under `layer` scope on multi-segment parts. |
| 6 | M2 underpainting | 3 | `allowed_occluders` plus `composite(f0)==master` is a sound pair. Rule 1 is implied by rule 3. "0 transparent holes" (I6.3, M2 acceptance 4) has **no defined detector**, since `topology: single` counts components and cannot see holes (N1). |
| 7 | Static unique z | 4 | A clear, honest simplification with a path to `layers/2`. |
| 8 | M3 layered PNG + manifest | 3 | Standalone and Unity-safe (V17). `opacity<255` makes `alpha_composite(layers)==flattened` impossible by construction (N5). `--hide-layer` builds overwrite the production `NAME.png/NAME.json` if pointed at the same out dir. The Lua importer is unverifiable. |
| 9 | Native `.aseprite` spike / round-trip | 2 | The tier-1 "independent" parser is written by the same implementer from the same reading of the spec (common-mode error). Tier-3 "reference fixtures" have no stated source: nothing here can generate genuine ones, and third-party sample files raise licence questions. Default-on shipping without a live reopen is premature. |
| 10 | Approval lock honesty | 4 | Correctly separates integrity from identity and refuses TTY theatre. It does not say that the implementer will itself lock the committed Tree Enemy fixtures, so `--require-approval` in M1/M2 acceptance proves integrity only. |
| 11 | Backward compatibility and regression coverage | 3 | Opt-in design and an untouched legacy path; F1 breaks the proof test. The existing Tree Enemy idle stays in Legacy Mode, so no real deformation animation is ever validated under M1. |
| 12 | Scope, false-positive risk, missing requirements | 2 | Static canvas-space `allowed_contact`/`overlaps` boxes do not move with `shift`/`move_part`, so every bobbing frame gets `wrong-contact-zone` or a stale `E(p)` (B1). There is no canonical code list (`wrong-contact-zone`, `missing-frame-parts`, `frame0-ownership-mismatch`, `approval-invalidated` and `segment-seam-gap` are missing from the section 6.4 table). |

## 4. Test and counterexample evidence

**Baseline:** `217 passed in 15.84s`; slime and Tree Enemy lint baselines are identical to the plan (V12, V13).

**Reproduced plan cases (all in a tempdir, `detached_check=1, pop_check=1`):**

| Case | Construction | Result |
|---|---|---|
| E3 (real) | Copied `tree_enemy`; appended `fill 31,74,13,2 .` to `f2.patch` | `codes=[]`, 25 px erased, 1 component ≥3 px, 6657 px. **Reproduced** |
| E5 (real) | `move 35,11,60,8 by 0,1` on master | `codes=[]`. **Not reproduced as stated** (F2) |
| S1 (synthetic, mine) | 24x24: trunk x2-11, forearm, hand x15-18, claws at x15/17/18, inner claw bridged to trunk at y15; `move 15,10,4,3 by 0,-2` + `move 17,13,2,3 by 0,-2` | `codes=[]`, 1 component. **Reproduced** |
| S2 (synthetic) | S1 + `move 15,13,1,3 by 0,1` (inner claw onto trunk only) | `codes=[]`. **Reproduced** |
| S3 (synthetic) | `fill 14,8,3,3 .` (wrist) | `codes=[]`. **Reproduced** |
| S4 (synthetic) | Master with a 4x4 occluder over the trunk interior; `move 5,12,4,4 by 0,-2` | `codes=[]`, 8-px hole, area drift 4.1%. **Reproduced** |

**Novel adversarial counterexamples against the proposed design:**

- **N1 (holes are invisible to `topology: single`).** A trunk with a 2x2 interior hole is still **1** component (measured with `lint.components`: before 1, after 1). Under the plan, a hole made by `fill .`, `replace A .`, or a `move` whose overlap was never declared in `overlaps` goes undetected. This also leaves M2 acceptance 4 ("0 transparent holes") without a check.
- **N2 (`--under` erosion becomes permanent through `fs.base`).** I simulated the plan's semantics: a 10-px arm moves `-3,0 --under` (f1, 6 px survive), then f2 (base f1) moves it back `+3,0`: **the arm has 6 px forever.** It is still 1 component and its area is >0, so `topology-change` and `missing-attachment-unit` stay silent. `--over` erodes the parent the same way.
- **N3 (`left-behind` evasion, corner graze).** Hand x3-5 y2-3, claw x6 y3-5. After the hand moves up 1 px and the claw stays, 8-connected contact edges go 3→**1**. That passes the plan's own `j_right_claw_inner` (`connectivity 8, min_contact_edges 1`). `left-behind` is the only guard, and it requires the claw's colors to be 100% identical to the base, so recolouring one claw pixel (a glint) disables it. This is exactly pre-mortem 4's scenario.
- **N4 (`flip x` vs M2 layers, logical).** Section 6.3 swaps `right_*`↔`left_*` in the PartGrid, while section 7.1 maps `right_*` segments to `front_arms` (z=40) and `left_*` to `back_limbs` (z=20). After a flip, the front-arm pixels are labelled `left_*`, whose segments live on `back_limbs`. Either the arm jumps behind the trunk, or the frame raises `part-not-on-layer` / `segment-part-mismatch`. The plan does not define either outcome.
- **N5 (opacity contradiction).** `alpha_composite(bark (120,80,40), skin@128 alpha)` gives `(160,120,80)`, **not in the palette**. Flattened frames are written from palette-index `Grid`s (`anim.py:411`), so with any `opacity<255` layer, M3-A's `alpha_composite(layers)==flattened_frame` (I8.2) and Signal 2 fail by construction.
- **N6 (cross-layer contact semantics, logical).** In M2 the trunk's underpaint extends *under* the right claws. Level 1 validates over "the union of per-layer PartGrid masks", so the right claw's mask overlaps the trunk's. `right_claw_outer.forbidden_contacts: ["trunk"]` then fires wherever the claw is drawn in front of the trunk, unless contact is redefined (composite-visible vs per-layer).

## 5. Blocking issues (required plan changes)

**B1. Canvas-space contracts do not follow motion, and `left-behind` is undefined.** Evidence: section 6.1 `allowed_contact: [40,62,14,16]` and `overlaps.region` are canvas boxes; section 6.3 transforms them only for `flip x`; Issue 5 defines "parent moved" as `M_F(parent) != M_B(parent) via movement`. Any `shift 0,1` bob moves every joint out of its box (`wrong-contact-zone` false positive) and makes `E(p)` stale. N3 shows the evasion. **Required:** (a) make `allowed_contact` and `overlaps` parent-relative, or translate them by the parent's net `rigid_ops` displacement since `fs.base`; (b) define "parent moved" as "the parent has a rigid op in this patch with nonzero net delta", and fire `left-behind` when the unpinned child has none, regardless of child recolours; (c) add tests: a `shift 0,1` bob that stays quiet, a hand deformation without a rigid op that stays quiet, and N3 (graze plus 1-px recolour) that must flag.

**B2. No part-conservation or hole check; the S4 claim is overstated.** Evidence: N1 and N2; Issue 2 failure case (b) and section 2 say S4 is caught "deterministically", but `E(p)` is empty unless the author declared `overlaps`; M2 acceptance 4 and I6.3 promise "0 transparent holes" with no detector. **Required:** add two opt-in-by-anatomy checks: `part-area-drift` (per-part pixel count vs master, with a tolerance field) and `new-hole` (a transparent region enclosed by one part's pixels that was not enclosed transparent in the base, reusing the border-connected idea from `clean.background_mask`). Specify `--hide-layer` acceptance in terms of `new-hole == 0`. Restate S4 detection as "requires declared `overlaps` or the `new-hole` check". Add tests for N1 and N2.

**B3. Multi-layer semantics are contradictory or undefined (N4, N6).** **Required:** (a) define where joint contact, `forbidden_contacts` and `wrong-parent` are evaluated in M2: recommended on the **composite visible PartGrid**, with topology and holes on per-part union masks; (b) resolve `flip x`: recommended **no label swap** (labels stay with pixels; only mirror the boxes), which removes the N4 contradiction and the asymmetric-contract problem, or else forbid `flip x` in Multi-Layer Mode in M2; (c) state the rules for `move`/`copy`/`fill` under `layer` scope on a multi-segment part. Add a negative and a positive test for each.

**B4. `opacity < 255` contradicts I6.1, I8.2 and Signal 2 (N5).** **Required:** in `pixelsmith-layers/1`, reject `opacity != 255` (`LayerError`) and make `visible:false` layers part of neither the f0 invariant nor the flattened output, with a test. Defer translucency to `layers/2`.

**B5. A falsified dependency and an unreproducible piece of evidence.** Evidence: F1 (`pixelsmith_logo/` is gitignored, `.gitignore:22`) and F2. **Required:** remove `forge_logo` from `test_backward_compat_legacy_suite` (or decide to track it, which is a human question), and run the suite on `examples/slime/*` and `evals/corpus/*` only (both tracked). Correct E5 in section 2.3 to the measured result, or drop it. Commit the S1-S4 synthetic fixtures as test data in M1.

**B6. Measurement independence and `.aseprite` gating.** Evidence: section 11.2 Signal 1 (8 clips, no author, no freeze, no baseline); section 9.3 tiers 1 and 3 (same-author verifier, fixtures of unknown provenance). **Required:** (a) the held-out structural corpus is authored by a different session or the human **without seeing the check list**, hashed and committed before M1.3 wiring, with the v0.2.0 result measured on it first (expected: 0 recall); (b) include at least 2 legitimate **deformation** clips (squash/stretch, like the Tree Enemy idle) as false-positive probes; (c) `.aseprite` ships **behind `--aseprite-experimental` by default** until a live Aseprite reopen is recorded by the human. Name the tier-3 fixture source and its licence, or drop tier 3. Label `import_aseprite.lua` "untested; requires Aseprite" in section 13.

## 6. Non-blocking suggestions

- **Early spike (M1.0):** label `examples/tree_enemy/master.parts`, then write `claw_reach` **and** one squash key from the idle using the new commands. Record the command count and any false positives before building validators. This tests U3 cheaply.
- **`restore` usability:** with B1's net displacement tracked, allow `restore U from S` when `U` has only rigid ops since `S` by translating the source (or add `restore ... offset auto`). Otherwise document that Flat-mode `restore` is unusable in bobbing idles and steer authors to M2.
- **Collision default:** consider making `move_part` default to `--over` only for its own parent chain, with `error` for unrelated parts. Otherwise every wrist bob needs a flag.
- **Canonical code registry:** one table of every finding and error code (add `wrong-contact-zone`, `missing-frame-parts`, `frame0-ownership-mismatch`, `approval-invalidated`, `segment-seam-gap`, `part-not-on-layer`).
- **Single source for part chars:** keep chars only in the `.parts` legend (or only in `anatomy.json`), and make the section 6.1 example pass its own schema rules.
- **`--hide-layer`** should write into a subfolder (like `keys/`) so it never overwrites the Unity-imported `NAME.png/NAME.json`.
- **Unknown-key rejection** in `anatomy.json` blocks forward-compatible additions. Prefer rejecting only `approved`/`approval*` keys, plus a schema version bump for new keys.
- **Lock honesty:** state that committed fixture locks are created by the implementer, so they prove integrity, not review.
- **Fix minor citation drift:** `pyproject.toml` is lines 11-12; `resolve_frames` ends at 219; section 7.1's 14 segments vs "18 segments" in M2 acceptance.

## 7. Red-team answers

1. **Goodhart:** the structural checks and the 13 M1 fixtures were designed together, so passing them proves little. B6(a)'s blind, frozen corpus plus deformation false-positive probes is the only guard, and the plan currently lacks it.
2. **Checks pass but the motion still looks bad:** the plan correctly says structural validation is not visual quality (section 11.2) but sets no next step. Add: if the human rejects `claw_reach.gif`, record it in the REPORT and do not start M2 until the M1 authoring flow is revised.
3. **Blind input:** deformation (squash/stretch, rotation) with no rigid op: `left-behind` and `restore` both rely on rigid ops. Also interior holes (N1) and clipped parts (N2). The plan is aware of none of these.
4. **Cheapest falsifying experiment:** the M1.0 spike (label the Tree Enemy parts, write two frames with `move_part`, count commands and false positives), about one hour. It is not in the plan.
5. **Secretly two tasks, and the riskiest:** M1.2 (patch ownership plus `move_part` plus `copy` plus `flip` plus `restore`/ledger) is at least three tasks. M3.2 is a binary writer plus a verifier. The riskiest is the `VacatedLedger`/`restore` machinery; it should be cut or deferred, not merely scheduled early.
6. **Agent behaviour assumptions:** that agents will correctly hand-paint an 18-part `.parts` grid, declare `overlaps`, choose `--with-children` vs `--self-only` and `--over` vs `--under`, and use `own` before every paint. No evidence is offered. The Tree Enemy idle already shows agents falling back to thousands of `set`/`fill` lines.
7. **Existing users:** legacy specs are untouched (V4; `apply_patch` unchanged). A v0.2.0 install silently ignores `"anatomy"` on specs that use only old directives (pre-mortem 9). This is acceptable if documented.
8. **Halve the work:** approve M1 only, without the `VacatedLedger`/`PartLineage`/`restore` machinery (keep `own` paint, plus B2's area/hole checks to catch holes) and without `copy as`/`flip` relabelling. Defer M2/M3 to a re-plan informed by M1 evidence. Drop `layers propose`, the Lua importer and default-on `.aseprite`.
9. **Hardest final-docs claim:** that layered `.aseprite` output is "editable in Aseprite". The only evidence the plan produces is a same-author parser. Only a human reopen substantiates it (B6c).

## 8. Missing tasks, tasks to cut, reordering

**Missing:** M1.0 spike (section 6); blind, frozen structural corpus plus a v0.2.0 baseline (B6); `part-area-drift` and `new-hole` checks (B2); contract translation (B1); M2 contact-evaluation spec plus flip rule (B3); opacity restriction (B4); a code registry; committed S1-S4 fixtures.

**Cut or defer:** Flat-mode `VacatedLedger`/`history_under`/staleness `restore` (defer behind M2, or reduce to translated restore); `flip x` label swap; `layers propose` heuristic; `opacity<255`; default-on `.aseprite`; `import_aseprite.lua` (or label it untested).

**Reordered:**
1. M1.0 spike + blind corpus frozen + v0.2.0 baseline
2. M1.1 schema / `.parts` / lock
3. M1.2a `own` + `move_part` (with B1 translation) + legacy-op ownership
4. M1.3 validators (joints, `left-behind` via rigid ops, topology, `part-area-drift`, `new-hole`) + crops
5. M1.4 CLI + Tree Enemy `claw_reach` + one-shot held-out evaluation, **then human GIF review**
6. M1.2b (optional) `copy as`, `restore` (translated)
7. M2/M3: revise and re-assess after M1 evidence

## 9. Questions for the human (reply `default` to accept)

1. **Scope:** approve **M1 only** now, with M2/M3 re-planned and re-assessed after the M1 report? *Default: yes.*
2. **`flip x` semantics:** keep part labels with their pixels (no `left_*`↔`right_*` swap; only mirror the contract boxes)? *Default: yes (removes the N4 contradiction).*
3. **`.aseprite`:** ship only behind `--aseprite-experimental` until you open a generated file in Aseprite? *Default: yes.*

On the plan's own questions: Q1 track Tree Enemy: yes, but exclude `anims/idle/out/` and keep `examples/player/` untouched. Q2 32-bit RGBA: yes. Q3 mark `UNKNOWN` and fail `unowned-pixels`: yes.

---

PHASE 2 COMPLETE: REVISE. Return to Phase 1 with this assessment; re-assess in a fresh session. (Maximum two revision rounds, then escalate to the human.)
