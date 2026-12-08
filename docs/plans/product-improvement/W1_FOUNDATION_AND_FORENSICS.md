# WAVE 1 — FOUNDATION, FORENSICS & PILOT BENCHMARK

**Document Role:** Wave 1 Subplan (1 of 6)  
**Parent Plan:** [PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md)  
**Supporting Core Docs:** [PIXELSMITH_ARCHITECTURE_AND_FAILURE_AUTOPSY.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_ARCHITECTURE_AND_FAILURE_AUTOPSY.md) · [PIXELSMITH_QUALITY_STANDARDS_AND_BENCHMARK.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_QUALITY_STANDARDS_AND_BENCHMARK.md) · [PIXELSMITH_WAVE_RISK_REGISTER.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_WAVE_RISK_REGISTER.md)  
**Exit Gate:** **Gate W1** (Green Repository Baseline + Forensics Closure + Frozen 12-Task Pilot)

---

## 1. Objective

Establish a trustworthy, 100%-green engineering and evaluation baseline on `D:\pixelsmith` before adding new planning, provenance, or choreography capabilities. Specifically:
1. Resolve the three verified baseline test failures (`master_x4.png` test hygiene and 102 unindexed visual files + duplicate `visual.zip`).
2. Eliminate low-risk foundational hygiene defects surfaced in Part 0 (stale `out/anatomy/*.png` crops on clean rebuild, duplicate `load_spec`/`resolve_frames` pass in `cli.py:cmd_anim_build`, raw `np.int64(...)` repr in `anatomy.py` messages, `M2FrameState.grid` `int32` vs `int16` dtype mismatch).
3. Close any owner-supplied forensic addendum on the unavailable rejected animations (`claw_strike_vslice`, `sword_slash`, `idle_breathe`) and freeze the **12-task initial pilot (`P01`–`P12`, strict subset of the 30-task Master Benchmark)** alongside the Part 1 quality standard and defect catalog.

## 2. Scope

