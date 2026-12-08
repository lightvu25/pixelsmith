# PIXELSMITH — QUALITY STANDARDS, FOUR-TIER QA & BENCHMARK SPECIFICATION (PART 1 + SECTION 8)

**Document Role:** Core Quality Architecture, Validator Catalog & Benchmark Spec (3 of 4 Core Documents)  
**Parent Plan:** [PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md)  
**Companion Autopsy:** [PIXELSMITH_ARCHITECTURE_AND_FAILURE_AUTOPSY.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_ARCHITECTURE_AND_FAILURE_AUTOPSY.md)

---

## 1. Epistemic Quality Assurance Architecture (Four QA Tiers)

Pixelsmith's central failure mode today is **conflating structural validity with artistic quality**: `anim lint` prints `OK: no consistency warnings` on animations that contain exposed orphan pixels, cross-material bark leaks, frozen torsos, and 95.7% identical silhouettes.

To eliminate false passes permanently, all Pixelsmith validation is partitioned into **four epistemic tiers** with **separate, non-collapsing verdicts**:

| Tier | Name | Epistemic Basis | Allowed Verdicts | Blocking Policy |
|---|---|---|---|---|
| **Tier 1** | **Deterministic Invariants** | Mathematical / structural invariants provable directly from authoritative artifacts (schema, palette membership, canvas bounds, lock SHA-256, `0px` RGBA composite equivalence, `isolated_export_root` containment, patch syntax). | `PASS`, `FAIL` (or `INDETERMINATE` if required input absent) | **Hard FAIL allowed.** Non-ignorable for locks/security/composite invariants. |
| **Tier 2** | **Contract-Based Validation** | Verifiable obligations declared in an **authoritative user/project contract** (`anatomy.json`, `layers.json`, `visual_plan.json`, `repair_scope.json`, `choreography.json` motion contracts). | `PASS`, `FAIL`, `INDETERMINATE` | **Hard FAIL allowed ONLY when the relevant authoritative contract exists.** If the contract is absent or a required contract field is unset, MUST output **`INDETERMINATE`**—never guessed `PASS` or `FAIL`. |
| **Tier 3** | **Calibrated Heuristic Signals** | Quantitative perceptual/pixel-grammar/motion indicators (`silhouette-drift`, `part-local-orphan`, `cluster-anomaly`, `stray-fragments`, `material-anomaly`, `shading-direction`, `pose-distinctness`, `motion-discontinuity`, `no-ease`, `flicker`, `new-part-hole`). | `PASS`, `WARN`, `FAIL` *(only post-calibration)*, `INDETERMINATE` | **Initially `WARN` with visual evidence & affected region.** Promotion to blocking `FAIL` is strictly forbidden until calibrated on frozen datasets (Dev/Validation split) and verified on frozen Held-Out datasets with measured recall & FP bounds. |
| **Tier 4** | **Artistic Judgment** | Silhouette appeal, anatomical expressiveness, shape language, weight/impact feel, live GIF motion readability, style fidelity. | `PENDING_HUMAN_REVIEW`, `ACCEPTED`, `REJECTED` | **Human / Owner only.** Automated tools NEVER emit `ART: PASS` or pretend deterministic lint proves artistic quality. |

### 1.1 Mandatory `INDETERMINATE` Semantics & Non-Collapsing Output Contract

Every QA run (`qa_report.json` — schema `pixelsmith-qa-report/1`) MUST emit:
1. **Four independent tier summaries:** `tier1_invariants`, `tier2_contracts`, `tier3_heuristics`, `tier4_artistic` (always `"PENDING_HUMAN_REVIEW"` unless a verified, hash-matched `acceptance.json` exists for the exact build inputs).
2. **Explicit `INDETERMINATE` reason codes:** e.g., `INDETERMINATE [missing-visual-plan]`, `INDETERMINATE [missing-anatomy-contract]`, `INDETERMINATE [missing-light-dir]`, `INDETERMINATE [missing-motion-contract]`, `INDETERMINATE [untraced-direct-grid]`.
3. **Explicit `overridden_checks` audit array:** Whenever `spec.json` overrides a style/default check (such as `"ease_check": 0` or `"max_changed_ratio": 0.72` in `examples/player/anims/idle/spec.json`) or `--ignore` drops a code, the report MUST print an explicit audit line (`AUDIT: overridden checks: ease_check=0, max_changed_ratio=0.72`) so relaxed checks never masquerade as strict passes.
4. **Unified `QAFinding` record shape:**
   ```json
   {
     "code": "part-local-orphan",
     "tier": 3,
     "state": "WARN",
     "severity": "medium",
     "domain": "pixel_grammar",
     "frame": "f3",
     "layer": "body",
     "part": "trunk",
     "coords": [[45, 71]],
     "bbox": [45, 71, 1, 1],
     "op_ref": "master:0 (revealed by f3.patch:2)",
     "lineage_class": "MASTER_RIGID",
     "message": "frame (f3): (45,71) became an isolated 1px orphan after neighbor (44,71) revealed underpaint '0'.",
     "fix_hint": "Match underpaint/body.pgrid at (44,70..71) to color '1' (#5d275d) or merge (45,71).",
     "evidence_png": "qa/f3_part-local-orphan.png"
   }
   ```

---

## 2. Comprehensive Validator Specification Catalog

Every existing and planned validator across Tiers 1–4 is specified below with all nine mandatory fields.

### 2.1 Tier 1 — Deterministic Invariants

