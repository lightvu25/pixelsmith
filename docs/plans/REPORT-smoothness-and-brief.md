# Final Implementation Report: `smoothness-and-brief`

Branch: `feat/smoothness-and-brief`  
Plan: [`docs/plans/PLAN-smoothness-and-brief.md`](PLAN-smoothness-and-brief.md)  
Assessment: [`docs/plans/ASSESSMENT-smoothness-and-brief.md`](ASSESSMENT-smoothness-and-brief.md) (`APPROVE WITH CONDITIONS`, all conditions B1–B5 applied prior to implementation)  
Progress log: [`docs/plans/PROGRESS-smoothness-and-brief.md`](PROGRESS-smoothness-and-brief.md)

---

## 1. What Changed, Per Task

1. **Task 1 (`da794af`) — Cross-platform baseline & 1-frame diff output fixes**:
   - `src/pixelsmith/templates.py`: Caught `ValueError` in `os.path.relpath` when `--master` and `--out` reside on different Windows drives, falling back to `Path(master).resolve().as_posix()` and printing a 1-line portability note to `stderr`.
   - `src/pixelsmith/anim.py` & `cli.py`: `build()["files"]["diff"]` now returns `None` when `len(frames) < 2` instead of reporting a nonexistent `*_diff.png` path.
   - `tests/test_anim.py`: Replaced `r["files"][key].split("/")[-1]` with `Path(r["files"][key]).name` and added regression tests.
2. **Task 2 (`71b3566`) — Frozen corpora, measured v0.2.0 baseline, & blind rating tools**:
   - `evals/corpus/`: Committed 7 `.pgrid` masters, `calibration/` ($N=10$), frozen `held_out/` ($N=12$ across 4 unseen masters: `beetle_24`, `lantern_16`, `fencer_32`, `mage_32`), `blind_extra/` ($N=4$ out-of-checklist defect specs), and measured `baseline_v0_2_0.json` **before** touching any check logic.
   - `evals/blind_pack.py` & `evals/score_ratings.py`: Built shuffled 21-clip anonymous HTML + GIF rating generator (enforcing non-adjacent matched twins + 1 non-adjacent repeat clip) and scorer (average-rank tie-adjusted Spearman $\rho$, raw counts, self-consistency check, and `>25%` disagreement flag).
3. **Task 3 (`7e480ad`) — Spike-gated 1D multi-channel reversals & shift-aligned `redraw-suspected`**:
   - Passed mandatory calibration spike gate first (`slime/idle` `[2, 4]`, zero phantom reversal at `f0_1`; `C1`–`C4` reversals detected).
   - `src/pixelsmith/animlint.py`, `anim.py`, `retime.py`: Replaced centroid-only `reversal_frames` with an amplitude-floored (`reversal_min_range = 0.75px`) union across independent 1D channels (`cx`, `cy`, `span_x`, `span_y`, `lr_dy`, and area-conserved minority detail colors `<= 30%` opaque area) plus `pingpong` endpoints (`0` and `N-1`). Shared with `retime --hold-extremes`. Added integer centroid-shift alignment for `redraw-suspected` when `anchor == "none"` or `root_motion == True`.
4. **Task 4a (`6108e41`) — Opt-in `detached-part` and `part-pop` checks**:
   - `src/pixelsmith/anim.py`, `animlint.py`, `templates.py`, `lint.py`: Added `detached-part` (`detached_check=0` default, `1` in `smooth` and `limited`; `detached_tolerance=2` in `death`) and explicit opt-in `part-pop` (`pop_check=0` in `DEFAULT_CHECKS` and all `STYLE_CHECKS`, size-scaled `max_step_px`, skipped on `events` frames). Unboxed bool grid lookups in `lint.py:components()` so `64x64` 12-frame specs load and lint in `< 0.2s`.
5. **Task 5a (`4e6b3fc`) — Style profiles, `--keys-only`, and scaffold timings/counts**:
   - `src/pixelsmith/cli.py`, `anim.py`, `templates.py`: `anim build --keys-only` lints under the `sketch` profile (explicit `spec.checks` still win); `walk` and `run` scaffold non-uniform Contact/Down/Passing timings (`120/110/90ms` and `80/70/90ms`) and eventless `snappy` scaffolds hold `f0` `+20ms`; `STYLE_CHECKS["limited"]["min_frames"] = 2`; non-looping `smooth` scaffolds with `< 6` frames (`hurt`) set `checks.min_frames = len(frames)` (`5`).
