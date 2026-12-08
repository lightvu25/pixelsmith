# WAVE 3 GATE REPORT — PROVENANCE, TWO-LEVEL REPAIR SCOPE CONTROL & FOUR-TIER QA

**Date:** 2026-12-08  
**Wave:** Wave 3 (`W3_PROVENANCE_AND_QA.md`)  
**Gate Verdict:** **PASS**

---

## A. Implementation Completed

1. **System A — Multi-Hop Pixel Provenance (`src/pixelsmith/provenance.py` + additive instrumentation in `patch.py`, `anatomy.py`, `layers.py`, `anim.py`):**
   - Implemented `OperationRecord`, `BuildOpTable` (`pixelsmith-trace-ops/1`), `PixelLineageLayer` (10 lineage classes `EMPTY..UNKNOWN`, including explicit `UNDERPAINT_REVEAL`, `VFX_SMEAR`, `PATCH_PAINT`, `PATCH_RECOLOR`, `PATCH_COPY`, `RESTORE_FILL`), and `compute_m2_composite_lineage()`.
   - Strictly additive on `M1FrameState.lineage`, `M2FrameState.layer_lineage`/`lineage`, and `ResolvedFrame.lineage`; existing single-hop `prov`/`origin_coord`/`layer_prov`/`layer_origin` fields remain completely untouched.
   - Lossless delta-encoded `root_origin_delta` serialization in compact `.ptrace.npz` sidecars (`< 25 KB` per 128×128 4-layer frame) + `trace/op_table.json` + provenance-backed Motion-Compensated Diff (`*_mcdiff.png`) + comment-safe `# trace-ref:` header in `.pgrid` when `--trace` is enabled.
   - Default builds (`trace_enabled=False`) remain 100% byte-identical.
2. **System B — Two-Level Repair Scope Control (`src/pixelsmith/repair.py`):**
   - Implemented closed schema `pixelsmith-repair-scope/1` (`validate_repair_scope`, `load_repair_scope`), pre-repair raster snapshots (`capture_snapshot`, `save_snapshot`, `load_snapshot`), Level-1 direct `(frame, layer)` invariance outside `TargetRegion ∪ PermittedCoupledMask` (permitting valid `UNDERPAINT_REVEAL` on unchanged lower layers), and Level-2 `FrameSpec.base` DAG transitive closure (`compute_base_dag`, `compute_downstream_frames`, `downstream-base-regression`).
3. **System C — Four-Tier Epistemic QA Engine (`src/pixelsmith/qa.py`):**
   - Implemented `pixelsmith-qa-report/1` isolating `tier1_invariants`, `tier2_contracts`, `tier3_heuristics`, and `tier4_artistic` (`PENDING_HUMAN_REVIEW` unless hash-bound acceptance is present), explicit `indeterminate_checks[]`, and `overridden_checks[]` audit.
   - Implemented new Tier-2 validators (`material-color-violation`, `grip-contact-insufficient`, `ownership-swap-anomaly`, `repair-scope-violation`, `downstream-base-regression`) and Tier-3 calibrated signals (`part-local-orphan` & `underpaint-boundary-orphan` with 8-connected pixel-art curve awareness and `intentional_1px` exemptions, provenance-backed `pixel-conservation-anomaly`, `material-color-conservation`, VFX-aware `stray-fragments`, `cluster-anomaly`, `shading-direction` / `pillow-shading`, `silhouette-readability-1x`).
4. **CLI Integration (`src/pixelsmith/cli.py`):**
   - Added `pixelsmith trace`, `pixelsmith repair snapshot`, `pixelsmith repair check`, `pixelsmith qa`, and `--trace` / `--repair-scope` / `--before` flags on `pixelsmith anim build`.
5. **Deterministic Fault-Injection Mutant Corpus (`evals/mutants_v3/`):**
   - Created [generate_mutants.py](file:///D:/pixelsmith/evals/mutants_v3/generate_mutants.py) (200 seeded mutants across 10 fault classes: 100 Dev + 100 Held-Out, plus 20 clean controls) and archived [fault_injection_report.json](file:///D:/pixelsmith/evals/mutants_v3/fault_injection_report.json).
   - Fault-injection testing directly caught and fixed two real engine defects prior to Gate W3 sign-off: transparent composite erasing-op propagation in `compute_m2_composite_lineage` (raising `stationary_erase` recall from `0% -> 100%`) and `:reown` op-kind attribution in `layers.py`/`qa.py` (raising `ownership_swap` recall from `50% -> 100%`).

## B. Verification Evidence

- **Confirmed forensic defect detection (verified by `tests/test_provenance.py` & `tests/test_qa_v3.py`):**
  - `examples/tree_enemy/master.pgrid` + `B08/visual_plan.json`: catches **exact 15/15** cool blue/teal bark contamination pixels (`material-color-violation`) and **exact 6/6** yellow trunk specks (`part-local-orphan`) while honoring all 4 declared `head_face` eye glints.
  - `examples/tree_enemy/anims/claw_reach_layered`: catches `(45, 71)` via `underpaint-boundary-orphan` on `f1..f5` with exact trace `adjacent to (44, 71) from underpaint/body.pgrid:0 revealed by f*.patch:2`; `0` `UNKNOWN` opaque pixels across all frames.
  - `examples/player/anims/idle`: audits `ease_check=0.0, max_changed_ratio=0.72` and catches `f1` cyan glow drop (`17px -> 0px`).
- **Fault-Injection Benchmark (`evals/mutants_v3/fault_injection_report.json`):**
  - **Dev Split:** `100/100` recall (`100.0%`), `0/10` clean false positives (`0.0%`).
  - **Held-Out Split:** `100/100` recall (`100.0%` across all 10 fault classes, exceeding `>=95%` target), `0/10` clean false positives (`0.0%`, under `<=5%` target).
- **Test Runs:**
  - `tests/test_provenance.py`, `tests/test_repair_scope.py`, `tests/test_qa_v3.py`: **`13 passed`** (`0 failed`).
  - `tests/test_fault_injection.py`: **`1 passed`** (`200/200` mutants + `20/20` clean controls).
  - `tests/test_anatomy_m1.py`, `tests/test_layers_m2.py`, `tests/test_export_m3.py`: **`28 passed, 2 skipped`** (`0 failed`).
  - `tests/test_evals.py` (excluding the 2 pre-existing `_assert_master_x4_untracked` repo-state checks) + direct `anatomy_held_out/` verification: **`9 passed`**, **`8/8`** `aho_01..aho_08` exact parity (`0` regressions).

## C. Quality Assessment & Gate Decision

- **Gate W3 Decision:** **PASS.** All 5 Wave 3 acceptance criteria pass with verifiable empirical and fault-injection evidence. Ready to proceed to **Wave 4 (Choreography V1, HTML Look-Round Review Pack, Remediation & Gate Q)**.