| Validator / Code Group | Purpose | Required Inputs | Authoritative Source | Output State | Severity | Evidence Format | False-Positive Risk | Calibration Requirements | Blocking Allowed |
|---|---|---|---|---|---|---|---|---|---|
| `grid-schema-and-palette` (`Grid.from_text`, `patch.py`) | Enforce valid `.pgrid` dimensions, palette charset (`<=62`), and exact palette membership across all frames. | `.pgrid`, `spec.json`, `.patch` | Master `.pgrid` palette & `pixelsmith-grid v1` grammar | `PASS` \| `FAIL` | Critical | Line number, row/col, offending char | Zero (exact grammar) | None (mathematical invariant) | **Yes (Hard FAIL)** |
| `patch-bounds-and-syntax` (`rect-out-of-bounds`, `move-out-of-bounds`, `invalid-patch-syntax`, `move-collision`, `copy-collision`) | Prevent out-of-bounds edits, syntax errors, and atomic op collisions in flat/M1/M2 patches. | Base state, `.patch` | Canvas `(W, H)` & atomic patch grammar | `PASS` \| `FAIL` | Critical | Frame ID, patch file, line number, bbox | Zero | None | **Yes (Hard FAIL)** |
| `rig-lock-integrity` (`lock-invalidated`, `path-escapes-trusted-root`, `untrusted-workspace-root`) | Guarantee canonical SHA-256 immutability of static rig/underpaint assets and fail-closed workspace/export containment. | `anatomy.lock.json`, `workspace_root`, build outputs | Policy B `pixelsmith-rig-lock/1` & OS filesystem checks | `PASS` \| `FAIL` | Critical | File relpath, expected vs actual SHA-256, non-ignorable | Zero (excluding documented Windows TOCTOU limit) | None (requires POSIX CI verification) | **Yes (Hard FAIL, Non-Ignorable)** |
| `rgba-composite-equivalence` (`composite-mismatch-f0`, `manifest-schema`) | Verify `0px` / 0-channel RGBA identity between ascending-`z` composited visible layers and flattened PNGs + closed `manifest.json`. | `manifest.json`, `frames/*.png`, `layers/*/*.png` | `pixelsmith-layer-manifest/1` & Pillow `alpha_composite` | `PASS` \| `FAIL` | Critical | Frame index, diff px count, max channel delta, diff crop | Zero | None | **Yes (Hard FAIL)** |
| `isolated-layer-replay` (`hidden-layer-body-mismatch`) | Confirm hiding a layer never mutates remaining layers across any frame. | M2 `spec.json`, `--hide-layer` IDs | `layers.json` + M2 patch replay | `PASS` \| `FAIL` | Critical | Frame ID, layer ID, mismatched coords, `hidden_<slug>/` PNGs | Zero | None | **Yes (Hard FAIL)** |
| `provenance-completeness` (`unknown-provenance`, `broken-op-lineage`) *(W3)* | Verify every opaque pixel in a patched frame maps to a valid `OperationRecord` (zero `UNKNOWN` outside explicit `direct_grid` opt-in). | `M1`/`M2`/Flat trace rasters + `op_table.json` | Patch execution engine & `pixelsmith-trace-ops/1` | `PASS` \| `FAIL` \| `INDETERMINATE` | High | Frame ID, `(x,y)` count, sample coords | Zero on patched frames (`INDETERMINATE` on legacy direct full-grid) | None (invariant of instrumented patch engine) | **Yes (Hard FAIL in `Advanced` / Repair)** |

### 2.2 Tier 2 — Contract-Based Validation