6. **Task 5b (`2290a9b`) — Pingpong GIF expansion & `lint-frames` / `collect.py` parity**:
   - `src/pixelsmith/anim.py`, `animlint.py`, `cli.py`, `evals/collect.py`: `write_gif` expands `pingpong` specs (`N >= 3`) into `2N - 2` frames (`0..N-1..1`) while keeping `N` unique frames in `NAME.png` + `NAME.json`; `anim lint-frames` and `evals/collect.py` accept `--style`, `--timings`, sidecar sheet JSON durations, and `.gif` files.
7. **Task 4b (`c284e4f`) — Post-freeze one-shot held-out evaluation**:
   - Evaluated frozen `evals/corpus/held_out/` once after all lint semantics froze (`git diff 71b3566..HEAD -- evals/corpus/held_out` empty) and locked regression test in `tests/test_evals.py`.
8. **Task 6 (`771d475`) — Trimmed `brief.json` wiring**:
   - `src/pixelsmith/brief.py`, `templates.py`, `cli.py`: `anim new --brief` consumes `animation.fps` (constant durations + sets `uniform_check=0` and `ease_check=0` with printed note), `guidance.camera_view == "top-down"` (`anchor = "none"`), and `--style-file`; `clean` accepts optional `image` from `init_image.path`, consumes `general.advanced.colors`, and adds `--no-remove-bg`; `brief show` prints `advanced` entries.
9. **Task 7 (`e7b421e`) — Documentation honesty audit & fresh-venv zip verification**:
   - Updated `README.md`, `CHANGELOG.md`, `skills/pixelsmith/SKILL.md` (`69` lines), `references/brief.md`, `references/animation-principles.md`, and `tests/test_prompts.py`.

---

## 2. Evidence (Commands Run and Real Outputs)

Executed on Windows (CPython 3.12.12, `numpy 2.5.5`, `Pillow 13.0.0`, `pytest 9.2.0`) from a clean repository `.zip` installed into a fresh virtual environment (`pip install ".[dev]"`):

- **`pytest -q`**:
  - Baseline before changes: `1 failed, 184 passed in 15.24s` (`185` tests).
  - Final fresh-venv from zip: **`217 passed in 16.13s`** (`0` failures; `+32` new tests covering negative, positive, and backward-compatibility cases).
- **`pixelsmith anim build examples/slime/anims/idle/spec.json -o <fresh_out> --strict`**:
  `built 6 frames ... slime_idle: 6 frames, 970ms total | changed per step: 8%, 22%, 35%, 29%, 29% | loop seam 7% | OK: no consistency warnings` (exit `0`).
- **`pixelsmith anim build examples/slime/anims/idle/spec.json -o <fresh_out> --keys-only --strict`**:
  `built 3 key frames (sketch pass) ... slime_idle: 3 frames, 970ms total | changed per step: 29%, 47% | loop seam 37% | OK: no consistency warnings` (exit `0`; previously failed with exit `1` and 4 warnings).
- **`pixelsmith anim lint examples/slime/anims/idle_choppy/spec.json --strict`**:
  Exited `1` with exact 3 warnings (`too-few-frames`, `no-ease` at `f1`, `no-ease` at `f3`).
- **`pixelsmith anim lint examples/slime/anims/idle_broken/spec.json --strict`**:
  Exited `1` with exact 5 warnings (`redraw-suspected` x2 at `84%`, `baseline-moved`, `flicker`, `loop-duplicate`).
- **Skill line count**: `69` lines (`<= 110` limit).
- **Blind human rating pack**: `python evals/blind_pack.py evals/corpus/calibration evals/corpus/held_out evals/corpus/blind_extra -o out/blind_pack --seed 42` -> `wrote 21 anonymized clips -> out\blind_pack\index.html (key: out\blind_pack\key.json)`.

