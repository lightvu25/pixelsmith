# Progress Log: `smoothness-and-brief`

## Setup & Preconditions Verification
- **Plan**: `docs/plans/PLAN-smoothness-and-brief.md` exists.
- **Assessment**: `docs/plans/ASSESSMENT-smoothness-and-brief.md` exists (`APPROVE WITH CONDITIONS`, 37/50).
- **Approval**: Human replied `APPROVED: docs/plans/PLAN-smoothness-and-brief.md`.
- **Assessment conditions applied to plan prior to implementation**:
  - **B1**: Defined exact 1D scalar-axis union rule (`cx`, `cy`, `span_x`, `span_y`, `lr_dy`, minority detail-color axes `<= 30%` area) with amplitude floor `reversal_min_range = 0.75px`; added `C1` to Task 3 negative tests; added mandatory Task 3 calibration spike gate.
  - **B2**: Added `detached_check` (`0` in `DEFAULT_CHECKS` for unstyled specs, `1` in `smooth`/`limited`, `0` in `sketch`/`snappy`); kept `pop_check` explicit opt-in (`0` in all `STYLE_CHECKS`); added unstyled vs styled part-splitting backward-compat tests and `CHANGELOG.md` note on styled `pingpong` endpoint `no-ease`.
  - **B3**: Added measured v0.2.0 baseline (`evals/corpus/baseline_v0_2_0.json`) in Task 2; split into Task 4a (implement), Tasks 5a/5b (freeze style/`lint-frames` semantics), and Task 4b (post-freeze one-shot held-out evaluation + pre-registered opt-in fallback).
  - **B4**: Explicit `animation.fps` in `brief.json` disables both `uniform_check` and `ease_check` with a printed note; Task 6 tests a reversing `smooth` animation.
  - **B5**: Relabeled Section 5 signals honestly; added 4 out-of-checklist defect clips + 1 repeated consistency clip + tied average-rank Spearman $\rho$ + raw counts to `blind_pack.py`/`score_ratings.py`; enforced strict rule prohibiting any `README`/`CHANGELOG` claim that animations are visually "smoother" until Signal 2 human ratings exist.
  - **Non-blocking trims**: Cut `general.output` plumbing and `guidance` stub comments; split Task 5 into `5a`/`5b`; added cross-drive stderr note, translated+reshaped negative test, fast-motion false-positive tests, `make_dirty.py` wording fix, and Windows platform note.
- **Branch**: `feat/smoothness-and-brief` (snapshot commit of v0.2.0 baseline + plan + assessment created).
- **Baseline `pytest -q` (Windows, Python 3.12.12)**: `1 failed, 184 passed` (`185` tests total; `tests/test_brief.py::test_anim_new_takes_its_settings_from_the_brief` fails on cross-drive `os.path.relpath`).

---

## Task 1: Cross-platform baseline & 1-frame output-path fixes
- **Acceptance check**: `pytest -q` -> `0 failed` (`>= 187 passed`).
- **Pre-fix test run**: `3 failed, 67 passed` (`test_scaffold_cross_mount_falls_back_with_note`, `test_single_frame_build_omits_nonexistent_diff_file`, `test_anim_new_takes_its_settings_from_the_brief`).
- **Post-fix suite & acceptance output**: `187 passed in 9.16s`.
- **Deviations**: None.
- **Surprises**: None; `test_brief.py` immediately went green on Windows once cross-mount `relpath` fallback landed.

## Task 2: Freeze corpora, commit measured v0.2.0 baseline, and build blind rating tools
- **Acceptance check**: `pytest tests/test_evals.py -q && python evals/blind_pack.py evals/corpus/calibration evals/corpus/blind_extra -o out/test_pack --seed 42` -> exits `0`.
- **Pre-fix test run**: `4 failed, 1 passed` in `tests/test_evals.py` (`missing expected.json`, missing `blind_pack.py`, missing `"no animation specs"` error, missing `score_ratings.py`).
- **Measured unchanged v0.2.0 baseline (`evals/corpus/baseline_v0_2_0.json`)**:
  - `calibration` ($N=10$): `6/10` exact matches (`1/5` clean false positives on `cal_09_slime_jump_clean` `redraw-suspected`; `2/5` defect recall).
  - `held_out` ($N=12$, frozen): `4/12` exact matches (`3/6` clean false positives: `ho_02` `redraw-suspected`, `ho_05` `redraw-suspected`, `ho_06` `too-few-frames`; `1/6` defect recall: only `ho_10` caught).
- **Post-fix suite & acceptance output**:
  - `191 passed in 13.40s`
  - `wrote 13 anonymized clips -> out\test_pack\index.html (key: out\test_pack\key.json)`