| Validator / Code Group | Purpose | Required Inputs | Authoritative Source | Output State | Severity | Evidence Format | False-Positive Risk | Calibration Requirements | Blocking Allowed |
|---|---|---|---|---|---|---|---|---|---|
| `anatomy-ownership-and-joints` (`frame0-ownership-mismatch`, `unowned-pixels`, `joint-gap`, `wrong-parent`, `forbidden-contact`, `wrong-contact-zone`, `topology-change`, `left-behind`, `partial-left-behind`, `missing-attachment-unit`, `separation-*`, `invalid-occlusion`, `unrestored-vacated`) | Enforce semantic part ownership, parent-child joint connectivity, contact matrices, attachment movement, pins, and topology limits. | Resolved M1/M2 frames + `anatomy.json` + `.parts` | Authoritative `pixelsmith-anatomy/1` contract | `PASS` \| `FAIL` \| `INDETERMINATE` | High | Frame ID, part/joint ID, exact `(x,y)` coords, annotated `out/anatomy/*.png` crop | Low (only if `anatomy.json` mis-authored; mitigated by `anatomy preview` & lock) | Existing Tier-3 sub-params (`min_socket_retain=0.50`) frozen in `anatomy_params_frozen.json` (`8/8` held-out) | **Yes when `anatomy.json` exists; `INDETERMINATE` otherwise** |
| `layers-underpaint-contracts` (`underpaint-incomplete`, `underpaint-outside-occluder`, `underpaint-exceeds-expected-coverage`, `underpaint-overwrites-visible`, `segment-seam-gap`, `unowned-segments`) | Enforce Frame-0 underpainting mask coverage and multi-segment continuity across layers. | `layers.json`, `.segments`, `underpaint/*`, `.mask` | Authoritative `pixelsmith-layers/1` contract | `PASS` \| `FAIL` \| `INDETERMINATE` | High | Layer/segment ID, coords, 5-panel `layers preview` | Low | None (exact mask set operations) | **Yes when `layers.json` exists; `INDETERMINATE` otherwise** |
| `repair-scope-lock` (`repair-scope-violation`, `downstream-base-regression`) *(W3)* | Enforce Level-1 `(frame, layer)` invariance outside `TargetRegion ∪ PermittedCoupledMask` (allowing legitimate `UNDERPAINT_REVEAL`) and Level-2 `FrameSpec.base` DAG rebuild integrity. | Pre-repair & post-repair states, `repair_scope.json`, `spec.json` | Authoritative `pixelsmith-repair-scope/1` contract | `PASS` \| `FAIL` \| `INDETERMINATE` | Critical | `(frame, layer)`, leaked pixel coords, `op_ref`, before/after crop, affected downstream frame list | Very Low (explicit `permitted_coupled_mask` handles intentional cascades) | Mutant tests verifying zero false positives on legitimate underpaint reveals | **Yes when `repair_scope.json` exists; `INDETERMINATE` otherwise** |
| `material-palette-contract` (`material-color-violation`) *(W2/W3)* | Flag pixels inside a part whose palette index violates the part's declared material ramp (e.g., canopy blue `#29366f` inside bark `trunk`). | Frame grid + `.parts` + `visual_plan.json` (`materials` map) | Authoritative `visual_plan.materials` + `anatomy.json` | `PASS` \| `FAIL` \| `INDETERMINATE` | High | Frame, part, `(x,y)`, actual color vs allowed ramp, highlighted crop | Low if material ramp includes shared outline/accent colors | Verify on `tree_enemy` master (must catch 15 blue/teal bark leaks) + clean sprites (`0` FP) | **Yes when material contract declared; `INDETERMINATE` otherwise** |
| `grip-and-attachment-contact` (`grip-contact-insufficient`) *(W3/W4)* | Prevent "1px corner touch passes pin while hand visibly drops weapon" by verifying contracted minimum overlap/contact-edge length. | Resolved frames + `anatomy.json` / `choreography.json` grip contract | Declared `min_grip_contact_px` in joint/motion contract | `PASS` \| `FAIL` \| `INDETERMINATE` | High | Frame, child/parent part, actual vs required contact length, zoom crop | Low when contract is explicit | Calibrate negative/positive grip fixtures in W3/W4 | **Yes when grip contract declared; `INDETERMINATE` otherwise** |
| `choreo-schema-and-phase-contract` (`choreo-invalid-schema`, `choreo-phase-mismatch`, `choreo-pin-violation`, `choreo-off-action-budget`) *(W4)* | Validate `pixelsmith-choreography/1` (preserving V1 phase vocabulary, rejecting forbidden `Impact` phase/field), pinned anchor immobility, and declared off-action quiet budgets. | `choreography.json`, `spec.json`, resolved frames | Authoritative `pixelsmith-choreography/1` & action-specific `motion_contract` | `PASS` \| `FAIL` \| `INDETERMINATE` | High | Beat/phase ID, frame ID, violating part & pixel delta, trace ref | Low (contracts are action-specific, never universal) | Test across idle, walk, slash, thrust, claw swipe, stoic poses | **Yes when `choreography.json` exists; `INDETERMINATE` otherwise** |

### 2.3 Tier 3 — Calibrated Heuristic Signals

> **Governance Rule:** Every Tier-3 check begins as **`WARN` only** with visual evidence and affected-region metadata. Promotion to blocking requires (1) frozen Dev/Validation calibration log, (2) zero tuning on frozen Held-Out evaluation set, (3) recall and FP rates meeting targets, and (4) explicit owner sign-off.

