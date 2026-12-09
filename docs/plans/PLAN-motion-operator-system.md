# PIXELSMITH — MOTION OPERATOR SYSTEM ARCHITECTURE & AS-BUILT RECORD (REV 2.1)

**Document Path:** `docs/plans/PLAN-motion-operator-system.md`  
**Status:** Implemented (Waves 0–3) — Technical Verification Complete; Confirmed Pre-Existing Repository Baseline Issues Documented; Tier-4 Owner Visual Review Pending  
**Target Repository:** `D:\pixelsmith`  
**Date:** 2026-12-08  
**Supersedes:** Rev 2 (resolves rest-pose displacement-space spring semantics, two-parameter damping & timestep dependence, fixed-lattice hysteresis policy, cyclic periodic vs. one-shot event rules, full RK4/cyclic reproducibility, exact `player_rigged` scarf pixel-mask geometry, deterministic post-transform geometry validation, Pass 1–3 execution precedence, provenance/lineage consumer gaps, disciplined evidence/parity classification, benchmark baseline fairness, and Wave 0 scope bloat)

---

## 1. Executive Decision Summary

The goal of the Motion Operator System (MDS) is the **smallest coherent architecture** that demonstrably improves real pixel-art animation quality (naturalness, readability, secondary follow-through, material differentiation, and pixel cleanliness) while preserving deterministic execution, integer-pixel crispness, M1/M2 ownership and underpaint safety, traceability, and four-tier epistemic QA.

**Implemented Architecture:** Following owner authorization to implement **Waves 0, 1, 2, and 3** autonomously, **Option C (Hybrid Direct M1/M2 Evaluation inside `anim.py::resolve_frames()` + First-Class Discrete `fs.patch` & Post-Op `fs.override_patch` + Optional One-Way `motion bake`)** has been implemented across all four waves and verified on Dev/Val benchmarks (`MB-01`, `MB-02`, `1×` vs. `2×` cadence, `MB-03a`, `MB-03b`), Dev calibration (`evals/corpus/calibration/`), and a single-pass Held-Out evaluation (`evals/mds_benchmarks/wave3_held_out/`). Automated technical invariants and tests pass (`24/24` new MDS tests); **Tier-4 human visual acceptance remains `PENDING_HUMAN_REVIEW`** pending owner inspection.

### Core Technical Corrections Made in Rev 2.1 (Including Model-Semantics Correction)
1. **Displacement-Space Spring Model, Two-Parameter Damping, Fixed-Lattice Hysteresis & Cyclic Events (§6.1 & Appendix A):** Adopted **Option A (Rest-Pose Displacement-Space)** coordinates where $p(t)$ and $y(t)$ measure displacements relative to rest pose (preserving the non-zero socket-to-tip rest offset $r_0$ automatically and matching M1/M2 `transforms`), explicit two-parameter damping separating **relative structural damping** ($\zeta_{\text{rel}}$) from **world-space aerodynamic drag** ($\zeta_{\text{drag}}$), fixed-substep RK4 ($\Delta t_{\max} = 5\text{ ms}$) with **exact mid-frame event-time splitting**, **Option B Fixed-Simulation-Timestep Hysteresis** on a uniform $\Delta t_q = 5\text{ ms}$ lattice (empirically confirmed `cadence_shared_px_diffs = [0, 0, 0, 0, 0, 0]` across Wave 1 `1×` vs. `2×` cadence evaluation), explicit cyclic event semantics (periodic events repeat with continuous wrap-tail decay; one-shot events rejected on cyclic specs via `oneshot-event-in-cyclic-spec`), and bounded continuous + quantized cyclic convergence ($P_{\max} = 20$, `spring-non-convergent`).
2. **Exact Pixel-Mask Scarf Geometry & Deterministic Post-Transform Validation (§2.2, §6.2, §7 & Appendix B):** Fixed the cape row-shear arithmetic error in Rev 2 (`y=22..33: 0`, `y=34..40: +1`, `y=41..45: +2`, `y=46..48: +3`), verified the **exact** pixel mask of `examples/player_rigged` `scarf` (`77 px`, bbox `x=8..21, y=22..32`: attached to `torso` strictly along `x=21, y=22..27`; contacting same-layer `back_arm` at `[(18,28),(19,27),(20,27),(21,27)]`; bifurcated by concave notch `(9,27)` into an upper-left streamer tip cluster `[(8,25),(9,25),(9,26)]` with leftmost 1px tip `(8,25)` and a lower pendant tail `y=28..32` ending at lowest 1px tip `(10,32)`). Replaced broad static width heuristics (including any universal `>= 2px` neck-width assumption, disproved by a 2px diagonal stair-step counterexample) with **deterministic post-transform mask & color validation**, retaining all 7 adversarial test cases including `scarf`'s real `q=-2` same-color orphan split (`[(9,24),(10,26)]` color `'1'`).
3. **Explicit Provenance Ownership, Lineage Consumer Audit & Disciplined Parity Targets (§9 & Appendix C):** Moved continuous spring state out of `M1FrameState`/`M2FrameState` into a separate `MotionEvalContext`, mapped all 6 pixel deformation fates, updated all 8 consumers of `LINEAGE_*` codes (`0..9` → `10`) across `provenance.py`, `qa.py`, `repair.py`, and `review_pack.py`, and separated live integer parity, live float64 trace tolerance, baked pixel parity (`0px` composite & per-layer RGBA/ownership verified in `test_motion_cli.py`), and explicitly lossy baked provenance.
4. **Canonical Schema, Unified Execution Precedence Matrix & Redraw-Safe Trajectory Extraction (§5, §7, §11):** Standardized `"loop"` + `"direction"` and external `"motion_plan"` references, reconciled §5 and §11 with Pass 1a/1b/2a/2b/2c/3 execution order, implemented 3-tier rigid-transform / joint-socket trajectory extraction (`extract_driver_trajectory`), and enforced `override_patch` isolation vs. Pass 1 temporal invalidation.
5. **Calibrated QA & Hard-Fail Hygiene (§8):** Tightened `deform-hole-created` against master-cavity false positives, aligned joint/pin checks with `anatomy.json` (`connectivity` `4`/`8` and `pin_policy`), and calibrated `operator-quantization-chatter` & related Tier-3 thresholds on Dev/Val corpora (`clean_lint_fp = 0`, `clean_mds_fp = 0`, `defect_recall = 5/5` on `evals/corpus/calibration/`).
6. **Ablated Vertical Slice & Frozen Corpus Discipline (§12, §13):** Completed the 4-stage ablation on `MB-01`, anchored `MB-02` to verified `examples/player_rigged` `scarf`, implemented fair M2 ablation on `MB-03a` (`tree_enemy_remediated`) and `MB-03b` (`slime`), preserved frozen Held-Out splits strictly untouched (`evals/benchmark_v3/pilot_12/*`, `evals/corpus/masters/*`), and kept optional `MB-04` Liquid/VFX, `player_rigged_caped`, and `visual-index.md` curation deferred.

### Concise Decision Log

| ID | Decision | Category | Status |
|---|---|---|---|
| **D-01** | Reuse existing `move_part --with-children` + `pin_policy` (`anatomy.py:2365-2440`, `layers.py:2270-2365`). | `[VERIFIED-REPO]` | Retained & Executed |
| **D-02** | Keep `pixelsmith-choreography/1` and its 13 V1 phases completely frozen (no `"impact"` phase). | `[VERIFIED-REPO]` | Retained (Untouched) |
| **D-03** | Separate biomechanical `part_compliance` from `visual_plan.materials` (`materials` = rigid hard vetoes + palette ramps only). | `[VERIFIED-REPO]` | Retained & Implemented |
| **D-04** | Use Option C (Hybrid 3-pass `resolve_frames()` + discrete/override `.patch` + optional `motion bake`). | `[DESIGN-REQ]` → `[VERIFIED-TEST]` | Implemented (Waves 0–3 Authorized & Complete) |
| **D-05** | Keep continuous physics state in separate `MotionEvalContext` (not inside `M1FrameState`/`M2FrameState`). | `[DESIGN-REQ]` → `[VERIFIED-TEST]` | Implemented in `motion_plan.py` |
| **D-06** | Add `LINEAGE_LOCAL_DEFORM = 10` + `apply_warp_cells()` across all 8 consumer sites (§9.3), and document `motion bake` as pixel-exact (`0px` diff) but provenance-lossy. | `[DESIGN-REQ]` → `[VERIFIED-TEST]` | Implemented & Verified (`test_motion_ops.py`, `test_motion_cli.py`) |
| **D-07** | Use rest-pose displacement-space RK4 ODE with explicit $(\omega_0, \zeta_{\text{rel}}, \zeta_{\text{drag}})$ + mid-frame event splits + periodic-event wrap tails + bounded cyclic convergence + fixed-lattice hysteresis ($\Delta t_q=5\text{ ms}, h=0.25\text{ px}$). | `[REPRODUCED-CALC]` / `[VERIFIED-TEST]` | Implemented & Verified (`1×` vs. `2×` parity `0px` on `MB-01`) |
| **D-08** | Support 1D scanline `anchored_shear` (`"x"`/`"y"`, `anchor_lock_cols=3` on `scarf`) with slope clamp `\|Δs\|<=1` and authoritative **deterministic post-transform mask validation**. | `[REPRODUCED-CALC]` / `[VERIFIED-TEST]` | Implemented & Verified (7/7 adversarial geometry tests pass) |
| **D-09** | Use explicit composable motion layer toggles (`primary`, `secondary_follow_through`, `micro_detail`, `environment_field`). | `[DESIGN-REQ]` → `[VERIFIED-TEST]` | Implemented in `motion_plan.py` & `templates.py` |
| **D-10** | Anchor Wave 1 `MB-02` to verified `examples/player_rigged` `scarf`; defer `player_rigged_caped`, Liquid/VFX (`MB-04`), `visual-index.md` curation, and auto-rotation. | `[VERIFIED-REPO]` | Executed (`player_rigged_caped`, `MB-04`, curation, auto-rotation remain **Deferred**) |

---

## 2. Pre-Implementation Repository Baseline & Implemented MDS Delta

Every claim and specification item in this document is explicitly classified using six non-overlapping epistemic labels:
- **`[VERIFIED-REPO]`**: Directly observed in existing `D:\pixelsmith` source code, assets, or configs.
- **`[REPRODUCED-CALC]`**: Reproduced directly by the executable Python scripts in Appendix A/B.
- **`[VERIFIED-TEST]`**: Proved by passing automated tests in `D:\pixelsmith`.
- **`[DESIGN-REQ]`**: Architectural or behavioral design requirement from the Rev 2.1 specification.
- **`[ACCEPTANCE-TARGET]`**: Verification target defined for Wave 0–3 gates.
- **`[PROVISIONAL]`**: Provisional engineering assumption or heuristic threshold (resolved via Wave 1/2 calibration where noted).

### 2.1 Pre-Implementation Repository Baseline (Historical Snapshot)

The table below records the exact **pre-MDS** behavior audited prior to Waves 0–3 implementation:

| Component | Source Location | Class | Pre-MDS Behavior & Gaps |
|---|---|---|---|
| **Preset Registry** | [`templates.py:18-282`](file:///d:/pixelsmith/src/pixelsmith/templates.py#L18-L282) | `[VERIFIED-REPO]` | 6 fixed presets (`idle`, `walk`, `run`, `attack`, `hurt`, `death`) + `custom`, 4 styles (`sketch`, `limited`, `smooth`, `snappy`). **Scaffolding only:** generates `spec.json` + empty comment-only `.patch` stubs; synthesizes zero pixels and links no `anatomy`/`layers`/`choreography`. |
| **Spec & Frame Resolver** | [`anim.py:60-535`](file:///d:/pixelsmith/src/pixelsmith/anim.py#L60-L535) | `[VERIFIED-REPO]` | **Executes:** `AnimSpec`, `FrameSpec`, Flat/M1/M2 resolution, `resolve_frames_with_trace()`, `keys_only()`. **Canonical loop fields in `spec.json`:** `"loop": bool` (default `True`) and `"direction": "forward" \| "pingpong"` (default `"forward"`). `AnimSpec.cyclic` (`anim.py:131-133`) is a **computed Python `@property`**, NOT a JSON field. |
| **Timing & Easing** | [`retime.py:18-111`](file:///d:/pixelsmith/src/pixelsmith/retime.py#L18-L111) | `[VERIFIED-REPO]` | **Executes:** rewrites `duration_ms` (`--fps`, `--curve`, `--hold-extremes`). Zero pixel mutation or spatial spacing. |
| **Flat Patch Engine** | [`patch.py:37-303`](file:///d:/pixelsmith/src/pixelsmith/patch.py#L37-L303) | `[VERIFIED-REPO]` | **Executes:** `at`, `move`, `copy`, `shift`, `set`, `fill`, `replace`, `flip x` with optional `BuildOpTable`/`PixelLineageLayer`. Rigid rectangular edits only. |
| **M1 Anatomy Engine** | [`anatomy.py:516-580`](file:///d:/pixelsmith/src/pixelsmith/anatomy.py#L516-L580), [`1326-1386`](file:///d:/pixelsmith/src/pixelsmith/anatomy.py#L1326-L1386), [`2365-2440`](file:///d:/pixelsmith/src/pixelsmith/anatomy.py#L2365-L2440) | `[VERIFIED-REPO]` | **Executes:** `M1FrameState`, `move_part --with-children\|--self-only` with recursive `children_by_part` lift and `pin_policy`. Pre-MDS had no differential child lag, stateful trajectories, or local deformation. |
| **M2 Layers Engine** | [`layers.py:295-315`](file:///d:/pixelsmith/src/pixelsmith/layers.py#L295-L315), [`1192-1206`](file:///d:/pixelsmith/src/pixelsmith/layers.py#L1192-L1206), [`2270-2365`](file:///d:/pixelsmith/src/pixelsmith/layers.py#L2270-L2365) | `[VERIFIED-REPO]` | **Executes:** `M2FrameState`, `layer`, `move_segment`, `move_part` across visible+hidden layers with `pin_policy`, `underpaint_contracts`, `--hide-layer` replay. |
| **Choreography V1** | [`choreo.py:36-677`](file:///d:/pixelsmith/src/pixelsmith/choreo.py#L36-L677) | `[VERIFIED-REPO]` | **Validates & evaluates only (no motion synthesis):** frozen `pixelsmith-choreography/1`, 13 V1 phases, forbids `"impact"`/`"Impact"`, `motion_mode: "hybrid_discrete"`, 10 `action_class`es, 6 `part_roles`, Tier-2/3 checks, silhouette strips. |
| **Provenance & Trace** | [`provenance.py:21-880`](file:///d:/pixelsmith/src/pixelsmith/provenance.py#L21-L880) | `[VERIFIED-REPO]` | **Executes:** `BuildOpTable`, `OperationRecord`, `PixelLineageLayer` (10 codes `0..9`), `compute_m2_composite_lineage`, delta `.ptrace.npz`, `write_mc_diff_sheet`, `query_trace`. |
| **Repair Scope** | [`repair.py:29-583`](file:///d:/pixelsmith/src/pixelsmith/repair.py#L29-L583) | `[VERIFIED-REPO]` | **Executes:** Level-1 `(frame, layer)` invariance + Level-2 `FrameSpec.base` DAG (`compute_downstream_frames`). Pre-MDS did not union temporal spring edges. |
| **AnimLint & 4-Tier QA** | [`animlint.py:89-400`](file:///d:/pixelsmith/src/pixelsmith/animlint.py#L89-L400), [`qa.py:62-1105`](file:///d:/pixelsmith/src/pixelsmith/qa.py#L62-L1105) | `[VERIFIED-REPO]` | **Executes:** 1D channels, reversals, flicker, baseline/sliding/detached/loop-seam; 4-tier `pixelsmith-qa-report/1`. |
| **Visual Plan** | [`visual_plan.py:38-166`](file:///d:/pixelsmith/src/pixelsmith/visual_plan.py#L38-L166) | `[VERIFIED-REPO]` | **Metadata/contract:** `materials[].surface_class` defines shading ramps, not skeletal rigidity. |
| **Reference Library** | [`ref_intel.py:612-664`](file:///d:/pixelsmith/src/pixelsmith/ref_intel.py#L612-L664), [`visual-index.md:1-84`](file:///d:/pixelsmith/skills/pixelsmith/references/visual-index.md), [`visual-discipline.md`](file:///d:/pixelsmith/skills/pixelsmith/references/visual-discipline.md) | `[VERIFIED-REPO]` | `pick_visual_references()` parses `## Catalog` (`<=3` cap). `visual-index.md` `## Catalog` has **`0` rows** (`IMAGE_CURATION_PENDING`); `references/visual/` holds **102 unindexed local files** pending curation. |
| **Review Pack** | [`review_pack.py:1-220`](file:///d:/pixelsmith/src/pixelsmith/review_pack.py#L1-L220) | `[VERIFIED-REPO]` | **Executes:** zero-CDN HTML Look-Round Review Pack (`1×/3×/6×`, `0.5×` slow-mo, M2 live toggles, hash-bound `acceptance.json`). |

### 2.1b Implemented MDS Module Delta (Current As-Built State)

| Component | Pre-MDS State | Implemented MDS Change & Current Behavior | Verification Evidence |
|---|---|---|---|
| **Motion Schema & Context** ([`motion_plan.py`](file:///d:/pixelsmith/src/pixelsmith/motion_plan.py)) | Did not exist | Closed `pixelsmith-motion-plan/1` schema, rigid-material veto enforcement, cyclic/one-shot recurrence rules, `pingpong_event_mode`, and standalone `MotionEvalContext`. | `tests/test_motion_plan.py` (7/7 pass) |
| **3-Pass Hybrid Engine & Bake** ([`motion_ops.py`](file:///d:/pixelsmith/src/pixelsmith/motion_ops.py)) | Did not exist | `evaluate_motion_pipeline()` (Pass 1a/1b/2a/2b/2c/3), displacement-space RK4 solver, 3-tier redraw-safe trajectory extraction, `anchored_shear`/`wave_ripple`/`squash_stretch`/`micro_motion`, `motion_field` (`wind`/`gravity`/`impulse`/`water_current`), deterministic mask validation, and one-way `bake_motion_to_patches()`. | `tests/test_motion_ops.py` (9/9 pass), `tests/test_motion_wave2.py` (5/5 pass), `tests/test_motion_cli.py` |
| **Spec & Resolver** ([`anim.py`](file:///d:/pixelsmith/src/pixelsmith/anim.py)) | Discrete `.patch` only | Opt-in `FrameSpec.override_patch` and `AnimSpec.motion_plan` / `resolve_frames_with_motion_context()`; byte-identical legacy path when omitted. | Existing `tests/test_evals.py` & `test_motion_ops.py` |
| **Provenance, Repair & Review** ([`provenance.py`](file:///d:/pixelsmith/src/pixelsmith/provenance.py), [`repair.py`](file:///d:/pixelsmith/src/pixelsmith/repair.py), [`review_pack.py`](file:///d:/pixelsmith/src/pixelsmith/review_pack.py)) | Lineage codes `0..9`, no temporal DAG | Added `LINEAGE_LOCAL_DEFORM = 10`, `temporal_dag` union in `repair.py`, `apply_warp_cells()`, royal-blue `LOCAL_DEFORM` MC-diff tint, `motion_state.json`, and `motion_plan.json`/`override_patch` input hashing. | `test_all_8_lineage_consumers_and_repair_scope_and_hashes` + `evals/mutants_v3/` |
| **QA & Isolated Replay** ([`qa.py`](file:///d:/pixelsmith/src/pixelsmith/qa.py), [`layers.py`](file:///d:/pixelsmith/src/pixelsmith/layers.py)) | No deformation invariants | Updated `valid_root`/`has_rig_or_disp` for `LINEAGE_LOCAL_DEFORM`; added `_evaluate_motion_qa()` with calibrated `operator-quantization-chatter`; wired motion pipeline into `verify_isolated_layer_replay()`. | `test_motion_wave2.py` + `cal_01..cal_10` (`clean_mds_fp = 0`) |
| **Reference Brief, Presets, CLI & Docs** ([`ref_intel.py`](file:///d:/pixelsmith/src/pixelsmith/ref_intel.py), [`templates.py`](file:///d:/pixelsmith/src/pixelsmith/templates.py), [`profiles.py`](file:///d:/pixelsmith/src/pixelsmith/profiles.py), [`cli.py`](file:///d:/pixelsmith/src/pixelsmith/cli.py), [`build_release.py`](file:///d:/pixelsmith/scripts/build_release.py), [`motion-operators.md`](file:///d:/pixelsmith/skills/pixelsmith/references/motion-operators.md), [`SKILL.md`](file:///d:/pixelsmith/skills/pixelsmith/SKILL.md)) | No MDS CLI, no `motion_plan` scaffold, `0` motion docs | Added `build_reference_brief()` (`INDEX_EMPTY` safe), `MOTION_LAYER_PROFILES` & `init_motion_plan_for_spec()` (all 7 presets; `scaffold()` unchanged), `has_motion_plan`, `pixelsmith motion init\|check\|bake`, `CORE_RUNTIME_MODULES` packaging, and skill docs (`SKILL.md` 80 <= 110 lines). | `tests/test_motion_cli.py` (3/3 pass), `tests/test_release_packaging.py` (7/7 pass), `tests/test_prompts.py` (55 pass; only pre-existing unindexed `references/visual/` fails) |

### 2.2 Verified Repository Assets & Corpus Split Membership (`[VERIFIED-REPO]`)

| Asset / Corpus | Verified Dimensions & Pixel-Mask Rig | Verified Split / Role | Exact Usability Notes |
|---|---|---|---|
| [`examples/player_rigged/`](file:///d:/pixelsmith/examples/player_rigged/anatomy.json) | `64×64`, M2 (3 layers, 8 parts, locked). **Exact `scarf` pixel mask (`master.parts` id `2`, `seg_scarf` on `bg_scarf_arm` z=10):** `77 px`, bbox `x=8..21, y=22..32`. **Torso attachment boundary:** 6 px strictly on `x=21` (`[(21,22)..(21,27)]`, 6 4-conn edges; `j_scarf.min_contact_edges=3`). **Same-layer `back_arm` contact:** 4 4-conn px `[(18,28),(19,27),(20,27),(21,27)]`. **Bifurcated free end** split by concave notch `(9,27)`: upper-left streamer tip cluster `[(8,25),(9,25),(9,26)]` (leftmost 1px tip **`(8,25)`**) + lower pendant tail `y=28..32` tapering to lowest 1px tip **`(10,32)`**. | **Dev** (`MB-01`, `MB-02`) | Existing baselines: `anims/idle_breathe` (6f, `loop:true`, `duration_ms=[180,130,220,130,220,140]`) & `anims/sword_slash` (6f, `loop:false`, star `base:"f0"`, `duration_ms=[100,80,130,140,110,100]`, torso `px=[0,-1,-1,+1,+1,+1]`, `py=[0,0,+1,+1,+1,+1]`). **No separate `long_hair` or `cape` exists** (hair is inside `head`). |
| [`examples/tree_enemy_remediated/`](file:///d:/pixelsmith/examples/tree_enemy_remediated/layers.json) | `128×128`, M2 (5 layers, 18 parts, locked: rigid `trunk`/`forearms`/`claws`, pinned `root_*`, flexible `canopy` + `hanging_vines`). | **Val** (`MB-03a`) | Existing M2 baseline: `anims/claw_strike_vslice` (7f). Note: [`examples/tree_enemy/anims/idle/spec.json`](file:///d:/pixelsmith/examples/tree_enemy/anims/idle/spec.json) (8f, flat, `max_changed_ratio: 0.72, ease_check: 0`) runs on the *original unremediated* `tree_enemy`, not `tree_enemy_remediated`. |
| [`examples/slime/`](file:///d:/pixelsmith/examples/slime/master.pgrid) | `16×16`, Flat (5 colors) | **Dev** (`MB-03b`) | Existing baseline: `anims/idle` (6f) + defect fixtures `idle_broken`, `idle_choppy`. |
| `evals/corpus/masters/` (`7` files) | Flat `16×16`–`32×32` | **MIXED — Split Resolved Below** | **Calibration-only:** `slime_16.pgrid`, `sym_16.pgrid`, `knight_32.pgrid` *(also in `blind_extra/bx_03`)*. **Held-Out-only (FROZEN, zero tuning):** `beetle_24.pgrid` (4 `held_out` specs), `fencer_32.pgrid` (3 `held_out` + `bx_01`), `lantern_16.pgrid` (3 `held_out` + `bx_04`), `mage_32.pgrid` (2 `held_out` + `bx_02`). |
| `evals/benchmark_v3/pilot_12/{B05,B17,B23}` & `evals/corpus/anatomy_held_out/*` | Frozen SHA-256 corpora | **Held-Out (FROZEN)** | Untouchable; zero tuning ever. |
| **Liquid & VFX Baselines** | *None* | `[VERIFIED-REPO]` (Absent) | Zero authored liquid or VFX animations exist in `examples/` or `evals/`. Deferred to Wave 2 (`OD-3`). |

---

## 3. Product Requirements & Non-Functional Requirements (`[DESIGN-REQ]`)

- **A. Animation Authoring:** Inputs are `master.pgrid`, optional `anatomy.json`/`layers.json`/`visual_plan.json`/`choreography.json`, target intent, and `ReferenceBrief`. Every motion decision (compliance, primary vs. secondary roles, discrete vs. operator split, forces, cluster rules) MUST be explicit in `motion_plan.json`. Discrete hand-authored poses (`fs.patch`) and post-operator artist overrides (`fs.override_patch`) MUST remain first-class and non-destructive across parameter re-tuning.
- **B. Motion Execution:** Exact integer-pixel output on the locked palette (zero AA, zero off-palette colors); timestep-partition-invariant continuous-time integration for stateful operators; bounded cyclic convergence (continuous state + quantized frame stability); deadband hysteresis quantization; configurable execution profiles across motion classes rather than one rigid universal pipeline.
- **C. Pixel-Art Quality:** Operators must not silently create new interior holes, orphan noise, broken sockets, A-B-A chatter, or rigid-material squishing. Automated checks (Tier 1–3) never auto-certify artistic appeal (Tier 4 = `PENDING_HUMAN_REVIEW`), and missing contracts always produce `INDETERMINATE`.
- **D. Data Integrity & Editability:** Same-host deterministic live evaluation (`0px` integer RGBA/ownership variance across repeated runs), numeric cross-platform float64 trace tolerance (without claiming unverified cross-OS float bit-identity — see §9.4); explicit ownership of frame raster state vs. multi-hop lineage vs. continuous physics context; accurate `repair_scope` temporal-DAG checking; honest provenance boundaries on optional `motion bake`.
- **E. AI & Reference Intelligence:** Strict 4-level epistemic separation (L1 documented rules, L2 visually inspected curated images, L3 AI hypotheses, L4 human-approved knowledge); zero fabricated image claims when `visual-index.md` is empty.
- **F. Non-Functional:** Zero new runtime Python dependencies (`Pillow>=10.0`, `numpy>=1.24`, stdlib); `[ACCEPTANCE-TARGET]` byte-identical behavior for all specs without `"motion_plan"`; zero weakening of frozen corpora/tests; `SKILL.md <= 110` lines.

---

## 4. Architecture Alternatives & Decision Matrix

| Criterion | Option A: Pure Compile-to-Patch | Option B: Pure Direct Evaluation | Option C: Hybrid (Selected & Implemented Architecture) |
|---|---|---|---|
| **Compatibility with existing pipeline** | High for rigid ops; breaks on non-rigid warps | Low (bypasses `.patch` & risks parallel runtime) | **High** (opt-in 3-pass hook inside `anim.py::resolve_frames()`; byte-identical when omitted) |
| **Determinism & reproducibility** | High until hand-edits diverge from plan | High | **High** (hash-bound `spec.json` + `motion_plan.json` + `.patch` + `override_patch`) |
| **Pixel-level precision** | Good rigid; **poor** non-rigid (`fill`+`at` ASCII dumps) | Good procedural; **poor** discrete combat silhouettes | **Highest** (exact integer scanline warps + hand-authored discrete `fs.patch` + 1px `override_patch`) |
| **Stateful temporal operators** | **Weak** (flattens physics; blind to star `base:"f0"`) | Strong | **Strong** (continuous RK4 `MotionEvalContext` across `f0..fN-1`) |
| **Operator composition** | Brittle (ASCII re-serialization between ops) | Strong | **Strong** (Pass 1 → Pass 2 → Pass 3 with explicit precedence) |
| **Editability & artist overrides** | **Poor** (recompile clobbers manual `.patch` edits) | **Poor** (no lightweight pixel-override syntax) | **Highest** (`fs.patch` and `fs.override_patch` survive re-tuning; optional one-way `motion bake`) |
| **Provenance & traceability** | **Broken for deformations** (`root_origin_xy` lost → `(-1,-1)`) | Strong if integrated with `BuildOpTable` | **Highest** (`LINEAGE_LOCAL_DEFORM` preserves `root_origin_xy` + `BuildOpTable` params; bake lossiness documented) |
| **Repair-scope compatibility** | Fails on star-topology temporal dependencies | Needs custom repair model | **Strong** (`repair.py` union of `base_dag` + `temporal_dag`; Pass 3 overrides stay isolated) |
| **Underpaint & M2 layers** | Degrades under `fill`+`at` overwrites | Strong | **Strong** (per-layer M2 execution + `CompositeStack` + `UNDERPAINT_REVEAL` + `--hide-layer`) |
| **Testability** | Easy parser tests; weak provenance tests | Good unit; weak hybrid tests | **Strong** (pure operator unit tests + timestep invariance + adversarial geometry + end-to-end QA) |
| **Maintainability** | Fragile patch-emitter formatting | High drift risk vs. `.patch` | **High** (single M1/M2 state model, single `BuildOpTable`, clean module boundary) |
| **Risk of second execution engine** | Low | **High** | **Low** (embedded strictly as opt-in passes inside `resolve_frames()`) |

**Architecture Selection & Implementation Outcome:** Among the three historical architecture candidates (Options A, B, and C), **Option C** was selected and is now **implemented across Waves 0–3** because it preserves Frame-0 pixel lineage across non-rigid deformations, protects discrete hand-authored pixel poses and post-op artist edits, handles star-topology temporal physics, and avoids a parallel animation runtime. Implementation verifies all technical contracts, provenance lineage, and `motion bake` pixel/ownership parity (`[VERIFIED-TEST]`), without claiming that technical implementation alone proves universal artistic superiority over Options A or B; human visual quality judgment remains `PENDING_HUMAN_REVIEW` (Tier 4).

---

## 5. Selected Architecture, Canonical Schemas & Data Flow

### 5.1 Canonical `spec.json` Loop & Motion Plan Reference Schema

1. **Loop & Playback Representation (No Duplicate `cyclic` JSON Field):**
   - `spec.json` retains its **verified existing fields** (`anim.py:110-133`): `"loop": bool` (default `true`) and `"direction": "forward" | "pingpong"` (default `"forward"`). **No `"cyclic"` JSON field is added.**
   - Effective temporal boundary mode derived deterministically from `(spec.loop, spec.direction)`:
     - **`loop=true, direction="forward"`** (`spec.cyclic == True`): Periodic steady-state loop over period $T_{\text{loop}} = \sum_{k=0}^{N-1} T_k$ (bounded warm-up convergence required).
     - **`loop=true, direction="pingpong"`**: Periodic steady-state loop over the **expanded symmetric playback sequence** $[f_0, f_1, \dots, f_{N-1}, f_{N-2}, \dots, f_1]$ of length $2N-2$ (matching `anim.py::write_gif` and Unity `ExpandPlaybackSequence`!), sampling the converged forward half $f_0 \dots f_{N-1}$ (or warning `pingpong-spring-asymmetry` if reverse-pass state differs from forward-pass state by `>= 1px` since a `pingpong` sheet shares single forward frames!).
     - **`loop=false`**: One-shot action starting from explicit initial rest state $(y_0 = p_0,\ u_0 = 0)$ at $t = 0$.
2. **Canonical `motion_plan` Reference Model (External Contained Path):**
   - `spec.json` adds **one optional field**: `"motion_plan": "motion_plan.json"` (relative POSIX path validated via `resolve_contained_file()` within `sprite_root` / `workspace_root`, identical to `anatomy`, `layers`, and `choreography` in `anim.py:279-313`).
   - `FrameSpec` adds **one optional field**: `"override_patch": "overrides/f3_override.patch"` (relative POSIX path validated identically; ignored if absent).
   - **Hashing & Export Inclusion:**
     - `review_pack.py::compute_build_input_hashes()` includes `"motion_plan.json"` and `"override_patch:<path>"` canonical SHA-256 digests when present.
     - `profiles.py::compute_export_bundle_digest()` hashes exported build deliverables (`sheet`, `json`, `manifest`, `frames/*.png`, `layers/**/*.png`), while `profiles.py::inspect_spec_for_routing()` records `"has_motion_plan"`.
     - `pixelsmith-layer-manifest/1` (`manifest.json`) stays **unchanged** (`[DESIGN-REQ]`) to preserve existing Unity `PixelsmithLayeredImporter.cs` compatibility.
3. **Redraw-Safe Trajectory Extraction (Distinguishing Translation from Shape Redraws, `[DESIGN-REQ]`):**
   - Pass 2 secondary springs MUST NOT blindly differentiate raw silhouette centroids (redrawing a sword from diagonal to horizontal shifts its silhouette centroid by `+8px` even if the hand moved `0px`!).
   - `trajectory_extractor` uses a strict **3-tier deterministic priority** for each `driver_part` at frame $k$ after Pass 1 completes:
     1. **Tier 1 (Preferred — Rigid Transform):** If `st.rigid[driver_part] == True` (moved purely by `move_part` / `move_segment` / Pass 1 rigid driver, e.g., `torso` and `head` across all 6 frames of `sword_slash`), read exact integer translation `(tx, ty)` directly from `st.transforms[driver_part]` (`M1FrameState:1363` / `M2FrameState:1198`). Zero shape-change contamination.
     2. **Tier 2 (Redrawn Part — Joint Socket Anchor):** If `st.rigid[driver_part] == False`, compute the integer centroid of the **4/8-connected joint contact boundary** between `driver_part` and its parent part (or explicit `driver_anchor_points[frame_id]` declared in `motion_plan.json`).
     3. **Tier 3 (Explicit Opt-In Only):** `trajectory_source: "silhouette_centroid"` is rejected by default on non-rigid parts and allowed only when explicitly opted in (logging a T3 provenance note).

### 5.2 Explicit Execution Precedence Matrix (Reconciling §5 & §11, `[DESIGN-REQ]`)

Precedence is governed across **three distinct boundaries** rather than one flat global hierarchy:
1. **Authoring-Time Defaults (`templates.py` / `motion init`):** Preset defaults expand explicitly into `motion_plan.json` at authoring time; `resolve_frames()` never reads preset defaults at runtime.
2. **Pre-/Post-Execution Contract Gates (`visual_plan`, `anatomy`, `layers`, `choreography`):** Hard raster invariants (T1) and declared material/joint/pin contracts (T2) validate inputs and final outputs — they reject or flag contract violations (`material-deform-violation`, joint detachment, palette errors) regardless of which stage caused them.
3. **Runtime Stage-by-Stage Execution Order inside `resolve_frames()`:**

| Order | Pass & Stage | May Next Stage Modify Same Part? | Affects Downstream Temporal State (`T_primary` / `MotionEvalContext`)? | Modifying Stage at Frame $k$ Invalidates Dependent Frames (`repair.py`)? |
|---|---|---|---|---|
| **1** | **Pass 1a — Primary Procedural Motion** (`cycle_driver`, rigid FK) | **Yes — Pass 1b (`fs.patch`) executes after Pass 1a.** If `fs.patch` also redraws part `P` (`fill`/`at`) on frame $k$, validator emits `primary-op-overwritten-by-patch` unless `P` is listed in `skip_primary_ops_on_frames`. | **Yes** — directly writes `T_primary[k]` (via `st.transforms` / socket anchor). | **Yes** — invalidates `base_dag(k)` **union** `temporal_dag(k)` (`k..N-1` one-shot; `0..N-1` forward cyclic). |
| **2** | **Pass 1b — Discrete `fs.patch` Poses** (hand-authored moves & redraws) | **Yes — Pass 2 may act on compliant parts after Pass 1b** (e.g., `torso` moves in `fs.patch`, then Pass 2 shears `scarf`). Pass 2 composes on top of Pass 1b's rigid transforms and never overwrites a Pass 1b-redrawn rigid part (`visual_plan` hard veto). | **Yes** — final Pass 1b state produces `T_primary[k]` consumed by Pass 2a springs. Manual edits intended to drive secondary physics MUST live in `fs.patch`. | **Yes** — invalidates `base_dag(k)` **union** `temporal_dag(k)` (`k..N-1` one-shot; `0..N-1` forward cyclic). |
| **3** | **Pass 2a — Secondary Motion** (`spring_follow` + `motion_field` forces) | **Yes — Pass 2b reads Pass 2a's quantized output $q_k$** (or Pass 2a applies rigid lag directly if no Pass 2b deform targets `P`). | **Yes (internally across Pass 2a)** — continuous RK4 state $(y_k, u_k, q_k)$ propagates forward across frames (and around loops) in `MotionEvalContext`; does NOT alter `T_primary`. | **Yes** — changing Pass 2a parameters or upstream fields invalidates all frames driven by that operator (`temporal_dag`). |
| **4** | **Pass 2b — Local Deformation** (`anchored_shear`; Wave 2 `squash_stretch`, `wave_ripple`) | **Yes — Pass 2c may adjust palette-ramp shading on the deformed mask**, and Pass 3 may polish any pixel. Wave 1 allows at most one 1D `anchored_shear` per part. | **No** — Pass 2b is a pure per-frame spatial warp driven by Pass 2a scalars; never feeds back into `T_primary` or `MotionEvalContext` ODEs. | **Single-frame only** for frame-scoped changes; shared operator changes re-evaluate all targeted frames without altering Pass 1–2a trajectories. |
| **5** | **Pass 2c — Material Appearance Changes** (Wave 2 `micro_motion`: `ramp_shimmer`, `micro_beat`, `cluster_shift`) | **Yes — Pass 3 (`fs.override_patch`) executes after Pass 2c** (and after M2 `CompositeStack` + `UNDERPAINT_REVEAL` refresh). | **No** — pure per-frame palette-locked color/cluster pass; never feeds back into `T_primary` or spring physics. | **Single-frame only** for frame-scoped changes; shared operator changes re-evaluate targeted frames without altering Pass 1–2b trajectories. |
| **6** | **Pass 3 — Post-Operator `fs.override_patch`** (isolated artist pixel polish) | **Terminal raster stage** — no subsequent motion stage executes after Pass 3 (only QA & export). | **No (Strictly Isolated)** — NEVER feeds back into `T_primary` or `MotionEvalContext`. | **No — strictly isolated to frame $k$** (`repair_scope` `isolated_only: true` passes with zero downstream invalidation). |

### 5.3 Three-Pass Hybrid Architecture Diagram

```mermaid
flowchart TD
    SPEC["spec.json (loop, direction, motion_plan, frames[].patch, frames[].override_patch)"] --> RES["anim.py::resolve_frames()"]
    MP["motion_plan.json (pixelsmith-motion-plan/1)"] --> RES
    VP["visual_plan.json (rigid vetoes & palette ramps)"] --> MP
    RI["ref_intel.py::build_reference_brief()"] --> MP
    RIG["anatomy.json + layers.json (M1/M2 rig & pin_policy)"] --> RES

    subgraph SinglePipeline["Single Authoritative Pipeline inside resolve_frames()"]
        P1["Pass 1 (k=0..N-1): Base + Primary Rigid Ops + Discrete fs.patch"]
        P1 -->|"Rigid transforms & socket anchors T_primary[0..N-1]"| CTX["MotionEvalContext (separate RK4 physics state & temporal_dag)"]
        CTX --> P2["Pass 2 (k=0..N-1): Spring Follow + Shared Fields + Local Deform + Micro-Motion -> M1/M2 State"]
        P2 -->|"Refresh M2 CompositeStack + UNDERPAINT_REVEAL + BuildOpTable"| P3["Pass 3 (k=0..N-1): Isolated Post-Op fs.override_patch"]
    end

    RES --> P1
    P3 --> QA["4-Tier Epistemic QA (animlint + qa + choreo + repair)"]
    P3 --> OUT["Exports (sheet, GIF, .ptrace.npz, review_pack HTML)"]
    P3 -.->|"One-way pixel freeze (provenance lossy for warps)"| BAKE["pixelsmith motion bake"]
```

---

## 6. Motion Model, Mathematical Specifications & Operator Dependency Graph

### 6.1 Spring Solver — Coordinate Semantics, Damping Physics, Quantization Policy & Cyclic Events (`spring_follow`)

#### Coordinate Semantics Selection (Rest-Pose Displacement-Space vs. Absolute World-Space)
A real scarf, hair strand, or cape has a **non-zero geometric rest-pose offset** $r_0 = Y_{\text{rest}} - P_{\text{rest}} \ne 0$ between its attachment socket $P_{\text{rest}}$ and free tip $Y_{\text{rest}}$ (e.g., on `examples/player_rigged` `scarf`, socket `x=21` to leftmost tip `(8, 25)` spans `r0_x = -13 px`). Treating world positions as $Y(0) = P(0)$ would collapse the tip onto the socket. We evaluate two formulations:
- **Option A — Rest-Pose Displacement-Space (SELECTED, `[DESIGN-REQ]`):** Define $p(t) = P(t) - P_{\text{rest}}$ (primary socket displacement relative to Frame-0/master rest pose) and $y(t) = Y(t) - Y_{\text{rest}}$ (secondary tip displacement relative to its own rest pose). The relative motion offset from rest equilibrium is $r(t) = (Y(t) - P(t)) - r_0 = y(t) - p(t)$. Setting $y(0) = p(0)$ (and $p(0) = 0$ when Frame 0 is the master rest pose) keeps both parts in their exact original rest poses with $r_0$ preserved automatically.
- **Option B — Absolute World-Space with explicit $r_0$:** Tracks $P(t), Y(t)$ directly with restoring target $P(t) + r_0$. Mathematically identical to Option A since $Y(t) - (P(t) + r_0) = y(t) - p(t)$ and $\dot{Y} = \dot{y},\ \dot{P} = \dot{p}$, but adds redundant $r_0$ bookkeeping that is ambiguous on bifurcated shapes (such as `scarf` with two distal tips `(8,25)` and `(10,32)`).

**Why Option A is selected:** `M1FrameState.transforms[driver_part]` and `M2FrameState.transforms[driver_part]` (`anatomy.py:1363`, `layers.py:1198`) already store exact integer displacements `(tx, ty)` relative to master rest pose, and `anchored_shear` already consumes rest-relative tip displacement $q$ (`0px` = undeformed master shape). Because Option A is an exact constant translation of Option B, **all continuous ODE equations and numerical solutions remain mathematically identical**.

#### Physical Meaning of Damping (Why Relative Damping vs. World-Space Drag Are NOT Interchangeable)
An earlier draft wrote `-2*zeta*omega0*y'` without distinguishing **internal relative damping** from **world-space aerodynamic drag**. Those two terms represent distinct physical mechanisms and produce opposite steady-state behaviors when the parent moves:
- **Relative / internal structural damping (`zeta_rel`, opposing $\dot{y} - \dot{p}$):** Models viscoelastic fiber or joint friction between the secondary part and its moving socket. It is **Galilean-invariant**: when the parent moves at constant velocity $v_0$, steady-state relative offset decays to $r_{\text{ss}} = 0$ (no sustained air trail), and during sudden parent acceleration $+2\zeta_{\text{rel}}\omega_0 \dot{p}$ pulls the appendage along with the socket. Appropriate for spring-mounted charms, antennae, or heavy tassels in negligible air drag.
- **World-space aerodynamic drag (`zeta_drag`, opposing world-frame velocity $\dot{y} = \dot{Y}$ against still ambient air):** Models linear Stokes-like air resistance opposing the appendage's velocity through air. When the parent moves at constant velocity $v_0$, it produces a sustained aerodynamic trail $r_{\text{ss}} = -\frac{2\zeta_{\text{drag}}}{\omega_0} v_0$ behind the moving body (essential for scarves, capes, and hair streaming behind a running/dashing character). In Wave 2, nonzero ambient wind velocity $v_{\text{air}}$ enters cleanly via `a_field` or replacing $\dot{y}$ with $(\dot{y} - v_{\text{air}})$.

**Adopted Explicit Two-Parameter Model (`[DESIGN-REQ]`):** `spring_follow` models **both** terms explicitly (no conflation, zero extra operator families):

#### Variables & Units (Rest-Pose Displacement-Space)
- $t\ [\text{s}]$: elapsed time; frame $k$ sample timestamp $t_k = \frac{1}{1000}\sum_{j=0}^{k-1} \text{duration\_ms}_j$, interval $T_k = \text{duration\_ms}_k / 1000\ [\text{s}]$.
- $p(t) = P(t) - P_{\text{rest}}\ [\text{px}],\ \dot{p}(t)\ [\text{px/s}]$: continuous piecewise-linear **primary socket displacement relative to rest pose** $p(t) = p_k + v_{p,k}(t - t_k)$ and piecewise-constant socket velocity $v_{p,k} = (p_{k+1} - p_k)/T_k$ on $[t_k, t_{k+1})$.
- $y(t) = Y(t) - Y_{\text{rest}}\ [\text{px}],\ u(t) = \dot{y}(t) = \dot{Y}(t)\ [\text{px/s}]$: continuous **secondary tip displacement relative to its own rest pose** and tip velocity (computed independently per active axis `x` and/or `y`; $y(t) - p(t) = 0$ means exact rest-pose alignment preserving $r_0$).
- $m = 1.0\ [\text{norm. mass}]$, $\omega_0 \in [1.0, 60.0]\ [\text{rad/s}]$ (natural angular frequency; stiffness $k = m\omega_0^2\ [\text{s}^{-2}]$).
- $\zeta_{\text{rel}} \ge 0\ [\text{dimensionless}]$ (relative/internal damping ratio opposing $u - \dot{p}$); $\zeta_{\text{drag}} \ge 0\ [\text{dimensionless}]$ (world-space aerodynamic drag ratio opposing $u$); total rest-frame damping ratio $\zeta_{\text{eff}} = \zeta_{\text{rel}} + \zeta_{\text{drag}}$ (cyclic loops require $\zeta_{\text{eff}} \ge 0.05$).
- $a_{\text{field}}(t) = F_{\text{field}}(t)/m\ [\text{px/s}^2]$: external field acceleration (e.g., event-triggered gust $A_0 e^{-(t - t_{\text{event}})/\tau}$ active on right-continuous interval $[t_{\text{event}}, \infty)$ with decay constant $\tau > 0\ [\text{s}]$).
- $g_{\text{rel}} > 0\ [\text{dimensionless}]$: relative displacement display gain (`max_disp_px` integer clamp $\ge 1$).

#### Governing ODE & Fixed-Substep RK4 Integration
$$\frac{dy}{dt} = u, \qquad \frac{du}{dt} = -\omega_0^2 \big(y - p(t)\big) - 2\zeta_{\text{rel}}\omega_0 \big(u - \dot{p}(t)\big) - 2\zeta_{\text{drag}}\omega_0 u + a_{\text{field}}(t)$$
$$\text{rel}(t) = \text{clamp}\!\big(g_{\text{rel}} \cdot (y(t) - p(t)),\ -\text{max\_disp\_px},\ +\text{max\_disp\_px}\big)$$

#### Five-Case Comparative Damping Evaluation (`[REPRODUCED-CALC]` in Appendix A.2; $\omega_0 = 12\text{ rad/s},\ g_{\text{rel}}=1.0,\ \Delta t_q=5\text{ ms},\ h=0.25\text{ px},\ T_k=100\text{ ms}$)

| Canonical Test Case (Displacement-Space) | Model A: Pure Relative ($\zeta_{\text{rel}}=0.38,\ \zeta_{\text{drag}}=0$) | Model B: Pure World Drag ($\zeta_{\text{rel}}=0,\ \zeta_{\text{drag}}=0.38$) | Model C: Combined ($\zeta_{\text{rel}}=0.20,\ \zeta_{\text{drag}}=0.18$) | Desired Pixel-Art Visual Behavior |
|---|---|---|---|---|
| **1. Parent fixed at rest** ($p=0,\ y_0=+2.0,\ u_0=0$) | `rel`: `[2.00, 1.03, -0.22, -0.54, -0.21, 0.10, ...]` (`q:[2,1,0,0,0,0,0,0]`) | **Identical** ($\dot{p}=0,\ \zeta_{\text{eff}}=0.38$) | **Identical** ($\dot{p}=0,\ \zeta_{\text{eff}}=0.38$) | Clean damped return to rest equilibrium ($y-p=0$) without A-B-A chatter. |
| **2. Parent constant velocity** ($v_0=+20\text{ px/s},\ p=0,2,\dots,14$) | Decays to $r_{\text{ss}}=0$ (`rel`: `[0,-1.02,-0.58,+0.09,+0.28,+0.12,-0.04,-0.07]`, `q:[0,-1,-1,0,0,0,0,0]`) | Sustained trail $r_{\text{ss}}=-1.27\text{ px}$ (`rel`: `[0,-1.64,-1.98,-1.52,-1.12,-1.08,-1.22,-1.31]`, `q:[0,-1,-2,-2,-1,-1,-1,-1]`) | Tunable trail $r_{\text{ss}}=-0.60\text{ px}$ (`rel`: `[0,-1.31,-1.24,-0.68,-0.38,-0.45,-0.60,-0.66]`, `q:[0,-1,-1,-1,-1,-1,-1,-1]`) | Cloth/scarf/hair MUST trail behind a moving character (`zeta_drag > 0`); rigid spring charms/antennae may settle to rest (`zeta_drag = 0`). |
| **3. Abrupt accel & decel** ($p=[0,0,4,4,4,4,4,4]$) | Smaller lag `-2.05`, crisp immediate overshoot `+0.89→+1.33` (`q:[0,0,-2,+1,+1,+1,0,0]`) | Deep lag `-3.27`, slower cross `-0.69→+0.92` (`q:[0,0,-3,-1,+1,+1,0,0]`) | Balanced lag `-2.63` + clean forward whip `+0.14→+1.14` (`q:[0,0,-2,0,+1,+1,0,0]`) | Strong lag on lunge followed by readable forward follow-through whip on stop, then clean settle. |
| **4. Constant velocity → return to rest** ($p=[0,2,4,6,8,8,8,8,8,8]$) | Already at `0px` before stop; whips `+1.15→+0.53` on stop (`q:[0,-1,-1,0,0,+1,+1,0,0,0]`) | Trails `-1.12px` during run; carries forward `+0.55→+0.76` on stop (`q:[0,-1,-2,-2,-1,0,+1,0,0,0]`) | Trails `-1px` during run, smoothly whips `+0.87→+0.64` (`+1px`) on stop (`q:[0,-1,-1,-1,-1,+1,+1,0,0,0]`) | Continuous run trail transitioning naturally into forward momentum overshoot when stopping, then settling to `0px`. |
| **5. External impulse, parent fixed** ($p=0,\ A_0=+260$ at $t=0.10\text{ s},\ \tau=0.10\text{ s}$) | `rel`: `[0, 0, +0.62, +0.91, +0.47, -0.02, -0.17, -0.08]` (`q:[0,0,0,+1,+1,0,0,0]`) | **Identical** ($\dot{p}=0,\ \zeta_{\text{eff}}=0.38$) | **Identical** ($\dot{p}=0,\ \zeta_{\text{eff}}=0.38$) | Wind/hit gust visibly billows appendage in force direction, peaks after onset, and returns smoothly to rest. |

#### Hysteresis Cadence Policy Comparison (Explicit Product Decision)
Define deterministic half-away-from-zero rounding $\text{rha}(v) = \lfloor v + 0.5 \rfloor$ for $v \ge 0$, else $-\lfloor -v + 0.5 \rfloor$, and deadband hysteresis ($h \in [0.0, 0.45]$, `[PROVISIONAL]` default $h = 0.25\text{ px}$):
$$q_{\text{next}} = \begin{cases} q_{\text{prev}} & \text{if } |\text{rel} - q_{\text{prev}}| < 0.5 + h \\ \text{rha}(\text{rel}) & \text{if } |\text{rel} - q_{\text{prev}}| \ge 0.5 + h \end{cases}$$

Because hysteresis is stateful, **when** `quantize_hyst` updates is a product decision:

| Evaluation Criterion | Option A: Output-Frame-Driven Hysteresis | Option B: Fixed-Simulation-Timestep Hysteresis ($\Delta t_q = 5\text{ ms}$ uniform lattice) — **Selected & Implemented** |
|---|---|---|
| **Pixel stability at shared timestamps** | **Weak:** Inserting intermediate frames can shift an existing keyframe by `±1px` (`cape f3`: `-3 → -2` between 1× and 2×/5×) even when continuous `rel(t)` agrees to `10^-15 px`. | **Strong (`[REPRODUCED-CALC]`):** `0px` quantized diff at shared timestamps across 1×, 2×, and 5× subdivisions on `scarf`, `cape`, `hair`, and cyclic `idle_breathe` (`1.78e-15 px` continuous diff). *(Caveat: does NOT claim universal mathematical invariance — a trajectory tangent within `~1e-7 px` of `q ± (0.5+h)` could still flip.)* |
| **Flicker suppression** | Suppresses oscillation at sampled output frames, **but** wide frame intervals cause multi-integer jump overshoots (e.g., `idle_breathe f5`: `-1 → +1` at `rel=+0.589`; `cape f3`: `0 → -3` at `rel=-2.518`). | Completely suppresses sub-deadband oscillation (`|rel - q| < 0.5 + h`) and enforces monotonic single-step crossings (`idle_breathe` becomes clean `[0,0,+1,0,-1,0]`). **Trade-off:** a fast suprathreshold dip *between* coarse frames can flip `q` before the next rendered frame. |
| **Retiming behavior (`retime.py` / adding in-betweens)** | Adding in-betweens can mutate existing keyframe pixels; changing `duration_ms` shifts both physics and quantization cadence. | Adding in-betweens preserves existing keyframe pixels at shared timestamps; scaling `duration_ms` smoothly varies physical elapsed time without cadence-step quantization jumps. |
| **Determinism** | Deterministic for a fixed frame list; sensitive to frame insertion/removal. | Deterministic on a single uniform internal lattice ($t_m = m \cdot \Delta t_q$, per-period local lattice in cyclic mode so non-multiple-of-5ms loop periods stay phase-locked — verified on `T_loop = 309ms` in Appendix A.5). |
| **Implementation complexity** | Minimal (~5 lines per frame). | Low (~15 lines: adds lattice ticks $m \cdot \Delta t_q$ into the same `splits` list already used for exact mid-frame events in `_integrate_segment_rk4`). |
| **Compatibility with existing `spec.json`** | Compatible with arbitrary `duration_ms`. | Compatible with arbitrary `duration_ms` (including non-multiples of `5ms`, e.g., 5× split `80ms → 16ms` or `103ms` frames) via exact split knots. |

**Selected Policy & Observed Two-Cadence Evidence:** **Option B (Fixed-Simulation-Timestep Hysteresis, $\Delta t_q = 5\text{ ms}$, $h = 0.25\text{ px}$)** was implemented (`src/pixelsmith/motion_ops.py`) to preserve keyframe pixel stability when inserting in-betweens and eliminate wide-step overshoot jumps (`idle_breathe f5`, `cape f3`). On the completed Wave 1 two-cadence evaluation (`evals/mds_benchmarks/wave1/outputs/wave1_summary.json`, `mb01_cadence_1x` 6f vs. `mb01_cadence_2x` 12f for the `MB-01` trajectory), observed shared-timestamp parity was **`cadence_shared_px_diffs = [0, 0, 0, 0, 0, 0]`** (`0px` diff across all 6 shared timestamps) with zero inter-frame chatter (`wave1_dev_chatter_checks: []`). Broader generalization across arbitrary unseen trajectories and frame cadences remains an engineering assumption (`[PROVISIONAL]`), **not** a universal mathematical theorem.

#### Numerical Integration, Event Representation & Cyclic Event Semantics (`[DESIGN-REQ]`)
- **Substep partitioning & exact split knots:** Over each frame interval $[t_k, t_{k+1})$, `_integrate_segment_rk4` inserts exact split knots at every strictly interior event timestamp $t_k < t_e < t_{k+1}$ AND every uniform quantization lattice tick $t_m = m \cdot \Delta t_q \in (t_k, t_{k+1})$. Each sub-segment of length $\Delta T$ uses $n_{\text{sub}} = \max(1, \lceil \text{round}(\Delta T / \Delta t_{\max}, 9) \rceil)$ with $\Delta t_{\max} = 0.005\text{ s}$ (`5 ms`) in IEEE-754 `float64` RK4 ($\omega_0 \Delta t \le 0.30 \ll 2.78$).
- **Event Timestamp Representation in `motion_plan.json` (No New Event Architecture):**
  - Operators attach forces to existing `spec.json` frame events using `trigger_event: "<name>"` (resolved automatically to that frame's start timestamp $t_k = \frac{1}{1000}\sum_{j=0}^{k-1} \text{duration\_ms}_j$, staying aligned across `pixelsmith retime`), plus optional `offset_ms: float` (default `0.0`) or explicit `time_ms: float` when sub-frame timing is required.
  - Each event trigger has an explicit `recurrence: "periodic" | "one_shot"` (default inferred from `spec.loop`: `"periodic"` if `spec.loop == True`, `"one_shot"` if `spec.loop == False`).
- **Cyclic vs. One-Shot Event Rules:**
  - **Periodic events (`recurrence: "periodic"`):** Repeat once per loop period $T_{\text{loop}} = \sum_{k=0}^{N-1} T_k$ at phase time $t_e \in [0, T_{\text{loop}})$ (e.g., recurring `footstep` thud in a `walk` cycle). Exponential tails $A_0 e^{-(t + m T_{\text{loop}} - t_e)/\tau}$ from prior warm-up periods carry continuously across the `f_{N-1} -> f_0` wrap boundary (truncated cleanly once $m T_{\text{loop}} / \tau > 28 \implies e^{-28} < 10^{-12}$) — never abruptly truncated to zero at $t = 0$ (verified in Appendix A.5 on `t_e = 0.88s, tau = 0.25s`).
  - **One-shot events (`recurrence: "one_shot"`):** Fire **exactly once** at $t_e \ge 0$ (e.g., `sword_slash` `"hit"` shockwave at $t_{\text{hit}} = 0.31\text{ s}$).
  - **Cyclic rejection rule:** Specifying `recurrence: "one_shot"` on a cyclic animation (`spec.loop == True`) is **explicitly rejected** with `MotionPlanError(code="oneshot-event-in-cyclic-spec")` (a one-shot transient cannot belong to a steady-state periodic loop without either breaking the loop seam or silently vanishing during warm-up). Conversely, `recurrence: "periodic"` on `spec.loop == False` fails with `periodic-event-in-oneshot-spec`.
- **Initial Conditions & Bounded Cyclic Convergence (Continuous + Quantized):**
  - *One-shot (`loop == false`):* Rest equilibrium $y(0) = p_0,\ u(0) = 0$ (preserving rest offset $r_0$; optional `(y0, u0)` override for unit tests).
  - *Cyclic (`loop == true, direction == "forward"`):* Schema requires $\zeta_{\text{eff}} = \zeta_{\text{rel}} + \zeta_{\text{drag}} \ge 0.05$. Integrate full wrap-around loop periods $f_0 \to \dots \to f_{N-1} \to f_0$ (wrap segment duration $T_{N-1}$) up to $P_{\max} = 20$ starting from $(p_0, 0)$; declare convergence at the first period $p \ge 2$ where **all three** hold:
    1. Continuous state converges: $\max\!\big(|y^{(p)}(0) - y^{(p-1)}(0)|,\ |u^{(p)}(0) - u^{(p-1)}(0)| / \omega_0\big) < \epsilon_{\text{conv}} = 10^{-3}\text{ px}$;
    2. Quantized frame sequence stabilizes: $(q_0^{(p)}, \dots, q_{N-1}^{(p)}) == (q_0^{(p-1)}, \dots, q_{N-1}^{(p-1)})$; AND
    3. Quantized wrap state matches: $q_{\text{end}}^{(p)} == q_{\text{start}}^{(p)}$.
    If unconverged after $P_{\max} = 20$, fail deterministically with `MotionPlanError(code="spring-non-convergent")` (reproduced in Appendix A.5).
  - *Ping-pong (`loop == true, direction == "pingpong"`):* Run the identical convergence check over the expanded $2N-2$ symmetric playback trajectory; emit Tier-3 warning `pingpong-spring-asymmetry` if converged reverse-pass values diverge from forward-pass values on shared frames by $\ge 0.5\text{ px}$.
- **Distinguishing Numerical Accuracy vs. Model & Visual Proof:** High RK4 accuracy (`<= 1e-3 px` continuous invariance across 2×/5× frame subdivisions and `dt_max = 5ms vs 1ms` internal refinement, verified in `tests/test_motion_ops.py`) establishes numerical fidelity to the ODE and exact two-cadence parity on tested cases; broader cross-sprite generalization remains engineering judgment, and artistic appeal remains **`PENDING_HUMAN_REVIEW`** under Tier 4.

### 6.2 Anchored Shear — Exact Geometry, Pixel Fates & Post-Transform Mask Validation (`anchored_shear`)

We **explicitly retract** both Rev 2's claim that inverse-pull sampling guarantees zero holes/orphans/topology preservation AND any broad static width heuristic claiming `>= 2px` minimum neck width universally preserves 4-connectivity. Instead, geometry support is governed by **deterministic post-transform mask & color validation (`[DESIGN-REQ]`)**:

- **Source & Destination Domains:**
  - Let $S_p \subset \{0,\dots,W-1\} \times \{0,\dots,H-1\}$ be the opaque pixels owned by `target_part` (or `target_segment`) on `target_layer` immediately after Pass 1.
  - **1D Scanline Shear Map $T$ (Wave 1 supports both axes):**
    - `axis = "x"` (`anchor_edge = "top" | "bottom"`, vertically hanging cape/hair/vines): $T(x, y) = (x + s(y),\ y)$, where $s(y) = \text{rha}\!\big(q \cdot u(y)^\gamma\big)$ ($\gamma=1$ linear or $\gamma=2$ quadratic), $u(y)=0$ across locked `anchor_lock_rows` adjacent to the joint, ramping linearly to $1$ at the free tip.
    - `axis = "y"` (`anchor_edge = "right" | "left"`, horizontally trailing banner/scarf — **required by `examples/player_rigged` `scarf` attached along `x=21, y=22..27`**): $T(x, y) = (x,\ y + s(x))$, locking `anchor_lock_cols` adjacent to the attachment edge (for `player_rigged` `scarf`, `anchor_lock_cols = 3` locks `x=19..21`, protecting both the `torso` socket at `x=21` and same-layer `back_arm` pixels directly beneath at `(19..21, 28)`).
- **Mapping Cardinality & Pixel Fates:**
  - **1D `anchored_shear`:** Strictly **one-to-one (bijective)** within every scanline — zero intra-scanline pixel merges, zero intra-scanline duplications, and zero intra-scanline holes can occur.
  - **Where pixel loss, gaps, shading orphans, or topology breaks CAN still occur (explicitly bounded):**
    1. *Cross-scanline slope breaking mask or color-cluster connectivity:* Slope clamp $|s(i+1) - s(i)| \le 1$ prevents multi-pixel jumps (logging `shear-slope-clamped`), **but does NOT universally preserve 4-connectivity or shading clusters**:
       - *Disproved width heuristic (`[REPRODUCED-CALC]`):* A **2px-wide diagonal stair-stepped band** `[(0,0),(1,0),(1,1),(2,1),(2,2),(3,2)]` (`cc4 = 1`, width `2px` on every row!) sheared along `axis="x"` with `s(y) = y` (`|Δs| = 1`) transforms to `[(0,0),(1,0),(2,1),(3,1),(4,2),(5,2)]`, shattering into **`cc4 = 3` disconnected 4-connected components** (`cc8 = 1`)!
       - *Real `player_rigged` `scarf` color-orphan split (`[REPRODUCED-CALC]`):* Even when `cc4 = 1` holds on the overall silhouette, at `q = -2` the 2px diagonal shadow stripe `[(9,26), (10,27)]` of color `'1'` shears to `[(9,24), (10,26)]` (2px vertical gap), producing **2 same-color 8-connected orphans** (`part-local-orphan`, `qa.py:90-107`), whereas `q ∈ {-1, +1, +2}` yield `0` color orphans!
    2. *Canvas boundary clip:* If $T(x, y)$ exits $[0, W) \times [0, H)$, default `bounds_policy = "error"` raises `motion-out-of-bounds`; explicit `"clip"` drops out-of-bounds pixels (**explicit pixel loss** logged in `MotionEvalContext`).
    3. *Same-layer neighbor collision:* If $T(x, y) \in \text{occupied}(\text{target\_layer}) \setminus S_p$ (e.g., `seg_scarf` shearing downward into `seg_back_arm` at `(19..21, 28)` on `bg_scarf_arm` if `anchor_lock_cols < 3`):
       - `layer_collision = "forbid"` (default): fails with `motion-layer-collision`.
       - `layer_collision = "under"`: colliding pixel of $p$ is **dropped (occluded behind neighbor)** — explicit pixel loss, counted against `area_tolerance`.
       - `layer_collision = "over"`: overwrites neighbor ONLY if neighbor is listed in `permitted_occluded_parts`, else Tier-2 failure.
    4. *Out-of-mask inverse-pull:* Inverse lookup $(x' - s(y'), y') \notin S_p$ always yields `TRANSPARENT` (never samples foreign parts).
    5. *Vacated pixels & underpaint:* Every $(x, y) \in S_p \setminus D_p$ is cleared on `target_layer` with `op_id` recorded, allowing `compute_m2_composite_lineage()` to classify exposed lower-layer pixels as `LINEAGE_UNDERPAINT_REVEAL`.
  - **Wave 2 Non-Bijective Deformations (`squash_stretch`, `wave_ripple`):** Explicitly **not one-to-one** — squash performs **many-to-one merges** (deterministic contour-preserving tie-break: darkest outline pixel wins collision, else nearest pre-image center; pixel loss logged) and stretch performs **one-to-many duplications** (two destinations inherit the same `root_origin_xy`; pixel duplication logged).
- **Geometry Support Classification — Authoritative Post-Transform Validation (`[DESIGN-REQ]`):**
  - *Hard structural rejections (pre-transform):* Simultaneous biaxial 2D shear, arbitrary-angle pixel rotation, invalid `anchor_lock_rows/cols` (`< 1` or `>= part_span`), and shearing any `visual_plan.materials` hard-rigid part without `allow_rigid_override: true`.
  - *Authoritative support determination (deterministic post-transform mask validation):* Whether a specific sprite part is validly supported under `anchored_shear` is **NEVER assumed from a bounding box or a static width rule (like `>= 2px`)** — it depends jointly on **(1) the actual source pixel mask, (2) shear axis (`"x"`/`"y"`), (3) the realized integer displacement profile $s(\cdot)$ for the frame's $q_k$, (4) declared `anatomy.json` part/joint connectivity (`4` or `8`) & `min_contact_edges`, and (5) same-layer collision & bounds conditions**. Every sheared frame runs deterministic post-transform validation on the actual resulting mask (component count under declared `connectivity`, joint contact edges, `deform-hole-created` cavity delta, same-layer collisions, area bounds, and Tier-3 same-color `part-local-orphan`). If a `connectivity: 4` part breaks into `cc4 > 1` under the realized shear profile, post-transform validation deterministically flags `deform-connectivity-broken`!
- **Adversarial Geometry Test Suite (`tests/test_motion_ops.py`, `[VERIFIED-TEST]` — 7/7 Cases Passing):**
  1. 1px-wide vertical/horizontal strand (tests slope clamp + post-transform `cc4 > 1` rejection on `connectivity: 4` + 8-conn tip orphan check).
  2. 2px-wide axis-aligned strand vs. **2px-wide diagonal stair-stepped band** `[(0,0),(1,0),(1,1),(2,1),(2,2),(3,2)]` under `|Δs| = 1`: verifies axis-aligned strand retains `cc4 = 1`, while diagonal 2px band shatters (`cc4 = 3`) and is caught deterministically by post-transform validation (proving width heuristics are insufficient).
  3. Diagonal 45° 1px strand (verifies post-transform disconnect / jagged blobbing detection).
  4. Concave C-shaped silhouette (verifies inverse-pull does NOT bridge across the concave bay or falsely trigger `deform-hole-created`).
  5. Narrow 1px/2px neck separating a broad bulb (verifies post-transform neck fracture detection across shear step boundaries).
  6. Irregular bifurcated multi-tip silhouette — **exact `examples/player_rigged` `scarf`** (`[(8,25),(9,25),(9,26)]` leftmost streamer tip + concave notch `(9,27)` + `(10,32)` lower pendant tip): verifies `0` cavities / `cc4=1` / `0` color orphans for `q ∈ {-1,+1,+2}`, AND verifies Tier-3 `part-local-orphan` catches the real `q = -2` diagonal color-`'1'` split `[(9,24),(10,26)]`!
  7. Adjacent same-layer part (`seg_scarf` vs. `seg_back_arm` at `(19..21, 28)` on `bg_scarf_arm` testing `anchor_lock_cols=3` clearance vs. forced downward collision rejection) + overlapping M2 layers (`body` over `bg_scarf_arm` & `fg_weapon_arm` over `underpaint/body.pgrid`).

### 6.3 Operator Dependency Graph & Configurable Composition Paths

```mermaid
flowchart LR
    ANAT["anatomy.json + pin_policy"] --> P1["Pass 1: cycle_driver / rigid FK + discrete fs.patch"]
    P1 --> TRAJ["trajectory_extractor (Tier 1 rigid transforms -> Tier 2 joint socket)"]
    VP["visual_plan.materials (rigid vetoes & ramps)"] --> GATE["Compliance Gate"]
    SPEC["spec.json (duration_ms, events, loop, direction)"] --> FLD["motion_field (Wave 2: wind/impulse/gravity/water)"]
    GATE --> FLD
    GATE --> SPR["spring_follow (Wave 1: RK4 ODE + hysteresis)"]
    GATE --> DEF["local_deform (Wave 1: anchored_shear; Wave 2: squash/wave)"]
    GATE --> MIC["micro_motion (Wave 2: ramp_shimmer/micro_beat/cluster_shift)"]
    TRAJ --> SPR
    FLD --> SPR
    FLD --> DEF
    SPR --> DEF
    P1 --> DEF
    DEF --> MIC
    MIC --> COMP["M2 CompositeStack + Lineage Refresh"]
    COMP --> OVR["Pass 3: Isolated fs.override_patch"]
```

Configurable `execution_profile` paths remain as defined in Rev 2 (`character_cyclic`, `character_action`, `organic_environment`, `liquid_vfx`), explicitly separating rigid body translation, articulated FK, discrete pose redraws, stateful secondary motion, local deformation, environmental fields, and palette-locked material appearance shifts.

---

## 7. Concrete Worked Examples (Verified `player_rigged` Scarf + Optional Hypothetical Cape/Hair)

### 7.1 Primary Wave 1 Target — Verified Existing `examples/player_rigged` `sword_slash` (`scarf` Only)

**Verified existing rig (`[VERIFIED-REPO]` from `examples/player_rigged/anatomy.json`, `layers.json`, `master.parts`, `master.pgrid`):**
- `torso` (254px, `body` z=20), `head` (168px, `body` z=20), `front_arm` (52px, `fg_weapon_arm` z=30), `sword` (82px, `fg_weapon_arm` z=30), `leg_left` (104px, pinned), `leg_right` (98px, pinned), `back_arm` (52px, `bg_scarf_arm` z=10), **`scarf`** (77px, `bg_scarf_arm` z=10, bbox `x=8..21, y=22..32`).
- **Exact `scarf` pixel-mask boundary inventory (`[VERIFIED-REPO]`, full column breakdown in Appendix B.2):**
  - *Torso attachment boundary (`x=21`):* 6 pixels `[(21,22), (21,23), (21,24), (21,25), (21,26), (21,27)]` (6 4-connected edges across `x=21↔22`, satisfying `j_scarf.min_contact_edges = 3`).
  - *Same-layer `back_arm` contact (`bg_scarf_arm`):* 4 4-connected pixels `[(18,28), (19,27), (20,27), (21,27)]` adjacent to `back_arm` at `(19..21, 28)`.
  - *Bifurcated free end (separated by concave notch at `(9, 27)`):* (a) upper-left streamer tip cluster `[(8,25), (9,25), (9,26)]` ending at the leftmost 1px extremity **`(8, 25)`**; and (b) lower pendant tail `y=28..32` ending at the lowest 1px extremity **`(10, 32)`** (which sits in 9px-tall column `x=10` and therefore translates rigidly with `(10, 31)` under column-wise `axis="y"` shear!).
- **Verified Pass 1 `torso` rest-pose vertical displacement (`sword_slash/f1..f5.patch`, `duration_ms = [100, 80, 130, 140, 110, 100]`):** `py = [0, 0, +1, +1, +1, +1]` (exact Option A rest-pose displacement read directly from `M2FrameState.transforms["torso"]`; `f5.patch` holds `torso` at `(+1,+1)`). Discrete horizontal/diagonal sword poses remain in `f3.patch`/`f4.patch`; baseline manual `move_part scarf` lines are replaced by Pass 2 operators in the `MB-02` treatment spec.
- **Pass 2 `scarf` RK4 Spring + Vertical `anchored_shear` (`axis="y"`, `anchor_edge="right"`, `anchor_lock_cols=3` locking `x=19..21`):**
  - Parameters (`[PROVISIONAL]`): $\omega_0 = 15.0\text{ rad/s}$, $\zeta_{\text{rel}} = 0.18$, $\zeta_{\text{drag}} = 0.20$ ($\zeta_{\text{eff}} = 0.38$), $g_{\text{rel}} = 1.6$, $\text{max\_disp} = 2\text{ px}$, fixed-lattice $\Delta t_q = 5\text{ ms}$, $h = 0.25\text{ px}$, one-shot upward `hit` gust `events = [(0.31, -340.0, 0.09)]` (`trigger_event: "hit"`, `recurrence: "one_shot"` at `f3` $t_{\text{hit}} = 0.31\text{ s}$).
  - **Reproducible RK4 outputs (`[REPRODUCED-CALC]` in Appendix A.3; $y, p$ are rest-pose displacements preserving $r_0$):**
    - `f0` (`0.00s`, `py=0`): `y=+0.0000`, `u=+0.000`, `rel_y=+0.0000` → **`q_dy = 0px`**
    - `f1` (`0.10s`, `py=0`): `y=+0.0000`, `u=+0.000`, `rel_y=+0.0000` → **`q_dy = 0px`**
    - `f2` (`0.18s`, `py=+1` coil drop): `y=+0.3269`, `u=+8.824`, `rel_y=-1.0770` → **`q_dy = -1px`** (scarf tail trails 1px UP relative to rest pose!)
    - `f3` (`0.31s`, `py=+1` strike lunge): `y=+1.2407`, `u=+2.410`, `rel_y=+0.3852` → **`q_dy = 0px`** (snaps back to rest alignment on hit!)
    - `f4` (`0.45s`, `py=+1` follow-through wake): `y=+0.2500`, `u=-3.560`, `rel_y=-1.2000` → **`q_dy = -1px`** (whips 1px UP from hit wake!)
    - `f5` (`0.56s`, `py=+1` lunge recovery hold): `y=+0.5258`, `u=+6.148`, `rel_y=-0.7587` → **`q_dy = -1px`** (holds cleanly inside deadband, zero chatter!)
  - **Exact pixel-mask check (`[REPRODUCED-CALC]` in Appendix B.2):** Locking `x=19..21` (`anchor_lock_cols=3`) keeps all 6 `torso` attachment pixels (`j_scarf`: 6 4-conn edges) fixed and yields `0` collisions with `back_arm` `(19..21, 28)`. At `q_dy = -1px`, columns `x=21..12` stay `0px` and columns `x=11..8` lift `-1px` (`cc4=1`, `cc8=1`, `0` cavities, `0` same-color 8-conn orphans).

### 7.2 Optional Multi-Part Worked Example — Character With Torso, Head, Arm, Long Hair & Cape *(Hypothetical Variant Rig — Not Required for Wave 1 Gate)*

> **Epistemic Label — `[PROVISIONAL]` / HYPOTHETICAL RIG:** Current `examples/player_rigged` does **not** separate `long_hair` from `head` or include a full `cape`. The geometry below (`long_hair` bbox `(14,13)..(24,26)` attached to `head` at `y=13..14` on `bg_scarf_arm`; `cape` bbox `(9,22)..(26,48)` attached to `torso` at `y=22..24` on `bg_cape` z=5) is an optional variant rig (`OD-4`), not an existing asset.

Using the verified `sword_slash` horizontal torso rest-pose displacement `p_x = [0, -1, -1, +1, +1, +1]` (`duration_ms = [100, 80, 130, 140, 110, 100]`, `events: ["swing", "hit"]` at `f3` $t_{\text{hit}} = 0.31\text{ s}$ — zero `"Impact"` phase in frozen Choreography V1):
- **`long_hair`** (lighter/stiffer: $\omega_0=18\text{ rad/s}$, $\zeta_{\text{rel}}=0.22$, $\zeta_{\text{drag}}=0.23$, $g_{\text{rel}}=1.6$, $\text{max\_disp}=3$, $\Delta t_q=5\text{ ms}$, $h=0.25$, `events=[(0.31, 260.0, 0.08)]`)
- **`cape`** (heavier/slower: $\omega_0=12\text{ rad/s}$, $\zeta_{\text{rel}}=0.18$, $\zeta_{\text{drag}}=0.20$, $g_{\text{rel}}=1.8$, $\text{max\_disp}=4$, $\Delta t_q=5\text{ ms}$, $h=0.25$, `events=[(0.31, 260.0, 0.10)]`)

**Reproducible RK4 Results (`[REPRODUCED-CALC]` in Appendix A.3; Option A Displacement-Space + Option B Fixed-Lattice $\Delta t_q=5\text{ ms}$):**

| Frame | $t_k$ (`s`) | Phase | Torso $p_x$ | `long_hair` $y_k$ / $u_k$ / $\text{rel}_x$ → $q_x$ | `cape` $y_k$ / $u_k$ / $\text{rel}_x$ → $q_x$ |
|---|---:|---|---:|---|---|
| `f0` | `0.00` | `neutral` | `0.0` | `0.0000` / `0.000` / `+0.0000` → **`0px`** | `0.0000` / `0.000` / `+0.0000` → **`0px`** |
| `f1` | `0.10` | `anticipation` | `-1.0` | `-0.5210` / `-10.113` / `+0.7665` → **`+1px`** | `-0.3269` / `-7.059` / `+1.2116` → **`+1px`** |
| `f2` | `0.18` | `anticipation` | `-1.0` | `-1.1242` / `-3.775` / `-0.1988` → **`0px`** | `-0.8987` / `-6.234` / `+0.1823` → **`0px`** |
| `f3` | `0.31` | `strike` (`hit`) | `+1.0` | `+0.2402` / `+19.983` / `-1.2156` → **`-1px`** | `-0.3991` / `+14.363` / `-2.5183` → **`-2px`** |
| `f4` | `0.45` | `follow_through` | `+1.0` | `+1.7850` / `-3.882` / `+1.2560` → **`+1px`** | `+2.2122` / `+10.517` / `+2.1820` → **`+2px`** |
| `f5` | `0.56` | `recovery` | `+1.0` | `+1.0710` / `-5.037` / `+0.1135` → **`0px`** | `+2.2435` / `-7.631` / `+2.2383` → **`+2px`** |

*(Material differentiation without hand-fudging: lighter `long_hair` lags `-1px` on strike `f3` and settles cleanly to `0px` on `f5`, whereas heavier `cape` lags deeper `-2px` on `f3` — identical across 1×, 2×, and 5× cadences under fixed-lattice hysteresis without wide-step `-3px` overshoot! — and holds its `+2px` follow-through billow across `f4..f5`. If a hypothetical recovery-to-neutral `f5: p_x = 0` is used instead, Appendix A.3 reproduces `long_hair f5: +1px` and `cape f5: +3px`. Exact row-by-row `anchored_shear` offsets for `q=+3` on `y=22..48` are reproduced in Appendix B.1: `y=22..33: 0`, `y=34..40: +1`, `y=41..45: +2`, `y=46..48: +3`.)*

---

## 8. Pixel-Art Safety & Calibrated QA Matrix (Four-Tier Epistemic Model)

All existing frozen thresholds (`evals/corpus/anatomy_params_frozen.json`, `anim.py::DEFAULT_CHECKS`) remain **untouched**. Missing authoritative contracts ALWAYS emit **`INDETERMINATE`**. Each MDS Tier-3 heuristic below carries its exact audited calibration status against [`src/pixelsmith/qa.py`](file:///d:/pixelsmith/src/pixelsmith/qa.py) and [`evals/mds_benchmarks/wave2/calibration_report.json`](file:///d:/pixelsmith/evals/mds_benchmarks/wave2/calibration_report.json) (zero Held-Out tuning). Tier-3 heuristics remain advisory and strictly distinct from hard Tier-1 invariants, hard Tier-2 contracts, and mandatory Tier-4 human review.

| Check | Class | Tier | Authoritative Contract / Implementation Evidence | Hard-Fail? | Zero-FP Rationale / Missing-Contract Behavior | Calibration / Human Review Status |
|---|---|---|---|---|---|---|
| **Palette bounds & ownership parity** | Authoritative invariant | **T1** | `master.palette`, `(color>=0)==(part>=0)`, zero `PART_UNKNOWN` | **Yes** | Mathematical raster invariants; never false-positive on valid data. | Authoritative T1 / No |
| **`deform-hole-created`** | Authoritative invariant | **T1** | Enclosed transparent cavity count inside `part_mask` **after** `local_deform` strictly exceeds cavity count **before** `local_deform` | **Yes** | Compares *delta* vs. Pass-1 pre-deform mask, so pre-existing intentional cavities never false-positive. | Authoritative T1 / No |
| **`material-deform-violation`** | Contract hard check | **T2** | `visual_plan.materials` hard rigid classes `{metal, stone, bone, glass}` vs. `local_deform` lacking `allow_rigid_override: true` | **Yes** | Explicit opt-out prevents false positives on stylized bends. Missing `visual_plan.json` → **`INDETERMINATE`**. | Authoritative T2 / No |
| **Joint connectivity (`4` or `8`)** | Contract hard check | **T2** | `anatomy.json` `joints[j].connectivity` (`4` or `8`) & `min_contact_edges` | **Yes** | Existing verified M1/M2 contract (`anatomy.py`). Missing `anatomy.json` → **`INDETERMINATE`**. | Authoritative T2 / Crops |
| **Attachment & pin integrity** | Contract hard check | **T2** | `anatomy.json` `pin_policy` (`whole_unit` 0px lift exclusion; `tip_contact` inside `anchor_region`) | **Yes** | Enforced by M1/M2 pin logic. Missing pin contract → **`INDETERMINATE`**. | Authoritative T2 / No |
| **Underpaint exposure & material ramps** | Contract hard check | **T2** | `layers.json` `underpaint_contracts` (`--hide-layer`), `visual_plan.materials[].palette_chars` (`material-color-violation`) | **Yes** | Deterministic set membership. Missing contract → **`INDETERMINATE`**. | Authoritative T2 / 5-panel preview |
| **Silhouette preservation** | Pre-existing T3 heuristic (+ T2 if `choreo`) | **T3** | `animlint` `silhouette-drift` + `choreo` `pose-distinctness` | No (strict opt-in) | Frozen pre-MDS defaults; never weakens `silhouette_tolerance`. | Pre-existing / **Yes (`1×`)** |
| **Detached / orphan pixels** | Pre-existing T3 heuristic | **T3** | 8-conn `part-local-orphan`, `underpaint-boundary-orphan` (honoring `intentional_1px` & `VFX_SMEAR`), `stray-fragments` | No (strict opt-in) | Pre-existing calibrated detectors (`evals/mutants_v3/`). | Pre-existing / Yes |
| **`operator-quantization-chatter`** | **MDS T3 heuristic** | **T3** | `qa.py:1138-1163`: `>= 3` consecutive alternating `±1px` spring steps (`abs(d1)==1 and d2==-d1 and d3==d1`) without driver reversal or nearby `fs.events` | No (strict opt-in) | Refined from 2-step check so damped `0→-1→0` overshoots & `hit` pulses do not FP; catches `[0,1,0,1,0]` chatter (`test_motion_wave2.py`, `0` FP on all 5 Wave 1 Dev spring runs & `cal_01..cal_09`). | **`CALIBRATED_ON_DEV_VAL`** / Yes (`1×`) |
| **`cluster-noise-regression`** | **MDS T3 heuristic** | **T3** | `qa.py:1214-1244`: delta 8-conn lone-pixel ratio vs. `f0` (`rk - r0 > 0.025 and ck - c0 >= 2`, excluding `intentional_1px` & `VFX_SMEAR`) | No (strict opt-in) | `0` clean FP on `cal_01..cal_10` & Wave 1–2 benchmarks; not swept against a dedicated noisy-cluster positive mutant set. | **`PROVISIONAL_NOT_FULLY_CALIBRATED`** / Yes (`4×/8×`) |
| **`loop-velocity-discontinuity`** | **MDS T3 heuristic** | **T3** | `qa.py:1165-1184`: continuous spring seam residual `cyclic_delta_px > 0.05` on forward cyclic specs; non-cyclic/`pingpong` emit **`INDETERMINATE`** | No (strict opt-in) | Threshold `0.05 px` not swept against an intentional seam-broken cyclic mutant set. | **`PROVISIONAL_NOT_FULLY_CALIBRATED`** / Yes (`1×` loop) |
| **`secondary-lag-absent`** | **MDS T3 heuristic** | **T3** | `qa.py:1186-1212`: requires `choreo.part_roles`, `>= 4` frames, & driver travel `>= 2.0 px` with `max(abs(q)) == 0`; else **`INDETERMINATE`** | No (strict opt-in) | Implemented as degenerate-zero-lag guard (cross-correlation `r_0`/`r_1` metric not implemented); no positive/negative recall sweep yet. | **`PROVISIONAL_NOT_FULLY_CALIBRATED`** / Yes (`0.5×`) |
| **`pingpong-spring-asymmetry` / `primary-op-overwritten-by-patch` / `shear-slope-clamped`** | **MDS T3 diagnostics** | **T3** | `qa.py:1135`, `motion_ops.py:1342,1509,1642` pass-through warnings | No (strict opt-in) | Unit-tested positively in `test_motion_ops.py`; no multi-sprite FP/FN sweep performed. | **`PROVISIONAL_NOT_FULLY_CALIBRATED`** / Yes |
| **`phase-snap-warning`** | Draft T3 heuristic | **T3** | Planned in Rev 2.1 §8 draft; **not implemented in `src/pixelsmith/qa.py`** | No | Not present in `qa.py`; pre-existing `animlint` `no-ease` & `part-pop` cover step jumps. | **`DISABLED_OR_NOT_IMPLEMENTED`** |
| **Motion readability & appeal** | Human visual judgment | **T4** | Live `1×` playback, `4×/6×` contact sheets, silhouettes, `0.5×` slow-mo (`review_pack.py`) | Never auto-certified | Always `PENDING_HUMAN_REVIEW` until owner signs hash-bound `acceptance.json`. | N/A / **Mandatory (`PENDING_HUMAN_REVIEW`)** |

---

## 9. Provenance, State Ownership & M1/M2 Integration Design

### 9.1 Strict Authority Boundaries (Eliminating Duplicated Ownership)

| Data Structure | Authoritative Responsibility | What It Does **NOT** Own |
|---|---|---|
| **`M1FrameState` / `M2FrameState`** (`anatomy.py`, `layers.py`) | Frame raster grids (`grid`, `layer_colors`), ownership (`part_grid`, `layer_parts`, `layer_segments`), M2 `CompositeStack`, `transforms`, `rigid`, and **legacy single-hop B1/B3 anatomy invariants** (`prov`/`layer_prov`, `origin_coord`/`layer_origin`). | Does **NOT** own continuous spring physics state (`MotionEvalContext` owns it!) or multi-hop cross-frame op histories. |
| **`MotionEvalContext`** (new, returned alongside `(frames, op_table)`) | Continuous per-operator RK4 trajectories `(y_k, u_k, rel_k, q_k)`, cyclic convergence logs, shear slope-clamp / pixel-clip counts, and `temporal_dag`. Serialized optionally to `trace/motion_state.json` when `--trace` is active. | Does **NOT** mutate rasters directly outside Pass 2 or store pixel provenance rasters. |
| **`PixelLineageLayer`** (`provenance.py`, `.ptrace.npz`) | **Authoritative per-pixel multi-hop provenance:** `op_id_grid`, `lineage_class` (`0..10`), Frame-0 `root_origin_xy`, `root_origin_part`, `root_origin_layer`, `hop_count`, `revealed_by_op_id`. | Does **NOT** duplicate continuous physics parameters. |
| **`BuildOpTable` / `OperationRecord`** (`provenance.py`, `op_table.json`) | **Authoritative operation instance log:** unique integer `op_id` per `(frame_id, op_ordinal)`, deterministic `stable_op_id`, optional `motion_op_id` (linking all per-frame instances back to one stable operator ID in `motion_plan.json`), compact `params`, `parent_op_ids` (upstream `op_id`s), `base_dag`, and `temporal_dag`. | Does **NOT** store dense per-pixel arrays. |

### 9.2 Exact Provenance Representation of All 6 Deformation Pixel Fates

| Pixel Fate Under Local Deformation | Single-Hop (`layer_prov` / `layer_origin`) | Multi-Hop (`PixelLineageLayer`) | `BuildOpTable` / Diagnostics |
|---|---|---|---|
| **1. Existing pixel displaced (1-to-1, e.g., `anchored_shear`)** | `PROV_DISPLACED` (`2`); `layer_origin = (src_x, src_y)` in base frame | `LINEAGE_LOCAL_DEFORM` (`10`); preserves exact Frame-0 `root_origin_xy`, `root_origin_part`, `root_origin_layer`, `hop_count`; `op_id_grid = op_id` | `op_kind="motion:anchored_shear"`, `motion_op_id`, `params`, `parent_op_ids` |
| **2. Pixel removed / clipped (bounds clip or `"under"` collision)** | Vacated cell becomes `PROV_EMPTY` (`0`), `(-1, -1)` | Vacated cell set to `LINEAGE_EMPTY` (`0`), `op_id_grid = op_id` (remembers clearing op!) | `clipped_px` / `occluded_px` count logged in `OperationRecord.params` |
| **3. Pixel duplicated (1-to-many stretch, Wave 2)** | Both destinations get `PROV_DISPLACED` (`2`) pointing to same `(src_x, src_y)` | Both get `LINEAGE_LOCAL_DEFORM` (`10`) sharing identical Frame-0 `root_origin_xy` | `duplicated_px` count logged in `OperationRecord.params` |
| **4. Multiple source pixels merged (many-to-1 squash, Wave 2)** | Destination gets `PROV_DISPLACED` (`2`) pointing to deterministic winning `(src_x, src_y)` (contour-priority / nearest-center) | Destination gets `LINEAGE_LOCAL_DEFORM` (`10`) carrying the winning source pixel's Frame-0 `root_origin_xy` | `merged_px` count logged in `OperationRecord.params` |
| **5. Pixel generated without 1-to-1 source (e.g., Pass 3 `override_patch` or VFX spawn)** | `PROV_NEWLY_PAINTED` (`3`), `(-1, -1)` | `LINEAGE_PATCH_PAINT` (`4`) or `LINEAGE_VFX_SMEAR` (`8`), `root_origin_xy = (-1, -1)` | Standard patch op record (`overrides/f4_override.patch:3`) |
| **6. Underpaint revealed by vacated upper layer** | Lower layer cell untouched (`PROV_BASE_STATIONARY`) | `compute_m2_composite_lineage()` tags `LINEAGE_UNDERPAINT_REVEAL` (`3`) with `revealed_by_op_id = upper_layer_deform_op_id` | `pixelsmith trace` reports both `underpaint/*.pgrid:0` and `motion_plan.json` clearing op! |

### 9.3 Complete Consumer Audit for Adding `LINEAGE_LOCAL_DEFORM = 10`

Adding code `10` is **NOT** automatically backward-compatible merely because `lineage_class` is `uint8`. Every verified consumer in `D:\pixelsmith` that must be explicitly updated in Wave 1:

1. [`provenance.py:24-46`](file:///d:/pixelsmith/src/pixelsmith/provenance.py#L24-L46): add `LINEAGE_LOCAL_DEFORM = 10` and `LINEAGE_NAMES[10] = "LOCAL_DEFORM"`.
2. [`provenance.py:325, 345, 388`](file:///d:/pixelsmith/src/pixelsmith/provenance.py#L325-L390) (`apply_shift`, `apply_flip_x`, `apply_move_cells`): preserve `LINEAGE_LOCAL_DEFORM` (do not downgrade or misclassify if a deformed layer is later shifted/moved!).
3. [`provenance.py:501`](file:///d:/pixelsmith/src/pixelsmith/provenance.py#L501) (`compute_m2_composite_lineage`): keep `UNDERPAINT_REVEAL` tagging strictly for `(LINEAGE_MASTER_RIGID, LINEAGE_MASTER_DISPLACED)` (and evaluate whether a lower layer that was itself deformed counts as underpaint reveal — no, only static/rigid underpaint reveals as `UNDERPAINT_REVEAL`; deformed lower layers retain `LINEAGE_LOCAL_DEFORM`).
4. [`provenance.py:660-673`](file:///d:/pixelsmith/src/pixelsmith/provenance.py#L660-L673) (`write_mc_diff_sheet`): render `LINEAGE_LOCAL_DEFORM` in a **distinct color** (e.g., soft blue `(90, 170, 255, 255)`) so reviewers immediately distinguish procedural local deformations from manual `PATCH_PAINT` (magenta) and rigid motion (dim gray)!
5. [`provenance.py:589-605, 736-840`](file:///d:/pixelsmith/src/pixelsmith/provenance.py#L589-L605) (`.ptrace.npz` loader & `query_trace`): automatically loads `uint8` `10` and maps via `LINEAGE_NAMES[10]`, plus displays `motion_op_id`/`params` in `format_trace_query()`.
6. [`qa.py:802, 911`](file:///d:/pixelsmith/src/pixelsmith/qa.py#L802-L911): include `LINEAGE_LOCAL_DEFORM` in `valid_root` ownership-swap check (`qa.py:802`) AND `has_rig_or_disp` (`qa.py:911`) so ownership swaps on deformed pixels are STILL caught!
7. [`repair.py:426-430`](file:///d:/pixelsmith/src/pixelsmith/repair.py#L426-L430): already checks `lin.root_origin_xy[py, px]` against `allowed_comp`, so preserving `root_origin_xy` on `LINEAGE_LOCAL_DEFORM` makes Level-2 downstream checks work seamlessly once `temporal_dag` edges are unioned into `compute_downstream_frames()`!
8. [`review_pack.py`](file:///d:/pixelsmith/src/pixelsmith/review_pack.py): update MC-diff legend text in HTML template to document `LOCAL_DEFORM` blue tint.

### 9.4 Distinct Parity Targets & Evidence Classification (No Overclaiming)

| Parity Dimension | Classification | Exact Scope & Acceptance Criterion |
|---|---|---|
| **1a. Live Evaluation — Integer Outputs** (RGBA, M1/M2 ownership, `.ptrace.npz` integer lineage grids, `BuildOpTable` quantized params) | `[DESIGN-REQ]` / `[ACCEPTANCE-TARGET]` | **Same-host:** identical inputs MUST produce `0px` RGBA/ownership diff and identical `.ptrace.npz` integer arrays across repeated runs. **Cross-platform:** integer RGBA/ownership parity is a **future acceptance target** (hysteresis $h=0.25\text{ px}$ absorbs sub-ULP `libm` differences away from exact thresholds), NOT yet proved across OSes. |
| **1b. Live Evaluation — Floating-Point Trace** (`MotionEvalContext` / `trace/motion_state.json`) | `[DESIGN-REQ]` / `[ACCEPTANCE-TARGET]` | **Same-host:** deterministic IEEE-754 `float64` repeatability. **Cross-platform bit-identical floating-point output is explicitly NOT claimed** (`math.exp` calls platform C `libm`, which may vary by `1–2 ULP` across OSes/architectures); cross-platform trace parity is specified as numeric tolerance `<= 1e-12 px` unless later verified bit-exact on a cross-OS CI matrix. |
| **2. Baked `.patch` Pixel Parity** (`pixelsmith motion bake`) | `[VERIFIED-TEST]` | Verified by `tests/test_motion_cli.py::test_motion_bake_four_parity_checks_and_cli`: (a) `0px` composite RGBA diff vs. live evaluation on every frame; (b) `0px` per-layer RGBA diff on every M2 layer; (c) `0px` `layer_parts` and `layer_segments` ownership diff on every frame; and (d) exact preservation of `spec.json` timing (`duration_ms`, `events`, `loop`, `direction`) plus clean `--hide-layer` replay. |
| **3. Baked `.patch` Provenance Parity** (`pixelsmith motion bake`) | `[DESIGN-REQ]` (**Explicitly Lossy for Non-Rigid Warps**) | Rigid shifts bake to `move_part`/`move_segment` (preserving `LINEAGE_MASTER_DISPLACED`), **but** non-rigid `anchored_shear`/`squash_stretch` bake to `fill`+`at` pixel blocks whose lineage becomes `LINEAGE_PATCH_PAINT` (`root_origin_xy=(-1,-1)`). `motion bake` MUST emit an explicit one-way provenance-loss warning and remain strictly opt-in. |

---

## 10. Reference Intelligence Design (Hybrid Reusable Service)

Retained cleanly from Rev 2: extend [`src/pixelsmith/ref_intel.py`](file:///d:/pixelsmith/src/pixelsmith/ref_intel.py) with `build_reference_brief()` returning a 4-level epistemic `ReferenceBrief`:
- **L1 (`documented_rules`):** Rules cited directly by file + section from `visual-index.md` §Category learning rules, `visual-discipline.md`, `animation-principles.md`, `palette-and-shading.md`.
- **L2 (`curated_observations`):** Populated **ONLY** from owner-curated `VR-NNN` rows in `visual-index.md` `## Catalog` (`<= 3` per task) with `inspected: true` after actual visual inspection; never inferred from filenames alone.
- **L3 (`motion_hypotheses`):** AI-generated parameter choices explicitly marked `review_required: true`.
- **L4 (`approved_precedents`):** Owner-curated `VR-NNN` entries or signed `acceptance.json` records.
- **Degraded Mode (Current `INDEX_EMPTY` Repo State):** Never scans the 102 unindexed files in `references/visual/`; sets `index_status: "INDEX_EMPTY"`, `curated_observations: []`, uses L1 documented rules + `visual_plan.json` + `anatomy.json`, and marks `reference-image-alignment` checks **`INDETERMINATE`**.

---

## 11. Existing Preset & Choreography V1 Integration (`[VERIFIED-TEST]` / As-Built)

Implemented and reconciled with §5.2:
- All 7 existing presets in [`templates.py`](file:///d:/pixelsmith/src/pixelsmith/templates.py) (`idle`, `walk`, `run`, `attack`, `hurt`, `death`, `custom`) remain **unchanged by default** (`scaffold()` untouched; `[VERIFIED-TEST]`: zero regressions on existing template/eval tests, all 7 profiles tested in `tests/test_motion_cli.py`).
- Frozen [`choreo.py`](file:///d:/pixelsmith/src/pixelsmith/choreo.py) (`pixelsmith-choreography/1`) was **never modified** (`[VERIFIED-REPO]`).
- Opaque `--detail-level` remains **rejected** in favor of explicit composable motion layers (`primary`, `secondary_follow_through`, `micro_detail`, `environment_field`). Implemented CLI entry point is `pixelsmith motion init SPEC [--preset <name>] [-o/--out <path>] [--attach] [--workspace-root <dir>] [--json]`, which populates `motion_layers` from `MOTION_LAYER_PROFILES[preset]` into editable `motion_plan.json` (note: a standalone `--motion-layers` CLI flag was not implemented; `motion_layers` is authored/edited directly in `motion_plan.json`).
- **Reconciled Precedence (delegates directly to §5.2 Execution Precedence Matrix):**
  - *Authoring time:* Preset profiles (`MOTION_LAYER_PROFILES`) populate `motion_plan.json` only during `motion init`; explicit user tracks in `motion_plan.json` supersede init defaults.
  - *Runtime (`resolve_frames()`):* Executes strictly in **§5.2** order (Pass 1a primary procedural → Pass 1b discrete `fs.patch` → Pass 2a secondary springs/fields → Pass 2b local deformation → Pass 2c material appearance shifts → Pass 3 isolated `fs.override_patch`).
  - *Contract authority:* Hard T1 invariants and T2 `visual_plan`/`anatomy`/`layers`/`choreography` contracts validate inputs and final outputs regardless of authoring source.

---

## 12. Implementation History (Waves 0–3 Completed)

Wave 0 was slimmed to the minimum prerequisite for the Wave 1 vertical slice; provenance and `repair.py` extensions landed alongside Wave 1, and optional out-of-scope expansions (`MB-04` Liquid/VFX, `player_rigged_caped`, Reference Library curation) remained explicitly deferred.

### Wave 0 — Minimal Vertical-Slice Foundations (`COMPLETED`)
- **Objective:** Establish the minimal closed `pixelsmith-motion-plan/1` schema, separate `MotionEvalContext`, `ReferenceBrief` L1/L2 contract, and archived untouched baselines for `MB-01` & `MB-02`.
- **Delivered Scope & Locations:**
  - `src/pixelsmith/motion_plan.py`: `MOTION_PLAN_SCHEMA = "pixelsmith-motion-plan/1"`, `MotionPlanError`, closed-key validation, rigid-material veto checks, cyclic/one-shot event recurrence enforcement, `pingpong_event_mode`, and `MotionEvalContext`.
  - `src/pixelsmith/ref_intel.py`: `build_reference_brief()` honoring `INDEX_EMPTY` safely.
  - `evals/mds_benchmarks/baselines/`: archived untouched baselines (`mb01_idle_breathe`, `mb02_sword_slash`).
- **Verification Evidence:** `tests/test_motion_plan.py` (`7 passed`) including positive/negative schema, rigid veto, recurrence, `INDEX_EMPTY`, and populated catalog tests.

### Wave 1 — Scarf-Based Character Vertical Slice + Provenance + Adversarial Geometry & Safety QA (`COMPLETED`)
- **Objective:** Implement and empirically evaluate Option C + displacement-space RK4 `spring_follow` + 1D `anchored_shear` + `override_patch` on `examples/player_rigged/` with full `LINEAGE_LOCAL_DEFORM = 10` provenance and adversarial geometry verification.
- **Delivered Scope & Locations:**
  - `src/pixelsmith/motion_ops.py`: 3-tier redraw-safe `extract_driver_trajectory()`, `cycle_driver`, displacement-space RK4 `spring_follow`, 1D `anchored_shear`, and deterministic `validate_post_transform_mask()`.
  - `src/pixelsmith/anim.py` & `src/pixelsmith/layers.py`: opt-in Pass 1/2/3 `resolve_frames()` hook (`motion_plan` + `override_patch`) and `--hide-layer` replay in `verify_isolated_layer_replay()`.
  - `src/pixelsmith/provenance.py`, `qa.py`, `repair.py`, `review_pack.py`: `LINEAGE_LOCAL_DEFORM = 10` across all 8 consumers, `apply_warp_cells()`, `temporal_dag` propagation, blue MC-diff tint, `motion_state.json`, ReviewPack hashes, and Wave 1 QA checks.
- **Verification Evidence:**
  - `tests/test_motion_ops.py` (`9 passed`): 5 damping regimes, RK4 subdivision/substep invariance, mid-frame event split, `1×` vs. `2×` two-cadence parity (`T_loop=309ms`), periodic wrap tails, negative convergence/recurrence tests, all 7 adversarial geometry cases, all 8 lineage consumers, `repair_scope` isolation/`temporal_dag`, and `--hide-layer` clean replay.
  - `evals/mds_benchmarks/wave1/outputs/wave1_summary.json`: `MB-01` 4-stage ablation (`mb01_s1_baseline`..`mb01_s4_spring_shear` — hip gap resolved on primary breath settle), `MB-02` (`mb02_sword_slash_mds`), and `1×` vs. `2×` cadence (`cadence_shared_px_diffs = [0, 0, 0, 0, 0, 0]`); all `T1=PASS` and inspected visually at `1×` & `4×` (Tier 4 remains `PENDING_HUMAN_REVIEW`).

### Wave 2 — Shared Fields, Organic/Elastic Deformation & Palette-Locked Micro-Motion (`COMPLETED`)
- **Objective:** Add `motion_field` (`wind`, `gravity`, `impulse`, `water_current`), contour-aware `squash_stretch`, `wave_ripple`, and ramp-locked `micro_motion` (`cluster_shift`, `ramp_shimmer`, `micro_beat`), calibrated strictly on Dev/Val corpora (`ZERO` Held-Out access).
- **Delivered Scope & Locations:**
  - `src/pixelsmith/motion_ops.py`: Wave 2 operators across M2, M1, and Flat modes.
  - `src/pixelsmith/qa.py`: calibrated `operator-quantization-chatter` (`_evaluate_motion_qa()`).
  - `evals/mds_benchmarks/wave2/`: `MB-03a` (`tree_enemy_bench/`), `MB-03b` (`slime_bench/`), `calibration_report.json`.
- **Deferred in Wave 2:** `MB-04` Liquid/VFX (no existing baseline; remains deferred).
- **Verification Evidence:**
  - `tests/test_motion_wave2.py` (`5 passed`): all 4 field kinds, `squash_stretch`, M2+Flat `wave_ripple`, all 3 `micro_motion` modes (palette-locked & interior-only), and calibrated chatter/clean calibration checks.
  - `evals/mds_benchmarks/wave2/calibration_report.json`: Dev calibration on `cal_01..cal_10` (`clean_lint_fp = 0`, `clean_mds_fp = 0`, `defect_recall = 5/5`); Wave 1 chatter checks `[]`; `MB-03a` (`mb03a_s1_rigid`, `mb03a_s2_wind_mds`) & `MB-03b` (`mb03b_s1_baseline`, `mb03b_s2_elastic_mds`) all `T1=PASS` and visually verified at `1×`/`4×`/`6×`.

### Wave 3 — Preset Integration, `motion bake`, CLI/Docs & Held-Out Verification (`COMPLETED`)
- **Objective:** Connect all 7 presets via composable motion layer profiles, add `pixelsmith motion init|check|bake`, document in `skills/pixelsmith/references/motion-operators.md`, package runtime modules, and execute single-pass Held-Out verification with zero tuning.
- **Delivered Scope & Locations:**
  - `src/pixelsmith/templates.py`, `profiles.py`, `cli.py`, `scripts/build_release.py`: `MOTION_LAYER_PROFILES` & `init_motion_plan_for_spec()`, `has_motion_plan`, `pixelsmith motion init|check|bake`, `CORE_RUNTIME_MODULES` packaging additions (`pixelsmith.motion_ops`, `pixelsmith.motion_plan`).
  - `skills/pixelsmith/references/motion-operators.md` & `skills/pixelsmith/SKILL.md` (`80` lines <= `110`).
- **Deferred in Wave 3:** Optional `player_rigged_caped` rig and Reference Library `visual-index.md` curation.
- **Verification Evidence:**
  - `tests/test_motion_cli.py` (`3 passed`): all 7 presets, CLI `init|check|bake`, and all 4 §9.4 bake parity checks (`0px` composite & per-layer RGBA, `0px` part/segment ownership, exact timing/events, clean `--hide-layer` replay + lossy provenance warning).
  - `tests/test_release_packaging.py` (`7 passed`) & `tests/test_prompts.py` (`55 passed`, `1` pre-existing failure on 102 unindexed `references/visual/` files).
  - `evals/mds_benchmarks/wave3_held_out/held_out_report.json`: single-pass zero-tuning Held-Out run across `B17`, `B23`, `B05`, `mage_32`, `fencer_32` (`t1_failures = []`, `t2_failures = []`, exit code `0` across all 5 cases).

---

## 13. Benchmark & Product Acceptance Strategy

### 13.1 Staged Ablation & Frozen Split Matrix (Zero Held-Out Leakage)

| Split | Case | Asset (`[VERIFIED-REPO]`) | Baseline / Ablation Ladder (`[ACCEPTANCE-TARGET]`) |
|---|---|---|---|
| **Dev** | **`MB-01`** | `examples/player_rigged/` (64×64 M2) | **4-Stage Ablation:** (1) Untouched original `idle_breathe` → (2) Primary `cycle_driver` only → (3) Primary + `spring_follow` (rigid scarf lag) → (4) Primary + `spring_follow` + `anchored_shear` (`axis="y"`, `anchor_lock_cols=3` locking `x=19..21`). |
| **Dev** | **`MB-02`** | `examples/player_rigged/` (64×64 M2, real `scarf`) | Untouched `sword_slash` baseline vs. preserved discrete blade poses + `hit`-wake `spring_follow` + vertical `anchored_shear` on `scarf` (`anchor_lock_cols=3`) + Pass 3 `override_patch` test. *(Optional `player_rigged_caped` separate from Wave 1 gate!)* |
| **Dev** | **`MB-03b`** | `examples/slime/` (16×16 Flat) | Untouched `anims/idle` (6f) vs. contour-aware `squash_stretch` + eye lead (Wave 2). |
| **Val** | **`MB-03a`** | `examples/tree_enemy_remediated/` (128×128 M2) | **Fair Ablation Baseline:** (1) M2 rigid-only canopy/vines settle (same remediated rig!) vs. (2) M2 shared `wind` + `wave_ripple` on `hanging_vines` + interior `cluster_shift` on `canopy`, plus informational side-by-side note against original flat `examples/tree_enemy/anims/idle` (never claiming an animation-quality win against a static PNG!). |
| **Val** | **`MB-04`** *(Deferred)* | *No existing repo asset* | Out of MDS Rev 2.1 implementation scope until clean 32×32 Liquid + VFX baseline animations are authored and frozen. |
| **Held-Out (FROZEN)** | **`MB-HO`** | `pilot_12/{B05,B17,B23}`, `anatomy_held_out/*`, `evals/corpus/masters/{beetle_24,fencer_32,lantern_16,mage_32}.pgrid` | **Strictly frozen — ZERO tuning ever.** Single-pass Wave 3 generalization run only; calibration uses ONLY `evals/corpus/calibration/` (`slime_16`, `sym_16`, `knight_32`). |

### 13.2 Visual Inspection & Rejection Protocol
All 11 evaluation axes (Naturalness, Readability, Primary-Secondary Coherence, Material Response, Silhouette/Cluster Quality, Temporal Continuity, Loop Quality, Pixel Cleanliness, Reproducibility, Editability, Reference-Guided Quality) are reported separately. Automated metrics **never** override visual rejection: any animation showing 1× boiling/chatter, pinched 1px shear breaks, worse 1× silhouette readability, or unconvincing ablation gain over Stage 1/2/3 is **rejected** even if T1–T3 pass.

---

## 14. Multi-Perspective Self-Review (As-Built Evidence & Remaining Limitations)

| Perspective | Implemented Choice | Original Assumption | Actual Implementation Evidence & Observed Results | Remaining Limitations / Future Invalidation Conditions |
|---|---|---|---|---|
| **Animation / Art Direction** | Hybrid discrete key poses (`fs.patch`) + procedural secondary shear/spring/squash (`Pass 2`). | 1D scanline shear / squash reads cleanly at `1×` without degrading silhouettes. | `MB-01` 4-stage ablation, `MB-02` `sword_slash`, `MB-03a` `tree_enemy`, & `MB-03b` `slime` built & inspected at `1×`/`4×`/`6×`: catching an initial hip gap on `MB-01` upward primary shift (fixed via downward breath settle) & vine breaks on high-amplitude wave (`MB-03a`), yielding clean `T1=PASS` outputs. | Cannot auto-rotate limbs/weapons without discrete poses; **Tier-4 owner visual review remains `PENDING_HUMAN_REVIEW`** and would reject any stage if human inspection prefers Stage 3/baseline at `1×`. |
| **Motion Engineering** | Displacement-space RK4 ODE with $(\zeta_{\text{rel}}, \zeta_{\text{drag}})$ + mid-frame event splits + periodic wrap tails + `MotionEvalContext` + fixed-lattice hysteresis ($\Delta t_q=5\text{ ms}, h=0.25$). | Fixed-lattice hysteresis preserves keyframe stability without introducing inter-frame visual chatter. | Wave 1 `1×` (6f) vs. `2×` (12f) two-cadence run achieved **`cadence_shared_px_diffs = [0, 0, 0, 0, 0, 0]`** (`wave1_summary.json`) and `0` chatter warnings (`wave1_dev_chatter_checks: []`); RK4 subdivision/substep/cyclic/pingpong tests pass (`test_motion_ops.py`). | `0px` shared-timestamp parity is verified on tested `MB-01` & unit-test trajectories; trajectories skimming threshold tangencies within `~1e-7 px` or unseen extreme retiming cadences remain `[PROVISIONAL]` assumptions. |
| **Pixel-Art Geometry** | 1D axis-aligned `anchored_shear` (`x`/`y`, `anchor_lock_lines`), slope clamp `\|Δs\|<=1`, & **deterministic post-transform mask validation**. | Post-transform mask & color checks catch every real connectivity/cavity/orphan defect without brittle static width heuristics. | All 7 adversarial geometry tests pass (`test_motion_ops.py`), including 2px diagonal `cc4: 1→3` break & `scarf` `q=-2` color-orphan catch; on `MB-03a`, high-amplitude vine ripple immediately triggered `deform-hole-created` + `deform-connectivity-broken`, confirming runtime enforcement before parameter adjustment. | Thin diagonal shapes or tight shading clusters can still trip post-transform checks at high displacement (`\|q\|>=2`), requiring smaller `max_disp_px` or Pass 3 `override_patch`; cross-sprite failure rate on unseen assets could exceed acceptable bounds. |
| **Provenance & Data Integrity** | `LINEAGE_LOCAL_DEFORM = 10` across all 8 consumers + `MotionEvalContext` + one-way lossy `motion bake`. | One additional lineage class captures local deformations cleanly without breaking existing fault detectors or repair isolation. | All 8 consumers (`provenance.py`, `qa.py`, `repair.py`, `review_pack.py`), `temporal_dag` propagation, `override_patch` `isolated_only`, `--hide-layer` replay, `evals/mutants_v3/`, and all 4 §9.4 bake parity checks (`0px` RGBA & ownership) pass in `test_motion_ops.py` & `test_motion_cli.py`. | `motion bake` remains intentionally provenance-lossy (`LINEAGE_PATCH_PAINT`) for non-rigid warps; cross-OS float64 trace identity within `<= 1e-12 px` is `[ACCEPTANCE-TARGET]` (verified on Windows host only). |
| **AI Authoring** | Explicit `motion_plan.json`, `MOTION_LAYER_PROFILES` (`motion init`), 4-level `ReferenceBrief`, 3-tier redraw-safe trajectory extraction. | Presets + trajectory extraction handle M2, M1, & Flat rigs cleanly while respecting rigid vetoes & `INDEX_EMPTY`. | All 7 presets (`test_motion_cli.py`), `build_reference_brief()` (`test_motion_plan.py`), `extract_driver_trajectory()` tiers (`test_motion_ops.py`), and single-pass `motion init` across `B17` (M2), `B23` (M1), `B05`, `mage_32`, & `fencer_32` (`held_out_report.json`) ran cleanly with `exit_code=0`. | Automatic `motion init` falls back to safe no-op/mild `squash_stretch` when no soft cloth/foliage hint exists; subtle creative motion still benefits from explicit authoring in `motion_plan.json`. |
| **QA & Benchmark** | 4-tier QA (`_evaluate_motion_qa()`), Dev/Val calibration (`cal_01..cal_10`), single-pass frozen Held-Out evaluation. | Ablations & calibration isolate T3 false positives without leaking Held-Out data. | `cal_01..cal_10` achieved `clean_lint_fp = 0`, `clean_mds_fp = 0`, `defect_recall = 5/5`; single-pass Held-Out (`5` cases) recorded `t1_failures = []`, `t2_failures = []` with zero tuning. | Only `operator-quantization-chatter` is `CALIBRATED_ON_DEV_VAL`; `cluster-noise-regression`, `loop-velocity-discontinuity`, & `secondary-lag-absent` remain `PROVISIONAL_NOT_FULLY_CALIBRATED`, and `phase-snap-warning` is `DISABLED_OR_NOT_IMPLEMENTED`. |
| **Product Workflow & Maintainability** | Opt-in `resolve_frames()` 3-pass pipeline + `pixelsmith motion init\|check\|bake`. | Existing CLI, choreography, M1/M2 rigs remain intact without noticeable build regression. | `choreo.py` untouched; all `371` pre-MDS passing tests remain passing (`test_prompts.py`, `test_release_packaging.py`, `test_evals.py` save 3 confirmed pre-existing failures); 128×128 5-layer `MB-03a` exported quickly in benchmark run. | Additional `1×`/`2×` cadences & `128×128` multi-op rigs remain fast on Windows; cross-OS wheel/build timing matrix not yet run in CI. |

---

## 15. Owner Decisions & Authorization Status

### Authorized & Executed (Full MDS Waves 0–3 Implementation)
- **Full Waves 0–3 Authorization (Supersedes initial Wave 0/1-only `OD-1` gate):** Owner authorized autonomous end-to-end execution of Option C across Waves 0, 1, 2, and 3 without intermediate stops. All four waves are implemented and verified.
- **`OD-2` — Provenance & Bake Contract (Executed):** Implemented `LINEAGE_LOCAL_DEFORM = 10` across all 8 audited consumers (§9.3), isolated physics state in `MotionEvalContext`, and delivered `pixelsmith motion bake` with verified `0px` RGBA/ownership parity and mandatory lossy-provenance warnings.

### Explicitly Deferred / Excluded Scope
- **`OD-3` / `MB-04` Liquid/VFX:** Remains **Deferred** (no clean baseline animations exist in `examples/` or `evals/`).
- **`OD-4` / Optional `player_rigged_caped` (`long_hair` + `cape`):** Remains **Deferred** / optional.
- **`OD-05` / Reference Library Visual Curation:** Curating `VR-NNN` rows in `visual-index.md` for the 102 local files under `skills/pixelsmith/references/visual/` remains **Deferred** (`IMAGE_CURATION_PENDING`).
- **Auto-rotation & Formal C2 work:** Remains **Deferred** and separate from MDS closure.

---

## 16. Implementation Closure & Readiness Statement

> **Epistemic Boundary:** Automated unit tests, numerical verification, provenance contracts, calibration metrics, and Held-Out checks establish **technical correctness**. **Tier-4 artistic visual acceptance remains `PENDING_HUMAN_REVIEW` until signed off by the owner.**

1. **Delivered Waves 0–3:** Full implementation across `motion_plan.py`, `motion_ops.py`, `anim.py`, `provenance.py`, `qa.py`, `repair.py`, `review_pack.py`, `layers.py`, `ref_intel.py`, `templates.py`, `profiles.py`, `cli.py`, `scripts/build_release.py`, `skills/pixelsmith/references/motion-operators.md`, and `skills/pixelsmith/SKILL.md`.
2. **Verified Technical Behavior:** Rest-pose displacement-space RK4 ODE with $(\zeta_{\text{rel}}, \zeta_{\text{drag}})$, mid-frame event splits, periodic wrap tails, fixed-lattice quantization ($\Delta t_q = 5\text{ ms}$), deterministic post-transform mask validation, `LINEAGE_LOCAL_DEFORM = 10` multi-hop lineage, `temporal_dag` repair isolation, `--hide-layer` replay, and 4-check `motion bake` parity.
3. **Test Verification Results:** All `24/24` new MDS tests pass across `tests/test_motion_plan.py` (7), `tests/test_motion_ops.py` (9), `tests/test_motion_wave2.py` (5), and `tests/test_motion_cli.py` (3); `tests/test_release_packaging.py` passes (7/7); `tests/test_prompts.py` passes all 55 prompt/doc/command checks with `1` confirmed pre-existing failure (`test_visual_reference_and_discipline_integrity`). Full `pytest -q` reports `395 passed, 2 skipped, 3 failed` (`+24` new passing MDS tests over the pre-MDS `371 passed, 2 skipped, 3 failed` baseline in [`evals/mds_benchmarks/remediation/pre_mds_baseline_pytest.log`](file:///d:/pixelsmith/evals/mds_benchmarks/remediation/pre_mds_baseline_pytest.log), with zero newly introduced failures).
4. **Benchmark & Calibration Evidence:** Wave 1 (`MB-01` 4-stage ablation, `MB-02`, and `1×` vs. `2×` cadence with `cadence_shared_px_diffs = [0, 0, 0, 0, 0, 0]`) and Wave 2 (`MB-03a` `tree_enemy_remediated` and `MB-03b` `slime`, all `T1=PASS`) are exported and visually verified at `1×` and `4×`/`6×`; Dev calibration on `evals/corpus/calibration/cal_01..cal_10` records `clean_lint_fp = 0`, `clean_mds_fp = 0`, and `defect_recall = 5/5`.
5. **Single-Pass Held-Out Results:** Evaluated `B17` (M2), `B23` (M1), `B05` (Flat), `mage_32` (Flat), and `fencer_32` (Flat) under `evals/mds_benchmarks/wave3_held_out/` with zero tuning: `t1_failures = []`, `t2_failures = []`, exit code `0` across all 5 cases.
6. **Confirmed Pre-Existing Repository Baseline Issues:** All 3 failures in the full suite (`test_m1a_anatomy_corpora_freeze_manifest_and_baseline`, `test_m1c_held_out_one_shot_and_tree_enemy_rig`, `test_visual_reference_and_discipline_integrity`) are **confirmed pre-existing** in portable archived baseline logs ([`pre_master_plan_baseline_pytest.log`](file:///d:/pixelsmith/evals/mds_benchmarks/remediation/pre_master_plan_baseline_pytest.log) and [`pre_mds_baseline_pytest.log`](file:///d:/pixelsmith/evals/mds_benchmarks/remediation/pre_mds_baseline_pytest.log)), unrelated to MDS.
7. **Unverified Issues:** None identified (`0` `UNVERIFIED` failures).
8. **Deferred Scope:** `MB-04` Liquid/VFX, optional `player_rigged_caped`, `visual-index.md` visual curation, auto-rotation, and separate formal C2 work.
9. **Remaining Owner Responsibilities:** Perform human Tier-4 visual sign-off on Review Packs / native `1×` strips, and optionally resolve the two pre-existing repository-state issues (`examples/tree_enemy/master_x4.png` git tracking status and `skills/pixelsmith/references/visual/` curation).

---

## Rev 2.1 Change Log

- **Rev 2.1 Architecture & Model-Semantics Corrections (Design Foundations Retrained/Preserved):** Selected **Option A (Rest-Pose Displacement-Space)** spring coordinate semantics preserving non-zero socket-to-tip rest offset $r_0$ without altering ODE math; clarified two-parameter physical damping ($\zeta_{\text{rel}}$ relative structural damping vs. $\zeta_{\text{drag}}$ world-space aerodynamic drag) with 5-case comparative evaluation; adopted **Option B ($\Delta t_q = 5\text{ ms}$ fixed-timestep hysteresis)**; defined explicit cyclic vs. one-shot event semantics (`oneshot-event-in-cyclic-spec` rejection & periodic wrap-tail decay); replaced static `>= 2px` neck-width connectivity assumptions with **deterministic post-transform mask validation** (disproved via 2px diagonal stair-step `cc4: 1→3` counterexample); upgraded Appendix A to a standalone executable reference; documented exact `player_rigged` `scarf` geometry (Appendix B) & `LINEAGE_LOCAL_DEFORM` consumer audit (§9.3); reconciled Pass 1–3 execution precedence (§5.2) & `evals/corpus/masters/` splits.
- **As-Built Closure Separation (Post-Waves 0–3 Implementation & Remediation):**
  1. **Final Architectural Decisions (Implemented Waves 0–3):** **Option C** (hybrid opt-in Pass 1–3 pipeline inside `resolve_frames()`, separate `MotionEvalContext`, `LINEAGE_LOCAL_DEFORM = 10`, one-way provenance-lossy `pixelsmith motion bake`, frozen Choreography V1 & untouched default presets) authorized and implemented end-to-end.
  2. **Empirically Verified Engineering Behavior:** All `24/24` MDS tests (`tests/test_motion_{plan,ops,wave2,cli}.py`), all 4 §9.4 bake parity checks, Wave 1 two-cadence parity on `MB-01` (`cadence_shared_px_diffs = [0, 0, 0, 0, 0, 0]`), `MB-02`, `MB-03a`/`MB-03b`, calibrated `operator-quantization-chatter` (`clean_lint_fp = 0`, `clean_mds_fp = 0`, `defect_recall = 5/5`), single-pass Held-Out (`0` T1/T2 failures), and `test_release_packaging.py` (7/7) verified.
  3. **Remaining Provisional Heuristic & Generalization Assumptions:** `cluster-noise-regression`, `loop-velocity-discontinuity`, `secondary-lag-absent`, and pass-through warning thresholds remain `PROVISIONAL_NOT_FULLY_CALIBRATED`; `phase-snap-warning` is `DISABLED_OR_NOT_IMPLEMENTED`; cross-OS float trace tolerance (`<= 1e-12 px`) & fixed-lattice hysteresis generalization across arbitrary unseen retiming cadences remain engineering assumptions (`[PROVISIONAL]` / `[ACCEPTANCE-TARGET]`).
  4. **Deferred Product Scope:** `MB-04` Liquid/VFX, optional `player_rigged_caped`, `visual-index.md` visual curation (`102` unindexed files), auto-rotation, and separate formal C2 work remain out of scope / deferred.
  5. **Tier-4 Owner Acceptance Status:** Automated technical checks do not self-certify artistic appeal; Tier 4 remains **`PENDING_HUMAN_REVIEW`** pending owner visual review.

---

## Appendix — Reproducible Calculations & Provenance Mappings

### Appendix A: Fully Reproducible Reference RK4 Spring Solver & Verified Numerical Tables (`[REPRODUCED-CALC]`)

#### A.1 Complete Self-Contained Reference Implementation (Displacement-Space + Fixed-Lattice Hysteresis + Mid-Frame Events + Periodic-Event Cyclic Wrap)

```python
import math

def r_half_away(v: float) -> int:
    return int(math.floor(v + 0.5)) if v >= 0 else -int(math.floor(-v + 0.5))

def quantize_hyst(x: float, q_prev: int, h: float = 0.25) -> int:
    return q_prev if abs(x - q_prev) < 0.5 + h else r_half_away(x)

def _integrate_segment_rk4(y, u, q, t_start, t_end, p0, p1, omega0, zeta_rel, zeta_drag,
                           gain, max_disp, h, events, dt_max=0.005, dt_q=0.005):
    """Integrate rest-pose displacement-space ODE on [t_start, t_end]:
      y'' = -w0^2*(y - p) - 2*z_rel*w0*(u - p') - 2*z_drag*w0*u + a_field(t)
    where p(t), y(t) are displacements relative to rest pose (rest offset r0 preserved when y - p == 0).
    Inserts exact split knots at interior event timestamps AND uniform quantization lattice ticks m * dt_q."""
    dt_frame = t_end - t_start
    if dt_frame <= 0.0:
        return y, u, q
    vp = (p1 - p0) / dt_frame
    splits = [t_start, t_end]
    for (te, _, _) in events:
        if t_start + 1e-12 < te < t_end - 1e-12:
            splits.append(te)
    if dt_q is not None and dt_q > 0.0:
        m_first = int(math.floor((t_start + 1e-12) / dt_q)) + 1
        m_last = int(math.floor((t_end + 1e-12) / dt_q))
        for m in range(m_first, m_last + 1):
            tq = m * dt_q
            if t_start + 1e-12 < tq < t_end - 1e-12:
                splits.append(tq)
    splits = sorted(set(round(s, 12) for s in splits))
    for sa, sb in zip(splits, splits[1:]):
        seg_dt = sb - sa
        n_sub = max(1, int(math.ceil(round(seg_dt / dt_max, 9))))
        dt = seg_dt / n_sub
        active_ev = [(te, amp, tau) for (te, amp, tau) in events if sa + 1e-12 >= te]
        for s in range(n_sub):
            ts = sa + s * dt
            def deriv(t, yy, uu):
                pa = p0 + vp * (t - t_start)
                af = sum(amp * math.exp(-max(0.0, t - te) / tau) for (te, amp, tau) in active_ev)
                acc = (-(omega0 ** 2) * (yy - pa)
                       - 2.0 * zeta_rel * omega0 * (uu - vp)
                       - 2.0 * zeta_drag * omega0 * uu
                       + af)
                return uu, acc
            k1y, k1u = deriv(ts, y, u)
            k2y, k2u = deriv(ts + 0.5 * dt, y + 0.5 * dt * k1y, u + 0.5 * dt * k1u)
            k3y, k3u = deriv(ts + 0.5 * dt, y + 0.5 * dt * k2y, u + 0.5 * dt * k2u)
            k4y, k4u = deriv(ts + dt, y + dt * k3y, u + dt * k3u)
            y += (dt / 6.0) * (k1y + 2.0 * k2y + 2.0 * k3y + k4y)
            u += (dt / 6.0) * (k1u + 2.0 * k2u + 2.0 * k3u + k4u)
        if dt_q is not None and dt_q > 0.0:
            m_near = round(sb / dt_q)
            if abs(sb - m_near * dt_q) <= 1e-9:
                pa_sb = p0 + vp * (sb - t_start)
                rel_sb = max(-float(max_disp), min(float(max_disp), gain * (y - pa_sb)))
                q = quantize_hyst(rel_sb, q, h=h)
    return y, u, q

def solve_spring_oneshot_rk4(p_knots, durs_ms, omega0, zeta_rel, zeta_drag, gain, max_disp,
                             h=0.25, events=None, dt_max=0.005, dt_q=0.005, y0=None, u0=0.0):
    """One-shot rest-pose displacement-space solver (accepts recurrence='one_shot' events only)."""
    events = events or []
    t_frames = [0.0]
    for d in durs_ms[:-1]:
        t_frames.append(t_frames[-1] + d / 1000.0)
    y = float(p_knots[0]) if y0 is None else float(y0)
    u = float(u0)
    rel0 = max(-float(max_disp), min(float(max_disp), gain * (y - p_knots[0])))
    q = r_half_away(rel0)
    out = [(0, 0.0, float(p_knots[0]), y, u, rel0, q)]
    for k in range(len(p_knots) - 1):
        y, u, q = _integrate_segment_rk4(
            y, u, q, t_frames[k], t_frames[k + 1], float(p_knots[k]), float(p_knots[k + 1]),
            omega0, zeta_rel, zeta_drag, gain, max_disp, h, events, dt_max=dt_max, dt_q=dt_q
        )
        rel = max(-float(max_disp), min(float(max_disp), gain * (y - p_knots[k + 1])))
        if dt_q is None:
            q = quantize_hyst(rel, q, h=h)
        out.append((k + 1, t_frames[k + 1], float(p_knots[k + 1]), y, u, rel, q))
    return out

def solve_spring_cyclic_rk4(p_knots, durs_ms, omega0, zeta_rel, zeta_drag, gain, max_disp,
                            h=0.25, periodic_events=None, dt_max=0.005, dt_q=0.005,
                            eps_conv=1e-3, p_max=20):
    """Forward cyclic wrap f_{N-1} -> f_0 over durs_ms[N-1] (only periodic_events in [0, T_loop) allowed;
    one-shot events are rejected upstream by schema validation as 'oneshot-event-in-cyclic-spec').
    Carries decaying periodic-event tails continuously across period wraps and checks continuous + quantized + wrap stability."""
    periodic_events = periodic_events or []
    n = len(p_knots)
    t_loop = sum(durs_ms) / 1000.0
    y, u = float(p_knots[0]), 0.0
    q = r_half_away(0.0)
    prev_qs, delta, cur_qs = None, float("inf"), []
    for period in range(1, p_max + 1):
        y_start, u_start, q_start = y, u, q
        t_cur, rows = 0.0, []
        period_ev = []
        for (te, amp, tau) in periodic_events:
            period_ev.append((te, amp, tau))
            for p_back in range(1, period):
                if (p_back * t_loop) / tau > 28.0:  # exp(-28) < 1e-12
                    break
                period_ev.append((te - p_back * t_loop, amp, tau))
        for k in range(n):
            rel = max(-float(max_disp), min(float(max_disp), gain * (y - p_knots[k])))
            if dt_q is None and (period > 1 or k > 0):
                q = quantize_hyst(rel, q, h=h)
            rows.append((k, t_cur, float(p_knots[k]), y, u, rel, q))
            t_next = t_cur + durs_ms[k] / 1000.0
            y, u, q = _integrate_segment_rk4(
                y, u, q, t_cur, t_next, float(p_knots[k]), float(p_knots[(k + 1) % n]),
                omega0, zeta_rel, zeta_drag, gain, max_disp, h, period_ev, dt_max=dt_max, dt_q=dt_q
            )
            t_cur = t_next
        delta = max(abs(y - y_start), abs(u - u_start) / omega0)
        cur_qs = [r[6] for r in rows]
        if period >= 2 and delta < eps_conv and cur_qs == prev_qs and (dt_q is None or q == q_start):
            return {"converged": True, "periods": period, "delta": delta,
                    "y0_ss": y_start, "u0_ss": u_start, "rows": rows}
        prev_qs = cur_qs
    return {"converged": False, "error_code": "spring-non-convergent",
            "periods": p_max, "last_delta": delta, "last_qs": cur_qs}
```

#### A.2 Reproduced Five-Case Damping Comparison (`omega0=12.0, gain=1.0, max_disp=10, dt_q=0.005, h=0.25, durs=[100]*N, dt_max=0.005`)
- **Test 1 (Parent fixed at rest, `p=[0]*8, y0=2.0, u0=0`):** Models A `(0.38,0)`, B `(0,0.38)`, C `(0.20,0.18)` are identical: `rel = [2.0000, 1.0301, -0.2228, -0.5394, -0.2146, 0.0957, 0.1402, 0.0405]`, `q = [2, 1, 0, 0, 0, 0, 0, 0]`.
- **Test 2 (Constant velocity `v=+20 px/s`, `p=[0,2,4,6,8,10,12,14], y0=0, u0=0`):**
  - Model A `(0.38,0)`: `rel = [0.0000, -1.0229, -0.5766, +0.0859, +0.2801, +0.1234, -0.0430, -0.0738]`, `q = [0, -1, -1, 0, 0, 0, 0, 0]`.
  - Model B `(0,0.38)`: `rel = [0.0000, -1.6372, -1.9843, -1.5224, -1.1225, -1.0827, -1.2209, -1.3148]`, `q = [0, -1, -2, -2, -1, -1, -1, -1]`.
  - Model C `(0.20,0.18)`: `rel = [0.0000, -1.3139, -1.2434, -0.6759, -0.3843, -0.4479, -0.6009, -0.6616]`, `q = [0, -1, -1, -1, -1, -1, -1, -1]`.
- **Test 3 (Abrupt accel/decel, `p=[0,0,4,4,4,4,4,4], y0=0, u0=0`):**
  - Model A: `rel = [0.0000, 0.0000, -2.0458, +0.8926, +1.3250, +0.3883, -0.3134, -0.3326]`, `q = [0, 0, -2, 1, 1, 1, 0, 0]`.
  - Model B: `rel = [0.0000, 0.0000, -3.2743, -0.6944, +0.9239, +0.7998, +0.0796, -0.2764]`, `q = [0, 0, -3, -1, 1, 1, 0, 0]`.
  - Model C: `rel = [0.0000, 0.0000, -2.6277, +0.1409, +1.1350, +0.5832, -0.1272, -0.3060]`, `q = [0, 0, -2, 0, 1, 1, 0, 0]`.
- **Test 4 (Constant velocity then return to rest, `p=[0,2,4,6,8,8,8,8,8,8], y0=0, u0=0`):**
  - Model A: `rel = [0.0000, -1.0229, -0.5766, +0.0859, +0.2801, +1.1463, +0.5336, -0.1597, -0.3044, -0.1074]`, `q = [0, -1, -1, 0, 0, 1, 1, 0, 0, 0]`.
  - Model B: `rel = [0.0000, -1.6372, -1.9843, -1.5224, -1.1225, +0.5545, +0.7635, +0.2076, -0.1897, -0.1903]`, `q = [0, -1, -2, -2, -1, 0, 1, 0, 0, 0]`.
  - Model C: `rel = [0.0000, -1.3139, -1.2434, -0.6759, -0.3843, +0.8659, +0.6425, +0.0143, -0.2500, -0.1467]`, `q = [0, -1, -1, -1, -1, 1, 1, 0, 0, 0]`.
- **Test 5 (External impulse, parent fixed, `p=[0]*8, events=[(0.10, 260.0, 0.10)]`):** Models A, B, C are identical: `rel = [0.0000, 0.0000, +0.6198, +0.9104, +0.4705, -0.0246, -0.1749, -0.0785]`, `q = [0, 0, 0, 1, 1, 0, 0, 0]`.

#### A.3 Reproduced Worked-Example Outputs (`dt_q=0.005`, Exact Inputs → §7.1 & §7.2 Tables)
- **§7.1 Real `player_rigged` `sword_slash` `scarf`:** `solve_spring_oneshot_rk4([0,0,1,1,1,1], [100,80,130,140,110,100], 15.0, 0.18, 0.20, 1.6, 2, h=0.25, events=[(0.31,-340.0,0.09)], dt_q=0.005)` → `q = [0, 0, -1, 0, -1, -1]` (full `y, u, rel` in §7.1).
- **§7.2 Hypothetical `long_hair` & `cape` on verified `px=[0,-1,-1,1,1,1]`:** reproduced in §7.2 (`hair q = [0,+1,0,-1,+1,0]`, `cape q = [0,+1,0,-2,+2,+2]`). On hypothetical recovery-to-0 `px=[0,-1,-1,1,1,0]`: `f0..f4` identical; `f5`: `hair (rel=+0.8038 -> q=+1)`, `cape (rel=+3.3817 -> q=+3)`.

#### A.4 Reproduced Numerical Accuracy & Two-Cadence Shared-Timestamp Checks (`cape` params on `px=[0,-1,-1,1,1,1]`)
- **Internal substep refinement (`dt_max=0.005s` vs. `0.001s`, `dt_q=0.005s`):**
  - Frame-boundary event `t=0.31s`: continuous diff `6.98e-07 px`, `0px` quantized diff.
  - Mid-frame interior event `t=0.237s`: continuous diff `5.20e-07 px`, `0px` quantized diff.
- **2× / 5× frame-partition subdivision under fixed-lattice `dt_q=0.005s` (vs. output-frame `dt_q=None`):**
  - Frame-boundary event `t=0.31s`: continuous diff `1.78e-15 px` (2×) / `8.83e-08 px` (5×); **`dt_q=0.005s` shared-timestamp `q` diff = `0px` (`[0,+1,0,-2,+2,+2]` across 1×, 2×, 5×!)**, whereas output-frame `dt_q=None` drifts by `1px` at `f3` (`-3` at 1× vs. `-2` at 2×/5×).
  - Mid-frame interior event `t=0.237s`: continuous diff `1.78e-15 px` (2×) / `6.62e-08 px` (5×); **`dt_q=0.005s` shared-timestamp `q` diff = `0px`**.

#### A.5 Reproduced Cyclic Convergence, Periodic Event Wrap Tail, Odd `T_loop` & Non-Convergence Negative Test (`dt_q=0.005`)
- **Verified `idle_breathe` cyclic (`durs=[180,130,220,130,220,140]`, `p=[0,0,-1,-1,0,0]`, `w0=12, z_rel=0.18, z_drag=0.17, g=1.8, md=2`):** **`converged=True` at period 3**, $\Delta = 3.068 \times 10^{-5}\text{ px} < 10^{-3}\text{ px}$, steady-state $y_0 = -0.02469\text{ px},\ u_0 = -1.93937\text{ px/s}$, clean quantized sequence **`q = [0, 0, +1, 0, -1, 0]`** (`0px` diff between 1× 6f and 2× 12f cyclic subdivision; continuous diff `1.11e-15 px`).
- **Periodic event with wrap-around tail (`periodic_events=[(0.88, -180.0, 0.25)]` on `idle_breathe`):** **`converged=True` at period 3**, $\Delta = 1.245 \times 10^{-4}\text{ px}$, **`q = [-1, -2, 0, 0, -1, 0]`** (tail from `t=0.88s` decays continuously across `t=1.02s -> 0.00s` seam!).
- **Non-multiple-of-5ms loop period (`T_loop = 309 ms`, `durs=[103,103,103]`, `p=[0,-1,+1]` vs. 2× `durs=[51.5]*6`):** Both converge with identical shared-timestamp `q = [0, +1, -2]` (continuous diff `2.07e-08 px`).
- **Non-convergence negative test (bypassing schema $\zeta_{\text{eff}} \ge 0.05$ floor to test solver guard):** `solve_spring_cyclic_rk4([0,0,-1,-1,0,0], [180,130,220,130,220,140], 6.16, 0.005, 0.005, 1.8, 4, h=0.25, dt_q=0.005, p_max=20)` → **`converged=False`**, `error_code="spring-non-convergent"`, `periods=20`, `last_delta=0.4235 px`, `last_qs=[4, 4, 4, -4, -4, -4]`.

*(Note: Appendix A.4–A.5 demonstrate **numerical integration accuracy and convergence** on tested trajectories; **physical-model correctness**, **two-cadence `1×` playback feel**, and **visual quality** remain unproven until Wave 1 implementation and Tier-4 visual inspection.)*

---

### Appendix B: Verified Pixel-Mask Inventory & `anchored_shear` Tables (`[VERIFIED-REPO]` + `[REPRODUCED-CALC]`)

**B.1 — Hypothetical Cape Horizontal Shear** $s(y) = \text{rha}\!\big(3 \cdot \max(0, (y - 24)/24)^2\big)$ for $y \in [22, 48]$ (`anchor_lock_rows=3`):

| Rows $y$ | Normalized $u(y)$ | Exact Raw $3 u(y)^2$ | Exact Integer $s(y)$ |
|---|---|---|---|
| `22..24` (locked socket) | `0.0000` | `0.0000` | **`0px`** |
| `25..33` | `0.0417` .. `0.3750` | `0.0052` .. `0.4219` | **`0px`** |
| `34..40` | `0.4167` .. `0.6667` | `0.5208` .. `1.3333` | **`+1px`** |
| `41..45` | `0.7083` .. `0.8750` | `1.5052` .. `2.2969` | **`+2px`** |
| `46..48` (free hem) | `0.9167` .. `1.0000` | `2.5208` .. `3.0000` | **`+3px`** |

*(Max inter-row slope $|s(y+1)-s(y)| = 1$ everywhere.)*

**B.2 — Exact Pixel-Mask Inventory & Vertical Shear Table for Real `examples/player_rigged` `scarf`**

- **Verified pixel ownership (`examples/player_rigged/master.parts`, id `2`, `77 px`, bbox `x=8..21, y=22..32`):**
  - *Torso attachment boundary (`x=21`, 6 px):* `[(21,22), (21,23), (21,24), (21,25), (21,26), (21,27)]` (6 4-conn edges to `torso` `x=22`).
  - *Same-layer `back_arm` contact (`bg_scarf_arm`, 4 4-conn px):* `[(18,28), (19,27), (20,27), (21,27)]` (directly above `back_arm` `(19..21, 28)` and left of `(19,28)`).
  - *Upper-left horizontal streamer tip cluster (3 px):* `[(8,25), (9,25), (9,26)]` — leftmost 1px extremity is **`(8, 25)`**.
  - *Concave notch separating upper streamer and lower pendant:* empty cell `(9, 27)`.
  - *Lower pendant tail cluster (`y=29..32`, 11 px):* `[(9,29),(10,29),(11,29),(12,29), (9,30),(10,30),(11,30), (9,31),(10,31),(11,31), (10,32)]` — lowest 1px extremity is **`(10, 32)`** (in 9px-tall column `x=10`: `y=24..32`, so `(10,32)` shifts rigidly with `(10,31)` under `axis="y"` shear).
- **Vertical column shear** $s(x) = \text{rha}\!\big(q \cdot \max(0, (19 - x)/11)^2\big)$ with `anchor_edge="right"`, `anchor_lock_cols=3` locking `x=19, 20, 21`:

| Columns $x$ | $u(x)$ | `q = -1` raw → `dy` | `q = -2` raw → `dy` | `q = +1` raw → `dy` | `q = +2` raw → `dy` |
|---|---|---|---|---|---|
| `21..19` (locked socket + `back_arm` clearance) | `0.0000` | `0.0000` → **`0`** | `0.0000` → **`0`** | `0.0000` → **`0`** | `0.0000` → **`0`** |
| `18..14` | `0.0909..0.4545` | `-0.0083..-0.2066` → **`0`** | `-0.0165..-0.4132` → **`0`** | `+0.0083..+0.2066` → **`0`** | `+0.0165..+0.4132` → **`0`** |
| `13..12` | `0.5455..0.6364` | `-0.2975..-0.4050` → **`0`** | `-0.5950..-0.8099` → **`-1`** | `+0.2975..+0.4050` → **`0`** | `+0.5950..+0.8099` → **`+1`** |
| `11..10` | `0.7273..0.8182` | `-0.5289..-0.6694` → **`-1`** | `-1.0579..-1.3388` → **`-1`** | `+0.5289..+0.6694` → **`+1`** | `+1.0579..+1.3388` → **`+1`** |
| `9..8` (leftmost streamer tip `(8,25)`) | `0.9091..1.0000` | `-0.8264..-1.0000` → **`-1`** | `-1.6529..-2.0000` → **`-2`** | `+0.8264..+1.0000` → **`+1`** | `+1.6529..+2.0000` → **`+2`** |

- **Reproduced Pixel-Mask & Color-Orphan Verification (`[REPRODUCED-CALC]` on `master.parts` + `master.pgrid`):**
  - `q ∈ {-1, +1, +2}`: `len=77/77`, `cc4=1`, `cc8=1`, `cavities=0`, `j_scarf_4edges=6`, `back_arm_collisions=[]`, **`same_color_8conn_orphans=[]`**.
  - `q = -2`: `len=77/77`, `cc4=1`, `cc8=1`, `cavities=0`, `j_scarf_4edges=6`, `back_arm_collisions=[]`, **BUT `same_color_8conn_orphans=[(9, 24, '1'), (10, 26, '1')]`** (the 2px diagonal shadow stripe `[(9,26),(10,27)]` of color `'1'` splits across the `x=9/10` shear step `dy=-2 vs -1`, providing a real-sprite Wave 1 adversarial test case!).

---

### Appendix C: Concrete Pixel Provenance Mapping Examples — Live vs. Baked (`[VERIFIED-TEST]` Pixel & Structural Parity; Intentionally Lossy Warp Provenance)

**Pixel and structural parity — VERIFIED** (`tests/test_motion_cli.py::test_motion_bake_four_parity_checks_and_cli`):
- Composite RGBA parity: `0px`.
- Per-layer RGBA parity: `0px`.
- Part/segment ownership parity: `0px`.
- Timing/events: preserved (`duration_ms`, `events`, `loop`, `direction`), with clean `--hide-layer` replay.

**Provenance — INTENTIONALLY LOSSY** (no provenance parity claimed for baked non-rigid warps):
- A non-rigid deformation baked into `fill` + `at` patches becomes `LINEAGE_PATCH_PAINT` (`4`).
- Original deformation lineage (`LINEAGE_LOCAL_DEFORM` / `motion_plan.json` operator ancestry) and `root_origin_xy` (`(-1, -1)`) are not preserved for those pixels.
- This is an intentional limitation of one-way bake, not a failed pixel-parity test.

| Example Pixel (`player_rigged` `sword_slash` `f4`) | Live Hybrid Evaluation (`--trace`) | After `pixelsmith motion bake` (Wave 3) |
|---|---|---|
| **Rigidly moved torso `(28, 30)`** (`f4.patch:1` `move_part torso by 1,1`) | `class=MASTER_DISPLACED (2)`, `root=(27, 29)`, `op=f4.patch:1` | `class=MASTER_DISPLACED (2)`, `root=(27, 29)`, `op=f4.patch:1` (**Preserved**) |
| **Exposed torso underpaint `(37, 32)`** (`fg_weapon_arm` moved away) | `class=UNDERPAINT_REVEAL (3)`, `root=(37, 32)`, `op=underpaint/body.pgrid:0`, `revealed_by=f4.patch:6` | `class=UNDERPAINT_REVEAL (3)` (**Preserved**) |
| **Vertically sheared scarf leftmost tip `(9, 25)`** (`root=(8,25)` → Pass 1 torso `(+1,+1)` `(9,26)` → Pass 2 `op_scarf_shear` `q=-1`, `dy=-1` → `(9,25)`) | `class=LOCAL_DEFORM (10)`, `root=(8, 25)`, `op=motion_plan.json (op_scarf_shear)`, `parent_op_ids=[op_scarf_spring, f4.patch:1]` | `class=PATCH_PAINT (4)`, `root=none (-1,-1)`, `op=f4.patch:at` (**Pixel/structural parity VERIFIED (`0px` RGBA & ownership); provenance INTENTIONALLY LOSSY — `LINEAGE_PATCH_PAINT`, `root_origin_xy` not preserved**) |
| **Artist polish pixel `(9, 24)`** (`overrides/f4_override.patch:3`) | `class=PATCH_PAINT (4)`, `root=none (-1,-1)`, `op=overrides/f4_override.patch:3` | `class=PATCH_PAINT (4)`, `op=f4.patch:set` |

---

## Post-Implementation Remediation & Closure Record — 2026-12-08

### Remediation Scope & Files Changed During Remediation
- **Scope:** Read-only diagnostic audit of the 3 full-suite test failures against pre-MDS logs and filesystem state, artifact integrity audit across Waves 0–3, portable archiving of verbatim test logs, execution of missing `tests/test_prompts.py` & focused suite, complete as-built synchronization of this Rev 2.1 document, and final full-suite regression verification.
- **Files Modified/Added During Remediation & Documentation Closure:**
  - [`docs/plans/PLAN-motion-operator-system.md`](file:///d:/pixelsmith/docs/plans/PLAN-motion-operator-system.md) — Synchronized front matter, §4, §5.1, §6.1, §6.2, §8 (T3 per-check calibration status), §9.4, §11, §14, §15, §16, Rev 2.1 Change Log, and Closure Record.
  - [`evals/mds_benchmarks/remediation/`](file:///d:/pixelsmith/evals/mds_benchmarks/remediation/manifest.json) — Portable verbatim log archive (`pre_master_plan_baseline_pytest.log`, `pre_mds_baseline_pytest.log`, `post_mds_prompts_and_focused_pytest.log`, `post_mds_full_pytest.log`, and `manifest.json`). Zero source, test, fixture, asset, or frozen corpus files changed.

### Three-Failure Diagnostic Table

| Test | Exact Failure & Location | Root Cause | Baseline Proof (Portable Archive) | Classification | Disposition |
|---|---|---|---|---|---|
| `test_m1a_anatomy_corpora_freeze_manifest_and_baseline` | `tests/test_evals.py:1099 -> 1071`: `AssertionError: assert 'examples/tree_enemy/master_x4.png' == ''` | `examples/tree_enemy/master_x4.png` (9,250 B, valid `RGBA 512x512`) is tracked in Git (`git ls-files`); `_assert_master_x4_untracked()` expects it untracked/absent. | Identical failure & traceback in [`evals/mds_benchmarks/remediation/pre_master_plan_baseline_pytest.log`](file:///d:/pixelsmith/evals/mds_benchmarks/remediation/pre_master_plan_baseline_pytest.log) and [`evals/mds_benchmarks/remediation/pre_mds_baseline_pytest.log`](file:///d:/pixelsmith/evals/mds_benchmarks/remediation/pre_mds_baseline_pytest.log). | `CONFIRMED_PRE_EXISTING` | Preserve (do not alter git index or weaken check) |
| `test_m1c_held_out_one_shot_and_tree_enemy_rig` | `tests/test_evals.py:1324 -> 1071`: `AssertionError: assert 'examples/tree_enemy/master_x4.png' == ''` | Same `_assert_master_x4_untracked()` check fails after all Held-Out, R55-04(a/b), and `claw_reach` checks pass. | Identical failure & traceback in [`pre_master_plan_baseline_pytest.log`](file:///d:/pixelsmith/evals/mds_benchmarks/remediation/pre_master_plan_baseline_pytest.log) and [`pre_mds_baseline_pytest.log`](file:///d:/pixelsmith/evals/mds_benchmarks/remediation/pre_mds_baseline_pytest.log). | `CONFIRMED_PRE_EXISTING` | Preserve (do not alter git index or weaken check) |
| `test_visual_reference_and_discipline_integrity` | `tests/test_prompts.py:291`: `AssertionError` (`Left contains 102 more items`, first `'unindexed file in references/visual/: visual/Animation Principles/13-Idle_Cycles.gif'`) | `skills/pixelsmith/references/visual/` contains 102 unindexed files across 7 folders while `visual-index.md` catalog has 0 rows (`IMAGE_CURATION_PENDING`). | Identical failure & traceback in [`pre_master_plan_baseline_pytest.log`](file:///d:/pixelsmith/evals/mds_benchmarks/remediation/pre_master_plan_baseline_pytest.log) and [`pre_mds_baseline_pytest.log`](file:///d:/pixelsmith/evals/mds_benchmarks/remediation/pre_mds_baseline_pytest.log). | `CONFIRMED_PRE_EXISTING` | Preserve (Reference Library curation deferred) |

### Verification Runs & Artifact Integrity
- **Artifact Audit:** Confirmed existence and consistency of `evals/mds_benchmarks/baselines/` (120 items), `wave1/outputs/wave1_summary.json` (7 benchmarks, `cadence_shared_px_diffs = [0, 0, 0, 0, 0, 0]`), `wave2/calibration_report.json` (`clean_lint_fp = 0`, `clean_mds_fp = 0`, `defect_recall = 5/5`, 4 Wave 2 benchmarks), and `wave3_held_out/held_out_report.json` (5 Held-Out cases, `t1_failures = []`, `t2_failures = []`).
- **Archived Test Run Results ([`manifest.json`](file:///d:/pixelsmith/evals/mds_benchmarks/remediation/manifest.json)):**
  - `pytest tests/test_prompts.py -q` → `55 passed, 1 failed in 1.38s` (sole failure: `test_visual_reference_and_discipline_integrity`; [`post_mds_prompts_and_focused_pytest.log`](file:///d:/pixelsmith/evals/mds_benchmarks/remediation/post_mds_prompts_and_focused_pytest.log)).
  - Focused MDS + packaging + prompt suite (`tests/test_motion_*.py`, `tests/test_release_packaging.py`, `tests/test_prompts.py`) → `86 passed, 1 failed in 30.05s` (`24/24` MDS + `7/7` packaging + `55` prompt tests pass; [`post_mds_prompts_and_focused_pytest.log`](file:///d:/pixelsmith/evals/mds_benchmarks/remediation/post_mds_prompts_and_focused_pytest.log)).
  - `pytest tests/test_animlint.py -q` → `43 passed in 2.02s` (re-verified cleanly after an earlier transient loaded-host `0.273s < 0.2s` wall-clock spike in `test_part_pop_is_explicit_opt_in_and_scales_with_size`; [`post_mds_full_pytest.log`](file:///d:/pixelsmith/evals/mds_benchmarks/remediation/post_mds_full_pytest.log)).
  - Full `pytest -q` → `395 passed, 2 skipped, 3 failed in 93.10s` (`+24` new MDS tests over the `371 passed, 2 skipped, 3 failed` pre-MDS baseline, with only the 3 `CONFIRMED_PRE_EXISTING` failures above; [`post_mds_full_pytest.log`](file:///d:/pixelsmith/evals/mds_benchmarks/remediation/post_mds_full_pytest.log)).
- **Final Verdict:** **`READY WITH DOCUMENTED REPOSITORY BASELINE ISSUES`**
- **Remaining Owner Actions / Limitations:** (1) Perform Tier-4 visual acceptance review on generated `1×`/`4×`/`6×` Review Packs and native strips (`PENDING_HUMAN_REVIEW`); (2) Decide offline whether to untrack `examples/tree_enemy/master_x4.png` or curate the 102 `references/visual/` assets in `visual-index.md` (strictly outside MDS closure).