- **In Scope:**
  - Repository baseline hygiene & CI guard ensuring POSIX-only tests are never silently skipped on Linux/macOS.
  - Fixing the 4 confirmed small codebase defects from Part 0 without changing any existing validation semantics or breaking `anatomy_held_out/` (`8/8`) or `held_out/` (`12/12`).
  - Creating the frozen benchmark manifest, pilot task input specifications (`evals/benchmark_v3/`), and rubric definitions separating `dev` / `val` / `held_out`.
  - Preserving `evals/corpus/anatomy_held_out/`, `evals/corpus/anatomy_params_frozen.json`, `evals/corpus/held_out/`, and any external C1/C2 or Token Efficiency records untouched.
  - Updating stale [prompts/context.md](file:///D:/pixelsmith/prompts/context.md) accuracy only if approved (and regenerating `MEGA-PROMPT.md` via `python prompts/build_mega.py` so `test_mega_prompt_is_up_to_date` stays green).
- **Not In Scope:** New Visual Contract engine (W2), Provenance rasters or Repair Scope Lock (W3), Choreography V1 (W4), Reference Intelligence (W5), Aseprite/Unity integration (W6).

## 3. Current Dependencies

- **Codebase baseline:** `D:\pixelsmith` (`288 passed, 3 failed, 2 skipped` as measured in Part 0).
- **Required Owner Decisions before starting W1 code:** `OD-01` (`examples/tree_enemy/master_x4.png` disposition), `OD-02` (quarantine/removal of unindexed `skills/pixelsmith/references/visual/` + `visual.zip`), `OD-03` (confirmation of 12-task pilot task list `P01`–`P12`).
- **Optional Owner Input:** Archived rejected frames/specs for `claw_strike_vslice`, `sword_slash`, `idle_breathe` (if owner wants a pre-W4 forensic addendum; W1 proceeds cleanly even if absent).

## 4. Proposed Architecture

Wave 1 makes **zero invasive architectural rewrites**; it hardens existing boundaries so W2–W4 build on a deterministic foundation:

```mermaid
flowchart LR
  A["WP1.1 Baseline Hygiene<br/>(3 Failing Tests Fixed +<br/>CI POSIX Guard)"] --> B["WP1.2 Part-0 Micro-Fixes<br/>(Single-Pass Build, Clean Crops,<br/>int16 Parity, Plain Int Coords)"]
  B --> C["WP1.3 Defect Catalog &<br/>Forensics Addendum"]
  C --> D["WP1.4 30-Task Schema &<br/>Frozen 12-Task Pilot (P ⊂ M)"]
  D --> G1{"Gate W1"}
```

## 5. Detailed Work Packages

### WP1.1 — Restore 100% Green Baseline & CI POSIX Verification
- Execute owner-approved `OD-01` for `examples/tree_enemy/master_x4.png` so `test_m1a_anatomy_corpora_freeze_manifest_and_baseline` and `test_m1c_held_out_one_shot_and_tree_enemy_rig` pass.
- Execute owner-approved `OD-02` for `skills/pixelsmith/references/visual/` (102 unindexed files, 4.69 MB) and `skills/pixelsmith/references/visual.zip` (4.27 MB) so `test_visual_reference_and_discipline_integrity` passes and core skill size stays clean.
- Add a CI check in [.github/workflows/ci.yml](file:///D:/pixelsmith/.github/workflows/ci.yml) verifying that `test_m3_real_posix_kernel_dir_fd_and_symlink_blocking` executes (0 skips) on `ubuntu-latest` and `macos-latest`.

### WP1.2 — Part-0 Confirmed Hygiene Micro-Fixes
- **Eliminate double frame resolution in `anim build`:** Update `anim.build()` ([anim.py:647](file:///D:/pixelsmith/src/pixelsmith/anim.py#L647)) to optionally return/pass already-resolved `frames` + `spec` to `cli.py:cmd_anim_build` ([cli.py:361-366](file:///D:/pixelsmith/src/pixelsmith/cli.py#L361-L366)) so `--lint` does not re-load and re-resolve every frame a second time.
- **Purge stale `out/anatomy/*.png` failure crops on rebuild:** Reconcile `out/anatomy/` inside `write_failure_crops_in_session` ([export_layers.py:1005-1045](file:///D:/pixelsmith/src/pixelsmith/export_layers.py#L1005-L1045)) and `render_failure_crops` ([anatomy.py:3398-3439](file:///D:/pixelsmith/src/pixelsmith/anatomy.py#L3398-L3439)) so clean rebuilds remove stale failure PNGs from prior failed builds (verified on `examples/tree_enemy/anims/claw_reach_layered/out/anatomy/`).
- **Fix `np.int64` repr leakage in `anatomy.py` / `layers.py` warning messages:** Cast coordinate tuples explicitly to `(int(x), int(y))` before string interpolation so JSON/CLI messages never emit `(np.int64(7), np.int64(14))`.
- **Restore `Grid.data` `int16` dtype parity in `M2FrameState`:** Update [layers.py:1223,1362,1405](file:///D:/pixelsmith/src/pixelsmith/layers.py#L1223) from `.astype(np.int32)` to `.astype(np.int16)` matching `Grid` contract ([grid.py:39](file:///D:/pixelsmith/src/pixelsmith/grid.py#L39)).

### WP1.3 — Forensic Addendum & Machine-Readable Defect Catalog
- If the owner provides archived artifacts for `claw_strike_vslice`, `sword_slash`, or `idle_breathe`, inspect them at 1× and nearest-neighbor zoom and append confirmed rows to the forensic log (`docs/plans/product-improvement/evidence/w1-forensics-addendum.md`). If not supplied, formally close the addendum as "artifacts unavailable; greenfield W4 remediation authorized."
- Materialize the Part 1 Defect Catalog (`DEF-01`..`DEF-08+`) as a versioned structured artifact (`docs/plans/product-improvement/evidence/defect_catalog_v1.json`) linking each defect to its planned W3/W4 detector and repair recipe.

### WP1.4 — Benchmark Specification & Frozen 12-Task Pilot (`P ⊂ M`)
- Create `evals/benchmark_v3/` with:
  - `master_benchmark_30.json` (`pixelsmith-benchmark/1`): defines all 30 tasks (`B01`–`B30`), track, split (`dev`/`val`/`held_out`), `pilot: true|false` (exact 12 tasks `P01`–`P12`), canvas/rig class, required input files, and 9-axis scoring schema.
  - `pilot_12/` task inputs and frozen `pilot_held_out/freeze_manifest.json` (`pixelsmith-corpus-freeze/1`, SHA-256 digests of the 4 held-out pilot tasks `B05`, `B17`, `B23`, plus `B08`/`B13`/`B14`/`B16`/`B19`–`B21` dev/val fixtures).
  - Non-collapsing 9-axis scorecard template (`evals/benchmark_v3/scorecard_schema.json`) and runner stub (`evals/benchmark_v3/verify_freeze.py`).

## 6. Implementation Sequence

1. Confirm `OD-01`, `OD-02`, `OD-03` with owner.
2. Execute **WP1.1** → verify `pytest -q` hits `0 failed`.
3. Execute **WP1.2** (test-first: write failing tests for stale crop cleanup, single-pass `build`, plain-int messages, `int16` dtype, then implement minimal fixes) → re-run full `pytest -q`.
4. Execute **WP1.3** (defect catalog + optional forensic addendum).
5. Execute **WP1.4** (author 30-task registry + 12-task pilot inputs + SHA-256 freeze manifest + freeze verification tests) → verify zero mutation to `evals/corpus/anatomy_held_out/`, `anatomy_params_frozen.json`, and `evals/corpus/held_out/`.
6. Run **Gate W1** verification & archive evidence.

## 7. Interfaces and Data Contracts

- **`evals/benchmark_v3/master_benchmark_30.json` (`pixelsmith-benchmark/1`):**
  ```json
  {
    "schema": "pixelsmith-benchmark/1",
    "version": "3.0.0",
    "splits": {"dev": 10, "val": 10, "held_out": 10},
    "pilot_count": 12,
    "scorecard_axes": [
      "visual_quality", "silhouette_recognizability", "anatomy_attachment",
      "pixel_cleanliness", "editability_provenance", "repair_safety",
      "animation_readability", "regression_fault_rates", "reproducibility"
    ],
    "tasks": [
      {
        "id": "B01", "pilot_id": "P01", "track": "T1_static_creation",
        "split": "dev", "canvas": [16, 16], "rig_mode": "flat",
        "brief_path": "pilot_12/B01/brief.json", "acceptance_rubric_id": "RUB-STATIC-1"
      }
    ]
  }
  ```
- **Internal `anim.build()` return contract (additive, backward-compatible):** Keeps all existing returned dict keys (`name`, `frames`, `gif_frames`, `out_dir`, `hidden_out_dir`, `replay_findings`, `files`) and accepts internal `_return_resolved: bool = False` (or internal helper `_build_core`) so existing callers and tests stay 100% compatible.

## 8. Acceptance Criteria (Observable Outcomes & Required Evidence)

1. **`pytest -q` passes with `0 failed`** on `D:\pixelsmith` (291+ passed; only Windows-specific privilege/POSIX skips allowed locally, with Linux/macOS CI configured to fail if POSIX tests skip). *Evidence:* full `pytest -rA` transcript.
2. **Stale crop cleanup verified:** Running `anim build` on a failing M1/M2 spec writes `out/anatomy/*.png`, fixing the patch and rebuilding removes every stale PNG from `out/anatomy/`. *Evidence:* automated regression test in `tests/test_export_m3.py` and `tests/test_anatomy_m1.py`.
3. **Single-pass `anim build --lint` verified:** Monkeypatch call-count test confirms `resolve_frames` is called exactly **1 time** (not 2) during `pixelsmith anim build SPEC`. *Evidence:* unit test in `tests/test_cli.py`.
4. **Plain integer coordinate formatting & `int16` dtype verified:** Zero `np.int64` substrings in `lint_anatomy_frames` / `lint_m2_frames` output, and `rf.grid.data.dtype == np.int16` for M2 frames. *Evidence:* unit tests in `tests/test_anatomy_m1.py` & `tests/test_layers_m2.py`.
5. **12-task pilot strictly verified as a subset of the 30-task master benchmark:** Automated schema test confirms `len(tasks) == 30`, `len(pilot) == 12`, `set(pilot_ids) <= set(master_ids)`, exact `10/10/10` Dev/Val/Held-Out split, valid SHA-256 `freeze_manifest.json` on pilot held-out inputs, and unchanged SHA-256 hashes on `evals/corpus/anatomy_held_out/freeze_manifest.json` and `anatomy_params_frozen.json`. *Evidence:* `tests/test_benchmark_v3.py`.

## 9. Required Tests and Evidence

- **Positive & Negative Tests (per `AGENTS.md`):**
  - `test_clean_rebuild_removes_stale_anatomy_crops` (negative: stale crop left -> fails without fix; positive: clean rebuild clears directory).
  - `test_anim_build_resolves_frames_once` (asserts call count == 1).
  - `test_anatomy_warning_coords_are_plain_ints` (negative: ensures `np.int64` never appears in message strings).
  - `test_m2_composite_grid_dtype_is_int16`.
  - `test_benchmark_v3_subset_and_freeze_integrity` (positive: valid 30-task + 12-task pilot; negative: tampered held-out file or duplicate/non-subset pilot ID fails).
- **Preserved Corpus Non-Regression Proof:** Exact pass of `test_evals.py` (`anatomy_held_out` `8/8`, `held_out` `12/12`, `anatomy_calibration` `10/10`).

## 10. Risks and Mitigations

- **Risk:** Updating `anatomy.py` coordinate string formatting changes exact message text compared against `evals/corpus/m1c_held_out_eval_report.json`? *Check:* [test_evals.py](file:///D:/pixelsmith/tests/test_evals.py) compares `predicted_codes` (code list, not raw message text) and SHA-256 of existing `m1c_held_out_eval_report.json` (which must NOT be overwritten!). *Mitigation:* Never edit `m1c_held_out_eval_report.json`; verify `test_m1c_held_out_one_shot_and_tree_enemy_rig` passes cleanly.
- **Risk:** Moving unindexed `skills/pixelsmith/references/visual/` files breaks a user's local workflow expecting those raw files. *Mitigation:* Quarantine to a clearly documented local staging path outside `skills/` (e.g., `refs_staging/` ignored by packaging) pending owner W5 curation (`OD-02`).

## 11. Rollback or Fallback Strategy

- Every WP1.1–WP1.4 change is modular and additive. If any micro-fix in WP1.2 introduces unexpected behavior in M2/M3 export sessions, revert only that isolated change while keeping WP1.1 (green tests) and WP1.4 (frozen pilot) intact.

## 12. Owner Decisions Required

- **`OD-01`:** Approve disposition of `examples/tree_enemy/master_x4.png`.
- **`OD-02`:** Approve quarantine/removal of unindexed `skills/pixelsmith/references/visual/` + duplicate `visual.zip` pending W5 curation.
- **`OD-03`:** Approve 30-task Master Benchmark / 12-task Pilot task definitions (`B01`–`B30`, `P01`–`P12`).

## 13. Explicit Out-of-Scope Items

- Building `visual_plan.json` or execution profiles (Wave 2).
- Adding `operation_id` provenance rasters, Repair Scope Lock, or new Tier-2/3 validators (Wave 3).
- Authoring Choreography V1 (`choreo.py`) or rebuilding `claw_strike_vslice` / `sword_slash` / `idle_breathe` (Wave 4).
- Curating/licensing visual references into `visual-index.md` or implementing Reference Intelligence (Wave 5).
- Native `.aseprite`, Unity layered importer, or formal C2 evaluation (Wave 6).