| Validator / Code | Purpose | Required Inputs | Authoritative Source | Output State | Severity | Evidence Format | False-Positive Risk | Calibration Requirements | Blocking Allowed |
|---|---|---|---|---|---|---|---|---|---|
| `part-local-orphan` & `underpaint-boundary-orphan` *(W3; upgrades `new-orphans`)* | Detect newly born 1px isolated pixels in **part-local coordinates** (including orphans created when upper-layer motion uncovers mismatched underpaint, like `claw_reach_layered` `(45,71)`), without being masked by master's pre-existing orphans or `+2` slack. | Current & base/master grids + provenance/part rasters | Calibrated heuristic + `M1`/`M2` provenance | `PASS` \| `WARN` \| `INDETERMINATE` | Medium | Frame, `(x,y)`, part/layer, 3×3 neighborhood, `op_ref`, zoomed crop | Medium on intentional 1px eye glints/sparkles unless listed in `visual_plan.intentional_1px` or preserved from master part-local position | Freeze mutant corpus (stray 1px + underpaint seam + clean 1px pupils); target recall `>=95%`, clean FP `<=5%` | **No initially (`WARN`); opt-in post-calibration** |
| `stray-fragments` / `detached-part` *(existing + VFX-aware W3)* | Flag unexpected disconnected components (`<=2px` static; `>=3px` multi-frame splits) while exempting declared `VFX_SMEAR` layers/regions. | Grid + optional layer/VFX tags | Calibrated heuristic (`STYLE_CHECKS`) | `PASS` \| `WARN` | Medium | Frame, component count, pixel coords, bbox crop | Medium on flying sparks/petals/rain without VFX layer tag | Validate on `evals/corpus/held_out/` (`12/12`) + W3 mutant suite | **Existing opt-in via `--strict`; keep `WARN` default** |
| `silhouette-drift` & `part-area-drift` *(existing)* | Flag unintended volume growth/shrinkage globally (`silhouette_tolerance`) and per part (`area_tolerance`, accounting for declared occlusions). | Frame grids + optional `anatomy.json` | Frozen `default_area_tolerance=0.25` ([anatomy_params_frozen.json](file:///D:/pixelsmith/evals/corpus/anatomy_params_frozen.json#L12)) | `PASS` \| `WARN` | Medium | Frame, part, area `f0` vs `fK`, `%` drift, bbox | Medium during dramatic foreshortening, capes, or smears | Already verified on `anatomy_held_out/` (`8/8`); re-verify on 12-task pilot | **Existing opt-in via `--strict`** |
| `new-part-hole` *(existing)* | Detect unintended new, split, or merged enclosed holes in a part (`B2 + C3` hole matching). | Frame grids + `anatomy.json` / `layers.json` | Frozen 8 hole params in `anatomy_params_frozen.json` | `PASS` \| `WARN` | Medium | Frame, part, hole coords, `out/anatomy/*.png` crop | Low–Medium on thin-limb self-crossing without cavity rule | Frozen on `anatomy_calibration` (`10/10`) & `anatomy_held_out` (`8/8`); do NOT retune on held-out | **Existing opt-in via `--strict`** |
| `cluster-anomaly` & `pixel-grammar-noise` *(W3)* | Measure pixel-cluster size distribution, mechanical checkerboard runs, isolated lone-pixel ratio vs master/style budget, and contour jaggedness ("jaggies"/doubles). | Grid + optional `visual_plan.pixel_grammar` | Calibrated heuristic (adapted per style, never a universal law) | `PASS` \| `WARN` \| `INDETERMINATE` | Low–Medium | Region heatmap crop, cluster histogram vs master, flagged coords | High on intentional dithered/textured styles (must respect `visual_plan.dither_allowed` & material texture class) | Calibrate across clean vs noisy-clean & dithered validation corpora before any strictness | **No (`WARN` only)** |
| `shading-direction` & `pillow-shading` *(W3)* | Check value-gradient alignment against declared `visual_plan.lighting.light_dir` and flag concentric outline-hugging pillow shading. | Grid + `visual_plan.lighting.light_dir` (+ optional `.parts`) | Declared `light_dir` + calibrated gradient heuristic | `PASS` \| `WARN` \| `INDETERMINATE` | Low–Medium | Vector-overlay PNG showing expected vs measured light normal per part/mass | Medium–High on glowing/emissive materials, metallic reflections, or flat-cel sprites (`INDETERMINATE` if `light_dir` unset) | Exempt `emissive`/`vfx` materials; calibrate on 12-task pilot | **No (`WARN` only)** |
| `silhouette-readability-1x` & `pose-distinctness` *(W3/W4)* | Flag weak 1× negative-space/part separation and near-static consecutive key poses (e.g., `IoU(f0, f3)=0.9573` on `claw_reach_layered` when action contract expects a wide strike). | Key-pose grids + action-specific `motion_contract` | Action-specific `max_key_iou` heuristic | `PASS` \| `WARN` \| `INDETERMINATE` | Medium | Silhouette strip PNG (`*_silhouettes.png`), pairwise IoU matrix | High if applied blindly to subtle idles/blinks → MUST read action contract (`INDETERMINATE` if no action contract) | Calibrate separately per action class (`attack`, `walk`, `idle`) on pilot & validation sets | **No initially (`WARN` only)** |
| `body-participation` & `arc-continuity` *(W4)* | Measure non-weapon body motion ratio & tip trajectory continuity against action-specific expectations (e.g., wide slash vs straight thrust vs stoic monk). | Resolved frames + `anatomy.json` + `choreography.json` | Action-specific `motion_contract` | `PASS` \| `WARN` \| `INDETERMINATE` | Medium | Motion-energy breakdown by part, tip trajectory overlay PNG | High if forced globally → strictly opt-in per action contract (`INDETERMINATE` if omitted) | Calibrate on multi-action validation rigs (`slash`, `thrust`, `claw`, `stoic_cast`) | **No initially (`WARN` only)** |
| `motion-discontinuity` (`flicker`, `no-ease`, `uniform-timing`, `loop-seam`, `part-pop`, `sliding`, `baseline-moved`, `redraw-suspected`) *(existing + MC-diff upgrade W3)* | Flag single-frame pixel flicker, abrupt reversals without easing/holds, loop snaps, single-step pops, and unaligned redraws. Upgrade `flicker` & `redraw-suspected` to use **actual provenance / motion-compensated diff** instead of naive global diffs. | Resolved frames + `spec.json` + optional provenance | `DEFAULT_CHECKS` / `STYLE_CHECKS` + provenance MC-diff | `PASS` \| `WARN` | Medium | Metric table, `*_diff.png` + `*_mcdiff.png`, frame/coord list | Medium on intentional camera shake, fast 1-frame smears, or constant-FPS retro styles | Preserve `12/12` on `evals/corpus/held_out/` + prove mutant recall against `PROV_DISPLACED` hiding `PATCH_PAINT` | **Existing opt-in via `--strict`; MC-diff additions start `WARN`** |

### 2.4 Tier 4 — Artistic Judgment

| Review Gate | Purpose | Required Inputs | Authoritative Source | Output State | Severity | Evidence Format | False-Positive Risk | Calibration Requirements | Blocking Allowed |
|---|---|---|---|---|---|---|---|---|---|
| `master-artistic-acceptance` | Confirm static master sprite readability at 1× and zoomed resolution across all active visual domains (silhouette, form, anatomy separation, materials, palette/value, pixel clusters). | `master.pgrid`, 1× & 6×/8× PNG, `visual_plan.json`, `qa_report.json` | Human / Owner visual review | `PENDING_HUMAN_REVIEW` \| `ACCEPTED` \| `REJECTED` | Gate | Signed `master_acceptance.json` with date, input SHA-256, 1–5 rating, defect ticks, notes | N/A (human authority) | Standardized 3-step inspection rubric (`visual-discipline.md`) | **Yes — blocks animation start & Gate Q** |
| `animation-live-acceptance` | Confirm live animation playback quality, perceived action clarity, weight, timing feel, and zero visual contamination. | HTML Look-Round Review Pack (1×/3×/6× GIF, 0.5× slow loop, frame strip, silhouette strip, MC-diff, layer toggles, `qa_report.json`) | Human / Owner visual review | `PENDING_HUMAN_REVIEW` \| `ACCEPTED` \| `REJECTED` | Gate | Signed `acceptance.json` (input SHA-256, rating `>=4/5`, zero stray-pixel ticks, owner notes) | N/A (human authority) | Time-boxed `<= 3 min`/animation review workflow; exploratory only (never replaces formal C2) | **Yes — Gate Q mandatory blocker** |

---

## 3. Nine-Domain Quality Standards & Pixel Defect Catalog

### 3.1 Static Sprite Quality Standard (Domains 1–8)
1. **Intent & Contract (D1):** Canvas size, camera/view, direction, outline mode, and locked palette match `brief.json`/`visual_plan.json`.
2. **Plane & Spatial Structure (D2):** Foreground/body/background layers separate cleanly; occluded underpaint matches adjacent seam color & cluster structure (`0px` Frame-0 composite diff).
3. **Anatomy & Topology (D3):** Every body part is cleanly separable in silhouette/value/contour at 1×; joints connect with natural thickness (not fragile 1px corner touches unless stylistically intended).
4. **Shape (D4):** Solid black silhouette at 1× reads immediately as the intended subject/pose; clear negative space separates limbs from torso.
5. **Form (D5):** Value masses read as coherent 3D planes/volumes rather than flat stickers or pillow-shaded blobs.
6. **Material (D6):** Distinct materials (bark vs foliage vs metal vs cloth vs skin vs emissive glow) use distinguishable value structures, edge sharpness, and specular patterns within the locked palette.
7. **Palette, Value & Light (D7):** Consistent light direction across parts; clear dark-mid-light value hierarchy; hue shifts stay inside locked palette.
8. **Pixel Grammar (D8 — continuous):** Coherent varied pixel clusters; zero unmotivated 1px noise specks; clean contour curves (no accidental double-pixel corners/jaggies); purposeful 1px accents only (pupils, specular glints, edge catches).

### 3.2 Animation Quality Standard (Domain 9)
1. **Perceived Action Readability:** Each action's intent reads unambiguously at 1× native size (checked via live GIF + silhouette strip).
2. **Action-Specific Phase Clarity:** Follows the V1 phase vocabulary (`neutral`, `anticipation`, `strike`, `follow_through`, `recovery` as applicable to the action; no forced `Impact` field).
3. **Coordinated Rig Mechanics:** Primary driver, supporting torso/shoulder/hips, counterbalance, secondary lag (hair/cape/vines/canopy), and pinned anchors obey the action-specific motion contract.
4. **Hybrid Pixel Integrity:** Uses rigid translation + ownership-aware localized discrete pixel poses; preserves part volume, symmetry, and grip attachment across every frame without blurry rotation/warping.
5. **Timing, Spacing & Loop Integrity:** Eased extremes, crisp arcs/paths, appropriate hit-stop via `duration_ms` holds (never duplicate frames), clean loop seams on cyclic actions.

### 3.3 Core Pixel Defect Catalog (Initial Seed — Expanded in W1/W3)

| Defect ID | Symptom | Likely Causes | Primary Detector | Bounded Repair | Legitimate False-Positive Cases |
|---|---|---|---|---|---|
| `DEF-01` | Isolated 1px dot in flat mass (e.g., `tree_enemy` `(52,66)`) | Noisy `clean` quantization or stray `set` op | `orphan-pixels` / `part-local-orphan` | `set X,Y <neighbor>` inside `RepairScope` | Intentional 1px eye glints (`(70,61)`), metallic specular highlights |
| `DEF-02` | New 1px orphan exposed during limb motion (e.g., `claw_reach_layered` `(45,71)`) | Underpaint color discontinuity adjacent to visible boundary | `underpaint-boundary-orphan` (W3) | Repaint `underpaint/*.pgrid` seam pixel + re-lock + verify Frame-0 composite | Intentional contrasting seam detail declared in visual plan |
| `DEF-03` | Wrong-material color speck inside part (e.g., canopy blue `#29366f` at `(46,77..78)` in `trunk`) | Unconstrained palette snap or accidental patch/ownership bleed | `material-color-violation` (Tier 2) | Recolor to owning part's material ramp or reassign pixel ownership | Reflective metal reflecting sky/ground (must include reflected color in material ramp) |
| `DEF-04` | Detached small fragment floating near limb/weapon (e.g., `player_64/attack` `f3` 5px fragment) | Uncleaned `at` redraw debris OR undeclared VFX spark | `stray-fragments` / `detached-part` (VFX-aware) | Erase stray debris OR tag layer/region as `VFX_SMEAR` | Intentional sparks, dust puffs, sweat drops, detached floating limbs (`separations`) |
| `DEF-05` | Weapon/part visually detached while passing 1px corner contact | Weak `min_contact_edges` or missing grip contract | `grip-contact-insufficient` (Tier 2) | Adjust hand/weapon pose overlap in patch | Thrown/released projectile (`separations` active) |
| `DEF-06` | Unintended mutation outside target edit region | Over-broad `at`/`fill`/`replace` or unguarded `FrameSpec.base` cascade | `repair-scope-violation` / `downstream-base-regression` | Roll back patch, constrain `RepairScope`, isolate with `base: "f0"` if appropriate | Valid lower-layer underpaint revealed by upper-layer movement (`UNDERPAINT_REVEAL`) |
| `DEF-07` | Frozen body while weapon/arm slides (`claw_reach_layered`, reported `sword_slash`) | Patching a single limb without pose-first choreography | `pose-distinctness` + `body-participation` (Tier 3) + Silhouette Strip (Tier 4) | Author pose-first `choreography.json` key poses with supporting torso/shoulder motion | Intentionally stoic/robotic/turret animation (declared in action contract) |
| `DEF-08` | Material color collapse across frames (e.g., `player/idle` `f1` cyan glow `17px→0px`) | Hand-redrawn `at` block dropped accent color | `material-color-conservation` (Tier 3) | Restore cyan ramp pixels on sword blade inside `RepairScope` | Intentional emissive blink/pulse declared in visual plan |

---

## 4. Section 8 — Master Benchmark (30 Tasks) & Pilot Subset (12 Tasks)

### 4.1 Preserved Evaluation Assets & Strict Anti-Leakage Governance

The following existing evaluation assets MUST be preserved untouched (zero tuning or retroactive modification):

| Asset | Current Status in `D:\pixelsmith` | Preservation & Anti-Leakage Rule |
|---|---|---|
| [evals/corpus/anatomy_held_out/](file:///D:/pixelsmith/evals/corpus/anatomy_held_out/) + [freeze_manifest.json](file:///D:/pixelsmith/evals/corpus/anatomy_held_out/freeze_manifest.json) | **Present & verified** (8 cases, `8/8` live exact match) | **Immutable Held-Out.** SHA-256 freeze manifest verified in `test_evals.py`. Never tune thresholds on these 8 cases. |
| [evals/corpus/anatomy_params_frozen.json](file:///D:/pixelsmith/evals/corpus/anatomy_params_frozen.json) | **Present & verified** (10 frozen M1 parameters) | **Immutable v1 Parameter Baseline.** Any future heuristic additions live in new versioned param files, never mutating this frozen baseline. |
| [evals/corpus/held_out/](file:///D:/pixelsmith/evals/corpus/held_out/) + [baseline_v0_2_0.json](file:///D:/pixelsmith/evals/corpus/baseline_v0_2_0.json) + [blind_extra/](file:///D:/pixelsmith/evals/corpus/blind_extra/) | **Present & verified** (12 held-out + 10 calibration + 4 blind_extra) | **Immutable Held-Out.** Must remain `12/12` with zero regressions. |
| C1 / C2 Formal Evaluation Evidence | **Not present inside `D:\pixelsmith`** (only protocol docs in `evals/README.md` and references in prior plans; `m1c_held_out_eval_report.json` is M1c anatomy eval, not Choreography C1/C2) | **Preserved & Separate.** Any existing external C1/C2 artifacts provided by the owner are archived read-only without modification; **formal C2 remains separate and deferred to W6** and never blocks W1–W5. |
| Token Efficiency Assets & Records | **Not present inside `D:\pixelsmith`** (`PLAN-competitive-edge.md` noted external folder `D:\pixelsmith-evidence`) | **Preserved as Secondary Evaluation Material.** Never deleted or modified; treated strictly as secondary metrics, never overriding visual quality, semantic correctness, or editability. |

### 4.2 Three-Split Separation (Development / Validation / Held-Out)

| Split | Purpose | Allowed Operations | Contamination Rule |
|---|---|---|---|
| **Development (`dev`, 10 tasks)** | Build workflows, calibrate Tier-3 heuristics, debug provenance & choreography, iterate prototypes. | Full inspection, iterative tuning, error analysis. | Scores on `dev` are reported as *training/dev diagnostics only*, NEVER as final evaluation claims. |
| **Validation (`val`, 10 tasks)** | Check generalization of calibrated thresholds, profile routing, and fault-injection recall before freezing a Wave release. | One calibration checkpoint per Wave; logged in `calibration_log.json` with SHA-256 hash. | Any threshold edit after viewing `val` requires re-verifying on fresh held-out cases. |
| **Held-Out (`held_out`, 10 tasks)** | Final blind evaluation for Gate Q (pilot subset) and Gate W6 (full 30-task competitive proof). | **Strictly frozen (`freeze_manifest.json`) before running evaluation.** Zero tuning allowed after opening results. | Reported verbatim (wins AND losses) alongside blind human ratings. |

### 4.3 Full 30-Task Master Benchmark (`M`) & 12-Task Initial Pilot (`P ⊂ M`)

The **12-Task Pilot (`P`) is a strict subset of the 30-Task Master Benchmark (`M`)** — 4 tasks from `dev`, 4 from `val`, 4 from `held_out`, spanning 4 Static/Clean tasks, 4 Structured Editing/Repair tasks, and 4 Animation tasks (matching the owner's 4+4+4 pilot balance while directly nesting inside the 5×6 = 30 master benchmark).

| ID | Track | Pilot (`P ⊂ M`) | Split | Canvas & Rig Class | Task Description | Primary Evaluation Focus |
|---|---|---|---|---|---|---|
| **B01** | T1: Static Creation | **Yes (P01)** | `dev` | 16×16 Flat | Potion bottle icon (glass + liquid + cork, `sweetie16`, selective outline) | Direct Pixel workflow, material distinction, 1× silhouette |
| **B02** | T1: Static Creation | — | `dev` | 32×32 Flat | Medieval shield & sword crest (metal + wood + gem, top-left light) | Form, value hierarchy, lighting direction, pixel clusters |
| **B03** | T1: Static Creation | **Yes (P02)** | `val` | 32×32 Flat | Top-down fantasy mage (hat, robe, wooden staff, glowing orb) | Silhouette readability, anatomical separation, emissive material |
| **B04** | T1: Static Creation | — | `val` | 48×48 M1 | Armored beetle warrior (shell, 6 legs, mandibles, `pico8`) | Multi-part proportions, contour rhythm, cluster discipline |
| **B05** | T1: Static Creation | **Yes (P03)** | `held_out` | 32×32 Flat | Retro sci-fi drone (metal hull, glass visor, thruster glow, 8 colors) | Held-out static quality, material separation under tight palette |
| **B06** | T1: Static Creation | — | `held_out` | 64×64 M2 | Winged gargoyle boss (stone body, layered wings, horns) | Held-out large-sprite form, plane/layer readiness |
| **B07** | T2: Reference Clean | — | `dev` | 32×32 Flat | Clean blurry anti-aliased AI slime PNG (`256→32`, preserve 1px pupil) | `clean` core vote, pupil survival, zero halo noise |
| **B08** | T2: Reference Clean | **Yes (P04)** | `dev` | 128×128 M2 | Remediate/clean `tree_enemy` master (eliminate 15 blue bark leaks + 6 trunk specks) | Master acceptance gate, material ramp compliance, underpaint prep |
| **B09** | T2: Reference Clean | — | `val` | 64×64 M2 | Clean noisy humanoid hero reference + segment into `.parts`/`.segments` | Reference Intelligence decomposition, confidence flags, human correction |
| **B10** | T2: Reference Clean | — | `val` | 48×48 Flat | Clean busy-background prop reference with `--no-remove-bg` vs corner removal | Edge contamination handling, palette snapping |
| **B11** | T2: Reference Clean | — | `held_out` | 64×64 M1 | Held-out AI-generated quadruped wolf PNG → clean + `.parts` | Blind Reference-Assisted accuracy & uncertainty calibration |
| **B12** | T2: Reference Clean | — | `held_out` | 32×32 Flat | Held-out low-contrast dark dungeon chest PNG → clean to `gameboy` (4 colors) | Value remapping & 1× readability under extreme palette constraint |
| **B13** | T3: Edit & Repair | **Yes (P05)** | `dev` | 128×128 M2 | Bounded repair of `claw_reach_layered` `(45,71)` underpaint orphan + verify Level-1/2 scope lock | Provenance trace, underpaint reveal tolerance, 0px leak outside scope |
| **B14** | T3: Edit & Repair | **Yes (P06)** | `val` | 64×64 Flat | Restore vanished cyan sword glow on `player/anims/idle` `f1` without mutating body/scarf | Localized color repair, scope invariance on unrigged animation |
| **B15** | T3: Edit & Repair | — | `dev` | 64×64 M2 | Repair `f1.patch` in a chained `f0→f1→f2→f3` spec and validate downstream `f2`/`f3` rebuild | Level-2 `FrameSpec.base` DAG dependency rebuild & regression guard |
| **B16** | T3: Edit & Repair | **Yes (P07)** | `val` | 48×48 M2 | Recolor armor trim material across 6 frames while preserving shading & underpaint | Material-scoped editability, provenance `PATCH_RECOLOR` lineage |
| **B17** | T3: Edit & Repair | **Yes (P08)** | `held_out` | 64×64 M2 | Held-out stray-pixel injection (5 fault classes) — diagnose exact `(frame, xy, op_ref)` & repair | Blind provenance accuracy (`0% UNKNOWN`), fault recall `>=95%`, scope lock |
| **B18** | T3: Edit & Repair | — | `held_out` | 32×32 M1 | Held-out weapon swap (sword → spear) on existing rigged 6-frame walk cycle | Re-rigging safety, attachment preservation, non-weapon pixel invariance |
| **B19** | T4: Animation | **Yes (P09)** | `dev` | 128×128 M2 | **Remediated `tree_enemy/anims/claw_strike_vslice`** (Choreography V1, full body + claw strike) | **Gate Q core case:** pose distinctness, underpaint clean reveal, owner `>=4/5` |
| **B20** | T4: Animation | **Yes (P10)** | `dev` | 64×64 M2 | **Remediated `player_rigged/anims/sword_slash`** (Choreography V1, coordinated slash + grip) | **Gate Q core case:** body participation, grip contact, arc clarity, owner `>=4/5` |
| **B21** | T4: Animation | **Yes (P11)** | `val` | 64×64 M2 | **Remediated `player_rigged/anims/idle_breathe`** (Choreography V1, layered overlap, subtle) | **Gate Q core case:** smooth breathing, zero stray pixels, live playback `>=4/5` |
| **B22** | T4: Animation | — | `val` | 48×48 M2 | Shield-bearer straight spear thrust (linear thrust contract — tests non-arc action contract!) | Action-specific contract flexibility (no forced wide arc), grip & weight |
| **B23** | T4: Animation | **Yes (P12)** | `held_out` | 48×48 M1 | Held-out quadruped 6-frame walk/trot cycle (unseen rig, frozen thresholds) | Cross-rig generalization, leg overlap, zero hardcoded `tree_enemy`/`player` assumptions |
| **B24** | T4: Animation | — | `held_out` | 32×32 M1 | Held-out stoic mage spell-cast (minimal torso movement contract + VFX layer) | Proves `body-participation` respects stoic contract & VFX layer exemption |
| **B25** | T5: Production | — | `dev` | 64×64 M2 | Export layered animation to `.aseprite` + round-trip via local Aseprite batch CLI | Bit-exact PNG/palette/duration/tag/layer round-trip (W6, post-Gate Q) |
| **B26** | T5: Production | — | `dev` | 64×64 M2 | Import `manifest.json` + `layers/` into Unity batch mode (`PPU`, pivot, slices, events) | Automated Unity compile & import verification (W6, post-Gate Q) |
| **B27** | T5: Production | — | `val` | 16×16 Tile | 16-tile dungeon terrain tileset with inner/outer corners + seam/adjacency check | W6 Tileset workflow & seamless tiling verification |
| **B28** | T5: Production | — | `val` | 32×32 UI | 9-slice RPG dialog panel + 4 button states (normal/hover/pressed/disabled) | W6 UI workflow, state consistency, contrast readability |
| **B29** | T5: Production | — | `held_out` | 64×64 VFX | 6-frame fire-burst impact VFX (palette glow hierarchy, particle timing, loop=false) | W6 VFX workflow, brightness control, clean fade-out |
| **B30** | T5: Production | — | `held_out` | 256×128 BG | 3-plane parallax forest backdrop (FG/MG/BG value separation, seamless horizontal wrap) | W6 Background workflow, plane separation, seam-free wrap |

### 4.4 Multi-Dimensional Non-Collapsing Scorecard (9 Axes)

**Rule:** Benchmark results MUST be reported as a **9-axis profile vector**—NEVER collapsed into a single blended percentage or scalar average that could conceal a fatal stray-pixel or broken-anatomy defect behind high structural scores.

| # | Axis | Measurement Method | Tier | Target (Pilot / Gate Q / W6) |
|---|---|---|---|---|
| **1** | **Visual Quality (Artistic)** | Blind human / owner 1–5 rating at 1× + zoomed + live GIF playback (median + min across raters; `>=3` raters for W6 competitive eval). | Tier 4 | Gate Q: `>=4.0/5` on all 3 core cases, `0` critical art rejections |
| **2** | **Silhouette & Recognizability** | 1× silhouette-strip identification pass rate + action-contract key-pose distinctness (`IoU` within action bounds). | Tier 3 + 4 | `100%` subject/action recognition at 1× on pilot & Gate Q cases |
| **3** | **Anatomy & Attachment Correctness** | Tier-2 anatomy/joint/grip/underpaint pass rate + zero visually detached grips on review. | Tier 2 + 4 | `100%` Tier-2 PASS on rigged tasks; `0` detached-grip ticks |
| **4** | **Pixel Cleanliness (Pixel Grammar)** | Part-local orphan birth count, cross-material violation count, stray fragment count, visual stray-pixel checklist ticks. | Tier 2 + 3 + 4 | `0` unapproved stray pixels; `0` material-contract violations |
| **5** | **Editability & Provenance** | `%` opaque pixels with resolved non-`UNKNOWN` lineage; coordinate diagnosis accuracy on injected-fault tasks (`B17`). | Tier 1 | `100%` (`0% UNKNOWN`) on patched builds; `>=98%` exact op attribution on mutants |
| **6** | **Repair Safety** | Level-1 out-of-scope pixel leak rate + Level-2 downstream `FrameSpec.base` regression count. | Tier 2 | `0px` unauthorized leak outside `TargetRegion ∪ PermittedCoupledMask` |
| **7** | **Animation Readability & Motion Quality** | Action-phase clarity, body participation / secondary lag per contract, timing/easing smoothness, blind human playback rating. | Tier 3 + 4 | Gate Q: `>=4.0/5` motion readability on all 3 target animations |
| **8** | **Regression & Fault-Detection Rates** | Recall & clean FP rate across frozen fault-injection mutant corpus (`>=20` seeded mutants/class) + zero regressions on `anatomy_held_out` (`8/8`) & `held_out` (`12/12`). | Tier 1–3 | Mutant recall `>=95%` (stray/ownership/composite/detached/displaced-hiding-paint), clean FP `<=5%`; `0` held-out regressions |
| **9** | **Reproducibility** | Byte-identical deterministic rebuild hash across repeated runs (Windows + POSIX CI) and intact input-closure digests (`anatomy.lock.json`, `op_table.json`). | Tier 1 | `100%` byte-identical deterministic rebuilds |

*(Secondary operational telemetry—tokens, tool calls, wall time—is logged separately in benchmark metadata and never outweighs Axes 1–9.)*