---

## 3. Measurement Results Against Targets (Including Misses & Pending Signals)

| Signal | Independence | Target | Measured Result | Status |
|---|---|---|---|---|
| **Signal 1: Frozen `held_out/` ($N=12$, synthetic)** | Author-labelled generalization check (not visual quality) | `>= 10/12` exact, `<= 1/6` clean FP, `>= 5/6` defect recall | **v0.2.0 baseline**: `4/12` exact (`3/6` FP, `1/6` recall) -> **Post-freeze**: **`12/12` exact (`0/6` FP, `6/6` recall)** (both default styles and with `pop_check=1`; fallback did not trigger) | Met (code generalization) |
| **Signal 2: Blind human smoothness pack ($N=21$ clips in `out/blind_pack/index.html`)** | **Sole independent visual smoothness signal** | `>= 7/8` pair wins/ties, `>= 12/16` binary agreement, Spearman $\rho \le -0.50$, `<= 5/20` lint-clean/human-low | **Pending owner rating** (`out/blind_pack/index.html` generated and ready; takes ~2–3 min in browser, then run `python evals/score_ratings.py out/blind_pack/key.json ratings.csv`). Notably, on the 4 out-of-checklist defect clips (`blind_extra/`), **3 of 4 (`bx_01` missing arc, `bx_03` rigid zero-overlap block, `bx_04` diagonal jaggies) produce `0` lint warnings**, proving the linter remains blind to those flaws. | **Pending human visual judgment** |
| **Signal 3: Deterministic output delta** | Unit behavior check (satisfied by construction) | `retime --hold-extremes` fixes `C1`–`C4`; `write_gif` writes `2N-2` pingpong frames | Verified in `test_retime.py` (`cal_04`, `cal_06`, `cal_08`, `pingpong` retimed and cleared of `no-ease`) and `test_anim.py` (`10` GIF frames on 6-frame pingpong) | Met (behavior check) |

---

## 4. Definition of Done Walk

- [x] `pytest -q` passes with **0 failures** on Windows (`217 passed`).
- [x] Task 2 committed `evals/corpus/{calibration,held_out,blind_extra}` and `baseline_v0_2_0.json` (`71b3566`) before Tasks 3–5, and Task 4b (`c284e4f`) evaluated frozen `held_out/` with zero edits (`12/12` vs `4/12`).
- [x] Task 3 spike gate passed on `calibration/` (`slime/idle` `[2, 4]`, zero phantom reversal at `f0_1`, `C1`–`C4` detected).
- [x] Unstyled v0.1/v0.2 specs (`idle_broken`, unstyled part-splitting test) emit identical warning sets to v0.2.0 (`detached_check=0`, `pop_check=0` default); `idle` (`0` warnings), `idle_choppy` (`3` warnings), and `idle --keys-only --strict` (`exit 0`) all pass.
- [x] `evals/blind_pack.py` and `evals/score_ratings.py` generate and score the 21-clip blind pack (`test_evals.py`).
- [x] Trimmed `brief.json` settings (`fps` disabling `uniform_check` + `ease_check` with note, `camera=top-down`, `init_image.path`, `advanced.colors`, `--no-remove-bg`, `--style-file`, `brief show` `advanced`) pass CLI tests (`test_brief.py`).
- [x] Zero `README.md` or `CHANGELOG.md` claim states animations are visually "smoother" or "better" ahead of Signal 2 ratings; `SKILL.md` is `69` lines (`<= 110`).
- [x] Fresh zip -> fresh virtualenv install + `pytest -q` + strict/choppy/broken CLI checks exited as required, and `git status` is clean.

---

## 5. Honesty Audit of Every Claim Added to Docs