- **Deviations / fixture note**: During initial `calibration/` generation, `cal_07_internal_eyes_clean` / `cal_08` used a single-pixel `set 2,13 1` in `f3` which legitimately triggered `flicker` (fixture bug, not code bug); replaced with `fill 2,12,2,2 1` before freezing. `held_out/` was untouched.

## Task 3: Calibration spike gate, 1D multi-channel reversals (`animlint` + `retime`), and shift-aligned `redraw-suspected`
- **Acceptance check**: `pytest tests/test_animlint.py tests/test_retime.py -q && pixelsmith anim lint examples/slime/anims/idle/spec.json --strict` -> exits `0`.
- **Mandatory B1 calibration spike gate**: Executed across all 10 `evals/corpus/calibration/` specs + `C4` pingpong prior to editing `src/`:
  - `cal_01_slime_idle_clean`: `reversals=[2, 4]`, `no_ease_at=[]` (zero phantom reversal at `f0_1`).
  - `cal_02_slime_idle_choppy`: `reversals=[1, 3]`, `no_ease_at=[1, 3]`.
  - `cal_04_knight_walk_pop` (`C1`), `cal_06_sym_pulse_uneased` (`C2`), `cal_08_internal_eyes_uneased` (`C3`), and `C4` (`pingpong`) all detected (`[1, 4]`, `[1, 4]`, `[2, 4]`, `[0, 5]`), while clean twins `cal_03`, `cal_05`, `cal_07`, `cal_09` had `0` false `no-ease` warnings.
- **Pre-fix test run**: `6 failed` across `test_animlint.py` and `test_retime.py` (`cal_04`, `cal_06`, `cal_08`, `cal_09`, `pingpong`, `retime`).
- **Post-fix suite & acceptance output**:
  - `202 passed in 13.83s`
  - `slime_idle: 6 frames, 970ms total | changed per step: 8%, 22%, 35%, 29%, 29% | loop seam 7% | OK: no consistency warnings` (`STRICT_EXIT:0`)
- **Small refinement logged**: During the calibration spike, transient 1-frame shading fills caused non-conserved color counts to shift a color's centroid without any part translating; requiring detail-color channels to conserve area within `max(1, int(0.10 * mean_count))` cleanly separates translating features (eyes, gems) from appearing/disappearing highlights.

## Task 4a: Implement opt-in `detached-part` and `part-pop` checks
- **Acceptance check**: `pytest tests/test_animlint.py -q` -> exits `0`.
- **Pre-fix test run**: `2 failed, 38 passed` (`test_detached_part_caught_in_smooth_and_ignored_when_unstyled`, `test_part_pop_is_explicit_opt_in_and_scales_with_size`).
- **Surprise & code fix (zero test weakening)**: On the first run, `test_part_pop_is_explicit_opt_in_and_scales_with_size` failed `assert elapsed < 0.2` (`0.218s` on a `64x64` 12-frame spec including file load) because `lint.py:components()` evaluated NumPy scalar ufuncs (`data[ny, nx] >= 0`) inside its inner Python neighbor loop. Unboxing `(data >= 0).tolist()` once per call in `src/pixelsmith/lint.py` brought the full `64x64` 12-frame load + lint well under `0.2s` without touching the test assertion.
- **Post-fix suite & acceptance output**: `205 passed in 15.48s` (`tests/test_animlint.py`: `40 passed`).
- **Deviations**: Also touched `src/pixelsmith/lint.py` (5 lines) to unbox bool lookups in `components()`.

## Task 5a: Style profiles, `--keys-only` sketch pass, and template duration/frame fixes
- **Acceptance check**: `pixelsmith anim build examples/slime/anims/idle/spec.json -o out/keys_check --keys-only --strict && pytest -q` -> exits `0`.
- **Pre-fix test run**: `4 failed, 48 passed` (`--keys-only --strict` exited `1` with 4 false warnings; `snappy` walk failed `uniform-timing`; `hurt --style smooth` failed `too-few-frames`; 2-frame `limited` blink failed `too-few-frames`).
- **Post-fix suite & acceptance output**:
  - `slime_idle: 3 frames, 970ms total | changed per step: 29%, 47% | loop seam 37% | OK: no consistency warnings` (`KEYS_EXIT:0`)
  - `209 passed in 13.91s`
- **Deviations**: None.

