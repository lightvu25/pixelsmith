# Plan: Measurable Smoothness, Local Motion Analysis, and Real Brief/Style Behavior (`smoothness-and-brief`)

> **Revision Note (Applied Phase 2 Assessment Conditions B1–B5 & Suggestions — `docs/plans/ASSESSMENT-smoothness-and-brief.md`)**
> 1. **B1 (Exact motion-channel combination rule & Task 3 spike gate)**: Replaced ambiguous gated tiers with an explicit **1D scalar-axis union with per-axis amplitude floor (`reversal_min_range = 0.75px`)**. Verified in scratch prototype: `examples/slime/anims/idle` stays `[2, 4]` (no phantom reversal at `f0_1` or `f2_1`), `idle_choppy` stays `[1, 3]`, and `C1` (walk leg spread), `C2` (symmetric squash/stretch), `C3` (internal eye motion), and `C4` (pingpong endpoints) are all detected. Added `C1` to Task 3's negative tests and made the **calibration spike gate** the mandatory first step of Task 3.
> 2. **B2 (`detached-part` opt-in & styled pingpong compatibility note)**: Added `"detached_check": 0` to `DEFAULT_CHECKS` (off for unstyled specs, preserving A5; enabled in `smooth` and `limited` subject to Task 4b's fallback gate, off in `sketch`/`snappy`). Kept `"pop_check": 0` explicit opt-in via `checks` (`"pop_check": 0` in all `STYLE_CHECKS` by default unless explicitly requested). Added unstyled vs styled part-splitting backward-compat tests and a `CHANGELOG.md` note that styled `pingpong` specs now gain endpoint `no-ease` checks.
> 3. **B3 (Measured v0.2.0 baseline, Task 4a / 5 / 4b split, and pre-registered fallback)**: Task 2 now runs the unchanged v0.2.0 linter over both corpora and commits `evals/corpus/baseline_v0_2_0.json` (replacing the 42% estimate). Split Task 4 into **Task 4a** (implementation) and **Task 4b** (one-shot held-out evaluation executed *after* Tasks 5a/5b freeze all lint semantics), with a pre-registered fallback: if clean false positives exceed `1/6` or defect recall falls below `5/6`, `detached_check` and `pop_check` ship explicit `checks` opt-in only (`0` in all `STYLE_CHECKS`) and are labelled experimental.
> 4. **B4 (`animation.fps` disables both `uniform_check` and `ease_check`)**: When `animation.fps` is set in `brief.json`, `anim new --brief` sets both `"uniform_check": 0` and `"ease_check": 0` in `spec.json` and prints a note stating why; Task 6's positive test uses a **reversing** `smooth` animation.
> 5. **B5 (Honest section 5 relabeling, out-of-checklist blind clips, and no unverified "smoother" claim)**: Retitled Section 5 to distinguish code generalization/behavior checks (Signals 1 & 3) from independent human perception (Signal 2). Added 4 out-of-checklist defect clips (straight-line limb path without arc, self-occlusion across torso, zero-overlap stiff pose-to-pose, diagonal outline jaggies) + 1 repeated consistency clip to the blind pack, average-rank Spearman tie handling, count-based targets, and a hard Definition-of-Done rule prohibiting any `README`/`CHANGELOG` claim that animations are visually "smoother" until Signal 2 human ratings exist.
> 6. **Non-blocking improvements applied**: Cut `general.output` plumbing and `guidance` stub-comment clutter; split Task 5 into **5a** (styles/templates/`--keys-only`) and **5b** (`pingpong` GIF + `lint-frames` parity); added cross-drive warning note in Task 1; added translated-and-reshaped negative test in Task 3; added fast-motion false-positive tests (32x32 4–5px leg swing, non-event sword swing, run cycle) in Task 4a; noted Windows testing and `make_dirty.py` transparency in Task 7.

---

## 1. Understanding

### The problem (7 lines)
Animations made with `pixelsmith` v0.2.0 still risk looking mechanical or broken because smoothness detection (`animlint.py`) and auto-retiming (`retime.py`) rely on one signal — the whole-sprite opaque-mask centroid — which is blind to internal motion (eyes/face), symmetric squash/stretch, counter-swinging walk legs, sudden limb pops, detached body parts, and pingpong turnaround endpoints.
Simultaneously, legitimate motions and workflows fail false alarms: `anim build --keys-only` lints rough key poses under strict `smooth` rules, `shift`-based jumps/lunges trigger `redraw-suspected` (73–79% unaligned pixel diff), `snappy` walks scaffold uniform durations that fail `snappy`'s own `uniform-timing` check, `hurt --style smooth` scaffolds 5 frames against a 6-frame minimum, and `pingpong` GIF previews snap instead of reversing.
Finally, several `brief.json` settings (`animation.fps`, `init_image.*`, `general.advanced.*`, `guidance.camera_view`, and CLI override `--no-remove-bg`) are stored without driving `clean` or `anim new`, and `evals/collect.py` cannot evaluate smoothness or compare checks against blind human perception.

### Assumptions and how each will be verified

| # | Assumption | How it will be verified |
|---|---|---|
| A1 | Sprites processed by `animlint` are small pixel-art grids (typically `8x8` to `64x64`, max ~`128x128`), so exact pairwise numpy coordinate distances on changed pixels take `<5ms` per animation without SciPy. | Timed in unit tests on a `64x64` 12-frame spec (`pytest` assertion `< 0.2s`). |
| A2 | Unioning reversals across independent **1D scalar motion axes** (`cx`, `cy`, `span_x`, `span_y`, `lr_dy`, and minority detail-color centroids `<= 30%` opaque area) filtered by a per-axis peak-to-peak amplitude floor (`reversal_min_range = 0.75px`) preserves `[2, 4]` on `slime/idle` (no `f0_1` phantom reversal) while catching `C1`–`C4`. | Verified in scratch prototype (`idle` `[2, 4]`, `idle_choppy` `[1, 3]`, `C1` `[1]`, `C2` `[1, 4]`, `C3` `[2, 4]`, `C4` `[0, 5]`) and gated by the mandatory **Task 3 spike** over `evals/corpus/calibration/`. |
| A3 | Rigid body translation is only intended when `anchor == "none"` or `root_motion == True`; aligning by rounded centroid delta before checking `redraw-suspected` stops false alarms on jumps/lunges without excusing stationary shifts, recolors, or translated-plus-reshaped redraws. | Verified by negative tests (`idle_broken` flags 84%; translated + reshaped sprite flags `redraw-suspected`) and positive tests (`C7` jump, `C10` lunge). |
| A4 | Freezing `evals/corpus/held_out/` and measuring the v0.2.0 baseline in Task 2 *before* implementing Tasks 3–5 prevents tuning thresholds to the test cases, while only blind human ratings (`Signal 2`) can substantiate whether animations actually look smoother. | Git commit order enforces Task 2 freeze and Task 4b post-freeze evaluation; `README`/`CHANGELOG` forbid visual "smoother" claims until `Signal 2` ratings are recorded. |
| A5 | Existing v0.1/v0.2 specs **without `"style"`** must produce identical lint codes to v0.2.0 (`detached_check=0`, `pop_check=0`, `ease_check=0`, `uniform_check=0`, `min_frames=0` by default); styled `pingpong` specs intentionally gain endpoint `no-ease` checks (documented in `CHANGELOG.md`). | Dedicated backward-compatibility tests on unstyled and styled specs (including part-splitting and pingpong specs). |

---

## 2. Evidence

### Files read (all 50 repository text files inspected from disk)
- **Context, docs, CI, packaging**: `AGENTS.md`, `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `pyproject.toml`, `.gitignore`, `.github/workflows/ci.yml`, `docs/plans/README.md`, `unity/README.md`, `unity/Editor/PixelsmithPostprocessor.cs`.
- **Prompts**: `prompts/README.md`, `prompts/context.md`, `prompts/1-plan.md`, `prompts/2-assess-plan.md`, `prompts/3-implement.md`, `prompts/build_mega.py`.
- **Agent skill & references**: `skills/pixelsmith/SKILL.md` (69 lines), `skills/pixelsmith/references/brief.md`, `patch-format.md`, `animation-principles.md`, `reference-prompts.md`, `unity-export.md`.
- **Source (`src/pixelsmith/`)**: `__init__.py`, `palette.py`, `grid.py`, `clean.py`, `lint.py`, `patch.py`, `anim.py`, `animlint.py`, `retime.py`, `templates.py`, `brief.py`, `cli.py`.
- **Examples & evals**: `examples/slime/README.md`, `master.pgrid`, `make_dirty.py`, `anims/idle/{spec.json,f0_1.patch,f1.patch,f1_1.patch,f2.patch}`, `anims/idle_choppy/{spec.json,f1.patch,f3.patch}`, `anims/idle_broken/{spec.json,f1.patch,f2.patch}`, `evals/README.md`, `evals/collect.py`.
- **Tests (`tests/`)**: `conftest.py`, `test_anim.py`, `test_animlint.py`, `test_brief.py`, `test_clean.py`, `test_cli.py`, `test_evals.py`, `test_grid.py`, `test_palette.py`, `test_patch.py`, `test_prompts.py`, `test_retime.py`.

### Baseline commands run and measured numbers
Executed on Windows (CPython 3.12.12 in an isolated `uv venv` with `pip install -e ".[dev]"`, `numpy 2.5.5`, `Pillow 13.0.0`, `pytest 9.2.0`; global Python 3.14 had stale `pixelsmith 0.1.0` installed):

1. **`pytest -q`**: **`1 failed, 184 passed in 15.24s`** (185 total tests).
   - **Real baseline failure found on Windows**: `tests/test_brief.py::test_anim_new_takes_its_settings_from_the_brief` exited `2` (`error: path is on mount 'D:', start on mount 'C:'`) because `src/pixelsmith/templates.py:191` calls `os.path.relpath(Path(master).resolve(), out.resolve())` without catching `ValueError` across drives.
   - **Latent Windows test bug found**: `tests/test_anim.py:14` uses `r["files"][key].split("/")[-1]` instead of `Path(r["files"][key]).name`.
2. **`pixelsmith anim lint examples/slime/anims/idle/spec.json`**:
   `slime_idle: 6 frames, 970ms total | changed per step: 8%, 22%, 35%, 29%, 29% | loop seam 7% | OK: no consistency warnings`.
3. **`pixelsmith anim lint examples/slime/anims/idle_choppy/spec.json`**:
   `slime_idle_choppy: 4 frames, 640ms total` + 3 warnings: `too-few-frames`, `no-ease` (`f1`), `no-ease` (`f3`).
4. **`pixelsmith anim lint examples/slime/anims/idle_broken/spec.json`**:
   `slime_idle_broken: 4 frames, 560ms total` + 5 warnings: `redraw-suspected` x2 (`84%`), `baseline-moved` (`f1`), `flicker` (`f2` `(2,2)`), `loop-duplicate`.
5. **`pixelsmith anim build examples/slime/anims/idle/spec.json -o <scratch>/out --strict`**: Built 6 frames, exited `0`.
6. **`pixelsmith brief init` + `pixelsmith brief ask`**: Listed 3 required fields first (`description`, `size`, `palette`), then 12 optional fields with options and defaults.
7. **`README.md` clean demo audit (`C14`)**: `examples/slime/make_dirty.py` outputs transparent alpha; only after compositing onto opaque white does `clean_image(..., colors=5, remove_bg=True)` produce `256x256 -> 16x16, detected-scale-16, 5 colors, background removed (47% of the image)`. `README.md:37` overstates that `make_dirty.py` itself generates the opaque background.

### Adversarial failure cases constructed and run (Step 3 evidence)

| ID | Input constructed | Expected | Actual (measured) | Why it matters |
|---|---|---|---|---|
| **C1** | 32x32 knight 6-frame `smooth` walk where left & right legs counter-swing symmetrically with **5px leg pops** (`f0->f1`, `f3->f4`) and unheld `100ms` leg extremes | Flagged for un-eased leg extremes (`no-ease`) and limb pop (`part-pop` when opted in) | **`codes=[]` (0 warnings)**; `centroid_steps=[0.0, 0.0, 0.0, 0.65, 0.27, 0.41]`, `reversals=[4]` (misses `f1` completely) | Walk cycles cancel horizontal centroid (`-dx` + `+dx` = 0); even when minor overlap creates a blip at `f4`, symmetric contact extremes (`f1`) and 5px jumps pass silently. |
| **C2** | 16x16 centered 8x8 block 6-frame `smooth` symmetric squash/stretch (`anchor="none"`, unheld extremes `f1`, `f4` at `100ms` vs `140ms`) | Detect reversals at `f1` and `f4`; flag `no-ease` | **`codes=[]` (0 warnings)**; `centroid_steps=[0, 0, 0, 0, 0, 0]`, `reversals=[]` | Sprite stretches visibly on 4 steps while centroid stays `(7.5, 7.5)`; both `no-ease` and `retime --hold-extremes` do nothing. |
| **C3** | 16x16 slime 6-frame `smooth` internal eye motion (eyes move 2px up/down inside opaque body; extremes `f2`, `f4` at `90ms` vs `140ms`) | Detect reversals at `f2` and `f4`; flag `no-ease` | **`codes=[]` (0 warnings)**; `centroid_steps=[0, 0, 0, 0, 0, 0]`, `reversals=[]` | `_centroid()` only checks `g.data >= 0`, making internal feature motion (`0.0px`) invisible to `no-ease` and `retime`. |
| **C4** | 6-frame `smooth` `direction="pingpong"` shifting `0..-5px` with unheld `100ms` endpoints (`f0`, `f5`), built to GIF + `retime --hold-extremes 1.6` | Reversals `[0, 5]` flagged for `no-ease`; `retime` holds `f0` & `f5`; GIF plays 10 pingpong frames (`0..5..1`) | **`codes=[]`, `reversals=[]`**, `retime` unchanged, **`gif_n_frames=6`** (snaps `-5px -> 0px`) | `reversal_frames` skips `0` and `n-1` when `cyclic=False`, breaking `no-ease` and `retime` on pingpong; `write_gif` writes forward-only frames. |
| **C5** | Clean `examples/slime/anims/idle/spec.json` built with `anim build --keys-only --strict` (documented sketch pass) | **PASS** (`exit_code=0`, 0 warnings) | **`exit_code=1`**, flags `redraw-suspected` (47%), `too-few-frames` (3 < 6), `no-ease` x2 | `cmd_anim_build` lints stripped key poses under `smooth` thresholds instead of `sketch`. |
| **C6** | 6-frame `walk` scaffolded with `--style snappy` and valid leg patches | **PASS** (0 warnings) | Flags **`WARN [uniform-timing]`** (`[90, 90, 90, 90, 90, 90]`) | `walk` and `run` have flat template timings and no `events`, failing `snappy`'s own `uniform_check=1`. |
| **C7** | Clean 6-frame `smooth` slime jump (`anchor="none"`, crouch `180ms` -> `shift 0,-2`..`-5` `200ms` -> `-1`) | **PASS** (0 warnings) | Flags **`WARN [redraw-suspected]` on all 5 steps** (`79%, 73%, 54%, 73%, 73%`) | Unaligned canvas diff treats rigid 2px `shift` translations on `16x16` sprites as 73–79% redraws. |
| **C8** | `hurt` template scaffolded with default `--style smooth` (`3 keys + 2 inbetweens = 5 frames`) | **PASS** `too-few-frames` | Flags **`WARN [too-few-frames]`** (`5 < 6`) | Non-looping 3-key `hurt` has only 2 gaps (`5` frames), guaranteed `< 6` under `smooth`. |
| **C9** | 32x32 knight 6-frame `smooth` anim where `move 12,6,8,8 by 0,-2` detaches head 2–3px off torso without refilling neck row | Flagged for split body part (`detached-part` under `smooth`) | **0 `detached-part` warnings** (splits from 1 component into 2 large components silently) | Forgetting to refill a row vacated by `move` splits the character in two; `animlint` never checks `lint.components()`. |
| **C10** | 5-frame `snappy` knight melee attack (`root_motion=True`) with `shift 4,0` lunge + `6x3` smear | **PASS** (0 warnings) | Flags **`WARN [redraw-suspected]`** (`62.9% > 60%`) | Unaligned pixel diff penalizes `root_motion` lunges as redraws. |
| **C11** | `brief set fps=10 style=limited colors=5` -> `anim new --brief` & `clean --brief` | `anim new` sets `100ms` frames; `clean` uses 5 colors; `--no-remove-bg` overrides brief | `durations=[240, 140, 140, 140]`; `advanced.colors` ignored; no `--no-remove-bg` flag | Promised `brief.json` settings are ignored or un-overridable from CLI. |
| **C12** | `anim lint-frames` (used by `evals/collect.py`) on exported PNGs of `idle_choppy` | Can check smoothness when `--style smooth` and timings are provided | **`codes=[]` (0 warnings)** — ties `idle` | `lint_png_frames` lacks `style` and hardcodes `100ms`, making `evals/collect.py` blind to smoothness. |
| **C13** | 2-frame eye blink (`900ms` open, `90ms` closed) under `style="limited"` | **PASS** (`animation-principles.md:48` says `idle: 2-4 frames`) | Flags **`WARN [too-few-frames]`** (`2 < 3`) | `STYLE_CHECKS["limited"]["min_frames"] = 3` contradicts `animation-principles.md`. |

---

## 3. Options

### Option 1 ("Do less"): Bug Fixes, Brief Wiring, and Doc Audit Only (Areas A + E, no C/B)
- **Benefits**: Smallest code change (~110 LOC); zero risk of false positives from new motion signals.
- **Costs / Risks**: Leaves `C1`–`C3` and `C9` completely undetected and leaves `anim retime --hold-extremes` a no-op whenever whole-sprite opaque centroid cancels out.
- **Decision**: **Rejected as standalone** (its bug fixes are kept inside Option 3, but stopping here misses the core motion blind spots).

### Option 2: Automated Pixel/Patch In-Between Synthesizer (`pixelsmith anim tween` — Area A + Heavy B)
- **Benefits**: Reduces manual in-between authoring on multi-pixel translations.
- **Costs / Risks**: High complexity (~400 LOC) and high risk of smearing `1px` outlines/pupils or collapsing `0.5 * 1px` moves into duplicate frames (Lesson #6) before motion checks are reliable enough to catch bad tweens.
- **Decision**: **Rejected for this phase.**

### Option 3 (Chosen): Audit & Harden + Amplitude-Floored 1D Multi-Channel Motion Analysis + Opt-In Local Checks + Trimmed Brief Wiring + Frozen Corpus & Blind Rating Pack (Areas A + C + trimmed E + D-core)
- **Benefits**: Fixes all verified v0.2.0 bugs (`C4`–`C8`, `C10`–`C14`, Windows cross-drive crash), upgrades **both** `anim lint` and `anim retime --hold-extremes` via a mathematically clean 1D scalar-channel union rule (`C1`–`C4`), adds opt-in `detached-part` and `part-pop` checks with pre-registered fallback gates, wires real `brief.json` behavior without speculative dead plumbing, and grounds visual quality claims strictly on blind human ratings.
- **Costs / Risks**: Multi-channel reversals and `detached-part` could still flag unusual animations; mitigated by Task 3's spike gate, `detached_check=0` on unstyled/`sketch`/`snappy` specs, `pop_check=0` as explicit `checks` opt-in, and Task 4b's pre-registered held-out fallback.
- **Decision**: **Selected.**

### Option 4: Combined Everything Scope (Option 3 + `parts` Schema & `anim tween` + Live LLM Benchmarks)
- **Decision**: **Rejected** (doubles scope and couples speculative schema changes with foundational measurement fixes).

---

## 4. Chosen Approach and Scope

### Exact multi-channel motion & reversal specification (Condition B1)
Given resolved grids $g_0, \dots, g_{N-1}$:
1. **Extract independent 1D scalar channels** (each an array of length $N$ in pixel units):
   - `cx`, `cy`: whole-sprite opaque centroid $(x, y)$.
   - `span_x`, `span_y`: $2 \cdot \operatorname{std}(x_{\text{opaque}})$ and $2 \cdot \operatorname{std}(y_{\text{opaque}})$ (captures symmetric squash/stretch `C2` and symmetric walk leg spread `C1` without orthogonal X/Y cross-coupling).
   - `lr_dy`: $0.5 \cdot (\bar{y}_{x < c_{x,0}} - \bar{y}_{x \ge c_{x,0}})$ when both halves have opaque pixels (captures opposing left/right vertical limb swings).
   - `c<k>_x`, `c<k>_y`: centroid $(x, y)$ of each palette color $k$ that has $\ge 2$px in **every** frame and average area $\le 30\%$ of average opaque area (when $\ge 2$ common colors exist; captures internal detail motion like eyes `C3` while excluding majority body fill).
2. **Per-channel amplitude floor**: A channel is **active** iff $\operatorname{ptp}(\text{vals}) = \max(\text{vals}) - \min(\text{vals}) \ge \text{reversal\_min\_range}$ (default `0.75` px, configurable via `checks.reversal_min_range`). This screens out sub-pixel background-refill jitter (e.g. `span_x = 0.439` and `c1_x = 0.317` on `slime/idle`).
3. **Per-channel 1D reversals**: On each active channel with step differences $\Delta_i = \text{vals}_{i+1} - \text{vals}_i$ (wrapping $N-1 \to 0$ when `cyclic=True`):
   - If `pingpong=True` and $N \ge 2$: frame `0` reverses if $|\Delta_0| \ge \text{min\_px}$; frame $e \in \{1,\dots,N-2\}$ reverses if $|\Delta_{e-1}| \ge \text{min\_px} \land |\Delta_e| \ge \text{min\_px} \land \Delta_{e-1}\cdot\Delta_e < 0$; frame $N-1$ reverses if $|\Delta_{N-2}| \ge \text{min\_px}$.
   - Otherwise ($N \ge 3$): frame $e \in (\{0,\dots,N-1\} \text{ if cyclic else } \{1,\dots,N-2\})$ reverses if $|\Delta_{e-1}| \ge \text{min\_px} \land |\Delta_e| \ge \text{min\_px} \land \Delta_{e-1}\cdot\Delta_e < 0$.
4. **Union rule**: `reversal_frames` returns the sorted **union** of reversing frame indices across all active channels. In `no-ease`, an extreme $e$ is considered `slowed` if on every active channel that reverses at $e$, $\min(|\Delta_{e-1}|, |\Delta_e|) \le 0.7 \cdot \operatorname{median}(\{|\Delta| \ge \text{min\_px}\})$.

### In scope
1. **Cross-platform & output fixes (Task 1)**: Cross-drive `os.path.relpath` fallback in `templates.py` (with printed portability note on stderr when an absolute path is written), `files["diff"] = None` on 1-frame builds, `Path(...).name` in `test_anim.py`.
2. **Frozen corpora, measured v0.2.0 baseline, & blind rating tools (Task 2)**: `evals/corpus/calibration/` ($N=10$), frozen `evals/corpus/held_out/` ($N=12$), 4 out-of-checklist blind clips, committed `evals/corpus/baseline_v0_2_0.json`, `evals/blind_pack.py`, and `evals/score_ratings.py`.
3. **1D multi-channel reversals (spike-gated) & shift-aligned `redraw-suspected` (Task 3)**: Shared across `animlint.py` and `retime.py`, plus integer-shift alignment for `redraw-suspected` when `anchor == "none"` or `root_motion == True`.
4. **Opt-in local defect checks (Task 4a) & post-freeze evaluation (Task 4b)**:
   - `detached-part`: controlled by `"detached_check": 0` in `DEFAULT_CHECKS` (enabled `1` in `STYLE_CHECKS["smooth"]` and `STYLE_CHECKS["limited"]`, `0` in `sketch`/`snappy`/unstyled; `"detached_tolerance": 0` default, `2` in `death` template; subject to Task 4b fallback).
   - `part-pop`: controlled by `"pop_check": 0` in `DEFAULT_CHECKS` **and** `0` in all `STYLE_CHECKS` (explicit opt-in via `"checks": {"pop_check": 1}`, with size-scaled `max_step_px = max(spec.check("max_step_px"), round(0.10 * max(w, h)))` where default `max_step_px = 3.0`, skipped on `events` frames).
5. **Style/scaffold fixes (Task 5a) & pingpong GIF / `lint-frames` parity (Task 5b)**: `--keys-only` uses `sketch` profile; rhythmic `walk`/`run`/`snappy` scaffold timings; `hurt --style smooth` and `limited` `min_frames=2`; `write_gif` pingpong expansion (`0..N-1..1`); `lint-frames --style/--timings` + `evals/collect.py` support.
6. **Trimmed `brief.json` consumption (Task 6)**: `animation.fps` (sets constant durations + disables **both** `uniform_check` and `ease_check` with printed note), `guidance.camera_view == "top-down"` (`anchor = "none"`), `clean` optional `image` from `init_image.path`, `general.advanced.colors`, `--no-remove-bg`, `--style-file` on `anim new`, `brief show` printing `advanced`.
7. **Honest docs & fresh-venv check (Task 7)**: Update `README.md`, `CHANGELOG.md`, `SKILL.md` (`<= 110` lines), and `references/` with verified claims only.

### Explicitly out of scope (including items cut per Assessment)
- **Automated pixel/patch tween generation (Area B)**.
- **`general.output` JSON/CLI plumbing and `guidance` stub-comment headers** (cut per Assessment Section 7: `general.output` remains documented honestly as an MCP/agent prompt hint in `references/brief.md`).
- **`part-pop` as a default-on style check** (ships explicit opt-in via `checks.pop_check=1`).
- **Live multi-agent LLM benchmark runs, native `.aseprite` binary writer, Unity/C# compilation, and 4/8-way sheets**.

---

## 5. Evaluation and Verification Design (Separating Code Regression from Independent Human Judgment)

Per Condition B5, only **Signal 2** is an independent test of visual smoothness; Signals 1 and 3 are non-independent code generalization and behavior checks:

### Signal 1: Held-Out Generalization & Regression Corpus (*Author-labelled; checks threshold generalization, not visual quality*)
- **Setup (Task 2)**: Commit `evals/corpus/calibration/` ($N=10$) and frozen `evals/corpus/held_out/` ($N=12$ unseen animations across **4 new masters**: `24x24` beetle, `32x32` top-down mage, `16x16` lantern orb, `32x32` fencer; **6 clean** and **6 defective**), and immediately record the unchanged v0.2.0 linter results in `evals/corpus/baseline_v0_2_0.json`.
- **One-shot evaluation & fallback rule (Task 4b, after all lint semantics freeze in Task 5b)**: Evaluate `held_out/` once with zero post-hoc threshold edits:
  - **Target**: **$\ge 10/12$** exact pass/fail match, **$\le 1/6$** clean false positives, **$\ge 5/6$** defect recall (reported both for default `STYLE_CHECKS` and with explicit `pop_check=1`).
  - **Pre-registered fallback**: If default `STYLE_CHECKS` produces **`> 1/6` clean false positives** or **`< 5/6` defect recall**, `detached_check` drops out of `STYLE_CHECKS` to explicit `checks`-only opt-in (`0` everywhere by default), and `README.md` labels both `detached-part` and `part-pop` opt-in/experimental.

### Signal 2: Blind Human Smoothness Rating Pack (*Sole independent measure of visual smoothness; pending human rating*)
- **Setup**: `python evals/blind_pack.py ... -o out/blind_pack --seed 42` builds an anonymized static HTML page containing **21 shuffled clips** (`clip_01.gif`..`clip_21.gif` at `8x` nearest-neighbor scale):
  - **16 matched-pair clips (8 pairs)**: choppy vs smooth/retimed versions across idle, pingpong, symmetric squash, internal motion, leg-pop walk, detached-neck bob, uniform vs rhythmic walk, choppy vs smooth run — shuffled with a **non-adjacency constraint** so matched twins never appear side-by-side.
  - **4 out-of-checklist defect clips** (defects we did **not** build checks for: straight-line limb path lacking an arc, arm occluded across torso with unchanged silhouette, zero-overlap stiff pose-to-pose with eased timing, diagonal outline staircase shimmer; plus `--extra-dir` support so the human can blind-mix external clips).
  - **1 repeated duplicate clip** to check intra-rater consistency (`|score_A - score_B| <= 1`).
- **Scoring (`evals/score_ratings.py`)**: Uses **average ranks for tied 1–5 scores** in Spearman $\rho$, reports **raw counts** (not percentages) at small $N$:
  - **Targets**: **$\ge 7/8$ pairs** where the smooth/retimed clip beats or ties-above its defective twin (`>= 6/8` strict wins); **$\ge 12/16$ matched clips** agreeing between `human_score >= 4` and `0 smoothness/defect warnings`; Spearman $\rho \le -0.50$ across all 20 unique clips.
  - **Disagreement rule (Red-Team Q2)**: If lint-clean / human-low (`human_score <= 2` while `warnings == 0`) disagreements exceed **`5/20` clips (`25%`)**, smoothness checks must be labelled experimental in `README.md` and new heuristics kept explicit opt-in.
  - **Documentation gate (B5)**: Neither `README.md` nor `CHANGELOG.md` may claim animations are "smoother" until `Signal 2` ratings are recorded.

### Signal 3: Deterministic Behavior / Output Delta Check (*Unit behavior check, satisfied by construction*)
- Automated tests confirming `anim retime --hold-extremes 1.6` rewrites reversal durations on `C1`–`C4`, `anim new --brief` applies `fps` and `camera_view`, and `write_gif` outputs `2K - 2` frames for $K$-frame `pingpong` specs ($K \ge 3$).

---

## 6. Work Breakdown (Reordered per Assessment Section 8)

### Task 1: Cross-platform baseline & 1-frame output-path fixes (Size: **S**)
- **Goal**: Make `pytest -q` pass 100% on Windows, warn clearly when cross-drive `master` falls back to an absolute POSIX path, and fix 1-frame `diff` path reporting.
- **Files touched**: `src/pixelsmith/templates.py`, `src/pixelsmith/anim.py`, `src/pixelsmith/cli.py`, `tests/test_anim.py`, `tests/test_brief.py`.
- **CLI / format changes**: `build()["files"]["diff"]` becomes `None` when `< 2` frames (`cli.py` omits printing `diff:` when `None`); cross-drive `scaffold()` writes `Path(master).resolve().as_posix()` and prints a 1-line portability note to `stderr`.
- **Tests to write**:
  - *Regression / negative*: `test_scaffold_cross_mount_falls_back_with_note` (monkeypatches `os.path.relpath` to raise `ValueError`, confirming crash before fix and POSIX fallback + stderr note after fix); `test_single_frame_build_omits_nonexistent_diff_file`.
  - *Positive*: `test_brief.py::test_anim_new_takes_its_settings_from_the_brief` passes on Windows; `test_anim.py` uses `Path(r["files"][key]).name`.
- **Acceptance check**: `pytest -q` -> `0 failed` (`>= 187 passed`).
- **Dependencies**: None. **Rollback**: `git revert <commit>`.

### Task 2: Freeze corpora, commit measured v0.2.0 baseline, and build blind rating tools (Size: **M**)
- **Goal**: Commit `evals/corpus/{calibration,held_out,blind_extra}`, record the exact measured v0.2.0 baseline (`evals/corpus/baseline_v0_2_0.json`), and build `evals/blind_pack.py` + `evals/score_ratings.py`.
- **Files touched**: `evals/corpus/README.md`, `evals/corpus/masters/*.pgrid`, `evals/corpus/calibration/**`, `evals/corpus/held_out/**`, `evals/corpus/blind_extra/**` (4 out-of-checklist clips), `evals/corpus/baseline_v0_2_0.json`, `evals/blind_pack.py`, `evals/score_ratings.py`, `evals/README.md`, `tests/test_evals.py`.
- **CLI / format changes**: Standalone scripts `evals/blind_pack.py` and `evals/score_ratings.py` (tie-aware average-rank Spearman $\rho$, non-adjacent twin shuffle, 1 repeated consistency clip, raw count output).
- **Tests to write**:
  - *Positive*: All 26 corpus specs resolve cleanly; `baseline_v0_2_0.json` matches live v0.2.0 lint output before Tasks 3–5; `blind_pack.py` produces 21 anonymized GIFs where no matched twins are adjacent (`|idx_a - idx_b| > 1`) and 1 clip is repeated; `score_ratings.py` computes exact counts and tied-rank Spearman $\rho$ on a synthetic tied-score fixture.
  - *Negative*: `blind_pack.py` fails on empty input; `score_ratings.py` rejects missing clip IDs or ratings outside `1..5`.
- **Acceptance check**: `pytest tests/test_evals.py -q && python evals/blind_pack.py evals/corpus/calibration evals/corpus/blind_extra -o out/test_pack --seed 42` -> exits `0`.
- **Dependencies**: Task 1. **Rollback**: `git revert <commit>`.

### Task 3: Calibration spike gate, 1D multi-channel reversals (`animlint` + `retime`), and shift-aligned `redraw-suspected` (Size: **M**)
- **Goal**: (1) Run mandatory **spike gate** verifying the Section 4 1D amplitude-floored channel union rule over `evals/corpus/calibration/` (`C1`–`C4` reversals detected, `slime/idle` == `[2, 4]`, zero phantom reversal at `f0_1`; **if spike fails, stop and ask the human**). (2) Land the rule in `animlint.py` + `retime.py` and integer-shift alignment for `redraw-suspected` when `anchor == "none"` or `root_motion == True`.
- **Files touched**: `src/pixelsmith/anim.py`, `src/pixelsmith/animlint.py`, `src/pixelsmith/retime.py`, `tests/test_animlint.py`, `tests/test_retime.py`.
- **CLI / format changes**: Adds `"reversal_min_range": 0.75` to `DEFAULT_CHECKS` and `"active_channels"` list to `report["metrics"]`.
- **Tests to write**:
  - *Negative*: `C1` counter-swinging walk, `C2` symmetric squash/stretch, `C3` internal eye motion, and `C4` smooth pingpong all flag `no-ease`; `idle_broken` still flags 84% `redraw-suspected`; a frame with `anchor="none"` that is **both translated (`shift 0,-3`) AND reshaped (>45% body silhouette/pixels changed)** still flags `redraw-suspected`.
  - *Positive*: `examples/slime/anims/idle` keeps `reversals == [2, 4]` and `0` warnings; `C7` jump and `C10` lunge have `0` `redraw-suspected` warnings; `retime(..., hold_extremes=1.6)` holds extremes on `C1`–`C4` and clears `no-ease`.
- **Acceptance check**: `pytest tests/test_animlint.py tests/test_retime.py -q && pixelsmith anim lint examples/slime/anims/idle/spec.json --strict` -> exits `0`.
- **Dependencies**: Task 2. **Rollback**: `git revert <commit>`.

### Task 4a: Implement opt-in `detached-part` and `part-pop` checks (Size: **M**)
- **Goal**: Add `detached-part` (`detached_check` default `0`, enabled in `smooth`/`limited`) and explicit opt-in `part-pop` (`pop_check` default `0` everywhere, size-scaled `max_step_px`), tested on both defects and legitimate fast motion.
- **Files touched**: `src/pixelsmith/anim.py`, `src/pixelsmith/animlint.py`, `src/pixelsmith/templates.py`, `tests/test_animlint.py`.
- **CLI / format changes**: `DEFAULT_CHECKS` adds `"detached_check": 0`, `"detached_tolerance": 0`, `"pop_check": 0`, `"max_step_px": 3.0`; `STYLE_CHECKS["smooth"]` and `["limited"]` add `"detached_check": 1`; `TEMPLATES["death"]["checks"]` adds `"detached_tolerance": 2`.
- **Tests to write**:
  - *Negative*: `C9` detached head under `style="smooth"` flags `detached-part` naming `f1`; `C1` 5px leg pop with `checks={"pop_check": 1}` flags `part-pop` with `(x,y)` coordinates.
  - *Positive & backward-compat*: Unstyled spec (`style=None`) that splits into 3 parts emits **0** `detached-part` warnings, whereas the same spec with `style="smooth"` flags `detached-part` (B2 test); Rayman-style 3-part master staying at 3 parts passes `smooth`; legitimate fast motions (32x32 walk with 4px leg swing, non-event sword swing within step budget, 6-frame run cycle, and `hit`-event smear) pass without false positives (`pop_check=1` kept explicit opt-in if 4–5px walk swing trips it).
- **Acceptance check**: `pytest tests/test_animlint.py -q` -> exits `0`.
- **Dependencies**: Task 3. **Rollback**: `git revert <commit>`.

### Task 5a: Style profiles, `--keys-only` sketch pass, and template duration/frame fixes (Size: **S**)
- **Goal**: Fix `--keys-only` false alarms (`C5`), rhythmic non-uniform `walk`/`run`/`snappy` scaffold timings (`C6`), `hurt --style smooth` `min_frames` (`C8`), and `limited` `min_frames=2` (`C13`).
- **Files touched**: `src/pixelsmith/anim.py`, `src/pixelsmith/templates.py`, `src/pixelsmith/cli.py`, `tests/test_anim.py`, `tests/test_animlint.py`, `tests/test_cli.py`.
- **CLI / format changes**: `--keys-only` lints with `style="sketch"` (explicit `spec.checks` still win); `STYLE_CHECKS["limited"]["min_frames"] = 2`; `walk`/`run` get varied Contact/Down/Passing timings (`120,110,90,...` / `80,70,90,...`) and eventless `snappy` scaffolds hold `f0` `+20ms`; non-looping `smooth` scaffolds with `<6` total frames set `checks.min_frames = len(frames)`.
- **Tests to write**:
  - *Negative*: `--keys-only --strict` still flags `unfilled-patch` and `baseline-moved` on broken key poses; 1-frame `limited` spec still flags `too-few-frames`.
  - *Positive*: `pixelsmith anim build examples/slime/anims/idle/spec.json --keys-only --strict` exits `0` (`C5`); `snappy` `walk`/`run` pass `uniform-timing` (`C6`); `hurt --style smooth` passes `too-few-frames` (`C8`); 2-frame `limited` blink passes (`C13`).
- **Acceptance check**: `pixelsmith anim build examples/slime/anims/idle/spec.json -o out/keys_check --keys-only --strict && pytest -q` -> exits `0`.
- **Dependencies**: Task 4a. **Rollback**: `git revert <commit>`.

### Task 5b: Pingpong GIF expansion and `lint-frames` / `evals/collect.py` parity (Size: **S**)
- **Goal**: Expand `pingpong` specs (`N >= 3`) to `2N - 2` frames in `write_gif` (`C4`) and add `--style` + GIF/sidecar JSON duration reading to `lint-frames` and `evals/collect.py` (`C12`).
- **Files touched**: `src/pixelsmith/anim.py`, `src/pixelsmith/animlint.py`, `src/pixelsmith/cli.py`, `evals/collect.py`, `tests/test_anim.py`, `tests/test_cli.py`, `tests/test_evals.py`.
- **CLI / format changes**: `pixelsmith anim lint-frames` adds `--style` and `--timings PATH` (and accepts a `.gif` directly or auto-reads sidecar `NAME.json` durations); `write_gif` expands `pingpong` while `NAME.png` + `NAME.json` stay at `N` unique frames.
- **Tests to write**:
  - *Negative*: `lint-frames --style smooth` on `idle_choppy` PNGs + sidecar JSON (or `.gif`) flags `too-few-frames` and `no-ease` (`C12`).
  - *Positive*: 6-frame `pingpong` spec writes 10 GIF frames (`0..5..1`) and 6 sheet frames (`C4`); `lint-frames` without `--style` preserves exact v0.2.0 unstyled behavior.
- **Acceptance check**: `pytest tests/test_anim.py tests/test_cli.py tests/test_evals.py -q` -> exits `0`.
- **Dependencies**: Task 5a. **Rollback**: `git revert <commit>`.

### Task 4b: One-shot evaluation on frozen `evals/corpus/held_out/` and fallback gate (Size: **S**)
- **Goal**: With **all lint semantics frozen** after Task 5b, run the single untuned evaluation on `evals/corpus/held_out/`, compare against `evals/corpus/baseline_v0_2_0.json`, and apply the pre-registered fallback if needed.
- **Files touched**: `tests/test_evals.py` (records frozen benchmark test), plus `src/pixelsmith/anim.py` *only* if fallback triggers (setting `detached_check: 0` in `STYLE_CHECKS`).
- **CLI / format changes**: None (unless fallback disables default-style `detached_check`).
- **Tests to write**:
  - *Positive / negative*: `test_held_out_corpus_improves_over_v0_2_0_baseline` verifies exact confusion counts on `calibration/` and `held_out/` vs `baseline_v0_2_0.json` without modifying any `held_out/` file.
- **Acceptance check**: `pytest tests/test_evals.py -q` -> exits `0`; exact counts logged in `docs/plans/PROGRESS-smoothness-and-brief.md`.
- **Dependencies**: Tasks 2, 3, 4a, 5a, 5b. **Rollback**: `git revert <commit>`.

### Task 6: Trimmed `brief.json` wiring (Size: **M**)
- **Goal**: Make `animation.fps`, `guidance.camera_view`, `init_image.path`, `general.advanced.colors`, `--no-remove-bg`, `--style-file`, and `brief show` (`advanced`) work end-to-end without dead metadata plumbing.
- **Files touched**: `src/pixelsmith/brief.py`, `src/pixelsmith/templates.py`, `src/pixelsmith/cli.py`, `tests/test_brief.py`, `tests/test_cli.py`.
- **CLI / format changes**:
  - `anim new --brief [--style-file F]`: applies `style.json` defaults; `animation.fps` sets constant `_r10(1000/fps)` durations, sets `"uniform_check": 0` **and** `"ease_check": 0` in `spec.json`, and prints `(constant N fps: disabled uniform-timing and no-ease checks)` (B4); `guidance.camera_view == "top-down"` defaults `anchor` to `"none"`.
  - `clean [image] -o OUT [--brief F] [--no-remove-bg]`: `image` optional when `--brief` has `init_image.use=True` and `init_image.path`; `--no-remove-bg` overrides brief's `remove_background=True`; `general.advanced.colors` sets color count when palette is unset.
  - `brief show`: prints `advanced: key=val ...` when `general.advanced` is non-empty.
- **Tests to write**:
  - *Negative*: `pixelsmith clean -o out.pgrid` without `image` or `init_image.path` exits `2`; nonexistent `init_image.path` exits `2` naming path; without `fps`, reversing `smooth` spec at constant `100ms` still fails `no-ease`.
  - *Positive*: Reversing 6-frame `smooth` animation scaffolded via `brief set fps=10` prints the disable note and passes `anim lint --strict` (`0` warnings, B4); `camera=top-down` sets `"anchor": "none"`; `init=ai.png colors=5` + `--no-remove-bg` cleans 5 colors keeping background; `--style-file` supplies `ppu`; `brief show` prints `advanced: colors=5`.
- **Acceptance check**: `pytest tests/test_brief.py tests/test_cli.py -q` -> exits `0`.
- **Dependencies**: Task 1, Task 5a. **Rollback**: `git revert <commit>`.

### Task 7: Docs honesty audit, lean `SKILL.md`, blind pack build, and fresh-venv zip check (Size: **S**)
- **Goal**: Update `README.md`, `CHANGELOG.md`, `skills/pixelsmith/SKILL.md` (`<= 110` lines), and `references/` with verified facts only; build `out/blind_pack/` for human rating; run clean zip -> fresh-venv check.
- **Files touched**: `README.md`, `CHANGELOG.md`, `skills/pixelsmith/SKILL.md`, `skills/pixelsmith/references/brief.md`, `skills/pixelsmith/references/animation-principles.md`, `tests/test_prompts.py`.
- **Required doc updates**:
  - Fix `README.md` `make_dirty.py` wording (transparent output, composited onto white for the demo).
  - Update platform note: tested locally on Linux and Windows (Python 3.12); macOS and Python 3.9 are configured in CI.
  - Note in `README.md` Limitations: whether agents follow `SKILL.md` reliably has not been measured yet, and motion checks remain blind to limb arcs, self-occlusion across the torso, rotation, and palette cycling.
  - Note in `CHANGELOG.md`: styled `pingpong` specs (`smooth`) now check endpoint reversals (`no-ease`).
  - **Strict B5 gate**: Make **zero** claim that animations are visually "smoother" or "better" until Signal 2 human ratings exist.
- **Tests to write**:
  - *Positive*: `SKILL.md` line count `<= 110`; `bad_commands(SKILL.md) == []` and `bad_commands(README.md) == []`.
  - *Negative*: `test_command_checker_can_fail` remains green.
- **Acceptance check**: Full verification script in Section 8 exits `0`.
- **Dependencies**: Tasks 1–6, 4b. **Rollback**: `git revert <commit>`.

---

## 7. Backward Compatibility

1. **Unstyled v0.1 / v0.2 specs (`style: null` / omitted)**:
   - `detached_check=0`, `pop_check=0`, `ease_check=0`, `uniform_check=0`, `min_frames=0` in `DEFAULT_CHECKS`.
   - Unstyled specs (including `idle_broken` and unstyled specs that split into multiple parts) emit the **exact same warning codes** as v0.2.0.
2. **Existing styled specs (`examples/slime/anims/idle` and `idle_choppy`)**:
   - 1D amplitude-floored union keeps `idle` at `reversals=[2, 4]` (`0` warnings) and `idle_choppy` at `reversals=[1, 3]` (`too-few-frames`, `no-ease` x2).
   - **Intentional styled change (documented in `CHANGELOG.md`)**: `smooth` + `direction: "pingpong"` specs now detect turnaround reversals at frame `0` and frame `N-1` (fixing `C4`), which may add `no-ease` warnings on previously unheld smooth pingpong endpoints.
3. **Existing CLI invocations & JSON outputs**: All existing positional arguments, flags, and `NAME.json` keys continue working unchanged.
4. **Proof tests**: Unstyled minimal spec, unstyled vs styled part-splitting spec (B2), and existing `slime` suite tested in `tests/test_animlint.py` and `tests/test_cli.py`.

---

## 8. Verification Plan

```powershell
# 1. Full test suite and strict example checks in dev venv
pytest -q
pixelsmith anim lint examples/slime/anims/idle/spec.json --strict
pixelsmith anim build examples/slime/anims/idle/spec.json -o out/verify_idle --strict
pixelsmith anim build examples/slime/anims/idle/spec.json -o out/verify_idle --keys-only --strict
pixelsmith anim lint examples/slime/anims/idle_choppy/spec.json
pixelsmith anim lint examples/slime/anims/idle_broken/spec.json

# 2. Skill line-count check (<= 110 lines)
python -c "from pathlib import Path; n=len(Path('skills/pixelsmith/SKILL.md').read_text().splitlines()); print('SKILL lines:', n); assert n <= 110"

# 3. Generate untracked 21-clip blind human rating pack (kept in untracked out/blind_pack for the owner, or regenerated after zip test)
python evals/blind_pack.py evals/corpus/calibration evals/corpus/held_out evals/corpus/blind_extra -o out/blind_pack --seed 42

# 4. Fresh-virtualenv install from a clean zip of the repository (excluding caches, .git, .venv, out, egg-info)
python -c "import zipfile, pathlib; z=zipfile.ZipFile('out/repo.zip','w'); [z.write(p, p.as_posix()) for p in pathlib.Path('.').rglob('*') if p.is_file() and not any(k in p.parts for k in ('.git','.venv','venv','out','__pycache__','.pytest_cache','pixelsmith.egg-info'))]; z.close()"
python -m zipfile -e out/repo.zip out/unzipped
uv venv out/fresh_venv
uv pip install --python out/fresh_venv/Scripts/python.exe "out/unzipped[dev]"
out/fresh_venv/Scripts/pytest.exe -q out/unzipped/tests
out/fresh_venv/Scripts/pixelsmith.exe anim build out/unzipped/examples/slime/anims/idle/spec.json -o out/fresh_out --strict
out/fresh_venv/Scripts/pixelsmith.exe anim lint out/unzipped/examples/slime/anims/idle_choppy/spec.json --strict   # must exit 1
out/fresh_venv/Scripts/pixelsmith.exe anim lint out/unzipped/examples/slime/anims/idle_broken/spec.json --strict   # must exit 1
```

Remove temporary zip/venv artifacts under `out/` (`out/repo.zip`, `out/unzipped`, `out/fresh_venv`, `out/fresh_out`, `out/verify_idle`), leaving only untracked `out/blind_pack/` if requested for the owner's browser review, and confirm `git status` shows zero untracked build/cache clutter.

---

## 9. Pre-Mortem (10 Specific Failure Modes and Mitigations)

| # | Failure mode | Early-warning signal | Mitigation built into this plan |
|---|---|---|---|
| 1 | **Channel combination misses C1 or re-introduces `f0_1` phantom reversal (B1)**. | Task 3 spike fails on `calibration/` or `slime/idle`. | 1D scalar axes (`ptp >= 0.75px`) verified in scratch prototype + mandatory Task 3 spike gate (stop and ask if spike fails). |
| 2 | **Thresholds fail on larger (`32x32`–`64x64`) sprites or fast swings**. | False `part-pop` on 32x32 4–5px leg swing or `64x64` stride. | `pop_check` is explicit opt-in (`0` in all `STYLE_CHECKS`) and scales `max_step_px` by `max(3.0, round(0.10 * max(w, h)))`. |
| 3 | **Checks remain blind to arcs, self-occlusion, rotation, or palette cycling**. | Owner scores out-of-checklist blind clips `<= 2/5` while linter says `OK` (`> 25%` disagreement). | 4 out-of-checklist clips included in `blind_pack`; `> 25%` disagreement rule triggers experimental labelling; `README` explicitly names arcs, occlusion, rotation, and palette cycling as blind spots. |
| 4 | **Self-authored corpus inflates confidence (Goodhart / B5)**. | High `held_out` score (`>= 10/12`) paired with weak blind human agreement (`< 12/16`). | Section 5 labels `held_out` as a generalization check only; `README`/`CHANGELOG` forbid claiming "smoother" animations until Signal 2 human ratings exist. |
| 5 | **Default-style `detached_check` over-flags legitimate part splits (B2 / B3)**. | Task 4b clean false positives `> 1/6`, or unstyled specs warn. | `detached_check=0` on unstyled, `sketch`, and `snappy` specs; pre-registered Task 4b fallback drops `detached_check` from `smooth`/`limited` if `held_out` clean FP `> 1/6`. |
| 6 | **Constant `fps` in `brief.json` triggers `no-ease` on reversing smooth specs (B4)**. | Task 6 reversing `fps=10` test fails `no-ease`. | Explicit `animation.fps` disables **both** `uniform_check` and `ease_check` in `spec.json` and prints an explicit note. |
| 7 | **Agents ignore `SKILL.md` or skip `brief ask` / `--keys-only`**. | Unmeasured agent compliance in real sessions. | Fix `--keys-only --strict` (`C5`), keep `SKILL.md <= 110` lines, and state explicitly in `README.md` that agent skill compliance has not yet been benchmarked. |
| 8 | **Cross-drive `master` fallback embeds machine-specific path silently**. | Moving `spec.json` to another machine breaks `master` lookup. | `scaffold()` prints a clear stderr warning when cross-drive `ValueError` forces an absolute path. |
| 9 | **Pingpong GIF frame count (`2N-2`) surprises sprite-sheet users**. | User compares 10-frame GIF to 6-frame PNG sheet. | Keep `NAME.png` + `NAME.json` at `N` frames with `"direction": "pingpong"` and label pingpong GIF frame count in `anim build` output and docs. |
| 10 | **Scope creep during Phase 3**. | Unplanned flags or modules appear in diff. | Cut `general.output` plumbing and `guidance` stub comments upfront; enforce per-task file lists and self-diff reviews. |

---

## 10. Unverifiable Items (and Exact Documentation Labels)

| Item | Why it cannot be verified here | Exact label to use in `README.md` / `CHANGELOG.md` / `SKILL.md` / `REPORT` |
|---|---|---|
| **Visual motion feel & "smoother" claim** | Agent inspects still arrays and durations, not real-time human motion perception; Signal 2 is pending owner rating. | *"Tools check mechanical consistency and rewrite durations; visual smoothness is unverified until blind human ratings (`evals/blind_pack.py`) are completed — open the GIFs yourself to judge motion."* |
| **Agent compliance with `SKILL.md`** | No live multi-agent evaluation has been run yet. | *"Live evaluation of how reliably agents follow `SKILL.md` vs naive drawing has not been run yet."* |
| **Synthetic corpora (`evals/corpus/`)** | Hand-crafted `.pgrid`/`.patch` fixtures rather than external artist or LLM outputs. | *"Synthetic/hand-crafted regression and calibration corpus (`evals/corpus/`); not live LLM benchmark data."* |
| **Unity C# importer (`unity/`)** | No Unity Editor or C# compiler here. | *"Experimental Unity editor script — not compiled or tested in Unity or CI."* |
| **Aseprite GUI / MCP import** | Aseprite GUI not executed in pytest. | *"Aseprite import steps and `brief` output hints are unverified across Aseprite versions in CI."* |
| **macOS & Python 3.9 CI runners** | Tested locally on Windows (Python 3.12) and previously Linux (Python 3.12); GitHub Actions matrix has not run on GitHub yet. | *"Tested locally on Linux and Windows with Python 3.12; macOS and Python 3.9 are configured in `.github/workflows/ci.yml` (not yet run on GitHub Actions)."* |

---

## 11. Open Questions for the Human (Resolved Defaults Ready)

All Phase 1 and Phase 2 questions have aligned recommended defaults (reply **`APPROVED: docs/plans/PLAN-smoothness-and-brief.md`** to accept all defaults below, or specify any override):

1. **Held-out fallback (Assessment Q1)**: If Task 4b held-out evaluation exceeds `1/6` clean false positives or `< 5/6` defect recall, ship `detached_check` (alongside `pop_check`) as explicit `checks` opt-in only? (**Default**: **Yes**.)
2. **Blind rating pack clips (Assessment Q2)**: Generate the 21-clip blind browser rating sheet (`16` matched clips + `4` out-of-checklist defect clips + `1` repeat clip) so you only need to click 1–5 labels (no drawing required)? (**Default**: **Yes**.)
3. **`animation.fps` semantics (Assessment Q3)**: Explicit `fps` in `brief.json` disables both `uniform_check` and `ease_check` with a printed note, while `write_gif` expands `pingpong` frames and opt-in `part-pop` scales `max_step_px` by sprite size? (**Default**: **Yes**.)

---

## 12. Definition of Done

- [ ] `pytest -q` passes with **0 failures** on Windows (including cross-drive regression fix and negative + positive tests for every new check, option, and bug fix).
- [ ] Task 2 commits `evals/corpus/{calibration,held_out,blind_extra}` and `evals/corpus/baseline_v0_2_0.json` *before* Tasks 3–5, and Task 4b runs the single post-freeze held-out evaluation (applying the pre-registered opt-in fallback if targets `< 10/12`, `FP > 1/6`, or `recall < 5/6`).
- [ ] Task 3 spike gate passes on `calibration/` (`C1`–`C4` detected, `slime/idle` reversals `[2, 4]`, zero phantom reversal at `f0_1`).
- [ ] Unstyled v0.1/v0.2 specs (`idle_broken`, unstyled part-splitting spec) produce **identical** warning sets to v0.2.0 (`detached_check=0`, `pop_check=0` by default); `idle` (`0` warnings), `idle_choppy` (`3` warnings), and `anim build examples/slime/anims/idle/spec.json --keys-only --strict` (`exit 0`) all pass.
- [ ] `evals/blind_pack.py` and `evals/score_ratings.py` generate and score the 21-clip anonymized HTML rating pack (with non-adjacent twins, 4 out-of-checklist clips, 1 repeat consistency clip, average-rank tied Spearman $\rho$, and raw count reporting).
- [ ] Trimmed `brief.json` fields (`fps` disabling both `uniform_check` & `ease_check` with printed note, `camera=top-down`, `init_image.path`, `advanced.colors`, `--no-remove-bg`, `--style-file`, `brief show` `advanced`) pass CLI tests.
- [ ] **No `README.md` or `CHANGELOG.md` claim states that animations are visually "smoother" or "better" before Signal 2 human ratings exist**; `make_dirty.py` transparency, Windows test evidence, styled `pingpong` `no-ease` note, blind spots (arcs, occlusion, rotation, palette cycling), and unmeasured agent skill compliance are all stated honestly; `SKILL.md` is `<= 110` lines.
- [ ] Fresh zip -> fresh virtualenv install (`pip install ".[dev]"` + `pytest -q` + strict/choppy/broken CLI checks) exits `0`, and `git status` shows no untracked cache/build clutter.