| File | Claim added | Supporting command or artifact |
|---|---|---|
| `README.md` | `make_dirty.py` generates blur/noise/blotches and the demo composites onto white | `examples/slime/make_dirty.py` + `tests/test_clean.py:63` (`_on_white`) |
| `README.md` | `detached-part` (`smooth`/`limited`), opt-in `part-pop` (`checks.pop_check`), multi-channel `no-ease` incl. `pingpong` endpoints | `tests/test_animlint.py` (`test_detached_part_...`, `test_part_pop_...`, `test_pingpong_endpoints_...`) |
| `README.md` | `anim lint-frames FOLDER [--style smooth] [--timings NAME.json]` and `.gif` support | `tests/test_cli.py::test_lint_frames_supports_style_and_timings_and_gif` |
| `README.md` | Limitations: synthetic corpus only, agent `SKILL.md` compliance unmeasured, visual smoothness pending `blind_pack.py`, blind to arcs/occlusion/rotation/palette-cycling/rigid-block, tested on Linux & Windows (Python 3.12) | `evals/corpus/README.md`, `evals/blind_pack.py`, `bx_01`..`bx_04` results, local Windows Python 3.12 test log |
| `CHANGELOG.md` | `Unreleased` bullets (1D channels, `pingpong` endpoint compatibility note + `2N-2` GIF, shift-aligned `redraw-suspected`, opt-in `detached-part`/`part-pop`, `--keys-only` sketch profile, `walk`/`run`/`snappy` timings, `limited` `min_frames=2`, `hurt` `min_frames=5`, `lint-frames`, `brief` wiring, `4/12`->`12/12` synthetic held-out, Windows `relpath` & 1-frame `diff` fixes) | Verified by commits `da794af`..`771d475` and `217 passed` suite |
| `SKILL.md` & `references/` | Optional `IMG` when `init=PATH` in brief, `--no-remove-bg`, `--style-file`, `fps` disabling `uniform-timing`/`no-ease`, `camera=top-down` `anchor=none`, `detached-part`/`part-pop` codes | `tests/test_brief.py`, `tests/test_prompts.py::test_skill_and_readme_stay_lean_and_accurate` |

---

## 6. What Was NOT Verified, and Why

- **Real-time visual motion quality (`Signal 2`)**: Cannot watch animated GIF playback visually in this CLI harness; `out/blind_pack/index.html` (21 anonymized clips) is ready for the human owner to rate in a browser.
- **Live LLM agent compliance with `SKILL.md` vs naive drawing**: No external paid LLM benchmark runs were executed here.
- **Unity C# compilation (`unity/Editor/PixelsmithPostprocessor.cs`)**: No Unity Editor or C# toolchain installed.
- **Aseprite GUI / CLI import across versions**: Verified at the GIF/PNG/JSON file-format level via Pillow only.
- **macOS & Ubuntu GitHub Actions runners**: Verified locally on Windows (CPython 3.12.12); GitHub Actions matrix (`3.12`) has not run on GitHub yet.

---

## 7. Deviations from the Plan

1. **Task 3 detail-color area-conservation filter (minor refinement)**: During the Task 3 calibration spike, transient 1-frame highlight patches shifted a color's centroid without any feature translating. Requiring detail-color channels to conserve pixel count within `max(1, int(0.10 * mean_count))` cleanly isolated translating features (`eyes`, `staff orb`) from transient shading.
2. **Task 4a `lint.py:components()` unboxing (`+5` lines in `src/pixelsmith/lint.py`)**: Unboxed `(data >= 0).tolist()` inside `components()` so `64x64` 12-frame specs load and lint under `0.2s` on Windows without weakening the planned performance assertion.

---

## 8. Follow-Ups and Open Risks

1. **Complete Signal 2 human rating**: Open `out/blind_pack/index.html`, rate the 21 clips (`~2–3` min), save `ratings.csv`, and run `python evals/score_ratings.py out/blind_pack/key.json ratings.csv`. If `lint_clean_human_low` exceeds `5/20` (`25%`), mark smoothness checks experimental.
2. **In-between / overlap patch assistance (Area B)**: Agents still author in-between patches manually, and `bx_01`/`bx_03` confirm that eased timing alone cannot fix missing arcs or zero-overlap lockstep motion. Once Signal 2 ratings identify the highest-friction cases, consider an explicit `parts` bounding-box lag/arc helper that emits inspectable `.patch` files.
3. **Live multi-agent benchmark (`evals/README.md`)**: Run Tasks `T1`–`T10` with naive vs `pixelsmith` agents and score both with `collect.py` and `blind_pack.py`.
