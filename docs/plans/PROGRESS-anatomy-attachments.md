# Progress Log: `anatomy-attachments`

## Setup & Preconditions Verification
- **Plan & Review Amendments**:
  - `docs/plans/PLAN-anatomy-attachments-R5.5-final.md`
  - `docs/plans/PLAN-anatomy-attachments-R5.5-final-review-amendment.md` (Sections 2 & 3 retained; Sections 1, 4, `R55-16`, `R55-19` superseded by Amendment 2)
  - `docs/plans/PLAN-anatomy-attachments-R5.5-final-review-amendment-2.md`
- **Owner Authorization**: `OWNER APPROVAL — Phase 3 Authorization: Begin M1a` (verdict: `APPROVE — ZERO unresolved BLOCKER, ZERO unresolved MAJOR`; authorized for **Phase 3, Commit `M1a` ONLY**).
- **Direct-`main` Git Workflow Override**: Overrides [3-implement.md](file:///d:/pixelsmith/prompts/3-implement.md#L14) / [context.md](file:///d:/pixelsmith/prompts/context.md#L92) per approved plan (`5` sequential direct-on-`main` commits `M1a` -> `M1b` -> `M1c` -> `M2` -> `M3`, zero branches, worktrees, or pushes; `examples/tree_enemy/master_x4.png` kept untracked; `examples/player/` untouched).
- **Mandatory Carry-Forward Implementation Guardrails (`MIN-01`–`MIN-04`)**:
  - **`MIN-01` (`M1b` — Error classification)**: `PatchError("rect-out-of-bounds")` must be supported where specified (`set`, `fill`, `at`, `expose`, `restore ... in R`, `move` `R_src`), preserving the exact distinction between `R_src` (`rect-out-of-bounds`) and `R_dst` (`move-out-of-bounds`).
  - **`MIN-02` (`M1b` — `move_part` flag arity)**: Exactly one of `--with-children` or `--self-only` is mandatory on `move_part`; omitting both or supplying both must raise `PatchError("invalid-patch-syntax")` (and `--over` + `--under` together must raise `PatchError("invalid-patch-syntax")`).
  - **`MIN-03` (`M3` — POSIX `dir_fd` export & FD cleanup)**: POSIX capability detection uses `os.rename` (`{os.open, os.mkdir, os.stat, os.unlink, os.rename} <= os.supports_dir_fd`) and commits via `os.rename(..., src_dir_fd=dfd, dst_dir_fd=dfd)` (never `os.replace in os.supports_dir_fd`); Multi-Layer export, including `manifest.json`, flattened outputs (`frames/NAME_kk.png`), and layer frame PNGs (`layers/<id>/frame_NNN.png`), must use the shared pinned directory-FD output strategy with all opened descriptors closed in `finally` blocks.
  - **`MIN-04` (`M1b` — M1 `copy` vacated-cell history)**: `copy` into a vacated M1 cell (`C_old == -1`) must use the same canonical top-entry pop rule as `set`/`fill`/`at`: pop at most one matching top entry (`history_under_F[p][-1] == σ_T^(F)`) and preserve all deeper LIFO history entries.

---

## Commit `M1a`: Freeze Corpus & Validator-Independent Preflight Gates
- **Acceptance check**: `python -m pytest tests/test_evals.py -k m1a -q` (fails before `anatomy_calibration/` and `anatomy_held_out/` exist; passes with `219 passed` in `pytest -q` after creation + blind zero-context subagent authoring + `freeze_manifest.json` + `baseline_anatomy_v0_2_0.json` + tracked `examples/tree_enemy/` idle files).
- **Baseline run (pre-M1a)**:
  - `python -m pip show pixelsmith` confirmed existing editable install `pixelsmith 0.2.0` at `D:\pixelsmith` (`python -m pip install --no-build-isolation --no-deps -e .` exited `2` due to absent offline `setuptools.build_meta`).
  - `$env:PYTHONPATH="src"; python -m pytest -q`: `217 passed in 8.79s`.
- **Pre-fix failing-first TDD run**:
  - `$env:PYTHONPATH="src"; python -m pytest tests/test_evals.py -k m1a -q`: `1 failed, 1 passed, 7 deselected in 0.63s` (`test_m1a_preflight_negative_and_containment_guards` passed; `test_m1a_anatomy_corpora_freeze_manifest_and_baseline` failed with `ValueError: missing-referenced-file: D:\pixelsmith\evals\corpus\anatomy_calibration`).
- **Calibration corpus note**: Initial `f2.patch` dummy `shift 0,0` frames triggered `v0.2.0` `no-op-patch`/`duplicate-frame`; removed dummy frames so all `10` synthetic `anatomy_calibration/` cases pass `_preflight_validate_corpus` with `0` `v0.2.0` warnings across `5` synthetic sprites.
- **Blind zero-context held-out corpus authoring**:
  - Authored in isolated subagent session [`4001cdb0-5a22-4043-b34f-b84ca84a8562`](conversation://4001cdb0-5a22-4043-b34f-b84ca84a8562) (zero reads of `docs/plans/*` or `evals/corpus/anatomy_calibration/*`; opaque directories `aho_01`..`aho_08`; held-out contents unread in main session).
  - `evals/corpus/anatomy_held_out/freeze_manifest.json`: `51` hashed files (`100%` coverage excluding self), `SHA256: 740D59D39880C2380748CC7AC4F0231F69BEDEC7AB3159F76529B1AB978FC7DF`.
  - `evals/corpus/baseline_anatomy_v0_2_0.json` (`SHA256: BB156AE5E30847C9E57A8E92A881C9B10C88D343DF6CB1349079FBCE34F2E8BF`): `{"total": 8, "exact_matches": 4, "clean_false_positives": 0, "defect_recall": 0}` (proves unchanged `v0.2.0` misses all `4` held-out semantic defects).
- **Post-fix suite & acceptance output**:
  - `$env:PYTHONPATH="src"; python -m pytest tests/test_evals.py -v`: `9 passed in 4.28s`.
  - `$env:PYTHONPATH="src"; python -m pytest -q`: `219 passed in 12.86s`.
- **Deviations**: None (`examples/tree_enemy/master_x4.png`, `examples/tree_enemy/anims/idle/out/**`, `examples/player/**`, `src/`, and prior plan docs untouched/untracked).

---

## Commit `M1b`: M1 Engine, Validators & Frozen Params Gate
- **Acceptance check**: `pytest tests/test_anatomy_m1.py tests/test_evals.py -k m1b -q` (fails before `src/pixelsmith/anatomy.py` exists; passes with `10/10` calibration accuracy, exact 10-constant runtime parity, and full `232 passed` in `pytest -q`).
- **Pre-fix failing-first TDD run**:
  - `$env:PYTHONPATH="src"; python -m pytest tests/test_anatomy_m1.py tests/test_evals.py -k m1b -q`: exited `1` (`ModuleNotFoundError: No module named 'pixelsmith.anatomy'`).
- **Intermediate runs & fixes disclosed**:
  - First `pytest tests/test_anatomy_m1.py -v` run: `6 passed, 5 failed` (`1.85s`) — identified 4 test setup mistakes plus 1 real bug in `verify_anatomy_lock()` where `load_anatomy()` ran before canonical SHA-256 verification of the locked files (causing `.parts` header/body tampering to raise `AnatomyError` before `LockError("lock-invalidated")`); fixed `verify_anatomy_lock()` to verify canonical SHA-256 digests first.
  - Calibration evaluation (`evals/corpus/anatomy_calibration/`, 10 cases): `10/10` exact matches (`5/5` `clean_deformation` -> `0` warnings, `5/5` `defect` -> exact expected codes) on first run using default frozen Tier-3 constants (`anatomy_calibration_log.json` canonical SHA-256: `60923fe8acd232397d51f7db216a4bf74219630299184b00e3bcef3f1acd7428`, written to `evals/corpus/anatomy_params_frozen.json`).
  - Full-suite integration (`pytest -q`): initial run failed on `test_m1a_anatomy_corpora_freeze_manifest_and_baseline` because M1a called `load_spec()` without disabling anatomy on held-out baseline specs; resolved under plan review by adding `load_spec(..., ignore_anatomy=True)` strictly for legacy baseline checks without inspecting or evaluating `anatomy_held_out/` under M1. Also fixed `tip_contact` `V == U` component gap setup in `test_m1b_additional_coverage_*`.
- **Implementation summary**:
  - `[NEW] src/pixelsmith/anatomy.py`: 10 exported Tier-3 defaults + `FROZEN_PARAM_DEFAULTS`, `SpecError`/`PatchError`/`AnatomyError`/`LockError`, fail-closed `trusted_workspace_root` & 6-stage `P_0` containment, closed schemas & Group-A mirror symmetry, verbatim `.parts` parser/writer, Policy B `anatomy.lock.json`, `Affine2D`, 12-op atomic `apply_m1_patch` (incl. `MIN-01`, `MIN-02`, `MIN-04`), all M1 validators (`B1` `socket_moved`, `B2`+`C3` `new-part-hole` with `ValidInteriorSupport`, `B3`+`C4` remnants & endpoint-aware contacts, `B5` `d_cell`, `VacatedLedger`), `check_anatomy_f0`, `preview_anatomy`, `render_failure_crops`.
  - `[MODIFY] src/pixelsmith/{patch,anim,animlint,cli}.py`: Untouched Legacy Mode (`anatomy=None, layers=None, workspace_root=None`), `anatomy check|preview|lock`, `anim lint|build --require-lock --workspace-root`, non-ignorable `lock-invalidated`, `<out>/anatomy/<frame_id>_<code>.png` failure crops.
  - `[NEW] tests/fixtures/syn_3claw/*`, `[NEW] tests/test_anatomy_m1.py`, `[MODIFY] tests/test_evals.py`.
- **Post-fix suite & CLI checks**:
  - `$env:PYTHONPATH="src"; python -m pytest -q`: `232 passed in 11.22s`.
  - `$env:PYTHONPATH="src"; python -m pixelsmith.cli anim lint examples/slime/anims/idle/spec.json --strict`: exit `0`.
  - `$env:PYTHONPATH="src"; python -m pixelsmith.cli anatomy check tests/fixtures/syn_3claw/anatomy.json --strict`: exit `0`.
- **Preserved files verified unchanged (SHA-256)**:
  - `evals/corpus/anatomy_held_out/freeze_manifest.json`: `740D59D39880C2380748CC7AC4F0231F69BEDEC7AB3159F76529B1AB978FC7DF`
  - `evals/corpus/baseline_anatomy_v0_2_0.json`: `BB156AE5E30847C9E57A8E92A881C9B10C88D343DF6CB1349079FBCE34F2E8BF`
  - `docs/plans/PLAN-anatomy-attachments-R5.5*.md`: all 4 SHA-256 digests unchanged.
- **Deviations**: None (`anatomy_held_out/` unread; `examples/tree_enemy/` untouched; `master_x4.png` untracked).

---

## Commit `M1c`: One-Shot `M1.4` Evaluation & Tree Enemy Human Review
- **History**: Direct on `main` over `M1a` (`d5443011b44bc17626f2c2b710c7261370614c77`) and `M1b` (`98255fd2416701cce821bf59c25dbf516a9447f5`); `M1c` commit hash recorded via `git log -1` (reported verbatim in the M1c completion report).
- **Files added/modified**:
  - `[NEW] evals/corpus/m1c_held_out_predictions.json` (raw `SHA256: 17EE3C455F8CAA69C44634E1C32A7B553E1342060B3CBC2CA1D79FE2E4FA77B2`, canonical `a04b034815c3f86a8e184e9b8b60195b7557a7d7c851de9a2cb4599620c88a4e`)
  - `[NEW] evals/corpus/m1c_held_out_eval_report.json` (raw `SHA256: CE81DD4A2BCE9A5301D8DB91648911D36227694AA4081A08B5D5BFBA14831AAB`)
  - `[NEW] examples/tree_enemy/anatomy.json` (canonical `pixelsmith-anatomy/1`, 18 parts, 17 joints, 3 localized `overlaps[]`, Group-A symmetric mirror contracts, 0 blanket whitelisting)
  - `[NEW] examples/tree_enemy/master.parts` (128x128 `pixelsmith-parts v1`, all 6,655 opaque pixels mapped cleanly across 18 parts with 0 `UNKNOWN` and 0 Frame-0 holes)
  - `[NEW] examples/tree_enemy/anatomy.lock.json` (`pixelsmith anatomy lock`, `mode: "m1"`)
  - `[NEW] examples/tree_enemy/anims/claw_reach/{spec.json, f1.patch, f2.patch, f3.patch, f4.patch, f5.patch}` (6-frame 750ms `claw_reach` loop exercising `move_part`, localized `overlaps[]` + `expose`, and `restore trunk from f0`)
  - `[MODIFY] tests/test_evals.py` (`test_m1c_held_out_one_shot_and_tree_enemy_rig` gate incl. `R55-04(a)`/`R55-04(b)`)
  - `[MODIFY] docs/plans/PROGRESS-anatomy-attachments.md`
- **One-shot untuned `M1.4` held-out evaluation (`evals/corpus/anatomy_held_out/`)**:
  - Executed in a fresh zero-context subagent (`c34b7997-e6e5-4e85-898e-17cea2e323b2`), command `$env:PYTHONPATH="src"; python ...\run_m1c_eval.py`, exit `0`.
  - **Pre-label verification & ordering**: Verified raw SHA-256 of `freeze_manifest.json` (`740D59D39880C2380748CC7AC4F0231F69BEDEC7AB3159F76529B1AB978FC7DF`) + 51/51 canonical file hashes, verified all 10 Tier-3 constants against `anatomy_params_frozen.json`, audited `0` runtime/per-spec/`--ignore` overrides across `aho_01`..`aho_08`, persisted and hashed `m1c_held_out_predictions.json` strictly before opening `expected.json`.
  - **Score**: `total: 8`, `exact_matches: 8` (`8/8` strict set-equal), `clean_false_positives: 0` (`0/4`), `defect_recall: 4` (`4/4`), `meets_m1_4_targets: true` (`>= 7/8` exact, `<= 1/4` clean FP).
  - **Per-case predicted vs expected**: `aho_01`: `["forbidden-contact"]` == `["forbidden-contact"]`; `aho_02`: `[]` == `[]`; `aho_03`: `[]` == `[]`; `aho_04`: `["new-part-hole"]` == `["new-part-hole"]`; `aho_05`: `[]` == `[]`; `aho_06`: `["part-area-drift"]` == `["part-area-drift"]`; `aho_07`: `["topology-change"]` == `["topology-change"]`; `aho_08`: `[]` == `[]`.
  - **Provenance limitation note**: `M1a`'s earlier `evals/corpus/baseline_anatomy_v0_2_0.json` recorded case-level `matched_expected` in a prior session, so complete project-wide blindness across all historical sessions is not claimed; `M1c` used a fresh zero-context subagent and froze `m1c_held_out_predictions.json` before reading `expected.json` to prevent further leakage or tuning.
- **Verification commands & exit codes**:
  - `$env:PYTHONPATH="src"; python -m pixelsmith.cli anatomy check examples/tree_enemy/anatomy.json --strict`: exit `0` (`anatomy 128x128: 18 parts, 17 joints`, 0 warnings)
  - `$env:PYTHONPATH="src"; python -m pixelsmith.cli anim lint examples/tree_enemy/anims/claw_reach/spec.json --strict`: exit `0` (`6 frames, 750ms total`, 0 warnings)
  - `$env:PYTHONPATH="src"; python -m pixelsmith.cli anim build examples/tree_enemy/anims/claw_reach/spec.json -o $env:TEMP\ps_m1c_claw_reach --strict --require-lock`: exit `0`
  - `$env:PYTHONPATH="src"; python -m pytest -q`: `233 passed in 17.45s`, exit `0`
- **Generated human-review preview**:
  - `C:\Users\VuQuang\AppData\Local\Temp\ps_m1c_claw_reach\claw_reach.gif` (37,063 bytes; copied to artifact directory `C:\Users\VuQuang\.gemini\antigravity\brain\c91ed1b6-84b1-4ad6-8b88-d29ddb681c84\claw_reach.gif`, plus `claw_reach_contact.png`).
- **Preserved hashes verified unchanged (SHA-256)**:
  - `evals/corpus/anatomy_params_frozen.json`: `63B5720DF75F8E3112162FBE2ADD3BC65689C75652704245683C5730B150765E`
  - `evals/corpus/anatomy_held_out/freeze_manifest.json`: `740D59D39880C2380748CC7AC4F0231F69BEDEC7AB3159F76529B1AB978FC7DF`
  - `evals/corpus/baseline_anatomy_v0_2_0.json`: `BB156AE5E30847C9E57A8E92A881C9B10C88D343DF6CB1349079FBCE34F2E8BF`
- **Deviations / Notes**: Initial `claw_reach/spec.json` draft used `"ms"` instead of AnimSpec's `"duration_ms"`, causing `load_spec` to default all 6 frames to `100ms` (`600ms`); corrected to `"duration_ms"` (`750ms` total slow-in/peak/follow-through) before re-running all CLI builds, `pytest -q`, and committing `M1c`. On `f1`–`f3`, M1 Flat Mode (`expose`) intentionally exposes transparent pixels where `right_hand`/`right_claw_*` lifted off overlapping `trunk`/`root_right` cells (underpainted layers are deferred to `M2`). `master_x4.png`, `examples/player/`, and all `docs/plans/PLAN-*` remain untracked/untouched. **STOPPED for owner review before `M2`.**

---

## Commit `M2`: Render Layers & Underpainting
- **History**: Direct on `main` over `M1c` (`8a07a58d5834dbec88824ec09ae0303359a053a9`).
- **Pre-fix failing-first TDD run**:
  - Added stub `test_m2_layers_module_import` in `tests/test_layers_m2.py`; `$env:PYTHONPATH="src"; python -m pytest tests/test_layers_m2.py -q` failed cleanly with exit `1` (`ImportError: cannot import name 'layers' from 'pixelsmith'`).
- **Intermediate issues & fixes disclosed**:
  1. **Shared underpaint grid bug (`src/pixelsmith/layers.py`)**: On layers with multiple `underpaint_contracts` sharing one `underpaint_grid` (e.g., `seg_trunk` and `seg_root_right` both in `examples/tree_enemy/underpaint/body.pgrid`), merging Contract 1 into `layer_colors['body']` before Contract 2 checked `ug_op & (layer_colors['body'] >= 0)` caused a false `underpaint-overwrites-visible` error. Fixed by capturing `f0_visible_mask = layer_colors[lid] >= 0` before any contract merge on that layer.
  2. **`layers preview` Panel 3 display bug (`src/pixelsmith/layers.py`)**: Reading `lspec.f0_layer_segments[uc.layer] == uc.segment_idx` after underpaint merge included already-visible trunk/root pixels, causing Panel 3 diff highlighting (`extra = up_union & ~ecov_union`) to shade the visible trunk orange. Fixed Panel 3 to read strictly from `uc.underpaint_grid_path` / `uc.underpaint_segments_path`.
  3. **Initial `claw_reach_layered` patch polish**: Initial multi-joint `-1,-1` moves on `f1`–`f3` overlapped `right_forearm`/`left_forearm` causing `topology-change`/`new-part-hole`/`flicker` warnings; replaced with clean progressive outward `move_part right_forearm` (`-1,0` -> `-2,0` -> `-3,0`) + peak `right_claw_outer -1,0` (`0` warnings across all checks).
  4. **Test offset/setup fixes (`tests/test_layers_m2.py`)**: Corrected `CE-R55-B` stationary coordinate setup in `test_m2_r55_14_ce_r55_b_depth_unshielded_g_k`, separated anchored/unanchored components in `R55-16j`, kept `'left_arm'` mapped in `R55-20a`, corrected `wrong-contact-zone` move offset `-2,1` -> `-3,1`, and isolated the multi-contract mask fixture in `test_m2_additional_contract_seam_zone_and_patch_errors`.
- **Files added/modified**:
  - `[NEW] src/pixelsmith/layers.py`: Closed `pixelsmith-layers/1` schema loader, verbatim `.segments` (`pixelsmith-segments v1`) & `.mask` (`pixelsmith-mask v1`, `'1'`/`.` only) parsers/writers, Frame-0 4-part `flip_reserve` validation, multi-contract underpaint validation & merge, `CompositeStack` (`Stack_F`/`Top_F`/`NextBelow_F`), depth-unshielded graph $G_k(u, c_u)$ (`R55-F2`), two-endpoint `pair_contact_unshielded` (`Amendment 1 Finding C`), 5-condition `rigid_F[V]` & 12-op atomic `apply_m2_patch` (`R55-F3`, `Amendment 2 Findings A1/E`), `propose_layers`, 5-panel `preview_layers`, `lint_m2_frames`, and all-frame `verify_isolated_layer_replay`.
  - `[MODIFY] src/pixelsmith/{anatomy,patch,anim,cli}.py`: `write_anatomy_lock`/`verify_anatomy_lock` `mode: "m2"` supporting both M1 & M2 specs under `examples/tree_enemy/anatomy.lock.json` while rejecting `mode: "m1"` on M2 specs; `load_spec`/`_resolve_frames_m2`/repeatable `--hide-layer`; `pixelsmith layers propose|check|preview` CLI commands; untouched Legacy `v0.2.0` & M1 paths.
  - `[NEW] tests/test_layers_m2.py`: Full M2 regression suite (`R55-01`, `R55-02`, `R55-05`, `R55-09`, `R55-14`, `R55-16a..m`, `R55-18` all 11 rows, `R55-20a,c,d,f`, `CE-6`, contracts, `segment-seam-gap`, `mode: "m2"` locks, CLI, and `--hide-layer` frame-`k >= 1` mismatch).
  - `[NEW] examples/tree_enemy/layers.json` (verbatim `R5.2` Sec 8 `28`-segment schema), `examples/tree_enemy/master.segments` (`6,655` px), `examples/tree_enemy/underpaint/{body.pgrid,body.segments,body_trunk_expected.mask,body_root_right_expected.mask}` (`26px` `seg_trunk` shoulder + claw-inner bark underpaint; `5px` `seg_root_right` underpaint), `[MODIFY] examples/tree_enemy/anatomy.lock.json` (`mode: "m2"`), `[NEW] examples/tree_enemy/anims/claw_reach_layered/{spec.json,f1.patch..f5.patch}` (`6` frames, `750ms`, `0` warnings).
- **Verification commands & exit codes**:
  - `$env:PYTHONPATH="src"; python -m pytest -q`: `242 passed in 23.16s` (exit `0`)
  - `$env:PYTHONPATH="src"; python -m pixelsmith.cli anatomy check examples/tree_enemy/anatomy.json --strict`: exit `0`
  - `$env:PYTHONPATH="src"; python -m pixelsmith.cli layers check examples/tree_enemy/layers.json --strict`: `layers 128x128: 5 layers, 28 segments, 2 contracts`, `OK`, exit `0`
  - `$env:PYTHONPATH="src"; python -m pixelsmith.cli layers preview examples/tree_enemy/layers.json`: `comp diff=0px`, exit `0`
  - `$env:PYTHONPATH="src"; python -m pixelsmith.cli anim lint examples/tree_enemy/anims/claw_reach_layered/spec.json --strict`: `6 frames, 750ms total`, `OK`, exit `0`
  - `$env:PYTHONPATH="src"; python -m pixelsmith.cli anim lint examples/tree_enemy/anims/claw_reach_layered/spec.json --hide-layer front_arms --strict`: `OK`, exit `0`
  - `$env:PYTHONPATH="src"; python -m pixelsmith.cli anim lint examples/tree_enemy/anims/claw_reach_layered/spec.json --hide-layer front_details --strict`: `OK`, exit `0`
  - `$env:PYTHONPATH="src"; python -m pixelsmith.cli anim lint examples/tree_enemy/anims/claw_reach_layered/spec.json --hide-layer back_limbs --strict`: `OK`, exit `0`
  - `$env:PYTHONPATH="src"; python -m pixelsmith.cli anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o $env:TEMP\ps_m2_claw_reach_layered --hide-layer front_arms --strict --require-lock`: `OK`, exit `0`
  - `$env:PYTHONPATH="src"; python -m pixelsmith.cli anim build examples/tree_enemy/anims/claw_reach/spec.json -o $env:TEMP\ps_m1c_recheck --strict --require-lock`: `OK`, exit `0`
  - `$env:PYTHONPATH="src"; python -m pixelsmith.cli anim lint examples/slime/anims/idle/spec.json --strict`: `OK`, exit `0`
- **Generated human-review preview artifacts**:
  - `examples/tree_enemy/out/layers_preview/layers_preview_5panel.png` & `panel_4_layer_occlusion_hidden.png` (copied to artifact dir)
  - `examples/tree_enemy/anims/claw_reach_layered/out/claw_reach_layered.gif`, `claw_reach_layered_contact.png`, `hidden_front_arms/claw_reach_layered.gif`, `hidden_front_arms/claw_reach_layered_contact.png` (copied to artifact dir)
- **Preserved hashes verified unchanged (SHA-256)**:
  - `evals/corpus/anatomy_params_frozen.json`: `63B5720DF75F8E3112162FBE2ADD3BC65689C75652704245683C5730B150765E`
  - `evals/corpus/anatomy_held_out/freeze_manifest.json`: `740D59D39880C2380748CC7AC4F0231F69BEDEC7AB3159F76529B1AB978FC7DF`
  - `evals/corpus/baseline_anatomy_v0_2_0.json`: `BB156AE5E30847C9E57A8E92A881C9B10C88D343DF6CB1349079FBCE34F2E8BF`
  - `evals/corpus/m1c_held_out_predictions.json`: `17EE3C455F8CAA69C44634E1C32A7B553E1342060B3CBC2CA1D79FE2E4FA77B2`
  - `evals/corpus/m1c_held_out_eval_report.json`: `CE81DD4A2BCE9A5301D8DB91648911D36227694AA4081A08B5D5BFBA14831AAB`
- **Scope note**: `MIN-03` (`M3` `dir_fd`/`renameat` export) remains deferred to `M3`. `examples/tree_enemy/master_x4.png`, `examples/player/`, `**/out/`, and `docs/plans/PLAN-*` remain untracked/untouched. **STOPPED for owner 5-panel + `claw_reach_layered.gif` review before `M3`.**

---

## Commit `M3`: Layered PNG Export, Manifest, Isolated Export-Root Verification & Clean-Archive Gate
- **History**: Direct on `main` over `M1a` (`d544301`), `M1b` (`98255fd`), `M1c` (`8a07a58`), and `M2` (`4fdc282`). *(The M3 commit SHA cannot be self-embedded inside `HEAD^{tree}` without changing the tree hash; the exact M3 commit hash and tree hash are reported verbatim in the M3 completion report and verified via `git log -1` / `git rev-parse HEAD^{tree}`.)*
- **Pre-fix failing-first TDD run**:
  - Created `tests/test_export_m3.py` importing `export_layers`; `$env:PYTHONPATH="src"; python -m pytest tests/test_export_m3.py -q` exited `1` (`ImportError: cannot import name 'export_layers' from 'pixelsmith'`).
- **Files added/modified**:
  - `[NEW] src/pixelsmith/export_layers.py`: Closed `pixelsmith-layer-manifest/1` builder/serializer/validator, `verify_frame_rgba_equivalence` (`0px`/0-channel exact RGBA diff across all frames), `_PosixPinnedExportSession` (`MIN-03` pinned `dir_fd` + `os.rename`), `_WindowsValidatedExportSession`, `open_isolated_export_session`, `write_layered_bundle_in_session`, `write_failure_crops_in_session`, `export_layered_outputs`, and fail-closed `verify_standalone_manifest`.
  - `[MODIFY] src/pixelsmith/anim.py`: Preserved Legacy and M1 flat builds unchanged; routed multi-layer `anim build` (including `--keys-only`, `--hide-layer`, and anatomy failure crops) through `open_isolated_export_session`, emitting `manifest.json` and `layers/<layer_id>/frame_NNN.png` alongside canonical flattened `frames/NAME_kk.png` + sheet/GIF/contact/diff, and enforcing `session.verify_isolated_export()`. Preserved `m1_state`/`m2_state` in `keys_only`.
  - `[MODIFY] src/pixelsmith/cli.py`: Printed `manifest` and `layers_dir` in `cmd_anim_build`; added `pixelsmith layers check-manifest <manifest> [--json] [--workspace-root <dir>]`.
  - `[NEW] tests/test_export_m3.py`: Manifest schema/types/`..` path tests, multi-frame RGB/alpha/transparent-RGB negative composite equivalence tests, `R55-15` / `R55-19a..m` security tests (including Windows NTFS junction & deterministic `FakePosixOS` `MIN-03` capability/renameat/`macos`/`R55-19h..j`/FD-cleanup suite), Tree Enemy M3 + `--hide-layer` integration, and Legacy/M1 compatibility tests.
  - `[MODIFY] tests/test_evals.py`: Added `_assert_master_x4_untracked()` (checking `git ls-files` inside `.git` checkouts and `not exists()` in `.git`-free extracted archives) and `_raw_eol_sha256_variants()` (matching LF/CRLF SHA-256 variants under Windows `core.autocrlf=true` `git archive` export + canonical SHA-256 checks) so M1a/M1c corpus tests run identically inside extracted `git archive` fresh virtualenvs without altering any `evals/corpus/` file or weakening tamper detection.
  - `[MODIFY] README.md`, `CHANGELOG.md`, `skills/pixelsmith/SKILL.md` (`71` lines <= `110`), `[NEW] skills/pixelsmith/references/anatomy-and-layers.md`, `[MODIFY] docs/plans/PROGRESS-anatomy-attachments.md` (this progress log, required by Section 14).
- **Manifest schema & output structure**:
  - Output root: `manifest.json`, `frames/NAME_kk.png`, `frames/NAME_kk.pgrid`, `layers/<layer_id>/frame_NNN.png`, `NAME.png`, `NAME.json`, `NAME.gif`, `NAME_contact.png`, `NAME_diff.png` (plus `hidden_<slug>/...` when `--hide-layer` is used).
  - Closed `pixelsmith-layer-manifest/1` schema: required `schema`, `app`, `version`, `name`, `size`, `ppu`, `loop`, `pivot`, `direction`, `palette`, `layers` (strictly ascending unique `z`, `opacity: 255`), `frames` (`0..N-1`), plus optional `pivot_norm_unity` (`[0.5, 0.0]` / `[0.5, 0.5]`); rejects unknown keys, `"approved*"` keys, `bool`-as-`int`, and `..`/absolute paths.
- **Security strategy & platform limitations**:
  - Separated input/standalone trust (`trusted_workspace_root`, fail-closed `untrusted-workspace-root` without `--workspace-root` or `.git`/`pyproject.toml`) from `anim build -o <out>` (`isolated_export_root`).
  - POSIX (`os.name == "posix"`, `MIN-03`): checks `{os.open, os.mkdir, os.stat, os.unlink, os.rename} <= os.supports_dir_fd` plus `O_DIRECTORY`, `O_NOFOLLOW`, `O_CLOEXEC` (never checks or uses `os.replace`), normalizes narrow macOS `/tmp` & `/var` aliases, walks/creates dirs via `dir_fd`, writes exclusive temps via `openat` + `O_NOFOLLOW`, commits via `os.rename(..., src_dir_fd=dfd, dst_dir_fd=dfd)`, verifies Step 8 terminal inode identity, and closes all FDs in `finally` blocks.
  - **Honest platform & host limitations**: On Windows (`os.name == "nt"`, Python `3.14.2`), stdlib exposes `os.supports_dir_fd == set()` and lacks `O_DIRECTORY`/`O_NOFOLLOW`; Windows export deterministically rejects drive roots, static user symlinks, and NTFS junctions (`isjunction`) and swaps via `os.replace`, leaving a concurrent local TOCTOU race inside shared temp directories as a documented stdlib limitation. On this unprivileged Windows host, real OS `os.symlink` tests and the real POSIX kernel test skip cleanly (`7 passed, 2 skipped` in `tests/test_export_m3.py`), while `MIN-03`, macOS alias normalization, and `R55-19h,i,j` race paths are verified deterministically via `FakePosixOS`.
- **Composite RGBA equivalence & Tree Enemy results**:
  - Frame-by-frame exact 4-channel RGBA composite equivalence (`0px` diff, `0` tolerance) enforced internally on every multi-layer build and standalone `layers check-manifest`: Tree Enemy `claw_reach_layered` (`6` frames, `5` visible layers, `128x128`) passed with `rgba diff=0px` (both full and `--hide-layer front_arms`), with underpaint masks preserved in `layers/body/frame_000..005.png`.
- **Verification commands & exit codes**:
  - `$env:PYTHONPATH="src"; python -m pytest tests/test_export_m3.py -v`: `7 passed, 2 skipped in 12.40s` (`M3_EXIT=0`)
  - `$env:PYTHONPATH="src"; python -m pytest -q`: `249 passed, 2 skipped in 43.34s` (`FULL_EXIT=0` / `REPO_PYTEST_EXIT=0`; 2 skipped on unprivileged Windows: `test_m3_real_os_symlink_blocking` and `test_m3_real_posix_kernel_dir_fd_and_symlink_blocking`)
  - `$env:PYTHONPATH="src"; python -m pytest tests/test_prompts.py -v`: `21 passed in 0.28s` (`PROMPTS_EXIT=0`)
  - `(Get-Content skills\pixelsmith\SKILL.md).Count`: `71` lines (`<= 110`)
  - `pixelsmith anim lint examples/slime/anims/idle/spec.json --strict`: `OK`, exit `0`
  - `pixelsmith anatomy check examples/tree_enemy/anatomy.json --strict`: `18 parts, 17 joints`, `OK`, exit `0`
  - `pixelsmith layers check examples/tree_enemy/layers.json --strict`: `5 layers, 28 segments, 2 contracts`, `OK`, exit `0`
  - `pixelsmith anim build examples/tree_enemy/anims/claw_reach/spec.json -o $env:TEMP\ps_m1 --strict --require-lock`: `OK`, exit `0`
  - `pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o $env:TEMP\ps_m3 --strict --require-lock`: `rgba diff=0px`, `OK`, exit `0`
  - `pixelsmith layers check-manifest $env:TEMP\ps_m3\manifest.json --workspace-root $env:TEMP\ps_m3`: `manifest 128x128: 5 layers, 6 frames (rgba diff=0px)`, exit `0`
  - `pixelsmith layers check-manifest $env:TEMP\ps_m3\manifest.json` (no `--workspace-root`): `error: untrusted-workspace-root`, exit `2`
  - `pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o $env:TEMP\ps_m3_hidden --hide-layer front_arms --strict --require-lock`: `OK`, exit `0`
  - `pixelsmith layers check-manifest $env:TEMP\ps_m3_hidden\manifest.json --workspace-root $env:TEMP\ps_m3_hidden`: `rgba diff=0px`, exit `0`
- **Preserved SHA-256 hashes (verified unchanged)**:
  - `evals/corpus/anatomy_params_frozen.json`: `63B5720DF75F8E3112162FBE2ADD3BC65689C75652704245683C5730B150765E`
  - `evals/corpus/anatomy_held_out/freeze_manifest.json`: `740D59D39880C2380748CC7AC4F0231F69BEDEC7AB3159F76529B1AB978FC7DF`
  - `evals/corpus/baseline_anatomy_v0_2_0.json`: `BB156AE5E30847C9E57A8E92A881C9B10C88D343DF6CB1349079FBCE34F2E8BF`
  - `evals/corpus/m1c_held_out_predictions.json`: `17EE3C455F8CAA69C44634E1C32A7B553E1342060B3CBC2CA1D79FE2E4FA77B2`
  - `evals/corpus/m1c_held_out_eval_report.json`: `CE81DD4A2BCE9A5301D8DB91648911D36227694AA4081A08B5D5BFBA14831AAB`
  - `docs/plans/PLAN-anatomy-attachments-R5.5.md`: `6247C6BEA20F4EF25AEF66B27A04724EB21B6368E57BB67AD7ED8AFB70E2CA97`
  - `docs/plans/PLAN-anatomy-attachments-R5.5-final.md`: `FD159169BA9DBD2B400177342BB405E609388D610A75AD2D2AF0E5D75378809A`
  - `docs/plans/PLAN-anatomy-attachments-R5.5-final-review-amendment.md`: `0EE23E7A9F7FD4EBA403E112E9522737B684C92CDF2884CE16493240FE6AA458`
  - `docs/plans/PLAN-anatomy-attachments-R5.5-final-review-amendment-2.md`: `79135B7C652FAEEE943BB20C2A098F75F274585CB4ECAE64C81FEAD3716E52A2`
- **Clean-archive fresh-environment gate (`git archive` from staged `git write-tree`)**:
  - Staged tree `74af573394c38ff8412447f0b9b6c560b08caec0` exported via `git archive --format=zip`, extracted to clean temp dir, installed into fresh `python -m venv` via `pip install ".[dev]"` (`ARCHIVE_PIP_EXIT=0`), `pytest -q` -> `249 passed, 2 skipped in 39.38s` (`ARCHIVE_PYTEST_EXIT=0`), `SKILL.md` = `71` lines (`<= 110`), `pixelsmith anim build examples\tree_enemy\anims\claw_reach_layered\spec.json --strict --require-lock` (`ARCHIVE_BUILD_EXIT=0`), `pixelsmith layers check-manifest ... --workspace-root ...` (`rgba diff=0px`, `ARCHIVE_MANIFEST_EXIT=0`).
  - After recording this result in `PROGRESS-anatomy-attachments.md`, the final `git write-tree` was re-verified via the same fresh-venv clean-archive gate prior to committing `M3` directly on `main`.

---

## M3 CI Follow-Up: POSIX Symlink Test Portability Fix
- **GitHub Actions status observed on M3 commit `0295f6c1689036682efc456c00b8f2636fcd2144`**:
  - `test (windows-latest, 3.12)`: `success`
  - `test (ubuntu-latest, 3.12)`: `failure` (`250 passed, 1 failed` on `tests/test_export_m3.py::test_m3_isolated_export_root_security_and_standalone_manifest` at line 677, `Failed: DID NOT RAISE SpecError`)
  - `test (macos-latest, 3.12)`: `failure` (`250 passed, 1 failed`, identical failure at line 677)
- **Root cause & exact execution path**:
  - **Test portability / mock-seam mismatch (NOT a production security defect).**
  - On POSIX (`ubuntu-latest`, `macos-latest`), `open_isolated_export_session(out)` (`src/pixelsmith/export_layers.py:945`) takes `_use_posix_dir_fd() == True` (`L71–72`) and instantiates `_PosixPinnedExportSession` (`L521`), which runs `_check_posix_dir_fd_capabilities()` (`L386`), `_posix_normalize_components()` (`L400`), and `_posix_walk_or_create_dir()` (`L449`). Every ancestor and leaf component is opened from `"/"` using kernel `os.open(comp, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC, dir_fd=cur_fd)` and maps `{ELOOP, EMLINK, ENOTDIR}` (`L57`) to `SpecError("path-escapes-trusted-root")`.
  - `_PosixPinnedExportSession` intentionally does **not** call `Path.is_symlink()`; that mock seam belongs strictly to `_WindowsValidatedExportSession` (`is_symlink_or_junction()` at `L782`). Creating a real directory `mocked_parent` and monkeypatching `Path.is_symlink` only tested Windows fallback behavior and did not trigger kernel `O_NOFOLLOW` on Linux/macOS.
- **Files modified (`2` files, zero changes to `src/pixelsmith/export_layers.py` or frozen corpora)**:
  - `[MODIFY] tests/test_export_m3.py`: Kept deterministic mocked `Path.is_symlink`, mocked `os.path.isjunction`, and real NTFS junction checks scoped to `os.name == "nt"`, and updated the POSIX (`os.name != "nt"`) branch of `test_m3_isolated_export_root_security_and_standalone_manifest` (plus `test_m3_real_os_symlink_blocking` and `test_m3_real_posix_kernel_dir_fd_and_symlink_blocking`) to test real filesystem symlinks on leaf, parent, nested-ancestor, and broken/dangling ancestor paths through both `open_isolated_export_session()` and `anim_mod.build()`.
  - `[MODIFY] docs/plans/PROGRESS-anatomy-attachments.md`: Recorded root cause, fix rationale, and local verification evidence.
- **Verification evidence**:
  - Windows local (`Python 3.14.2`): `$env:PYTHONPATH="src"; python -m pytest tests/test_export_m3.py -v` -> `7 passed, 2 skipped in 17.27s` (`M3_TESTS_EXIT=0`); `$env:PYTHONPATH="src"; python -m pytest -q` -> `249 passed, 2 skipped in 51.81s` (`FULL_SUITE_EXIT=0`; 2 skipped on unprivileged Windows: `test_m3_real_os_symlink_blocking`, `test_m3_real_posix_kernel_dir_fd_and_symlink_blocking`).
  - Local WSL Ubuntu (`Python 3.12.3` kernel `O_NOFOLLOW` check with `open_isolated_export_session` and in-memory `PIL`/`numpy` stubs): confirmed `{os.open, os.mkdir, os.stat, os.unlink, os.rename} <= os.supports_dir_fd` (`os.replace in os.supports_dir_fd == False`) and `open_isolated_export_session` rejected real leaf, parent, nested-ancestor, and broken symlinks with `SpecError("path-escapes-trusted-root")` while writing cleanly to a normal directory.
  - Preserved SHA-256 hashes verified unchanged (`anatomy_params_frozen.json`, `freeze_manifest.json`, `baseline_anatomy_v0_2_0.json`, `m1c_held_out_predictions.json`, `m1c_held_out_eval_report.json`).
  - **Honesty status**: Full GitHub Actions runs on `ubuntu-latest` and `macos-latest` remain pending push to `origin/main`; CI is NOT claimed fixed until actual GitHub Actions runs pass on both platforms.
