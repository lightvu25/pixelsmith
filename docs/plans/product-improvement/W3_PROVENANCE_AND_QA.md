# WAVE 3 — PROVENANCE, EDITABILITY SCOPE CONTROL & FOUR-TIER QA

**Document Role:** Wave 3 Subplan (3 of 6)  
**Parent Plan:** [PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md)  
**Data Model Spec:** [PIXELSMITH_ARCHITECTURE_AND_FAILURE_AUTOPSY.md §4](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_ARCHITECTURE_AND_FAILURE_AUTOPSY.md#L155-L270)  
**QA Spec:** [PIXELSMITH_QUALITY_STANDARDS_AND_BENCHMARK.md §1–3](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_QUALITY_STANDARDS_AND_BENCHMARK.md)  
**Upstream Dependency:** **Gate W2** ([W2_VISUAL_PLANNING.md](file:///D:/pixelsmith/docs/plans/product-improvement/W2_VISUAL_PLANNING.md))  
**Exit Gate:** **Gate W3** (0% `UNKNOWN` Trace + Two-Level Scope Lock + Fault-Injection Verified 4-Tier QA)

---

## 1. Objective

Build the **three cross-cutting technical systems** directly into Pixelsmith's existing `M1FrameState`/`M2FrameState` and validation stack so every pixel anomaly can be traced to its exact origin and operation, every repair is mathematically bounded across layers and `FrameSpec.base` dependencies, and automated QA honestly separates Tier 1–4 verdicts with proven fault-injection recall.

## 2. Scope

- **In Scope:**
  - **System A (Provenance):** Extend `M1FrameState` ([anatomy.py:1354](file:///D:/pixelsmith/src/pixelsmith/anatomy.py#L1354)), `M2FrameState` ([layers.py:1192](file:///D:/pixelsmith/src/pixelsmith/layers.py#L1192)), and flat `ResolvedFrame` via a shared `src/pixelsmith/provenance.py` (`OperationRecord`, `PixelLineageLayer`, compact `.ptrace.npz` + `op_table.json`, `.pgrid` comment-safe trace ref, `pixelsmith trace` CLI, and provenance-backed motion-compensated diff `*_mcdiff.png`).
  - **System B (Editability & Scope Control):** `src/pixelsmith/repair.py` implementing `pixelsmith-repair-scope/1`, Level-1 direct `(frame, layer)` invariance outside `TargetRegion ∪ PermittedCoupledMask` (explicitly permitting legitimate `UNDERPAINT_REVEAL`), and Level-2 `FrameSpec.base` DAG topological rebuild & downstream validation (`pixelsmith repair check|apply`).
  - **System C (Four-Tier Epistemic QA):** `src/pixelsmith/qa.py` implementing `pixelsmith-qa-report/1` (separate `TIER1`, `TIER2`, `TIER3`, `TIER4` verdicts, explicit `INDETERMINATE` reasons, `overridden_checks` audit), plus new Tier-2/3 validators: `material-color-violation`, `part-local-orphan` & `underpaint-boundary-orphan`, `grip-contact-insufficient`, VFX-aware `detached-part`, `cluster-anomaly`, `shading-direction`/`pillow-shading`, `silhouette-readability-1x`, and provenance-backed `flicker`/conservation audit.
  - **Fault-Injection Mutant Suite:** Deterministic seeded mutant generator & frozen mutant corpus (`evals/mutants_v3/`, `>=20` mutants per fault class) proving detector recall and clean-set false-positive rates before any threshold sign-off.
- **Not In Scope:** Choreography V1 motion planning/rendering (Wave 4), HTML Look-Round Review Pack UI (Wave 4), rebuilding the 3 rejected animations (Wave 4), Reference Intelligence (Wave 5), Aseprite/Unity (Wave 6).

## 3. Current Dependencies

- **Gate W2** passed (`visual_plan.json` material ramps, `light_dir`, `intentional_1px`, `ProfileConfig` router).
- Existing `M1FrameState` (`prov`, `origin_coord`) and `M2FrameState` (`layer_prov`, `layer_origin`, `stack: CompositeStack`) — **single-hop fields MUST remain semantically untouched** to preserve `8/8` on `evals/corpus/anatomy_held_out/`.
- Existing `evals/corpus/held_out/` (`12/12`) and `evals/corpus/anatomy_params_frozen.json` — preserved unmodified.

## 4. Proposed Architecture

```mermaid
flowchart TB
  subgraph PATCH["Instrumented Execution (Existing M1/M2/Flat Engines)"]
    P0["patch.py / apply_m1_patch / apply_m2_patch"]
    PT["provenance.py: OpTape + PixelLineageLayer<br/>(Additive on M1FrameState & M2FrameState;<br/>No-op when trace_enabled=False)"]
    P0 -->|"record(op_kind, line_no, mask, dx, dy)"| PT
  end

  subgraph STORAGE["Compact Artifacts (--trace / Advanced)"]
    NPZ["trace/NAME_kk.ptrace.npz (<25KB/frame)"]
    OPS["trace/op_table.json (pixelsmith-trace-ops/1)"]
    MCD["NAME_mcdiff.png (Provenance MC-Diff)"]
    PT --> NPZ
    PT --> OPS
    PT --> MCD
  end

  subgraph SCOPE["repair.py: Two-Level Scope Control"]
    L1["Level 1: Direct (frame, layer) invariance<br/>outside TargetRegion ∪ PermittedCoupledMask<br/>(Allows valid UNDERPAINT_REVEAL)"]
    L2["Level 2: FrameSpec.base DAG closure<br/>rebuild & downstream invariant verification"]
    PT --> L1 --> L2
  end

  subgraph QA["qa.py: Four-Tier Epistemic Engine"]
    T1["Tier 1: Invariants (Hard FAIL)"]
    T2["Tier 2: Contracts (FAIL or INDETERMINATE)"]
    T3["Tier 3: Calibrated Heuristics (WARN + Evidence)"]
    T4["Tier 4: Artistic (PENDING_HUMAN_REVIEW / acceptance.json)"]
    PT --> QA
    L2 --> QA
  end
```

## 5. Detailed Work Packages

### WP3.1 — Shared Multi-Hop Provenance Engine (`src/pixelsmith/provenance.py`)
- Implement `OperationRecord`, `BuildOpTable` (`pixelsmith-trace-ops/1`), `PixelLineageLayer`, and `OpTape` with deterministic `stable_op_id = sha256(frame_id|source_file|op_ordinal|canonical_cmd)[:12]`.
- Attach optional `lineage: Optional[PixelLineageLayer] = None` (M1/Flat) and `layer_lineage: Optional[Dict[str, PixelLineageLayer]] = None` (M2) onto `M1FrameState`, `M2FrameState`, and `ResolvedFrame`.
- **Inheritance rule:** Unlike single-hop `prov`/`origin_coord` (preserved untouched for B1/B3), `PixelLineageLayer` **inherits parent lineage across `FrameSpec.base` hops** (`hop_count += 1`), only updating `op_id_grid` and `lineage_class` on pixels mutated by the child frame's operations!
- Instrument all 8 flat ops (`patch.py`), 12 M1 ops (`anatomy.py`), and 12 M2 ops (`layers.py`) through shared helper calls in `provenance.py` (zero duplicated lineage math across `anatomy.py` and `layers.py`).
- Explicitly tag `UNDERPAINT_REVEAL` whenever `CompositeStack.top_layer_idx[y, x]` transitions from an edited/moved upper layer `L_hi` to an unchanged lower layer `L_lo` whose pixel comes from an `underpaint_contract` (`source_file = underpaint/*.pgrid`).
- Implement compact serializer (`trace/NAME_kk.ptrace.npz` + `trace/op_table.json`), comment-safe `.pgrid` trace header reference, and CLI command `pixelsmith trace SPEC --frame F [--at X,Y | --region X,Y,W,H] [--layer L] [--json]`.
- Implement **Provenance-Backed Motion-Compensated Diff (`*_mcdiff.png`)**: uses actual `root_origin_xy` / `op_id` displacement mappings (NOT guessed image warping!) to separate rigidly moved pixels (dim gray) from genuinely painted (`magenta`), recolored (`yellow`), erased (`cyan`), and underpaint-revealed (`teal`) pixels.

### WP3.2 — Two-Level Repair Scope & `FrameSpec.base` DAG Protection (`src/pixelsmith/repair.py`)
- Implement closed schema `pixelsmith-repair-scope/1` (`target_frames`, `target_layers`, `target_parts`, `target_regions`, `permitted_coupled_mask`, `permitted_coupled_parts`, `allow_underpaint_reveal`, `isolated_only`, `reason`).
- **Level-1 Verifier:** Snapshot pre-repair `(frame, layer)` states (`layer_colors`, `layer_parts`, `layer_segments` in M2; `grid`, `part_grid` in M1/Flat). After patch edit, assert `0px` mutation on every `(frame, layer)` outside `AllowedMask = TargetRegion ∪ PermittedCoupledMask`. On flattened composite, verify every changed pixel outside `AllowedMask` has `lineage_class == UNDERPAINT_REVEAL` with unchanged lower-layer bytes when `allow_underpaint_reveal=true`.
- **Level-2 Verifier:** Parse actual `FrameSpec.base` DAG (supporting chains, trees, and `base: "f0"` stars without forcing star topology), compute transitive downstream frames (`Descendants(TargetFrames ∪ ModifiedStaticFiles)`), rebuild all affected frames, propagate `AllowedMask` through downstream ops, verify zero unintended regressions or new Tier-1/2 defects, and record reproducible `repair_history` entry in `trace/op_table.json`.
- Add CLI command `pixelsmith repair check SPEC --scope repair_scope.json --before BEFORE_SNAPSHOT` (and integrated `pixelsmith anim build --repair-scope ...`).

### WP3.3 — Four-Tier Epistemic QA Engine & New Validators (`src/pixelsmith/qa.py`)
- Wrap all existing static (`lint.py`), animation (`animlint.py`), anatomy (`anatomy.py`), layers (`layers.py`), and manifest (`export_layers.py`) findings into unified `QAFinding` records grouped strictly by **Tier 1 / Tier 2 / Tier 3 / Tier 4** (`pixelsmith-qa-report/1`).
- Implement explicit `INDETERMINATE` emission whenever an authoritative contract is absent (`visual_plan.json`, `anatomy.json`, `layers.json`, `repair_scope.json`, `light_dir`, `materials`, `motion_contract`).
- Implement `overridden_checks` audit detection (flagging spec relaxations like `ease_check: 0` or `max_changed_ratio: 0.72` and CLI `--ignore` flags).
- Implement new Tier-2 Contract Validators:
  - `material-color-violation`: validates part pixels against `visual_plan.materials` palette ramps (`INDETERMINATE` without contract; catches all 15 confirmed blue/teal bark pixels on `examples/tree_enemy/master.pgrid`!).
  - `grip-contact-insufficient`: validates declared `min_grip_contact_px` / contact length beyond 1px corner touch (`INDETERMINATE` without grip contract).
  - `repair-scope-violation` & `downstream-base-regression` (from WP3.2).
- Implement new Tier-3 Calibrated Heuristic Signals (all initially `WARN` + cropped visual evidence):
  - `part-local-orphan` & `underpaint-boundary-orphan`: tracks newly created 1px isolated pixels in **part-local coordinates** and at revealed underpaint boundaries (catches confirmed `claw_reach_layered` `(45,71)` and `claw_reach` `(40,105)`/`(39,86)` defects while respecting `visual_plan.pixel_grammar.intentional_1px`!).
  - Provenance-backed `pixel-conservation-anomaly` (flags `PATCH_PAINT` outside declared part/region, invalid ownership transfers, and `PATCH_PAINT` masquerading inside a displaced boundary).
  - VFX-aware `detached-part` / `stray-fragments` (exempts `lineage_class == VFX_SMEAR`).
  - `cluster-anomaly` (lone-pixel ratio & checkerboard-run drift vs master per material, respecting `dither_policy`).
  - `shading-direction` & `pillow-shading` (value gradient vs `visual_plan.palette_light.light_dir`, exempting `emissive`/`vfx` materials; `INDETERMINATE` if `light_dir` unset).
  - `silhouette-readability-1x` (1× solid silhouette bounding/negative-space diagnostic + rendered 1× silhouette strip).

### WP3.4 — Deterministic Fault-Injection Mutant Corpus & Calibration (`evals/mutants_v3/`)
- Build a deterministic, seeded fault-injection generator (`evals/mutants_v3/generate_mutants.py`) producing `>=20` mutants per fault class across clean sprites/animations (split cleanly into Dev Calibration vs Frozen Held-Out Mutants):
  1. `stray_1px_other_part` (1–3px stray painted on unrelated body region)
  2. `underpaint_seam_orphan` (mismatched underpaint color exposing 1px orphan on limb slide)
  3. `ownership_swap` (cluster reassigned to wrong neighbor part)
  4. `material_color_leak` (wrong-material ramp pixel injected inside part)
  5. `layer_order_composite_error` (corrupted flattened frame vs layer composite)
  6. `inplace_recolor_stationary` (unauthorized color swap outside repair scope)
  7. `stationary_erase` (1–3px deletion in stationary region)
  8. `weapon_grip_detached_1_2px` (visibly ungripped 1px corner contact)
  9. `displaced_hiding_painted` (targeted adversarial test: newly painted pixel placed exactly where a displaced pixel could plausibly originate, verifying provenance distinguishes `PATCH_PAINT` from `MASTER_DISPLACED`)
  10. `downstream_base_leak` (mutation in `f1` leaking silently into dependent `f2` outside scope)
- Measure recall & clean-set FP table, persist frozen calibration report (`evals/mutants_v3/fault_injection_report.json`), and document any blind spot below target honestly in `SKILL.md` / QA docs.

## 6. Implementation Sequence

1. Build `provenance.py` data structures + unit tests for multi-hop inheritance, `UNDERPAINT_REVEAL`, and `.ptrace.npz` round-trip.
2. Instrument `patch.py`, `anatomy.py`, `layers.py` behind `trace_enabled` guard → verify byte-identical default builds (`trace_enabled=False`) and `0% UNKNOWN` on `claw_reach`, `claw_reach_layered`, `slime/idle`, `player/idle`.
3. Implement `pixelsmith trace` CLI and `*_mcdiff.png` renderer.
4. Build `repair.py` (Level-1 scope lock + Level-2 `FrameSpec.base` DAG verifier) with negative/positive tests (including legitimate underpaint reveal vs illegal leak).
5. Build `qa.py` four-tier aggregator + new Tier-2/3 validators (`material-color-violation`, `part-local-orphan`, `underpaint-boundary-orphan`, `grip-contact-insufficient`, `cluster-anomaly`, `shading-direction`, `silhouette-readability-1x`).
6. Freeze Dev/Held-Out mutant corpora (`evals/mutants_v3/`), run fault-injection evaluation, verify recall/FP targets without touching `evals/corpus/anatomy_held_out/` or `evals/corpus/held_out/`.

## 7. Interfaces and Data Contracts

- **`pixelsmith trace` compact CLI output:**
  `f3 (45,71) c=1(#5d275d) vis=body owner=trunk class=MASTER_RIGID root=(45,71) op=master:0 [neighbor (44,71) UNDERPAINT_REVEAL via f3.patch:2]`
- **`pixelsmith-trace-ops/1` (`trace/op_table.json`):** Closed schema containing `schema`, `spec_name`, `base_dag`, `input_hashes`, `ops[]`, `repair_history[]`.
- **`pixelsmith-repair-scope/1` (`repair_scope.json`):** Closed schema with `target_frames`, `target_layers`, `target_parts`, `target_regions`, `permitted_coupled_mask`, `allow_underpaint_reveal`, `isolated_only`, `reason`.
- **`pixelsmith-qa-report/1` (`qa_report.json`):** Four top-level verdict objects (`tier1_invariants`, `tier2_contracts`, `tier3_heuristics`, `tier4_artistic`), `indeterminate_checks[]`, `overridden_checks[]`, `findings[]`.

## 8. Acceptance Criteria (Observable Outcomes & Required Evidence)

1. **Zero `UNKNOWN` provenance on patched rigs & byte-identical default builds:** Running `--trace` on `claw_reach`, `claw_reach_layered`, and pilot tasks yields `0` `UNKNOWN` opaque pixels; running without `--trace` produces byte-identical PNG/GIF/JSON/manifest outputs vs W1 baseline. *Evidence:* `tests/test_provenance.py` + SHA-256 parity test.
2. **Confirmed Part-0 defects caught automatically with exact trace:**
   - `pixelsmith trace` + W3 QA on `examples/tree_enemy/anims/claw_reach_layered` flags `(45, 71)` via `underpaint-boundary-orphan` and attributes neighbor `(44, 71)` to `underpaint/body.pgrid` revealed by `f3.patch:2`.
   - W3 QA on `examples/tree_enemy/master.pgrid` with `B08` `visual_plan.json` flags all `15` cool blue/teal bark pixels via `material-color-violation`.
   - W3 QA on `examples/player/anims/idle` surfaces `AUDIT: overridden checks: ease_check=0, max_changed_ratio=0.72` and flags `f1` cyan drop.
   *Evidence:* deterministic regression fixtures in `tests/test_qa_v3.py`.
3. **Two-level Repair Scope Lock verified (including underpaint reveal):**
   - Level-1 blocks any 1px unauthorized edit outside `TargetRegion ∪ PermittedCoupledMask` (`FAIL [repair-scope-violation]`) AND passes (`PASS`) when moving an upper layer reveals unchanged lower-layer underpaint.
   - Level-2 detects an unintended mutation propagating from `f1` to `f2` across `FrameSpec.base: "f1"` (`FAIL [downstream-base-regression]`) AND passes when `f2` is rebuilt cleanly or isolated on `base: "f0"`.
   *Evidence:* `tests/test_repair_scope.py`.
4. **Epistemic `INDETERMINATE` discipline proven:** Removing `visual_plan.json` or `light_dir` produces `INDETERMINATE [missing-visual-plan]` / `INDETERMINATE [missing-light-dir]`—never guessed `PASS` or `FAIL`; Tier 4 always prints `PENDING_HUMAN_REVIEW` unless hash-matched `acceptance.json` is present. *Evidence:* `tests/test_qa_v3.py`.
5. **Fault-injection mutant targets met on frozen held-out mutants:** Recall `>=95%` across `stray_1px_other_part`, `underpaint_seam_orphan`, `ownership_swap`, `material_color_leak`, `layer_order_composite_error`, `inplace_recolor_stationary`, `stationary_erase`, `weapon_grip_detached_1_2px`, `displaced_hiding_painted`, and `downstream_base_leak`; clean-set FP `<=5%`; `0` regressions on `evals/corpus/anatomy_held_out/` (`8/8`) and `evals/corpus/held_out/` (`12/12`). *Evidence:* `evals/mutants_v3/fault_injection_report.json`.

## 9. Required Tests and Evidence

- `tests/test_provenance.py`: multi-hop lineage across 3-hop `base` chains, `flip x` canonical coordinate tracking, `UNDERPAINT_REVEAL` classification, `.ptrace.npz` size budget (`<25 KB` on 128×128 5-layer frame), `pixelsmith trace` CLI, `*_mcdiff.png` generation, byte-identical default build.
- `tests/test_repair_scope.py`: Level-1 negative/positive (pixel leak vs valid underpaint reveal vs `PermittedCoupledMask`), Level-2 negative/positive (chained `f0→f1→f2` cascade vs star `base: "f0"` isolation vs static underpaint change triggering all-frame rebuild).
- `tests/test_qa_v3.py`: 4-tier verdict isolation, `INDETERMINATE` negative tests, `overridden_checks` audit test, positive+negative tests for every new Tier-2 and Tier-3 validator.
- `tests/test_fault_injection.py`: reproducible mutant evaluation checking recall & clean FP bounds on frozen held-out mutants.

## 10. Risks and Mitigations

- **Risk (R-02):** Provenance alters existing M1/M2 single-hop `prov`/`origin_coord`. *Mitigation:* Never mutate existing `prov`/`origin_coord` fields; keep `PixelLineageLayer` strictly parallel/additive.
- **Risk (R-03):** Code duplication across `anatomy.py` and `layers.py`. *Mitigation:* All lineage math lives solely in `provenance.py`; `anatomy.py` and `layers.py` invoke minimal 1-line `tape.record_*` callbacks.
- **Risk (R-04):** Tier-3 heuristics (`cluster-anomaly`, `shading-direction`) create noisy false positives on dithered or flat-cel sprites. *Mitigation:* Every Tier-3 check stays non-blocking `WARN` by default and honors `visual_plan` exemptions (`dither_policy`, `emissive`, `intentional_1px`).

## 11. Rollback or Fallback Strategy

- Provenance emission is gated behind `trace_enabled` (`--trace` / `Advanced` profile); disabling it immediately falls back to W1/W2 deterministic behavior with zero output format change.
- Individual Tier-3 heuristic checks can be demoted to diagnostic `info` or disabled per-profile without affecting Tier-1/Tier-2 invariants or Repair Scope Lock.

## 12. Owner Decisions Required

- Confirm fault-injection minimum recall (`95%`) and maximum clean-set FP (`5%`) thresholds for Gate W3 sign-off.
- Confirm whether `part-local-orphan` / `underpaint-boundary-orphan` should remain Tier-3 `WARN` through Gate Q or promote to blocking after W3 held-out mutant verification (recommended: stay `WARN` with mandatory cropped visual evidence through Gate Q, evaluate promotion after W6 30-task benchmark).

## 13. Explicit Out-of-Scope Items

- Choreography V1 (`pixelsmith-choreography/1`) schema, motion planning, or action templates (Wave 4).
- Interactive HTML Look-Round Review Pack (Wave 4).
- Remediating `claw_strike_vslice`, `sword_slash`, or `idle_breathe` animations (Wave 4 — though W3 validates its detectors against the confirmed `tree_enemy` master & `claw_reach_layered` defects!).
- Reference Intelligence decomposition (Wave 5) or Aseprite/Unity integration (Wave 6).