## Task 5b: Pingpong GIF expansion and `lint-frames` / `evals/collect.py` parity
- **Acceptance check**: `pytest tests/test_anim.py tests/test_cli.py tests/test_evals.py -q` -> exits `0`.
- **Pre-fix test run**: `3 failed, 58 passed` (`gif.n_frames == 6` instead of `10` on 6-frame pingpong; `unrecognized arguments: --style` on `lint-frames`; `collect.py` scored `idle_choppy` at `0` warnings).
- **Post-fix suite & acceptance output**: `212 passed in 14.23s`.
- **Deviations**: None.

## Task 4b: One-shot evaluation on frozen `evals/corpus/held_out/` and fallback gate
- **Acceptance check**: `pytest tests/test_evals.py -q` -> exits `0` (`7 passed`), zero edits to `evals/corpus/held_out/` (`git diff 71b3566..HEAD -- evals/corpus/held_out` empty), zero post-hoc threshold changes.
- **One-shot frozen `held_out/` ($N=12$) results vs v0.2.0 baseline**:
  - **v0.2.0 baseline (`baseline_v0_2_0.json`)**: `4/12` exact matches, `3/6` clean false positives, `1/6` defect recall.
  - **Post-freeze evaluation (default `STYLE_CHECKS`)**: `12/12` exact matches (`>= 10/12` target), `0/6` clean false positives (`<= 1/6` target), `6/6` defect recall (`>= 5/6` target).
  - **With explicit `pop_check=1` on `smooth` specs**: `12/12` exact matches, `0/6` clean false positives, `6/6` defect recall (including `part-pop` caught on `ho_07_beetle_walk_uneased_pop`).
  - **Pre-registered fallback gate**: Did **not** trigger (`clean_fp = 0/6 <= 1/6`, `defect_recall = 6/6 >= 5/6`). `pop_check` remains explicit `checks` opt-in (`0` in all `STYLE_CHECKS`) per plan.
- **Out-of-checklist `blind_extra/` ($N=4$) honesty check**:
  - `bx_01_fencer_linear_arm_no_arc`: `[]` (blind to missing limb arc).
  - `bx_02_mage_torso_occlusion`: `['no-ease']` (internal color channel caught the un-eased 5px hand jump across the robe, though `part-pop` remained blind due to silhouette occlusion).
  - `bx_03_knight_stiff_block_bob`: `[]` (blind to rigid zero-overlap motion when timing is eased).
  - `bx_04_lantern_diagonal_jaggies`: `[]` (blind to diagonal outline staircase shimmer).
- **Deviations**: None.

## Task 6: Trimmed `brief.json` wiring
- **Acceptance check**: `pytest tests/test_brief.py tests/test_cli.py -q` -> exits `0` (`39 passed in 2.21s`).
- **Pre-fix test run**: `3 failed, 26 passed` in `tests/test_brief.py` (`fps` note and check overrides absent, `--style-file` unrecognized, `clean` required positional `image` even when `--brief` supplied `init_image.path`).
- **Post-fix suite & acceptance output**: `216 passed in 14.74s`.
- **Deviations**: None (`general.output` plumbing and `guidance` stub comments remained cut per revised plan).

## Task 7: Docs honesty audit, lean `SKILL.md`, blind pack build, and fresh-venv zip check
- **Acceptance check**: Full Section 8 verification script exits `0` (`SKILL.md` <= 110 lines, `bad_commands` == `[]`, blind pack generated, fresh-venv zip install & tests pass).
- **Pre-fix test run**: `1 failed, 20 passed` in `tests/test_prompts.py` (`"opaque background) generated by"` still in `README.md`).
- **Post-fix suite output**: `217 passed in 18.79s`.
- **Deviations**: None.

## Final Fresh-Zip Verification
- `SKILL.md` line count: `69` (`<= 110`).
- Blind pack generated: `wrote 21 anonymized clips -> out\blind_pack\index.html (key: out\blind_pack\key.json)` (`out/` untracked).
- Fresh zip (`$scratch\zip_verify\repo.zip`) -> fresh `uv venv` -> `pip install ".[dev]"`:
  - `pytest -q`: `217 passed in 16.13s` (`exit 0`)
  - `anim build examples/slime/anims/idle/spec.json --strict`: `exit 0`
  - `anim build examples/slime/anims/idle/spec.json --keys-only --strict`: `exit 0`
  - `anim lint examples/slime/anims/idle_choppy/spec.json --strict`: `exit 1` (3 warnings)
  - `anim lint examples/slime/anims/idle_broken/spec.json --strict`: `exit 1` (5 warnings)
- Interrupted commit recovery note: A host server restart interrupted `git commit` on Task 7, leaving 41 null bytes in `.git/refs/heads/feat/smoothness-and-brief`; recovered exact commit `e7b421e` from `.git/logs/refs/heads/feat/smoothness-and-brief` and verified repository integrity with `git fsck --no-progress` (`exit 0`).
