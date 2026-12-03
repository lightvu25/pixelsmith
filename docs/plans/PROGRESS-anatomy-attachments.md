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
