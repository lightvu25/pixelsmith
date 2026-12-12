# PIXELSMITH — MASTER VISUAL QUALITY & MOTION INTELLIGENCE TRANSFORMATION PLAN

**Document ID:** `PIXELSMITH-MASTER-VQMI-PLAN`  
**Proposed target path:** `docs/plans/PLAN-pixelsmith-visual-quality-motion-intelligence.md`  
**Status:** `DRAFT v1.4.2 — RC-01/RC-02/RC-03 REVIEW FINDINGS INCORPORATED — MOTION-COVERAGE ORACLE AND TEMPORAL FLICKER SEMANTICS REFINED — FOCUSED INDEPENDENT REVALIDATION REQUIRED — OWNER AUTHORIZATION REQUIRED — NO IMPLEMENTATION AUTHORIZED`  
**Revision:** `1.4.2`  
**Prepared:** 2026-12-11  
**Revision note:** preserves the Revision 1.3 architecture and the selective Scene Motion Quality additions from Revision 1.4. This focused correction incorporates the latest independent revalidation findings: it separates assembly-level continuity from renderer-identical pointwise mask transport, treats morphological closing as an experiment rather than a normative detector, unifies A-B-A analysis with visible premultiplied contribution and alpha handling, distinguishes event occurrences from unique pixel coordinates, and defines a provisional owner-only Wave 0 selection path without weakening benchmark evidence requirements. The reviewer-reported `APPROVE WITH CONDITIONS (48/50)` remains that reviewer's disposition, not implementation proof or owner authorization. Revision 1.4.2 requires focused independent revalidation. No implementation is authorized.  
**Repository baseline examined:** uploaded `pixelsmith.zip` (repository snapshot supplied for this review), AI planning/review material surfaced in this conversation, and the public `xikhar/pixelcore` repository.  
**Primary objective:** maximize perceptual quality, temporal coherence, artistic control, and editability of Pixelsmith output.  
**Priority rule:** output quality is the primary optimization target. Token count, number of tool calls, and implementation convenience are not quality goals and must not be used to justify weaker results.

> **Owner boundary:** This document is a research-backed proposal. It does not authorize source changes. Do not begin implementation, migration, schema changes, or broad refactoring until the owner has independently reviewed this plan and explicitly approves implementation.

---

# 0. Executive decision

## 0.1 The strategic problem

Pixelsmith has accumulated meaningful technical capabilities: pixel-grid editing, patches, animation specifications, semantic anatomy, layer ownership, underpainting, provenance, repair scopes, visual planning, QA tiers, and export workflows. These capabilities are valuable, but they do not automatically produce compelling art or natural animation.

The central product gap is the distance between:

1. **A technically valid asset** — schema-valid, deterministic, palette-compliant, traceable, exportable, and free of known structural violations; and
2. **A perceptually convincing asset** — readable at native size, visually coherent, materially plausible, rhythmically expressive, temporally stable, and artistically intentional.

Pixelsmith must optimize the second without sacrificing the first.

The project should not attempt to win by adding the largest number of operators, validators, schemas, CLI commands, or agent instructions. It should win by producing better assets under controlled, reproducible comparisons.

## 0.2 Recommended product direction

Develop Pixelsmith into an **intelligent, editable pixel-art production system** whose strongest differentiators are:

- high-quality static pixel-art authoring;
- semantic, topology-aware editing;
- motion planning tied to anatomy, materials, and scene relationships;
- a coherent motion evaluation model shared across character animation and animated scenes;
- pixel-preserving temporal rendering;
- evidence-based local repair;
- excellent native-scale review and human acceptance;
- reproducible, editable production output.

The key strategic shift is:

**From “AI can modify pixels and produce frames” to “AI can plan, author, inspect, and refine a coherent visual performance.”**

## 0.3 Decisions recommended by this plan

| ID | Decision | Recommendation | Rationale |
|---|---|---|---|
| D-01 | Quality priority | Perceptual output quality is the primary product objective | Feature count, token savings, and test count are not quality outcomes |
| D-02 | Existing motion architecture | Reuse `motion_plan.py`, `motion_ops.py`, `MotionEvalContext`, and the existing authoritative animation resolver | Avoid rebuilding shipped systems |
| D-03 | Scene integration | Extend the existing scene adapter to consume spatially sampled shared fields and stable pixel policies | The principal gap is character/scene integration, not absence of all motion infrastructure |
| D-04 | Motion fields | Prove spatial wind and water/ripple response first; defer broader field families | A small set of well-executed causes is more valuable than a large operator catalog |
| D-05 | Pixel fidelity | Preserve integer-pixel output, semantic ownership, underpainting, provenance, and editability | These are core differentiators |
| D-06 | Deformation | Reuse existing M1/M2 provenance-aware deformation; investigate scene-detail topology and lineage gaps | Avoid duplicating local deformation already present in the motion pipeline |
| D-07 | Primary animation | Preserve Choreography V1 and authored key poses; use procedural motion mainly for secondary/environmental response | Generic procedural movement is not a substitute for acting |
| D-08 | Lighting/compositing | Keep the compositor's blend semantics stable; implement scene occlusion/shadow/reflection buffers upstream and prove package parity | Avoid breaking existing OD-F output behavior |
| D-09 | QA/review | Extend existing four-tier QA and `review_pack.py`; add scene-oriented temporal review | Reuse the current review system rather than replacing it |
| D-10 | Benchmark | Use frozen baselines, held-out tasks, blind multi-rater review, and reproducible measurement artifacts | Prevent claims based on tuning scenes or a single showcase |
| D-11 | Pixelcore strategy | Adapt selected mechanisms; do not clone the renderer or assume its showcase proves general superiority | Keep Pixelsmith's own representation and strengths |
| D-12 | Implementation policy | No source changes until independent review is resolved and the owner explicitly approves | Protect the owner's review gate |
| D-13 | Scope priority | Scene quality vertical slice first, while verifying existing character Gate Q rather than rebuilding character infrastructure | Morning Park exposes the largest identified quality gap in the supplied snapshot |
| D-14 | Motion coverage integrity | Add an opt-in, contract-driven check for unintended exposure inside explicitly protected continuous regions | Detects a concrete class of motion tearing without treating every transparent gap as a defect |
| D-15 | Temporal pixel churn | Measure per-layer and composite pixel-change activity, including motion-compensated diagnostics; keep it report-only until calibrated | Makes excessive redraw/boil measurable without confusing legitimate motion with flicker |
| D-16 | Motion-part structure | Compare independent clumps, stable-core/moving-sprigs, and topology-aware articulated structures before choosing a default | The correct representation depends on the artwork and must be selected by visual evidence |
| D-17 | Continuous effects | Prefer coherent shape/field motion for clouds and stable ray structure as testable authoring hypotheses; do not mandate one representation for every effect | Separates object motion from uncontrolled per-pixel redraw while preserving artistic freedom |

## 0.4 What success means

A successful Pixelsmith release should reliably produce assets that:

- look intentional and readable at native resolution;
- maintain stable silhouettes and coherent pixel clusters across frames;
- express action through clear key poses, timing, spacing, arcs, anticipation, follow-through, and recovery;
- coordinate body parts and environmental objects through explicit relationships;
- respond differently according to material, mass, stiffness, attachment, and scene context;
- avoid flicker, jitter, detached pixels, palette drift, broken joints, and lighting contradictions;
- preserve editability and traceability;
- pass technical checks and independent visual acceptance;
- outperform the current baseline on frozen tasks, without degrading unrelated workflows.

A single overall score must never hide a catastrophic failure in one quality dimension.

---

# 1. Evidence base, source hierarchy, and confidence

## 1.1 Materials examined

This plan consolidates the following material supplied or referenced in this work:

### Repository documents from the supplied ZIP

- `docs/plans/PLAN-motion-operator-system.md`
- `docs/plans/PLAN-smoothness-and-brief.md`
- `docs/plans/ASSESSMENT-smoothness-and-brief.md`
- `docs/plans/REPORT-smoothness-and-brief.md`
- `docs/plans/MASTER PRODUCT IMPROVEMENT & QUALITY TRANSFORMATION PLAN.md`
- `docs/plans/PLAN-competitive-edge.md`
- `docs/plans/product-improvement/PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md`
- `docs/plans/product-improvement/PIXELSMITH_ARCHITECTURE_AND_FAILURE_AUTOPSY.md`
- `docs/plans/product-improvement/PIXELSMITH_QUALITY_STANDARDS_AND_BENCHMARK.md`
- `docs/plans/product-improvement/PIXELSMITH_WAVE_RISK_REGISTER.md`
- `docs/plans/product-improvement/W1_FOUNDATION_AND_FORENSICS.md`
- `docs/plans/product-improvement/W2_VISUAL_PLANNING.md`
- `docs/plans/product-improvement/W3_PROVENANCE_AND_QA.md`
- `docs/plans/product-improvement/W4_ANIMATION_AND_REPAIR.md`
- `docs/plans/product-improvement/W5_REFERENCE_INTELLIGENCE.md`
- `docs/plans/product-improvement/W6_INTEGRATION_AND_EXPANSION.md`
- wave evidence reports under `docs/plans/product-improvement/evidence/`
- the `morning_park_sunrise` example, including its brief, visual plan, scene specification, patches, and output artifacts.

### Source modules identified in the ZIP

The relevant source surface includes:

- `src/pixelsmith/anim.py`
- `src/pixelsmith/animlint.py`
- `src/pixelsmith/motion_ops.py`
- `src/pixelsmith/motion_plan.py`
- `src/pixelsmith/choreo.py`
- `src/pixelsmith/scene.py`
- `src/pixelsmith/compositor.py`
- `src/pixelsmith/dither.py`
- `src/pixelsmith/qa.py`
- `src/pixelsmith/qa_evidence.py`
- `src/pixelsmith/anatomy.py`
- `src/pixelsmith/layers.py`
- `src/pixelsmith/provenance.py`
- `src/pixelsmith/repair.py`
- `src/pixelsmith/brief.py`
- `src/pixelsmith/visual_plan.py`
- `src/pixelsmith/export_layers.py`

This list identifies modules to audit and reuse; it is not a claim that every proposed capability is implemented or fully integrated.

### External comparison and research

- Public Pixelcore repository: `https://github.com/xikhar/pixelcore`
- Pixelcore motion reference: `skills/pixelcore/references/motion.md`
- Pixelcore agent workflow: `skills/pixelcore/SKILL.md`
- Kuo, Yang, and Chu, *Feature-Aware Pixel Art Animation*, Computer Graphics Forum, 2016, DOI `10.1111/cgf.13038`.
- Additional pixel-art animation practice references are cited in §18.


### Exact snapshot facts confirmed during the independent review

The reviewer identifies the ZIP's Git HEAD as `d512e689` on `main`, with `pyproject.toml` package version `1.2.0`. Direct inspection of the supplied ZIP confirms the following source-level facts:

| Existing capability | Snapshot evidence | Planning consequence |
|---|---|---|
| Closed motion plan and `MotionEvalContext` | `src/pixelsmith/motion_plan.py`, 751 lines; schema `pixelsmith-motion-plan/1` | Extend the existing schema only when necessary; do not invent a competing top-level plan |
| M1/M2 motion execution | `src/pixelsmith/motion_ops.py`, 2,858 lines; `anim.py::resolve_frames()` routes motion plans through `evaluate_motion_pipeline()` | Reuse and test the current path |
| RK4 spring solver and hysteresis | `motion_ops.py` includes RK4 integration and `quantize_hyst()` | Do not implement a second spring/hysteresis system |
| Provenance-aware local deformation and bake | `motion_ops.py` documents local deformations and `bake_motion_to_patches`; existing provenance structures are imported | Audit scene gaps; do not recreate M1/M2 deformation |
| Choreography V1 | `src/pixelsmith/choreo.py`; `V1_PHASES` contains 13 phases | Correct the earlier five-phase description; retain schema vocabulary |
| Native Aseprite I/O and package verification | `aseprite_io.py`, `output_package.py`; `OD-F` Form A/B/C contract | Reuse, test, and protect parity; no new writer wave |
| Animation review pack | `review_pack.py` generates playback, slow motion, frame stepping, contact/diff/MC-diff, silhouette and acceptance artifacts for animation specs | Extend to `pixelsmith-scene/1`; do not rebuild animation review |
| Scene rendering operators | `scene.py` has `pivot_rotate`, `wave_sway`, periodic curves and scene-layer rendering | The immediate gap is spatial field integration and quality validation |
| Layer-anchored Bayer dithering | `dither.py` supports UV-offset anchored Bayer patterns | Define anchoring semantics precisely; do not assume no anchoring exists |
| Scene QA | `qa.py::evaluate_scene_qa()` includes dither shimmer checks and wrap handling | Audit the compensation logic and add a separate screen-space diagnostic where justified |

The reviewer could not complete a full live `pytest -q` run because of a reported 1.5 GB container memory limit. Therefore, test status remains **not independently verified in this review**. The next baseline run must be made in the owner's normal development environment.

## 1.2 Evidence labels

Every important claim in implementation planning, audit reports, and benchmark reports must use one of these labels:

- **[REPO-VERIFIED]** — directly confirmed in the repository snapshot or source.
- **[TEST-VERIFIED]** — reproduced by an automated test or executable command, with artifact/log retained.
- **[MEASURED-OUTPUT]** — measured from a specific rendered output, with input, command, and measurement method recorded.
- **[AI-REPORTED]** — stated by an AI review or generated audit, not independently reproduced.
- **[OWNER-REPORTED]** — supplied by the owner, not independently reproduced.
- **[EXTERNAL-RESEARCH]** — supported by external research or documentation.
- **[INFERENCE]** — reasoned interpretation from available evidence.
- **[PROPOSED]** — a recommendation not yet implemented or verified.
- **[UNKNOWN]** — evidence is missing or insufficient.

Do not silently promote AI-reported numbers to verified facts.

## 1.3 Critical evidence limitation

The AI-provided `Scene Motion, 2.5D Depth Lighting, and Temporal QA (v3.0)` material reports pixel-forensic measurements on `morning_park_sunrise/out/`, including 24 frames at 640×360 and 16 layers. The independent reviewer states that a direct pixel audit of the archived outputs confirmed the same values. However, the response does not include the complete measurement script and machine-readable result bundle, so this plan retains them as **reviewer-reproduced but not yet independently replayed** evidence. The reported measurements include:

- 22,709 composite A-B-A flicker events;
- 39,783 layer toggles on `morning_city_mist`;
- 1,510 composite RGB colors against a stated 48-color visual-plan target;
- a 4.9× cloud step-change ratio;
- 24,263 moving canopy pixels without corresponding moving shadow;
- 6,149 A-B-A toggles on individual leaves;
- a large imbalance between background motion energy and the cat focal region.

These are **[REVIEWER-REPORTED / MEASUREMENT SCRIPT PENDING]** until the complete measurement script, input hashes, and JSON output are archived and replayed. They are strong forensic leads, not acceptance thresholds.

The previously uploaded image previews are not sufficient to infer temporal quality. A still frame cannot prove or disprove natural animation. A GIF must be inspected as an actual sequence with frame count, frame durations, loop behavior, and decoded frames.

## 1.4 Repository snapshot and status caution

The plan is based on the supplied ZIP snapshot. Before implementation, the owner or implementation agent must compare the snapshot against the current Git branch and record:

- commit SHA;
- working-tree state;
- changed/untracked files;
- test baseline;
- active plan revisions;
- completed versus proposed work;
- missing benchmark artifacts.

Do not assume that a plan marked “proposed” remains unimplemented, or that an evidence report proves every related feature is integrated into the current branch.

## 1.5 Phase 2 independent review result and disposition

The review history is:

- Revision 1.1 received `APPROVE WITH CONDITIONS` (45/50).
- Revision 1.2 incorporated conditions C-01 through C-07.
- The subsequent independent review assessed Revision 1.2 as **`APPROVE` (48/50)** and stated that no further general architecture-review round is required.

The reviewer directly inspected the supplied ZIP snapshot at `main`, commit `d512e689`, package version `1.2.0`. It verified the key Revision 1.2 changes against source and repository tests, including:

- the `AGENTS.md` approval path convention;
- the scene renderer's current ascending-z evaluation structure;
- existing bounded cyclic spring convergence in `motion_ops.py`;
- existing local scanline deformation behavior in `scene.py`;
- `baked_stage` being metadata rather than a distinct recomposition mode;
- byte-for-byte duplication of the 102-file visual reference archive and root raw corpus.

The final review also identified three non-blocking copy edits and two implementation watchouts. They are incorporated in Revision 1.3:

1. Correct the Gate Q case path in §9.2.
2. Correct the Governance checklist to refer to OD-01 through OD-16.
3. Correct Appendix A's revision label.
4. Avoid adding `detail_offset` twice when the anchor is measured from a standalone detail buffer that already includes that offset.
5. Reuse the existing `solve_spring_cyclic_rk4()` convergence contract for stateful cyclic springs rather than writing a second solver inside `scene.py`.

The reviewer further confirmed that `skills/pixelsmith/references/visual.zip` contains 102 files whose SHA-256 hashes exactly match the 102 files in the repository-level `references/visual_raw/` corpus. The current `visual-index.md` has zero catalog rows and no `references/visual/` directory. The reviewer found that the reference-library validator is consistent with this empty, pending-curation state. Consequently, the previous wording that implied a known `tests/test_prompts.py` failure caused by these raw references was inaccurate and is corrected in Wave 0.

**Historical interpretation:** the Phase 2 approval applies to Revision 1.2. It does not cover the additional coverage-integrity, pixel-churn, and motion-structure work introduced in Revision 1.4. The subsequent focused reviewer returned `APPROVE (48/50)` for Revision 1.4 and supplied useful repository-specific watchouts, but the plan-author review found unresolved measurement semantics in fixed-coordinate canopy-mask comparison and raw RGBA churn. Revision 1.4.1 records those findings and requires focused revalidation of the corrected definitions. Neither review proves that code changes have been made, the local test suite has been run, Gate Q has human sign-off, or the flagship animation has improved.

---

## 1.6 Secondary Scene Motion Quality assessment — evidence and unresolved discrepancies

A second AI assessment and its draft `PLAN-scene-motion-quality.md` were reviewed when preparing Revision 1.4. Its most useful contribution is not a replacement architecture; it is a more concrete set of scene-motion failure hypotheses and proposed measurements. Unless explicitly identified as repository-verified, the figures below remain **[AI-REPORTED]** and must be replayed in Wave 0.

### Reviewer-reported direct reconciliation and remaining uncertainty

The focused reviewer supplied a reproducible Python excerpt and output from the provided `pixelsmith.zip`. The following are **[FOCUSED-REVIEWER-REPORTED]** measurements with definitions visible in that response. They have not been independently rerun by the plan author in this working session; Wave 0 must replay them from the frozen archive and preserve the script/output bundle.

| Metric | Reviewer-reported result | Scope and interpretation |
|---|---|---|
| Scene operators | 44 detail-level + 2 layer-level = **46 total**; 44 operators carry `phase_rad`; **39 distinct** phase values | Counts differ because 44 excludes two layer-level operators. The earlier 44 and 46 figures are not contradictory when scope is stated. |
| First-frame colors | Composite PNG: **272 RGB colors**; primary output GIF: **163**; 2× preview GIF: **254** | Different artifacts/encoding stages. Do not treat 254 and 272 as competing counts of the same image. PNG per-frame RGB colors were reported as 262–292. |
| Legacy raw churn ratio | Clouds 19.0%; canopy 7.9%; rays 10.5%; puddles 25.2%; building 1.4% | Reproduced by the reviewer using mean changed RGBA pixels over 24 adjacent/wrap steps divided by the sequence-wide ever-opaque pixel union. This is a **legacy raw RGBA metric**, not yet the canonical visible-color churn metric: RGB differences under fully transparent pixels may contribute. |
| Canopy fixed-coordinate mask comparison | 5×5 Chebyshev erosion r=2: min/mean/max **3 / 72.8 / 154**; Euclidean disk r≤2: **4 / 96.0 / 207**; 3×3 Chebyshev r=1: **6 / 175.9 / 340** | These count Frame-0 interior coordinates that are transparent in later frames. They are mask/kernel-dependent **coverage-loss candidates**, not confirmed tearing counts, because the mask is not transported with the moving/deforming foliage. |
| Small sealed pinholes | 1–8 px 8-connected sealed pinholes: **159–220 pixels/frame**, mean 192.8; 47–61 clusters/frame, mean 53.1 | A separate topology-based detector; not interchangeable with the eroded Frame-0 interior metric. |

The previous `72 / 107 / 169` canopy summary is **not reconciled** by the new excerpt's named kernels and reported outputs. It must remain `UNRECONCILED` until the exact mask, frame range, script revision, and aggregation producing those three values are supplied. The earlier summary range `122–282` is likewise not a comparable measure unless its definition is recovered.

### Discrepancy register — resolved by scope or retained as unresolved

| Metric | Current disposition | Wave 0 requirement |
|---|---|---|
| Scene operator count | **Resolved by scope [FOCUSED-REVIEWER-REPORTED]:** 44 detail-level; 2 layer-level; 46 total; 39 distinct phases | Replay from exact scene JSON and preserve counting code. |
| First-frame color count | **Resolved by artifact [FOCUSED-REVIEWER-REPORTED]:** 272 PNG; 163 output GIF; 254 2× preview GIF | Replay each exact artifact; record RGB/RGBA, alpha, frame index, palette/quantization stage. |
| Canopy coverage candidates | **Partially resolved:** multiple explicit mask/kernel definitions now have distinct outputs; `72/107/169` and `122–282` remain unreconciled | Reproduce each named metric, but do not call fixed-coordinate exposure a tearing count. Add motion-aware expected-coverage tests. |
| Temporal Pixel Churn | **Legacy ratio reproduced by reviewer:** 24-step `changed RGBA / ever-opaque union`; visual interpretation remains incomplete | Preserve this legacy ratio for backward comparison; add separately defined alpha, visible-color, composite, and motion-compensated metrics. |

Wave 0 must replay each reviewer-reported figure from the frozen archive or mark it `UNREPRODUCED`. Do not merge incompatible masks, denominators, image artifacts, or alpha treatments into one baseline.

### Important limitation in the canopy measurement

The expression `eroded_frame0_mask AND NOT current_frame_alpha` compares fixed screen-space coordinates from Frame 0 against later frames. A legitimate translating or deforming object naturally vacates some former coordinates. Erosion reduces boundary sensitivity but does not make the comparison motion-aware. Therefore, these values measure **rest-pose-coordinate exposure candidates**, not validated holes or tearing. They may be retained as descriptive diagnostics, but they must not be used as a hard acceptance metric or as proof that an animation contains that many defects.

The plan's authoritative Motion Coverage Integrity method is tightened in §10.2 G and Wave 0/Wave 1 below: expected protected coverage must be transported through a validated transform/deformation mapping for each frame. If reliable correspondence is unavailable, the result is `INDETERMINATE`, not a Tier 2 failure.

### Architecture interpretation

The assessment supports investigating four areas: unintended coverage loss during motion; overly independent motion parts; excessive or incoherent pixel redraw in continuous effects; and shared environmental causes with differentiated material responses. The latter is already covered architecturally by Rev 1.3. The new work in Rev 1.4 focuses on measurable coverage/churn diagnostics and controlled visual experiments, not a parallel scene-motion engine.

### Timing control for fair comparisons

Do not change global frame-rate or loop-duration defaults as part of these experiments. For a given A/B comparison, preserve the same source artwork, frame count, frame durations, loop behavior, output resolution, and review scale unless timing itself is the explicit independent variable. The second assessment's suggested 6-second/12-fps setting is not adopted as a default.

---

# 2. Product quality model

## 2.1 Nine non-collapsing quality dimensions

Pixelsmith should evaluate output as a quality profile, not one blended score.

| Axis | Quality dimension | Core question |
|---|---|---|
| Q1 | Artistic quality and appeal | Does the result look intentionally designed and visually compelling? |
| Q2 | Silhouette and readability | Can the subject, pose, action, and depth be understood at native size? |
| Q3 | Pixel craft | Are outlines, clusters, ramps, edges, and pixel placement deliberate? |
| Q4 | Structural integrity | Are anatomy, joints, attachments, layers, ownership, and underpainting correct? |
| Q5 | Material and lighting coherence | Do surfaces respond consistently to light and material properties? |
| Q6 | Temporal stability | Are pixels, silhouettes, palette, and details stable across time? |
| Q7 | Motion quality and performance | Does movement have readable mechanics, weight, timing, and expressive intent? |
| Q8 | Editability and provenance | Can a human understand, refine, trace, and reproduce the result? |
| Q9 | Delivery fidelity | Do exports preserve frames, timing, palette, layers, metadata, and intended playback? |

Rules:

1. Report all nine axes independently.
2. Report median, minimum, and spread for human ratings.
3. A fatal defect on one axis cannot be hidden by high scores elsewhere.
4. Keep technical validity separate from artistic acceptance.
5. Mark unavailable evidence `INDETERMINATE`, not `PASS`.
6. Report confidence and sample size alongside every benchmark conclusion.

## 2.2 Output quality hierarchy

Use the following order when trade-offs arise:

1. **Readability and intent** — the image or action must communicate.
2. **Silhouette and composition** — major shapes and focal hierarchy must work.
3. **Motion performance** — action, timing, weight, and continuity must feel convincing.
4. **Pixel craft** — clusters, outlines, palette, and details must remain deliberate.
5. **Material and lighting coherence** — the scene must obey its visual logic.
6. **Editability and delivery** — the asset must remain useful after generation.

This is not permission to ignore lower layers. It is a refinement order: do not polish texture or add motion detail while the action or silhouette is wrong.

## 2.3 Native-size-first rule

Every visual review must include:

- native 1× playback at intended display size;
- nearest-neighbor enlargement (at least 3× and 6× where useful);
- frame strip;
- silhouette strip;
- onion-skin or motion-compensated comparison;
- per-layer inspection;
- focal-region crops;
- slow playback and frame stepping.

The native-size view is authoritative for readability. Enlarged views diagnose pixel defects; they must not become the only basis for acceptance.

---

# 3. Forensic diagnosis and strategic interpretation

## 3.1 Six reported Morning Park failure classes

The AI v3.0 autopsy identifies six plausible root causes. This plan retains them as priority investigation items.

### F-01 — Brute-force patch animation for continuous effects

Reported evidence: very large `.patch` files for sun rays, clouds, and wet-puddle reflections.

Why this matters:

- a patch records a result, not the generating motion rule;
- retiming requires re-authoring many pixels;
- adjacent frames can drift or jump;
- motion intent and cause are not explicit;
- cross-object correlation is difficult;
- local edits can be overwritten when the sequence is regenerated.

Decision:

- retain `.patch` for authored pixel poses, discrete events, local corrections, and explicit artist overrides;
- do not use raw per-frame patch dumps as the primary representation of recurring environmental motion or continuous deformation;
- use declarative operators for repeatable motion;
- preserve the ability to bake a procedural result into ordinary frames/patches for final delivery or manual editing.

### F-02 — Temporal flicker and screen-space dither instability

Reported evidence: A-B-A toggles and a moving anchored Bayer pattern.

Why this matters:

- a pattern can be spatially valid in every frame yet unstable over time;
- camera-independent or screen-space patterns can crawl when objects move;
- pixel quantization can toggle at a boundary even when continuous motion is smooth;
- independent dithering can make fog, shadows, and gradients boil.

Decision:

- add temporal-aware dither modes and stability tests;
- distinguish object-space, material-space, world-space, and screen-space patterns;
- use stable pattern anchoring appropriate to the material and plane;
- define motion-compensated and uncompensated temporal checks;
- do not globally freeze all dithering: some effects require intentional movement, but it must be declared and controlled.

### F-03 — Lighting, occlusion, and shadow relationships

Reported evidence: light shafts rendered above occluding geometry; moving canopy without moving shadow.

Why this matters:

- light that ignores depth and occlusion breaks scene plausibility;
- a moving object with a static shadow appears detached from the ground;
- reflections and highlights can become stickers rather than material responses.

Decision:

- introduce explicit depth/occlusion semantics into the scene lighting path;
- model light receivers, blockers, casters, and reflectors;
- derive or update shadow/reflection effects from the same motion state as the source object;
- support artistic overrides where physical correctness conflicts with the intended style;
- inspect the existing compositor and scene schema before choosing exact implementation.

### F-04 — Palette explosion after compositing

Reported evidence: 1,510 composite RGB values against a declared 48-color target.

Why this matters:

- partial-opacity blending can create colors outside the authored palette;
- export quantization may vary from frame to frame;
- palette drift can create temporal flicker and weaken material ramps.

Decision:

- define palette semantics at the correct pipeline stages;
- distinguish strict indexed scenes from intentionally RGBA scenes;
- where strict indexed output is required, perform deterministic palette-aware compositing or a controlled final palette snap;
- preserve semantic ramp identity where possible, not merely nearest RGB;
- evaluate temporal consistency after quantization;
- do not force every project into a 48-color limit. The declared palette contract is project-specific.

### F-05 — Existing motion core is not fully shared with scene rendering

Verified snapshot state: `motion_ops.py` already implements `MotionEvalContext`, RK4 spring response, motion fields, hysteresis, and provenance-aware motion for the animation/M1/M2 path. `scene.py` has its own periodic operators and `_run_node_rest_and_rigid()` path. The current `sample_continuous_field_accel(fields, t)` is scalar/time-only and does not sample a spatial `(x, y)` location.

Why this matters:

- scene and character systems can react differently to the same nominal environmental cause;
- multiple scene objects cannot derive ordered spatial phase from the current scalar sampler alone;
- an attempted "shared field" integration could synchronize all objects if they receive the same scalar at the same time;
- duplicated motion logic may grow if the scene adapter does not reuse existing math.

Decision:

- do not create a new general-purpose motion kernel;
- reuse existing field/response math where its semantics fit;
- extend field sampling with explicit scene coordinates and connect it through a thin `scene.py` adapter;
- preserve current M1/M2 behavior and verify legacy output remains unchanged;
- keep scene-specific constraints in the scene system rather than duplicating character state/ownership models.

### F-06 — Inverted focal motion hierarchy

Reported evidence: background and canopy motion dominate the intended cat focal region.

Why this matters:

- motion is attention;
- if every layer moves, no movement feels important;
- a focal subject can be visually buried even when each layer is individually animated well.

Decision:

- add a motion hierarchy and motion budget to `visual_plan.json`;
- explicitly identify hero, secondary, ambient, and rest zones;
- preserve quiet regions;
- evaluate attention hierarchy at native size and during playback;
- allow exceptions for intentionally chaotic scenes.

### F-07 — Motion-induced coverage loss inside continuous forms

**[AI-REPORTED / REPRODUCTION PENDING]** The second assessment reports interior canopy pixels becoming transparent as separately animated clumps move. The proposed root cause is incomplete underpainting or an unsuitable partition of one continuous form into independently moving parts.

Why this matters:

- a continuous visual mass can split or expose unintended background even if every individual operator is mathematically smooth;
- per-layer checks may miss a hole that is visible only in the final composite, or may report a harmless gap already covered by a lower layer;
- generic alpha/hole checks can incorrectly flag intentional openings between leaves, branches, or particles.

Decision:

- introduce a contract-driven Motion Coverage Integrity diagnostic;
- evaluate both declared layer/region coverage and the final visible composite;
- protect only regions explicitly authored as continuous/solid, excluding intentional openings and boundaries;
- make strict failure conditional on an explicit coverage contract; inferred regions remain Tier 3 advisory;
- compare structural underpainting against alternate motion-part authoring before considering automated pixel filling.

### F-08 — Excessive temporal pixel churn and incoherent redraw

**[AI-REPORTED / METRIC DEFINITION AND REPLAY PENDING]** The second assessment reports high changed-pixel ratios in clouds, rays, canopy, and puddles. This may indicate pixel-by-pixel redraw or unstable internal texture rather than coherent object motion, but high churn can also be legitimate for water, fire, or deliberately evolving effects.

Why this matters:

- A-B-A flicker alone does not measure broad but continuous pixel churn;
- large frame deltas can be caused by true object translation, transparency changes, shape redraw, or unstable texture, and these causes should not be conflated;
- a single global churn threshold would penalize legitimate effect classes.

Decision:

- add Temporal Pixel Churn as a diagnostic family, not a universal quality score;
- report raw layer/composite churn separately from motion-compensated residual churn;
- state the denominator, support mask, color/alpha threshold, opacity treatment, and transform compensation used;
- keep it report-only until calibrated on clean and intentionally high-churn examples.

### F-09 — Motion-part decomposition does not match material behavior

**[INFERENCE FROM AI-REPORTED CASE STUDY]** Independently animated canopy clumps and short-wave motion may create a rippling/watery appearance where branch-driven bending is intended.

Decision:

- test independent clumps against stable-core/moving-sprigs and topology-aware branch structures;
- treat wavelength-to-part-size ratios as authoring heuristics to test, not hard schema invariants;
- retain enough underpainting to support the chosen motion structure;
- do not make a static canopy core a universal rule.

## 3.2 Important distinction: technical defect versus aesthetic preference

Not every unusual motion is a bug. A deliberately strobing neon sign, boiling magic effect, or exaggerated cartoon squash may be stylistically correct.

Therefore, every temporal detector must answer:

- what property is being measured;
- which motion class it applies to;
- what behavior is expected;
- whether the effect is intentional;
- whether an explicit exemption is justified.

Do not turn a heuristic threshold into a universal law of animation.

---

# 4. Architecture decision: extend the shipped motion path, do not rebuild it

## 4.1 Corrected architectural principle

Revision 1.0 described a shared motion kernel as though Pixelsmith still needed to build the foundational motion plan, spring solver, M1/M2 execution, provenance-aware deformation, and character choreography. That was too broad for the supplied v1.2.0 snapshot.

The corrected principle is:

**Preserve the existing motion-plan and character execution architecture. Add the missing spatial scene-field adapter and connect scene rendering to shared motion semantics without creating a second animation state machine.**

The current `anim.py::resolve_frames()` already routes motion-enabled specs to `motion_ops.evaluate_motion_pipeline()`. `motion_ops.py` already contains `MotionEvalContext`, RK4 spring integration, hysteresis quantization, local deformation operators, and motion baking. These systems need regression protection and targeted extensions, not replacement.

The scene engine currently has its own periodic curve and transform execution paths. The key architectural question is how much of the existing motion semantics can be reused by a scene adapter while retaining the scene system's declarative layer/detail model and deterministic frame rendering.

## 4.2 Existing architecture to preserve

| Existing system | Preserve | Investigate |
|---|---|---|
| `motion_plan.py` | Closed `pixelsmith-motion-plan/1`, `MotionEvalContext`, current operator/field contracts | Missing spatial field semantics and any required coordinate mapping |
| `motion_ops.py` | RK4 spring, field accumulation, hysteresis, deformation, provenance hooks, bake | Whether current scalar field API can be extended without changing legacy results |
| `anim.py` | Current `resolve_frames()` and `evaluate_motion_pipeline()` integration | Scene-to-animation sharing boundary; do not fork resolver |
| `anatomy.py` / `layers.py` | M1/M2 topology, ownership, contacts, underpainting | Whether scene detail nodes need equivalent topology constraints |
| `choreo.py` | `pixelsmith-choreography/1` and all 13 V1 phases | Gate Q acceptance status; do not redesign phases casually |
| `scene.py` | Scene schema, detail operators, layer build, compositing order | Spatial fields, temporal stability, 2D rotation quality, dynamic light/shadow/reflection |
| `dither.py` | Existing layer-anchored Bayer implementation | Additional explicit plane/world/screen anchoring modes and frame-to-frame behavior |
| `qa.py` | Existing four-tier scene QA and shimmer diagnostics | Uncompensated and motion-compensated temporal checks |
| `review_pack.py` | Existing animation playback/review/acceptance experience | Scene sequence support and A-B-A evidence visualizations |
| `aseprite_io.py` / `output_package.py` | Existing native Aseprite and OD-F output pipeline | New scene cases must pass existing package parity |

## 4.3 Corrected conceptual architecture

```text
scene.json + visual_plan.json + existing motion_plan.json (where relevant)
             |
             v
     Existing scene graph / layer / detail nodes
             |
             +-----------------------+
             |                       |
             v                       v
    Existing primary scene      Existing shared motion
    and discrete operators      primitives / MotionEvalContext
             |                       |
             +-----------+-----------+
                         |
                         v
              Spatial Scene Field Adapter
              - field sampling at world/plane coordinates
              - object-specific response
              - deterministic time/loop mapping
                         |
                         v
              Existing scene operator pipeline
              - wave_sway / rigid operators
              - material/dither behavior
                         |
                         v
              Scene lighting buffers
              - occluded sunlight
              - moving cast shadows
              - planar reflections
                         |
                         v
             Existing compositor and OD-F package
                         |
                         v
             Scene temporal QA + Scene Review Pack
```

The diagram deliberately does not introduce another general-purpose scene graph, entity database, timeline, constraint system, or second `resolve_frames()` implementation. It shows the intended connection between current systems.

## 4.4 Spatial field contract

The existing `sample_continuous_field_accel(fields, t)` returns a scalar function of time. It does not receive `(x, y)` and therefore cannot produce a travelling spatial phase by itself. The existing motion-plan schema already includes `wavelength_px`, but the current scalar sampler does not use spatial position or wavelength.

The proposed extension is a spatial sampler, provisionally named:

```python
sample_field_at(
    fields,
    t,
    *,
    x,
    y,
    t_loop=None,
)
```

The exact return type must be decided during Wave 1. It may remain a scalar acceleration along a declared axis for backward compatibility, or expose a small vector where the domain requires directional force. Do not make every field vector-valued without a demonstrated use case.

For a travelling wave, a candidate phase is:

\[
\phi(x,y,t)=2\pi\left(f t-\frac{(x-x_0)\cos\theta+(y-y_0)\sin\theta}{\lambda}\right)+\phi_0
\]

where:

- \(f\) is temporal frequency;
- \(\lambda\) is spatial wavelength in pixels;
- \(\theta\) is propagation direction;
- \((x_0,y_0)\) is field origin;
- \(\phi_0\) is initial phase.

This is a deterministic travelling-wave approximation, not a fluid simulation. It should create ordered propagation across objects while each entity applies its own response gain, damping, lag, stiffness, and limits.

### Coordinate-space requirement

The field must sample coordinates in a declared shared space. Layer-local coordinates from different layers cannot be compared without a transform. Wave 1 must specify:

- scene/world coordinate origin;
- plane-to-world mapping;
- whether depth planes alter propagation speed or amplitude;
- object anchor/centroid used for entity-level field sampling;
- behavior for wrapped or parallax planes;
- how nested details, standalone detail offsets, and negative layer offsets are transformed;
- whether a field samples a single entity anchor, a set of part anchors, or a local spatial grid.

Use the **Frame-0 rest-pose opaque centroid plus the layer/plane transform** as the default stable anchor for a rigid entity-level reader. This gives a deterministic spatial phase for separate leaves, branch groups, or other independently moving objects.

Do not use one centroid as the only sample point for an extended deformable entity. A long branch, cloth strip, smoke column, or water surface may need per-part, per-row, per-vertex, or bounded local samples so that the field can vary across the object. The sample strategy must be declared by the motion response class; it must not be inferred from a moving frame's changing bounding box.

Define the transform once and apply each offset exactly once. For an entity-level anchor, the conceptual mapping depends on where the rest anchor was measured:

- If the centroid is measured from the original standalone detail source before it is placed into the layer-sized rest buffer, include `detail_offset` once.
- If the centroid is measured from `nd.raw_rest_frames[0]` after `_render_standalone_detail_frames()` has already applied the standalone detail's `offset`, do **not** add `detail_offset` again. In that case, add only the parent layer offset and the plane-to-scene transform.

Conceptually:

`scene_xy = plane_to_scene(layer_offset + rest_anchor_already_in_layer_space)`

or, only when the anchor is still in the unshifted source-detail space:

`scene_xy = plane_to_scene(layer_offset + detail_offset + rest_anchor_source_local_xy)`

The exact origin and y-axis convention must be explicit. Do not hard-code `world_xy = layer_offset + centroid` as a universal rule where camera, parallax, nested detail, or plane transforms exist. This avoids double-applying the detail offset already used by `_render_standalone_detail_frames()`.

Do not ship spatial wind if objects in different planes accidentally sample the same local coordinate, or if an object's changing pose moves its sampling origin in a way that creates feedback or phase drift.

### Backward compatibility

The legacy scalar sampler must remain available as a wrapper or compatibility path. Existing M1/M2 motion plans without spatial fields must produce unchanged output. Add explicit bit-exact or pixel-exact regression tests before enabling the new scene path.

## 4.5 Execution boundaries

- M1/M2 remains authoritative for character anatomy/layer state.
- `choreo.py` remains authoritative for action-specific character phases/contracts.
- `scene.py` remains authoritative for scene graph, layer/detail assembly, and scene rendering.
- `motion_ops.py` remains the home of reusable spring/field math where it is genuinely shared.
- `dither.py` remains responsible for pixel-pattern generation; the scene declares the coordinate anchoring policy.
- `compositor.py` remains the pure blend/compositing layer. Do not place scene-specific depth/occlusion simulation inside the generic Aseprite blend engine.
- `output_package.py` and `aseprite_io.py` remain authoritative for output packaging and native editing.

## 4.6 Scene evaluation dependencies are not the same as visual z-order

The latest review identified a concrete ordering defect in the current `render_scene_layers()` structure: layers are evaluated in ascending visual `z`, but some derived outputs depend on source geometry that appears later in that order. For example, a ground shadow or puddle reflection may need the final canopy/source mask even though the receiver/reflection layer has a lower visual z.

The implementation must separate **evaluation dependency order** from **final compositing order**.

Required conceptual model:

1. Parse and validate all layer/detail nodes and their IDs.
2. Build primary/rest geometry and independently evaluable source buffers.
3. Build a dependency graph for derived buffers such as:
   - cast/contact shadows;
   - occlusion masks;
   - sunlight shafts blocked by specified geometry;
   - source-linked reflections;
   - any later derived effect that depends on another derived effect.
4. Topologically evaluate derived nodes after their declared dependencies are available.
5. Reject dependency cycles with a clear `SpecError` such as `scene-layer-cycle`, including the cycle path/IDs in the diagnostic.
6. Preserve each output node's declared visual z-order and sort the final `PackageLayerSpec` list for compositing/export only after evaluation dependencies are satisfied.

A simple two-stage description (independent geometry, then derived buffers) is acceptable for the first vertical slice only if the dependency model can represent chains of derived effects. Do not hard-code an architecture that cannot represent a future derived node depending on another derived node.

Proposed dependency declarations include `source_layers` and `occlude_by_layers`, but these are conceptual names until the exact closed `pixelsmith-scene/1` schema is audited. The implementation must define:
- whether references may target root layers, detail IDs, or both;
- how masks and promoted details participate;
- whether a source is sampled before or after its local operators;
- whether hidden/transparent layers remain available as effect sources;
- what a shadow/reflection's own z means independently of its dependency order;
- cycle detection and deterministic evaluation ordering.

**Critical distinction:** topological evaluation order must never silently rewrite visual z-order, and visual z-order must never be used as a substitute for dependency ordering.

## 4.7 Do not implement a second generic system

Do not add a new top-level motion-plan model containing duplicate `timeline`, `loop`, `entities`, `constraints`, `lighting_dependencies`, `pixel_policy`, or override declarations if those concepts already belong to `spec.json`, `scene.json`, `visual_plan.json`, Choreography V1, or existing frame state.

The existing `pixelsmith-motion-plan/1` schema is closed. Add only the minimum additive field parameters justified by the spatial sampling experiment. The reviewer specifically identifies `direction_deg` and `origin_xy` as likely missing field descriptors; `wavelength_px` is already allowed by the current schema and needs its runtime semantics completed.

Motion hierarchy belongs in the visual-plan domain if the current schema supports it or through a carefully versioned visual-plan extension—not in an unrelated motion-plan top-level redesign.

# 5. Motion planning data model: preserve the existing closed contract

## 5.1 Existing schema is authoritative

The supplied snapshot already contains `src/pixelsmith/motion_plan.py` and the closed schema `pixelsmith-motion-plan/1`.

Do not replace it with a new 15-section schema. Revision 1.0's conceptual `version`, `timeline`, `loop`, `entities`, `constraints`, `lighting_dependencies`, and `overrides` top-level proposal would collide with `check_closed_keys` and duplicate responsibilities in other files.

Retain the current model and extend only where a demonstrated scene-field capability requires it.

## 5.2 Responsibility boundaries

| Concern | Existing owner | Rule |
|---|---|---|
| Frame IDs, base dependencies, durations, animation playback | `spec.json` / `AnimSpec` | Do not duplicate in `motion_plan.json` |
| Scene frames, layer/detail declarations, scene-level operators | `scene.json` | Keep scene object structure here |
| Composition, materials, focal hierarchy, declared visual intent | `visual_plan.json` | Put scene motion hierarchy here where schema extension is appropriate |
| Character action phases, beat/part contract | `choreography.json` / `choreo.py` | Preserve all 13 V1 phases |
| Procedural character motion operators and fields | `motion_plan.json` / `motion_plan.py` | Retain closed schema and current execution profiles |
| M1/M2 state, topology, ownership | `anatomy.py` / `layers.py` | Do not introduce parallel entity/constraint authority |
| Scene temporal QA and review expectations | `scene.json` / QA contracts | Do not add duplicate generic `qa_expectations` fields without proving need |

## 5.3 Minimal spatial-field extension

The existing `_FIELD_OPT` already includes `wavelength_px`, `speed_hz`, `cycles_per_loop`, `axis`, `strength`, `gust_amp`, `gust_freq_hz`, and `phase_rad`. It remains the starting point for one canonical definition/validation contract; `scene.py` must not grow a second independent field schema.

Potential additions:

- `direction_deg`;
- `origin_xy`.

These are **proposed**, not yet approved schema changes. Before adding them:

1. inspect all current consumers and field validators;
2. determine whether current `axis` can represent the necessary direction;
3. define units and coordinate system;
4. add positive and negative schema tests;
5. prove existing files load unchanged;
6. prove non-spatial legacy rendering is pixel-identical;
7. document defaults and migration behavior.

Do not add optional fields simply because they might be useful someday.

## 5.4 Motion hierarchy location

The reviewer recommends placing `motion_hierarchy` in `visual_plan.json`, where focal regions and visual structure already live. This is the preferred direction, subject to verifying the current closed visual-plan schema and avoiding a new duplicate authority.

The hierarchy should express:

- focal subject(s);
- primary movers;
- secondary movers;
- ambient movement;
- quiet/static regions;
- permitted exceptions;
- expected attention order.

Avoid raw frame-delta budgets as the only representation. A quiet focal subject can be intentional.

## 5.5 Hybrid authoring remains mandatory

Continue to combine:

- hand-authored key poses;
- discrete `.patch` edits;
- procedural secondary motion;
- scene environmental operators;
- local material effects;
- event-driven motion;
- post-operator artist corrections.

The system should choose the representation based on the visual task, not force every movement into one operator family.

# 6. Motion intelligence: from independent oscillators to coherent performance

## 6.1 Shared fields

A shared field answers: “What influence exists at this position and time?”

Multiple objects can read the same field but respond differently.

For example, a morning breeze should influence:

- the upper canopy;
- branch tips;
- individual leaf clusters;
- grass;
- hanging signs;
- loose cloth;
- surface ripples.

These objects should not all move identically. They should exhibit correlated response with different amplitudes, lag, stiffness, damping, attachment constraints, and directional sensitivity. A shared cause is not a lockstep instruction: the trunk may barely move, a major branch may bend slowly, a branch tip may have greater travel, leaf clusters may lag, and grass may react with a different time constant.

This produces a common cause without synchronized motion. The field is sampled through the canonical motion-field path; do not introduce a second `scene.fields` implementation that merely converts spatial position into per-operator phase offsets.

## 6.2 Field types to prioritize

The first vertical slice should prove only the fields required by `morning_park_sunrise`:

| Field | First use | Current status / work |
|---|---|---|
| Spatial wind | canopy, branch, leaf and grass propagation | Existing motion-plan field kind exists; spatial `(x,y)` sampling is the principal missing behavior |
| Wave/ripple | water/puddle surface and reflection motion | Existing `wave_ripple` operator and water-current field concepts exist; scene response and source coupling need validation |
| Impulse | localized ripple/splash or gust event | Existing impulse field/event concept exists; use only where the scene requires it |

Defer until the vertical slice proves a need:

- general-purpose noise fields;
- pulse fields;
- disturbance/body-interaction fields;
- arbitrary custom fields;
- reference-video periodic curve fitting.

The goal is not to permanently reject these capabilities. It is to avoid expanding the field vocabulary before the first spatial wind/water implementation produces clearly better output.

## 6.3 Material response profiles

A field is the cause; a response profile is how a thing reacts.

Examples:

### Foliage

- root/attachment remains constrained;
- branch motion is lower frequency and lower amplitude;
- tip motion is greater and lags the root;
- leaf clusters have limited local movement;
- gusts propagate spatially;
- silhouette changes remain intentional and stable;
- continuous canopy masses must be partitioned according to real branch/attachment structure or backed by valid underpainting;
- for branch-like bending, begin experiments with a wavelength substantially larger than the affected part span, then tune by native-size review. A proposed ratio such as four times the span is only a starting heuristic, not a universal rule.

### Cloth

- anchored edge remains fixed;
- free edge lags;
- motion bends along the length;
- damping depends on material weight;
- stops and direction changes include overshoot/settle;
- folds do not appear/disappear randomly.

### Water

- ripple propagates from an event or disturbance;
- neighboring samples remain spatially correlated;
- reflections respond to the same surface field;
- highlights do not independently crawl;
- looped water must close without a visible reset.

### Smoke and mist

- motion is broad, low-frequency, and spatially coherent;
- detail evolves without pixel boiling;
- density and shape changes are controlled;
- dither anchoring is stable;
- foreground occluders remain respected.

### Mechanical objects

- gears and linked parts obey angular relationships;
- parent/child pivots remain attached;
- movement can be periodic but should not look like unrelated oscillators;
- mechanical stops and impacts have intentional timing.

### Organic characters

- primary action is authored pose-to-pose;
- secondary motion follows the primary action;
- breathing, blinking, ears, tail, hair, and cloth use different rhythms;
- contact and planted parts remain stable;
- motion is designed for readability at native resolution.

## 6.4 Secondary motion

Support:

- lag;
- follow-through;
- overshoot;
- damping;
- spring response;
- chained part response;
- event-driven settle.

Important constraints:

- do not add secondary motion before primary action is readable;
- do not let secondary motion obscure the silhouette or face;
- do not apply spring response indiscriminately;
- use lower-frequency or higher-damping response for heavy/rigid parts;
- use greater lag for long, loose, lightweight parts;
- allow a hand-authored response where physical simulation looks worse.

## 6.5 Timing and spacing

Naturalness is not equivalent to high FPS.

The system must represent:

- anticipation;
- action;
- impact/hold;
- follow-through;
- recovery;
- slow-in/slow-out;
- deliberate holds;
- uneven spacing;
- one-shot versus cyclic motion.

Do not force equal frame durations.

Frame count, timing, and playback speed are separate parameters. A low-frame-count animation can be expressive if the poses and timing are strong. A high-frame-count animation can look mechanical if all frames are evenly interpolated.

## 6.6 Observation-based motion fitting

Observation-based fitting remains a promising future capability, but it is not required for the first scene-quality vertical slice.

Defer automatic reference-video period/phase/lag fitting until:

- spatial field sampling is proven;
- the material response model is stable;
- the current benchmark shows that hand-authored motion contracts are insufficient;
- a concrete reference-input workflow is defined.

For the current work, references can be inspected manually to estimate motion direction, broad period, amplitude, and order of response. Do not build a video parser or fitting framework solely because Pixelcore has one.

# 7. Pixel-aware temporal rendering

## 7.1 Continuous simulation, discrete output

The motion kernel may use continuous internal state for velocity, spring, and field calculations. The final artwork must obey the project's pixel policy.

The intended separation is:

- internal evaluation can be continuous;
- emitted pixel positions and samples obey integer-grid constraints;
- palette output obeys declared palette semantics;
- silhouette and topology constraints are checked after quantization.

Do not use ordinary subpixel anti-aliased rendering as a shortcut to smooth pixel animation.

## 7.2 Quantization chatter

A critical failure occurs when a continuously moving value oscillates around a half-pixel or pixel threshold. The rendered pixel can toggle repeatedly even though the underlying trajectory is smooth.

Investigate:

- deadband/hysteresis;
- stable rounding rules;
- quantization-aware motion planning;
- temporal error accumulation;
- motion-aware rasterization;
- deterministic tie-breaking;
- per-axis and per-part policies.

The existing MDS Rev 2 design discusses stateful spring evaluation and hysteresis. Reuse and verify that work instead of creating a competing implementation.

No single hysteresis value should be hard-coded for all sizes and materials. Calibrate by object scale and task class.

## 7.3 Local deformation

Deformation should be:

- anchored;
- ownership-masked;
- topology-aware;
- bounded;
- reversible or reproducible;
- traceable to source pixels;
- constrained by silhouette and contact;
- deterministic.

Candidate deformation families:

- anchored shear;
- bend/curve;
- local warp;
- squash/stretch;
- wave deformation;
- soft-body-like response;
- controlled smear for explicitly declared effects.

Do not assume ordinary `.patch` operations can express these safely. The Motion Operator System Rev 2 identifies a specific risk: compiling deformations to paint operations can destroy origin lineage and make motion-compensated diffs and repair dependencies unreliable.

The recommended direction is a minimal provenance-aware deformation operation integrated with existing M1/M2 state, subject to code audit.

## 7.4 Pixel topology and silhouette protection

After each transform, validate:

- no unintended detached one-pixel fragments;
- no unintended holes;
- no broken joint sockets;
- no lost attachment;
- no illegal part overlap;
- no unexpected outline discontinuity;
- no invalid underpaint reveal;
- no material-ramp contamination;
- no unexplained silhouette popping.

Not every isolated pixel is wrong. Explicitly permitted effects (sparkles, dust, debris, impact particles) must be declared and excluded from inappropriate body-integrity checks.

## 7.5 Palette and material stability

Palette explosion is a real visual-quality concern, but the implementation must respect OD-F's three-form output contract.

The existing output package supports separability modes including `independent_layer`, `delta_overlay`, and `baked_stage`. Form A composite output, Form B editable layers, and Form C `.aseprite` must reproduce the same intended image under the declared package semantics.

**Do not independently snap only Form A's composite after blending translucent layers.** That can create a Form A image that no longer matches the recomposite of Form B layers or Form C's native project.

Run a dedicated design experiment before selecting the strict-palette architecture:

- **Option A — Opaque indexed/ramp-quantized cels:** render fog, sunlight, and reflections as opaque palette colors with binary/Bayer coverage where visually acceptable.
- **Option B — Explicit baked stage:** represent post-composite palette treatment as an explicit `baked_stage` separability layer, while documenting what becomes less independently editable.
- **Option C — RGBA stylized mode:** allow partial alpha and intermediate colors in a declared RGBA mode; do not falsely claim strict indexed membership.

The final decision must compare visual quality, palette fidelity, editing semantics, and exact Form A/B/C parity. Test against the existing `pixelsmith package verify` and Aseprite parity checks.

Nearest-RGB snapping alone is not automatically adequate. It can flatten warm/cool material ramps and alter intended hue shifts. Test ramp-aware mapping and the behavior of dithered coverage before choosing a default.

Do not impose a universal 48-color limit. The scene's declared palette contract determines the allowed palette size and semantics.

## 7.6 Dither stability

The current `dither.py` already implements layer-anchored Bayer UVs. Do not describe the project as having no anchored dithering.

The missing requirement is an explicit, unambiguous anchoring policy for each effect:

- **Object/layer-space:** pattern travels with the object; appropriate for texture attached to a material.
- **Plane/world-space:** pattern is fixed in a shared scene plane; appropriate for fog or environmental fields tied to a world plane.
- **Screen-space:** pattern is fixed to the final canvas; appropriate only when screen-locked behavior is intentional.
- **Animated pattern:** the pattern itself moves or cycles intentionally.

Do not create a new mode until the existing `anchor_uv`, operator `uv_offset`, and `wrap_drift` behavior have been mapped and the Morning Park case is reproduced.

Temporal QA must separate:
- uncompensated screen-space toggles;
- object/plane-motion-compensated pattern instability;
- intended pattern motion;
- intentional sparkles/emissive events.

A moving object necessarily changes pixels at fixed screen coordinates. That is not automatically flicker. A valid flicker test must compare both screen-space behavior and motion-compensated/object-space behavior.

# 8. Scene lighting, depth, shadows, and reflections

## 8.1 Goal

Animated scenes should maintain coherent spatial relationships between:

- geometry;
- depth planes;
- occluders;
- light sources;
- light receivers;
- cast shadows;
- contact shadows;
- reflective surfaces;
- animated objects.

The goal is not to turn Pixelsmith into a full 2D game engine or clone Pixelcore's deferred WebGL renderer. The goal is to make the existing scene compositor visually coherent for the classes of scene Pixelsmith intends to produce.

## 8.2 Depth and occlusion

Audit `scene.py` and `compositor.py` before deciding how to represent depth.

The model should be sufficient to answer:

- which object is in front;
- which surface blocks a light shaft;
- which object casts a shadow;
- which layer receives light;
- which object is reflected;
- which motion plane an object belongs to.

Start with a practical 2.5D model: ordered planes, depth/occlusion masks, and explicit light interaction. Avoid unnecessary physically based rendering complexity.

## 8.3 Moving shadows

A moving caster should update its shadow dependency.

Shadow response can be stylized and need not be physically exact, but it must not contradict the object's movement.

Required cases:

- canopy motion changes ground shadow;
- moving character changes contact/cast shadow where appropriate;
- moving lamp changes its light pool;
- moving object over a reflective surface updates reflection.

## 8.4 Reflections

Reflections must be linked to:

- source object;
- reflective surface;
- surface orientation;
- motion field or object transform;
- opacity/attenuation;
- palette policy.

For puddles and water, use surface response rather than independently animating a reflection patch without reference to the source.

## 8.5 Artistic override

Physical coherence is a support for art direction, not an absolute law.

Allow explicit stylized overrides such as:

- exaggerated glow;
- nonphysical light shafts;
- simplified shadow shapes;
- selective reflections;
- deliberately static painted shadows.

Overrides must be declared and reviewable, not accidental consequences of layer ordering.

---

# 9. Choreography and character animation quality

## 9.1 Preserve the implemented Choreography V1 contract

The supplied snapshot already contains `src/pixelsmith/choreo.py` and the closed `pixelsmith-choreography/1` schema.

Its `V1_PHASES` contains **13 phases**:

- Action phases: `neutral`, `anticipation`, `strike`, `follow_through`, `recovery`.
- Cyclic/locomotion/breathing phases: `contact`, `down`, `passing`, `up`, `inhale`, `peak`, `exhale`, `settle`.

Do not describe V1 as a five-phase schema. The five primary action phases are only a subset.

Do not rebuild Choreography V1 in this project. Wave 0 must audit its current tests, examples, integration points, and owner acceptance status. Any new phase or schema field requires a separate versioned decision.

## 9.2 Verify quality, not implementation existence

The presence of `choreo.py` does not prove every target animation has passed visual acceptance. Preserve the existing Gate Q objective and determine which cases are actually complete, tested, and owner-accepted.

The three named cases in the W4 plan remain relevant acceptance targets:

- `examples/tree_enemy_remediated/anims/claw_strike_vslice`;
- `player_rigged/anims/sword_slash`;
- `player_rigged/anims/idle_breathe`.

The reviewer confirms the schema implementation, not necessarily signed owner acceptance for all three. Do not assume Gate Q is passed until the relevant `acceptance.json` records and visual review artifacts are checked.

## 9.3 Primary action first

For each character animation, retain the current authoring sequence:

1. approve the static master;
2. validate anatomy/layers and underpainting;
3. define action intent and choreography;
4. inspect key poses and silhouette strip;
5. refine action timing and body participation;
6. add in-betweens;
7. add secondary motion;
8. run structural and temporal QA;
9. inspect native-size playback;
10. obtain human acceptance.

Do not add a new character-motion subsystem for work already supported by the current M1/M2 and Choreography V1 pipeline.

## 9.4 Action-specific contracts

Retain action-specific behavior rather than applying a universal choreography template.

Examples:

### Slash
- anticipation and weight shift;
- weapon arc;
- shoulder/torso/hip participation;
- grip/contact continuity;
- impact/hold;
- follow-through;
- recovery.

### Thrust
- primarily linear weapon trajectory;
- torso/hip drive;
- clear extension and recoil;
- less lateral sweep than a slash.

### Claw swipe
- readable limb extension;
- shoulder/body support;
- clear contact moment;
- recovery and weight return.

### Idle breathing
- subtle body volume/position change;
- stable feet/base;
- independent blink timing;
- small secondary ear/tail motion;
- no unnecessary whole-sprite bob.

### Walk/run
- planted contact;
- correct foot spacing;
- body weight transfer;
- arm/leg counter-motion;
- cadence matched to travel speed;
- no foot sliding.

## 9.5 Preserve M1/M2

Use current M1 and M2 capabilities where appropriate. Do not force all assets into a complex layered rig; do not flatten a rig where depth/underpainting interactions matter.

# 10. Temporal QA and motion diagnostics

## 10.1 Keep the four-tier QA model

The existing quality architecture is valuable and should be preserved:

- **Tier 1 — Deterministic invariants:** exact structural and data correctness.
- **Tier 2 — Authoritative contracts:** explicit requirements declared by the asset/scene.
- **Tier 3 — Calibrated heuristics:** suspicious patterns that require context and calibration.
- **Tier 4 — Artistic judgment:** human assessment of naturalness, appeal, readability, rhythm, and style.

Never promote a heuristic to authoritative failure without evidence. Never convert missing evidence into `PASS`.

## 10.2 Temporal QA categories

### A. Frame integrity

- dimensions and frame count;
- frame duration;
- palette validity;
- alpha behavior;
- layer and ownership invariants;
- provenance completeness.

### B. Temporal stability

- A-B-A flicker;
- repeated toggling;
- shimmer/boil;
- palette drift;
- dither crawl;
- detached-part pop;
- silhouette instability.

### C. Kinematics

- per-step displacement;
- velocity;
- acceleration;
- jerk;
- angular velocity;
- abrupt reversals;
- trajectory discontinuity;
- period and phase consistency.

### D. Motion semantics

- key-pose distinctness;
- action-phase clarity;
- planted contact;
- attachment stability;
- parent/child relationship;
- expected secondary lag;
- event timing.

### E. Scene coherence

- shared-field correlation;
- spatial propagation;
- quiet-zone compliance;
- motion hierarchy;
- moving shadow consistency;
- reflection consistency;
- occlusion correctness.

### F. Loop quality

- position continuity;
- velocity continuity;
- acceleration continuity where relevant;
- phase closure;
- event closure;
- no visible reset;
- stable playback duration.

### G. Motion Coverage Integrity

The purpose is to detect unintended exposure inside a region that the asset author explicitly declares must remain visually covered during motion. The check must be **motion-aware**: a rest-pose mask must not be compared at unchanged screen coordinates against later frames and interpreted as tearing.

Required semantics:

- Define coverage at the narrowest useful scope: semantic region, detail, or layer mask. Do not automatically treat every alpha-opaque pixel in a whole layer as a sealed shape.
- Define an authored protected-region mask in the region's canonical object/part coordinate space. Preserve intentional negative space as unprotected pixels/regions.
- For each frame, derive the **expected protected footprint** from validated per-frame motion correspondence (or a proven equivalent mapping) applied to the authored protected-region mask. The expected reference may use the renderer’s declared transform parameters, but must not simply reuse the same pointwise rasterized output being evaluated when that would make the check self-referential. Do not reuse the Frame-0 screen-space mask unchanged.
- Exclude a configurable contour band in canonical region space before transport, so legitimate silhouette/edge movement is not confused with an interior coverage defect. The erosion kernel, radius, connectivity, and coordinate space must be recorded.
- Compare the transported expected footprint with actual rendered coverage for that protected region. A missing expected pixel is a coverage-loss candidate; it becomes a Tier 2 failure only when the contract and mapping are valid and the pixel is not satisfied by declared supporting underpainting.
- Keep two findings distinct: (1) **layer/region coverage loss**, which diagnoses the moving part; and (2) **composite semantic exposure**, which determines whether the gap reveals an unrelated background or is properly supported by declared underpainting.
- A lower-z layer is valid backing only when the region's explicit coverage/underpaint contract identifies it as backing for that protected region (for example, an explicitly linked canopy-core underpaint). An arbitrary opaque sky, ground, or unrelated background is not valid backing merely because it makes final composite alpha opaque. Matching material labels alone are not sufficient unless the authored contract explicitly links the layers/regions.
- A declared backing layer must actually cover the candidate pixel at that frame and have the correct spatial/z relationship. Report which backing relationship satisfied each pixel.
- A layer-level `allow_holes: true` may permit undeclared gaps and inferred openings, but it must **not override a stricter explicitly protected subregion contract**. Legacy scenes without a new explicit coverage contract retain their current behavior.
- If a frame's transform/deformation cannot be mapped reliably into the protected region's canonical space, return `INDETERMINATE` for that region/frame. Do not apply a Tier 2 failure based on fixed-coordinate mask comparison or guessed optical flow.
- Report the mapping method and confidence/status, expected and actual masks, per-frame missing-pixel counts, affected frame indices, coordinates, region IDs, backing classification, and overlay/contact sheet.

**Coverage-oracle selection rules (required; do not preselect one universal detector):**

1. **Multi-part continuous assembly:** author the protected interior on the united assembly's canonical rest-pose silhouette, not independently on each moving child. Preserve intentional negative-space regions as exclusions. Derive the expected footprint using the assembly's validated common/bulk transform only; do not transport the expected mask through each child's differential sway/rotation and then compare it with the same children, because that can reproduce the very seams being tested. Compare the bulk-transported expected interior against the union of actual rendered child coverage and explicitly linked backing coverage. If the assembly has no separable, validated bulk transform, return `INDETERMINATE` rather than inventing one.
2. **Contour reserve:** exclude a configurable contour band in canonical assembly space to avoid treating ordinary silhouette motion as an interior defect. A candidate reserve may account for the maximum validated differential displacement plus rasterization margin, but it must be measured and bounded. Always report the original protected area, retained area, reserve radius/kernel, and retained-area ratio. If erosion empties the protected region or removes so much area that the check becomes vacuous, return `INDETERMINATE` or require the author to define a better region; never interpret an empty mask as a pass.
3. **Single-part rigid transform:** a canonical authored mask may be transformed as an independent reference for the rigid-motion control. Because applying the exact same rasterizer to both the protected subset and the rendered source mask is set-monotone and can become tautological, the injected-defect fixture must introduce loss after the reference footprint is generated and prove that the detector catches it. Do not claim this test detects every renderer-internal failure.
4. **Single-part non-rigid deformation:** do not compare a protected subset transported through the exact same pointwise inverse-lookup rasterizer against the output of that rasterizer and treat an empty difference as proof of continuity. The expected-coverage oracle must be independently derived from authored continuous/support semantics or another validated continuity model, then compared with actual rendered coverage. Candidate approaches include a continuous/deformation-space coverage oracle, a conservative swept-support model, and topology/connectivity invariants. Each candidate requires positive and negative fixtures before selection.
5. **Morphological closing:** may be evaluated as a diagnostic candidate for bridging rasterization-scale seams, but is not the default or normative detector. It can erase intentional openings, bridge unrelated components, or miss defects outside its structuring element. Record kernel shape/radius and test it against intentional negative space, separate adjacent objects, narrow gaps, and injected tears. A closing result alone cannot promote a finding to Tier 2.
6. **Independent-oracle requirement:** where expected coverage is derived from the same pointwise raster operation as actual coverage, explicitly mark the method `SELF_REFERENTIAL` and do not use it as a hard acceptance test. A validated independent expected-coverage oracle is required for Tier 2 enforcement. Otherwise retain Tier 3 advisory or `INDETERMINATE`.

Severity:

- **Tier 2 contract failure:** a region explicitly declared as sealed/coverage-protected has missing coverage under a validated frame mapping and an independent expected-coverage oracle, and no declared valid backing contract accounts for it. A `SELF_REFERENTIAL` oracle is never sufficient for Tier 2.
- **Tier 3 advisory:** a detector infers a possible hole without an explicit contract, or reports a fixed-coordinate/rest-pose exposure candidate that has not been motion-compensated.
- **Indeterminate:** the required transform/deformation correspondence or backing semantics cannot be established reliably.
- **No finding:** intentional gaps, unprotected boundaries, particles, or transparent shapes whose semantics permit openings; also no composite exposure defect where a declared, semantically valid underpaint supports the region.

The plan does not prescribe a final JSON key or implementation API. Wave 0 must inspect current scene/layer/mask semantics before any schema proposal. All new contract fields must be optional and leave legacy scenes unchanged. The `allow_holes` interaction and explicit valid-backing relationship must be covered by tests before an enforcement tier is chosen.

### H. Temporal Pixel Churn

Measure pixel-change activity as a diagnostic distinct from A-B-A flicker and step-velocity spikes. The metric contract must distinguish alpha/coverage change, visible color contribution, raw screen-space movement, and motion-compensated residual change.

Required outputs:

1. **Alpha/coverage churn:** count pixels whose alpha changes by more than a declared alpha threshold. Report cel/layer opacity changes separately rather than silently mixing them into pixel-level activity.
2. **Visible-color churn:** compare visible color contribution (use a documented compositing or premultiplied-alpha representation) only where the pixel is visible in at least one of the compared frames. RGB bytes under alpha zero must not count as visible-color churn. For partial alpha, the metric must account for alpha's effect on visible contribution.
3. **Composite churn:** compare the actual final-composited frame pixels, not raw hidden layer RGB. Record whether the metric is evaluated over the full canvas or a declared support mask.
4. **Raw screen-space churn:** measure changes without object-motion compensation. This captures visible screen-space change, including coherent translation.
5. **Motion-compensated residual churn:** report only where an exact or validated transform/correspondence maps the same source pixels between frames. A mathematical inverse transform alone is insufficient if rasterization, quantization, occlusion, or topology changes invalidate pixel correspondence.

Metric contract and denominator:

- For a layer pair, the primary support mask is the union of pixels visible in either frame (`alpha > alpha_epsilon` in frame A or B); report its pixel count and the threshold used. Count alpha changes and visible-color changes separately, then provide a documented combined changed-pixel count only if the combination rule is explicit.
- For the final composite, report the changed-pixel count and both the full-canvas denominator and any optional declared-region support denominator. Do not silently switch denominators between runs.
- For historical comparability, the reviewer-reported `mean changed RGBA pixels per step / sequence-wide ever-opaque union` may be emitted as a **legacy raw RGBA ratio**. It is not the canonical visible-color metric because it can count RGB changes in fully transparent pixels and uses a different support denominator.
- Include per-step counts/ratios, sequence summary distributions, representative heatmaps, frame count, loop seam inclusion, alpha epsilon, color-distance threshold, opacity handling, denominator, support mask, and effect-class annotation.

Motion-compensation status:

- Use exact renderer transforms/correspondence only when the transform maps the same underlying pixels and the compensation has been validated against a rigid-translation control.
- Do not add heuristic optical-flow estimation to `qa.py` as a substitute for missing provenance/transform data.
- For arbitrary `.patch`/sprite frame sequences without a reliable source-pixel mapping, emit raw churn and mark motion-compensated residual churn `INDETERMINATE` (or `NOT_AVAILABLE` with a reason); never silently report zero residual.
- A/B tests must include an exact rigid-translation control, a static control, partial-alpha content, fully transparent pixels with changing hidden RGB, cel-opacity variation, and a patch-driven sequence without transform metadata.

Do not define a universal “good” churn percentage. Translation of a solid object can produce raw screen-space churn while remaining perfectly coherent; water may legitimately have high residual churn; cloud texture may have high residual churn that warrants review. Keep churn report-only until calibration demonstrates useful separation between clean and defective cases.

## 10.3 A-B-A flicker

A-B-A is a useful detector for a specific one-frame toggle pattern, but it is not a complete temporal-quality metric. Its comparison representation must agree with §10.2 H; raw RGBA-byte equality is retained only as a separately named legacy diagnostic.

The implementation must:

- inspect composite frames and individual layers;
- account for intentional effects;
- distinguish **screen-space A-B-A** from **motion-compensated object-space A-B-A**; the latter is available only when source-pixel correspondence is validated;
- canonicalize fully transparent samples for measurement (e.g. set RGB contribution to zero when alpha is at/below the declared visibility epsilon) or compare a documented premultiplied visible-contribution representation; do not mutate source PNGs or rendering buffers merely to normalize a metric;
- compare alpha/coverage transitions separately from visible-color contribution. For partial alpha, compare the documented premultiplied/composited contribution and report alpha changes independently; do not use straight RGB bytes alone;
- report event units explicitly: (a) **pixel-frame event occurrences** summed over frames and (b) **unique pixel coordinates** affected at least once. Do not label the former as a count of unique pixels;
- report cel/layer opacity changes separately from per-pixel cel changes, and include final-composite behavior where opacity animation is visible;
- report affected regions, frame indices, severity, and evidence images;
- avoid false positives on intentional sparkles, blinking, or rapid effects.

For a three-frame A-B-A test at a fixed screen coordinate, define the compared sample as a documented visible-state representation containing alpha and premultiplied color contribution (with the chosen quantization/threshold). A screen-space event occurs when the middle sample differs from both neighbors while the two neighbor samples match under that representation. A motion-compensated event uses the same rule only after all three samples have been mapped to validated corresponding source locations. If mapping is unavailable, report screen-space A-B-A and mark object-space A-B-A `INDETERMINATE`.

Any RGB differences under alpha zero may be counted in the legacy raw-byte report but must not count as visible-color A-B-A. The v3.0 proposal's suggested thresholds (including `<500` total events or zero pixels with repeated toggles) are **candidate thresholds only**. Calibrate them on clean and intentionally defective examples before making them hard gates.

## 10.4 Step-velocity spike

A max/median changed-pixel ratio can identify abrupt changes, but it is sensitive to legitimate impulses and sparse motion.

Therefore:

- calculate per entity/layer and per region;
- distinguish impulsive events from cyclic movement;
- use trajectory-aware metrics where possible;
- compare against task-class baselines;
- report raw distributions, not only pass/fail;
- allow explicit event annotations.

The AI v3.0 proposed ratio `2.5×` is a starting hypothesis, not a universal acceptance threshold.

## 10.5 Motion energy and focal hierarchy

Measure motion energy by:

- focal entity;
- secondary entity;
- ambient region;
- static/quiet region.

Do not require the hero to move more than every background layer. A still focal subject may be the correct artistic choice. Instead, check whether motion supports or competes with the declared focal hierarchy.

The QA question is not “does the hero move the most?” but “does the movement direct attention as the visual plan intends?”

## 10.6 Jerk and acceleration

Add diagnostics for:

- displacement per frame;
- velocity changes;
- acceleration;
- jerk;
- angular equivalents;
- per-pixel and per-object trajectories.

A sequence can avoid A-B-A flicker and still feel mechanical due to abrupt acceleration or poor timing.

Do not use a single numerical jerk limit for all animation classes. Calibrate by scale, frame duration, and motion type.

## 10.7 Loop closure

For a loop, matching the first and last image is not enough.

Evaluate:

- position at seam;
- velocity at seam;
- acceleration at seam when applicable;
- periodic field phase;
- spring state convergence;
- event wrap behavior;
- frame-duration consistency.

For cyclic stateful solvers, use a deterministic cyclic initialization or warm-up/convergence method. Do not rely on arbitrary state inherited from a previous render session.

## 10.8 Review pack: extend what exists

The supplied snapshot already has `review_pack.py` for animation specs. It supports native/enlarged playback, slow motion, frame stepping, contact/diff/MC-diff, silhouette strips, M2 layer visibility, QA verdicts, provenance inspection, and hash-bound human acceptance.

Do not build a second animation review tool.

The actual gap is extending this review experience to `pixelsmith-scene/1` with:

- scene timeline playback at native 1× and nearest-neighbor enlarged scales;
- scene frame stepping;
- per-layer visibility toggles;
- composite and per-layer A-B-A heatmaps;
- separate uncompensated and motion-compensated temporal diagnostics;
- per-frame changed-pixel/velocity summaries;
- focal and material-region crops;
- palette and dither reports;
- Motion Coverage Integrity overlays and region/frame summaries;
- raw and motion-compensated Temporal Pixel Churn summaries with metric metadata;
- occlusion/shadow/reflection inspection;
- a scene-specific human acceptance artifact.

Keep the existing animation review behavior backward-compatible. The scene review should reuse the same visual-review principles, not duplicate the existing HTML machinery unnecessarily.

# 11. AI agent workflow redesign

## 11.1 The agent's job

The agent should not jump from prompt to frame patches.

It should:

1. understand the user's desired visual result;
2. inspect existing assets and project constraints;
3. build or update the visual plan;
4. identify what should move and what should remain still;
5. classify motion by cause and material;
6. choose authored poses versus procedural operators;
7. produce a first readable version;
8. inspect the actual animation;
9. diagnose defects;
10. perform bounded repairs;
11. generate review evidence;
12. report verified and unverified claims honestly.

## 11.2 Required planning questions

For each animation or animated scene, the agent must resolve:

- What is the focal subject?
- What is the intended action or atmosphere?
- Which objects are static?
- Which objects move?
- What causes each movement?
- Which objects share a cause?
- What is the primary motion?
- What is secondary motion?
- What is the material response?
- What are the anchors and constraints?
- What is the expected timing?
- Is the output a loop or one-shot?
- Which pixel/palette constraints apply?
- What regions require visual review?

If a critical answer is unknown, the agent must label it as an assumption or ask the user. It must not silently invent a physical relationship that changes the intended performance.

## 11.3 Motion contract generation

For every moving entity, generate a compact, inspectable record:

- entity ID;
- motion role;
- driver/field;
- operator;
- anchor/pivot;
- response parameters;
- expected trajectory or key poses;
- timing;
- allowed deformation;
- palette/material behavior;
- QA expectations;
- confidence/source.

Do not create a record for every decorative pixel. Use semantic entities and meaningful groups.

## 11.4 Prompt policy

Prompts should specify mechanics and acceptance criteria, not just adjectives. The agent must inspect existing motion-plan and scene capabilities before choosing a representation; it must not create per-pixel patch dumps for recurring continuous effects when an existing operator can express the motion.

Weak:
> Make the leaves move naturally.

Stronger:
> Use one spatially coherent breeze. The main branch responds first with restrained bending; outer branches lag; leaf clusters respond with smaller delayed motion. Keep roots anchored, preserve cluster silhouettes, avoid independent random oscillation, and ensure the ground shadow follows the canopy's motion.

The prompt is not a substitute for engine support. If the requested behavior cannot be represented, the agent must state the limitation and propose an engine-level capability rather than hallucinating success.

## 11.5 Incremental authoring order

For scenes:

1. composition and focal hierarchy;
2. planes and depth;
3. static material/lighting blockout;
4. occlusion and masks;
5. primary moving entities;
6. shared environmental fields;
7. material responses;
8. secondary details;
9. dynamic shadows/reflections;
10. palette and temporal stability;
11. review and repair.

For characters:

1. approved master;
2. anatomy and layers;
3. action intent;
4. key poses;
5. silhouette review;
6. primary motion;
7. contact/attachment validation;
8. secondary motion;
9. temporal QA;
10. native-scale review.

## 11.6 Review-round discipline

After each meaningful group of changes:

- render the full sequence;
- inspect native-scale playback;
- inspect relevant crops;
- check the motion diagnostics;
- record the three most important defects;
- fix the highest-impact defect first.

Do not polish small details while major action, silhouette, timing, or focal hierarchy remains wrong. Record why a repeated continuous effect is represented as patches rather than operators; unexplained mass patch authoring is a review warning, not an automatic hard failure.

## 11.7 Agent honesty

The agent must distinguish:

- implemented;
- rendered;
- technically checked;
- visually inspected;
- human-approved;
- not verified.

A passing test suite is not a visual sign-off. A screenshot is not proof of animation quality. A plan is not an implementation.

---

# 12. Reference intelligence and motion-from-reference

## 12.1 Reference classes

Support separate reference roles:

- composition/layout reference;
- style reference;
- palette reference;
- anatomy/structure reference;
- material reference;
- motion reference;
- lighting reference.

Do not let a style reference override the user's subject or composition unless explicitly requested.

## 12.2 Motion reference extraction

A future reference-analysis workflow may extract:

- frame sequence and durations;
- moving regions;
- stable anchors;
- object trajectories;
- key poses;
- period;
- amplitude;
- phase;
- lag;
- timing/easing;
- material response clues.

The extracted data must include confidence and be inspectable.

## 12.3 Human-confirmed hypotheses

Automatic segmentation and motion estimation are hypotheses, not ground truth.

For uncertain references:

- show detected regions;
- show proposed parts/anchors;
- show trajectories;
- mark low-confidence areas;
- require confirmation before using them as authoritative constraints.

## 12.4 Reference library quality

Keep references curated, task-routed, and traceable. Do not add large collections merely to increase count. Each reference should teach a specific visual or motion principle and have a clear provenance/licensing status.

---

# 13. Flagship reconstruction: `morning_park_sunrise`

## 13.1 Why this scene matters

`morning_park_sunrise` is an active development/validation target, not a held-out benchmark task. Never count it as evidence of generalization or as an uncontaminated blind win against Pixelcore. Freeze the original output as the baseline, then use the scene to develop and validate the vertical slice.

The scene is a useful stress test because it combines:

- architecture;
- cat focal subject;
- trees and foliage;
- clouds and sky;
- water/puddles;
- reflections;
- sunlight;
- mist;
- foreground grass;
- multiple depth planes.

It can test whether the new architecture coordinates different materials and motion roles without turning the scene into an everything-moves demo.

## 13.2 Proposed motion hierarchy

### Focal zone — cat

The cat should remain the primary attention anchor.

Possible restrained motions, only if consistent with the desired mood:

- subtle breathing;
- one small ear/tail adjustment;
- occasional blink;
- slight weight shift.

Do not add excessive whole-body bobbing. The cat's stillness may be intentional.

### Primary environmental zone — clouds and sunlight

- broad, slow cloud drift;
- coherent sun/sky evolution;
- no abrupt pixel-volume spikes;
- light rays respect occlusion;
- changes remain subtle enough not to dominate the cat.

### Secondary zone — canopy and foliage

- one canonical shared breeze field;
- trunk/root constraints;
- branch response with longer, bending-oriented spatial variation;
- delayed leaf-cluster or sprig response;
- restrained amplitude and materially distinct response;
- explicit coverage/underpainting policy for any continuous canopy region;
- moving shadow dependency.

Do not assume the best version keeps the entire canopy static. Compare three authoring structures: (A) current independently moving clumps; (B) a stable core with a small number of moving outer sprigs; and (C) topology-aware branches/leaf groups with sufficient underpainting. A/B/C are experiments, not permanent renderer modes.

### Surface zone — puddles

- small ripple events;
- reflections respond to water surface and scene objects;
- no independent reflection flicker;
- highlights remain palette-stable.

### Quiet/rest zone

Architecture, distant skyline, major trunks, and large lawn areas should remain mostly still unless the scene's visual plan explicitly says otherwise.

## 13.3 Rebuild sequence

1. Freeze the existing scene files, output frames, GIF/APNG, manifests, exact frame durations, loop behavior, and input hashes.
2. Produce deterministic forensic measurement scripts and archive machine-readable baseline JSON, including metric definitions and environment details.
3. Reproduce the reported A-B-A, palette, cloud step, operator-count, canopy-coverage, and churn measurements. Reconcile the discrepancies listed in §1.6; do not select one reported number without reproducing it.
4. Confirm the visual-plan focus and intended motion hierarchy.
5. **Before source changes**, create scratch-copy visual experiments for canopy structure: current independent clumps; stable core plus moving sprigs; topology-aware branches/leaf groups with underpainting. Keep artwork, timing, resolution, loop, and review scale constant. Randomize presentation labels for blind review.
6. Evaluate the structural variants at native 1× first and enlarged nearest-neighbor scales second. Preferred evidence is a blind review by at least three independent raters plus the owner; record preference, ghosting, static specks, tearing under matched periodic motion, and silhouette readability. If independent raters are temporarily unavailable, a blind native-1× owner review may select a **provisional development path** for a bounded Wave 1 prototype only. Record it as `PROVISIONAL OWNER SELECTION`, preserve the unselected variants, and do not call it independently validated, a final default, or benchmark evidence. Before promoting a structure to flagship/default status or making a quality claim, obtain at least three independent raters plus owner review. If the owner result is uncertain or variants are indistinguishable, mark the experiment inconclusive and do not force a selection. This Wave 0 result selects or rejects a **structural partition**, not the final naturalness of wind-driven motion. If underpainting creates visible ghosting or a rigid-looking tree, do not promote it as the default; replan toward topology-aware re-authoring.
7. Extend the existing canonical motion field sampler to spatial coordinates and connect it to scene detail/layer operators through a thin adapter. Do not introduce a duplicate scene-level field implementation. After the shared spatial field is driving the selected structure, repeat the motion-naturalness review; do not infer the final wind result from the pre-field A/B/C experiment.
8. Add an opt-in, contract-driven Motion Coverage Integrity check. Validate both region/layer coverage and visible final-composite holes; do not treat inferred gaps as hard failures.
9. Measure raw and motion-compensated Temporal Pixel Churn for cloud, rays, canopy, puddles, and control/static layers. Use the results to identify redraw patterns, not to impose a global threshold.
10. Test coherent cloud-shape drift and stable ray geometry/texture against the current implementation. Keep these as effect-specific authoring choices; do not mandate whole-object movement or disable all ray animation.
11. Add appropriate object/plane/screen dither semantics and inspect rotation quality; do not preselect RotSprite.
12. Add depth-aware sunlight occlusion, moving shadow response, and source-linked planar reflections upstream of the generic compositor.
13. Resolve palette behavior through OD-F-preserving experiments, not an isolated composite snap.
14. Rebuild the scene with restrained motion roles and an intentional quiet zone, retaining the original timing unless timing is the explicit experimental variable.
15. Generate a scene review pack and compare at native 1× and enlarged nearest-neighbor scales.
16. Perform repair rounds based on observed defects, not only numeric warnings.
17. Obtain owner visual acceptance.
18. Use separate frozen held-out scenes/tasks for benchmark generalization.

## 13.4 Flagship acceptance

Do not accept solely because numeric thresholds pass.

Acceptance requires:

- native-size scene remains readable;
- cat remains the intended focal anchor;
- cloud and foliage motion is coherent;
- leaves do not boil or flicker;
- explicitly coverage-protected canopy regions have no unintended interior exposure under validated per-frame correspondence; intentional openings are not flagged, and indeterminate mappings are not misreported as passes or failures; declared underpainting is distinguished from unrelated opaque backdrop exposure;
- canopy structure A/B review shows a native-size improvement over the frozen baseline, or the system retains the baseline structure and records why alternatives failed;
- Temporal Pixel Churn is reported by effect class and interpreted alongside playback, not reduced to a global pass/fail percentage;
- puddle reflections are visually linked to the water/source;
- moving foliage has coherent shadow response;
- palette policy is obeyed;
- no accidental light-through-occluder defects;
- loop is visually continuous;
- human reviewers rate the result as an improvement over the frozen baseline.

---

# 14. Benchmark and competitive proof

## 14.1 Benchmark principles

A valid benchmark must:

- use frozen tasks and inputs;
- compare equivalent constraints;
- separate development, validation, and held-out tasks;
- use blind human review;
- include multiple raters;
- report variance and disagreement;
- record human intervention and repair effort;
- preserve source prompts and outputs;
- avoid tuning on held-out tasks;
- report inconclusive results honestly.

Do not claim “better than Pixelcore” based on one showcase scene.

## 14.2 Benchmark groups

Retain and refine the existing 30-task master benchmark direction where its task definitions and artifacts remain valid.

At minimum, cover:

1. static sprite creation;
2. character/creature animation;
3. complex pixel editing;
4. semantic anatomy;
5. layered character motion;
6. environmental scene animation;
7. lighting/material response;
8. reference-to-scene translation;
9. repair and editability;
10. production export.

The 12-task pilot can remain a smaller early evaluation set if the existing split and manifests are still valid. Do not replace or mutate frozen held-out assets without an explicit benchmark revision.

## 14.3 Dedicated animation benchmark

Include diverse motion archetypes:

- idle breathing;
- walk/run;
- jump/fall/land;
- slash/thrust/claw action;
- tail/hair/cloth secondary motion;
- foliage in wind;
- water ripple/reflection;
- cloud/mist movement;
- mechanical gears;
- lighting/shadow transition;
- seamless ambient loop;
- one-shot impact or splash.

This prevents the system from overfitting to a single type of animation.

## 14.4 Comparison arms

For a fair comparison, compare:

- **A — Current Pixelsmith baseline**;
- **B — Pixelsmith with the proposed motion/quality improvements**;
- **C — Pixelcore**.

Use the same:

- brief;
- input/reference;
- canvas size;
- palette constraints;
- output duration;
- target style intent;
- allowed human intervention;
- review conditions.

Where a tool cannot satisfy a constraint, record that as a capability limitation rather than silently changing the task.

## 14.5 Human scoring rubric

Use a 1–5 scale for:

- visual appeal;
- native-size readability;
- silhouette consistency;
- motion naturalness;
- timing and rhythm;
- material response;
- temporal cleanliness;
- loop quality;
- editability/workflow usefulness.

Each rater should provide short evidence notes for low scores and critical defects.

Use at least three independent raters for a serious competitive claim. The owner can be one rater but should not be the only one.

## 14.6 Quantitative measures

Candidate measurements:

- changed pixels per frame;
- A-B-A events;
- repeated toggle pixels;
- displacement/velocity/acceleration/jerk;
- silhouette overlap and boundary changes;
- palette drift;
- detached component count;
- joint/contact validity;
- motion energy by hierarchy region;
- loop seam trajectory difference;
- reflection/shadow dependency consistency.

These metrics diagnose and compare. They do not replace human judgment.

## 14.7 Competitive claim policy

Use narrow, evidence-supported claims:

- “Pixelsmith outperforms baseline on layered, editable character animation under the tested tasks.”
- “Pixelsmith has stronger pixel-level provenance and localized repair in the tested workflows.”
- “Pixelsmith's scene animation is rated more coherent by blind reviewers on the selected environmental tasks.”

Do not claim general superiority if the sample is narrow or the confidence interval is weak.

---

# 15. Roadmap: four quality-first waves

The independent reviewer correctly identified that the previous eight-wave roadmap scheduled already-implemented systems as future work. This revision uses four waves, but each wave remains evidence-gated and detailed. Existing capabilities are verified and reused, not rewritten.

## Wave 0 — Snapshot Forensics, Existing-Capability Audit, and Frozen Baseline

**Priority:** P0  
**Purpose:** determine the exact current state and reproduce the defects before touching the engine.

### Work

- Record ZIP/Git SHA, current branch, package version, and working-tree state.
- Reconcile all existing plans, including MDS Rev 2, Smoothness/Brief, W4 Gate Q, Scene Motion v3.0, and current product-improvement wave reports.
- Verify existing tests and behavior for:
  - `motion_plan.py`;
  - `motion_ops.py`;
  - `anim.py::resolve_frames()`;
  - `choreo.py`;
  - `scene.py`;
  - `dither.py`;
  - `qa.py`;
  - `review_pack.py`;
  - `output_package.py`;
  - `aseprite_io.py`.
- Run the full test suite in the owner's development environment. Record failures rather than silently treating the test suite as green.
- Run focused test groups:
  ```bash
  pytest tests/test_motion_plan.py tests/test_motion_ops.py tests/test_motion_wave2.py -q
  pytest tests/test_choreo.py tests/test_gate_q_animations.py -q
  pytest tests/test_scene.py tests/test_dither.py tests/test_visual_qa_upgrade.py -q
  pytest tests/test_review_pack.py tests/test_output_package.py tests/test_aseprite_io.py -q
  ```
- Run current scene checks and package build:
  ```bash
  pixelsmith plan check examples/morning_park_sunrise/visual_plan.json --strict
  pixelsmith scene check examples/morning_park_sunrise/scene.json --visual-plan examples/morning_park_sunrise/visual_plan.json
  pixelsmith scene build examples/morning_park_sunrise/scene.json -o out/morning_park_baseline --visual-plan examples/morning_park_sunrise/visual_plan.json --qa
  pixelsmith package verify out/morning_park_baseline
  ```
- Inspect actual sequences, durations, loop tags, and final playback; do not infer animation behavior from a still image.
- Reproduce the reviewer-reported pixel measurements using archived scripts and machine-readable JSON.
- Reconcile the second Scene Motion Quality assessment's inconsistent operator counts (44/46), first-frame color counts (254/272), and canopy-hole counts (summary range 122–282 versus detailed min/mean/max 72/107/169). For each, record exact input hash, layer/frame scope, mask/threshold, alpha/compositing stage, counting rule, and script version. Mark irreproducible figures `UNREPRODUCED`; do not choose one by convenience.
- Establish a reproducible Temporal Pixel Churn and A-B-A metric contract before comparing percentages: pair-union/support denominator, full-canvas composite denominator, alpha epsilon, visible-color threshold, premultiplied/visible contribution, RGB-under-zero-alpha handling, per-layer/composite scope, separate cel/layer/cel-opacity reporting, transform compensation, loop-seam inclusion, and effect-class annotation. Preserve the reviewer-reported `ever-opaque-union` RGBA ratio only as a legacy comparison metric. For A-B-A, report pixel-frame event occurrences separately from unique affected pixel coordinates; test partial alpha and alpha-zero RGB changes without mutating source render buffers.
- Build Motion Coverage Integrity fixtures before selecting an enforcement rule: (a) a rigid object that legitimately translates; (b) a real injected hole introduced after the independent expected footprint is generated; (c) intentional negative space; (d) valid explicitly linked underpainting; (e) an unrelated opaque sky/ground backdrop that must not count as valid backing; (f) a protected region inside a layer with `allow_holes: true`; (g) an unsupported/ambiguous deformation mapping that must return `INDETERMINATE`; (h) a multi-part assembly whose child parts receive differential transforms while the expected continuous interior follows only a validated assembly bulk transform; (i) a single-part non-rigid deformation where renderer-identical pointwise transport is shown to be self-referential; (j) a morphological-closing false-positive control with intentional openings or adjacent independent objects; and (k) a contour-reserve case where erosion leaves too little protected area and must not silently pass.
- Freeze the original scene timing and playback metadata. Do not change FPS or loop duration to make the first structural comparison appear smoother.
- Verify Choreography Gate Q acceptance records; distinguish code/test completion from owner visual acceptance. The `claw_strike_vslice` path in this snapshot is `examples/tree_enemy_remediated/anims/claw_strike_vslice`, not `examples/tree_enemy/anims/claw_strike_vslice`.
- Verify the visual-reference-library test state; do not assume that `tests/test_prompts.py` currently fails because of `references/visual_raw/`.
  - The independent reviewer reports that `skills/pixelsmith/references/visual.zip` contains 102 files with SHA-256 hashes exactly matching the 102 files under repository-level `references/visual_raw/`.
  - The current `skills/pixelsmith/references/visual-index.md` has zero catalog rows and there is no `skills/pixelsmith/references/visual/` directory; under the inspected validator, this is a valid pending-curation state rather than a reason to index unverified assets.
  - Preserve the repository-level `references/visual_raw/` corpus as the source archive. Do not delete or alter its 102 files as part of this task.
  - After recording the archive's SHA-256 inventory and confirming no workflow consumes the bundled copy, remove only the redundant `skills/pixelsmith/references/visual.zip` from the distributable Skill folder. This is package-content cleanup, not a claimed fix for a failing reference-index test.
  - Run `pytest tests/test_prompts.py::test_visual_reference_and_discipline_integrity tests/test_release_packaging.py -q` in the owner's environment and record the actual result before/after the archive change.
  - Do not fabricate visual-index catalog entries or redistribute unverified references.
- Freeze current outputs and hashes before changes.
- On scratch copies only, create the canopy structure A/B/C variants described in §13.2–§13.3: current independently moving clumps; stable core plus moving sprigs; topology-aware branch/leaf groups with underpainting. Do not change engine code, schemas, timing defaults, or renderer behavior for this experiment. Keep scene intent, resolution, frame durations, and loop behavior constant; document any unavoidable artwork changes as the tested structural variable.
- Randomize variant labels and prepare a blind native-1× review pack. Preferred evidence is at least three independent raters plus an owner review. If independent raters are temporarily unavailable, a blind owner-only review may make a `PROVISIONAL OWNER SELECTION` for a bounded Wave 1 prototype only; preserve all alternatives and do not present this as independent validation, final default selection, flagship acceptance, or benchmark evidence. In this **pre-field Wave 0 gate**, judge partitioning/structural criteria: tearing under matched periodic motion, underpaint ghosting, frozen/static pixels, silhouette/readability, and whether the core/sprig or topology-aware representation remains structurally coherent. Record motion-naturalness ratings as exploratory observations only; do not make final claims about shared-wind naturalness before Wave 1's canonical spatial field drives the selected structure. Before default/flagship promotion or external quality claims, obtain at least three independent raters plus owner review. If the owner cannot distinguish variants or the alternatives do not clearly win on structural criteria, record the result as inconclusive rather than choosing the most complex option.

### Deliverables

- `FORENSIC_BASELINE.md`;
- deterministic measurement script and JSON result;
- source capability matrix: `IMPLEMENTED`, `IMPLEMENTED BUT INSUFFICIENT`, `MISSING`, `NOT VERIFIED`;
- frozen Morning Park output package;
- native-size and enlarged visual review pack;
- metric reconciliation report for operator count, color count, coverage candidates, and Temporal Pixel Churn;
- Motion Coverage Integrity fixture pack covering rigid translation, injected holes, intentional openings, valid/invalid backing, `allow_holes` precedence, and indeterminate mappings;
- Temporal Pixel Churn metric-contract report covering alpha-zero RGB, partial alpha, cel opacity, denominators, and motion-compensation availability;
- a no-source-change canopy structure A/B/C experiment pack;
- verified Gate Q status;
- classified baseline test report.

### Exit gate

- Existing architecture and actual missing capabilities are clearly mapped.
- All claimed forensic numbers are either reproducible or explicitly unverified.
- Motion-coverage fixtures demonstrate that valid translation is not mistaken for tearing, while injected defects are detected by an independent expected-coverage oracle rather than a renderer-identical pointwise mask transport.
- Multi-part assembly tests demonstrate that the protected interior is defined on the united assembly, expected coverage follows only a validated common/bulk transform, and actual child coverage is unioned after differential motion.
- Non-rigid single-part tests either validate an independent continuity oracle or return `INDETERMINATE`; morphological closing is not accepted as a normative detector without passing negative controls.
- Any contour erosion/reserve reports retained area and cannot silently pass when the protected mask becomes empty or ineffective.
- Semantic backing and `allow_holes` precedence are tested; unrelated opaque scene backdrops cannot satisfy the contract.
- Churn outputs disclose alpha/color thresholds, denominator, support, opacity treatment, and compensation status.
- Baseline output and commands are archived.
- No feature is scheduled for rebuild merely because a previous plan described it as future work.

## Wave 1 — Spatial Motion Fields and Scene Pixel Stability

**Priority:** P0  
**Purpose:** prove that scene objects can share a spatially varying cause and respond differently without pixel chatter.

### Work

1. Use the no-source-change canopy structure A/B/C evidence produced in Wave 0 as an input to the scene-motion design. Do not start renderer or schema work until the owner has reviewed the native-size results and selected a direction or requested a redesign. A `PROVISIONAL OWNER SELECTION` may authorize only a bounded Wave 1 prototype while preserving alternatives; it does not establish a final default or independent quality claim. If the experiment is inconclusive, stop and revise the art-authoring hypothesis before implementation.
2. Extend the existing field sampler with spatial coordinates:
   - define a single shared field-definition/validation contract used by `motion_plan.py` and `scene.py`; do not copy `_FIELD_OPT` into a second independent schema;
   - do not create an independently defined scene-level field schema; a scene may reference the canonical field definitions only through a thin adapter, and any scene-side collection must not redefine field kinds, units, validation, or phase semantics;
   - add the minimum missing spatial descriptors (reviewer candidates: `direction_deg`, `origin_xy`) only after confirming current `axis`, `wavelength_px`, `speed_hz`, `cycles_per_loop`, and `phase_rad` semantics;
   - define plane/world coordinate mapping, nested offsets, y-axis convention, propagation direction, origin, wavelength and time units;
   - use Frame-0 rest-pose centroid plus transform for rigid entity-level sampling, and local samples for extended deformable entities where spatial variation within the object matters;
   - preserve the legacy scalar sampler and pixel-identical legacy output;
   - determine whether scalar acceleration along an explicit axis is sufficient for the first vertical slice or whether a limited vector return is required.
3. Wire the field to selected scene operators through a thin `scene.py` adapter. Start with canopy/branch/leaf/grass motion; do not re-architect all scene operators.
4. Use one wind field with different per-object gain, response lag, damping, and motion limits.
5. Use existing motion-plan/operator facilities where possible; avoid duplicate field schemas.
6. Audit current dither anchoring:
   - clarify object/layer-space vs plane/world-space vs screen-space;
   - reproduce `morning_city_mist` behavior;
   - add only the missing anchoring semantics;
   - keep existing Bayer output unchanged for legacy scenes.
7. Investigate rotation quality:
   - create a small fixture set of thin leaves, branches, outlines, and compact details;
   - compare current nearest-neighbor rasterization with candidate feature-aware/RotSprite-style alternatives;
   - preserve exact cardinal rotations;
   - judge silhouette, line thickness, cluster integrity, and temporal stability at 1×;
   - do not select a new default until the comparison favors it.
8. Define deterministic quantization for scene operators. `quantize_hyst()` is stateful and accepts a previous quantized value; do not call it naively in a stateless arbitrary-frame renderer. The scene adapter must either:
   - evaluate from a canonical loop origin using a deterministic chronological lattice and a verified cyclic state initialization/convergence procedure; or
   - use an equivalent pure deterministic quantizer whose result is a function of the declared time/pose and stable tie-breaking rules.

   A single pass through `0..n_frames-1` is not automatically proof of cyclic convergence. The implementation must prove that the quantized state at the loop end returns to the same state at the loop origin, or explicitly classify the motion as non-looping. It must also prove that a requested frame sampled independently matches the corresponding frame from the canonical full-sequence render. Do not claim arbitrary-order determinism merely because the current build loop happens to iterate frames sequentially.

**Reuse the existing spring implementation:** `motion_ops.py::solve_spring_cyclic_rk4()` already performs bounded multi-period convergence, compares quantized frame sequences between periods, checks seam quantization, and reports `spring-non-convergent` when it cannot close within its configured limit. The scene path must reuse or adapt this convergence contract through the shared motion implementation; it must not introduce a second cyclic spring solver in `scene.py`. For stateless periodic scene operators such as a pure `wave_sway`, prefer a deterministic closed-form evaluation with stable quantization where that is sufficient. Do not run a stateful spring solver for effects that do not need state.
9. Keep primary object poses and material response independent: correlated field input must not force identical output.
10. Add Motion Coverage Integrity only after Wave 0 establishes reliable canonical masks and frame-to-frame correspondence. Generate the expected protected footprint by transporting the canonical region mask through the validated renderer transform/deformation mapping; never use an unwarped Frame-0 screen-space mask as a Tier 2 tearing test. If correspondence is unavailable, return `INDETERMINATE`.
11. Enforce semantic backing rules in the coverage diagnostic: a lower layer counts as valid backing only through an explicit region-to-backing/underpaint relationship and actual per-frame coverage. Opaque sky/ground or unrelated background is not valid backing. A layer-wide `allow_holes: true` does not bypass an explicitly protected subregion contract; no contract means legacy behavior and no new hard failure.
12. Produce Temporal Pixel Churn measurements under the metric contract in §10.2 H. Report alpha/coverage churn, visible-color churn, composite churn, legacy raw RGBA churn, and motion-compensated residual separately. Ignore hidden RGB changes under zero alpha for visible-color churn; separate cel-opacity effects; mark compensation `INDETERMINATE` where exact pixel correspondence is unavailable. This is initially an evidence/reporting capability, not a renderer behavior change or universal lint threshold.
13. For foliage bending, test wavelength relative to the affected part span and attachment structure. Document useful ranges by material/geometry class; do not enforce a universal `4×` rule.

### Required tests

- Spatial phase changes with position in the declared scene coordinate space.
- Three objects at different positions receive non-identical peak times.
- Three objects with different compliance parameters produce distinct but correlated trajectories.
- Same seed/spec/inputs produce byte-identical output across repeated builds.
- Legacy M1/M2 motion plans remain unchanged.
- Legacy scenes without new field settings remain pixel-identical.
- A one-pass warm-up, multi-cycle convergence, or pure quantizer is compared; the chosen method is justified by evidence.
- The loop's quantized state satisfies `q(T) == q(0)` for declared cyclic channels, or the system reports that the chosen state model cannot guarantee closure.
- Independently requested frames match canonical full-sequence frames byte-for-byte.
- Repeated builds, different internal traversal orders, and documented frame-access patterns produce identical results.
- No unexpected A-B-A increase in motion-compensated leaf/foliage regions.
- Clean, non-moving layers do not gain motion.
- A protected region transported through a known rigid translation remains clean; the old Frame-0 fixed-coordinate comparison must not report those vacated screen coordinates as tearing.
- An injected hole inside the transported expected protected footprint is detected and attributed to the correct region/frame.
- An unprotected intentional negative-space opening does not fail.
- Explicitly linked underpainting is recognized as valid backing; layer coverage loss remains visible in layer diagnostics while final-composite semantic exposure is classified as backed.
- An unrelated opaque sky/ground layer is not accepted as valid backing and is reported as unintended background exposure where it replaces the protected visual mass.
- A protected region inside a layer with `allow_holes: true` is still checked; undeclared/unprotected gaps remain allowed.
- Unsupported or ambiguous transform/deformation correspondence returns `INDETERMINATE`, not a Tier 2 failure.
- Legacy scenes without coverage contracts remain behaviorally and pixel-identical.
- Changing RGB bytes under alpha zero does not increase visible-color churn; alpha and partial-alpha contribution changes are measured under the documented thresholds.
- Cel/layer opacity changes are reported separately from intrinsic pixel changes.
- Exact rigid translation may have raw churn but near-zero motion-compensated residual only when pixel correspondence is validated; arbitrary patch sequences without mapping report residual `INDETERMINATE`.
- Legacy `ever-opaque-union` RGBA ratios reproduce only under their explicitly named legacy formula and are not silently substituted for canonical visible churn.
- Churn reports are deterministic, disclose denominators and thresholds, and do not hard-fail intentional high-churn water/effect fixtures.

### Candidate acceptance measures

- Spatial phase lag is measurable and matches the declared propagation direction.
- No unexplained quantization toggling at rest or near turning points.
- Foliage remains attached and readable.
- Motion is judged more coherent than the baseline at native 1×.
- The chosen foliage structure wins the blind comparison or the experiment is declared inconclusive; no structure is promoted based only on hole counts.
- Coverage-protected interiors report zero unintended exposure after the chosen structural fix, without visible ghosting or frozen artifacts.
- Temporal Pixel Churn is interpreted by effect class; no universal percentage target is imposed.
- No universal `>95%` A-B-A reduction requirement is imposed until intentional motion and clean cases are classified.

### Exit gate

A three-cluster wind experiment and a Morning Park canopy slice demonstrate a clear blind-review improvement over the frozen baseline without structural, palette, or provenance regressions.

## Wave 2 — Depth-Aware Scene Lighting, Shadows, Reflections, and OD-F Palette Fidelity

**Priority:** P1  
**Purpose:** connect motion to visible scene consequences while preserving the existing compositor and package contract.

### Work

1. Add/complete scene depth and occlusion semantics sufficient for:
   - sunlight blocked by foreground objects;
   - moving canopy shadow projection;
   - moving character/object shadow where relevant;
   - source-linked planar reflection.
2. Implement a cycle-checked scene dependency graph for source geometry, occlusion masks, shadows, reflections, and other derived buffers. Use topological evaluation order for dependencies, then preserve declared visual z-order for final composition. The initial implementation may use two broad classes (source/primary buffers and derived buffers), but the data model must allow more than one derived dependency level.
3. Implement sunlight, shadow, and reflection as scene-layer/RGBA buffers upstream of `compositor.py`. Keep the generic Aseprite blend engine focused on blend/composite behavior.
4. Couple shadow/reflection updates to the same resolved motion state as the source object. Do not re-author unrelated pixel patches for each frame.
5. Preserve artistic overrides for deliberately nonphysical lighting or static stylized shadows.
6. Resolve palette handling with explicit experiments:
   - opaque palette/ramp-quantized cels with binary/Bayer alpha;
   - explicit `baked_stage` separability;
   - opt-in RGBA stylized output.
7. Compare the three options on:
   - visual quality;
   - number and identity of palette colors;
   - temporal stability;
   - material-ramp preservation;
   - Form A/B/C exact parity;
   - practical editability in Aseprite.
8. Do not treat `separability: "baked_stage"` as a working special blend mode. The current package path stores/validates separability metadata but recomposition still uses the declared standard blend modes. If `baked_stage` is tested, define the actual emitted layer behavior and how it preserves OD-F Check 2/6; do not relax those checks silently.
9. Do not change `compositor.py` blending semantics or `aseprite_io.py` without evidence that upstream scene-layer construction cannot meet requirements.
10. Rebuild Morning Park after Wave 1 and Wave 2 integration.

### Required tests

- Sunlight has zero pixels inside declared opaque occluder interiors, except explicit rim-light policy.
- Canopy motion changes its projected shadow in a spatially coherent way.
- Reflection corresponds to declared source and reflective mask.
- Static source objects do not create moving shadows/reflections.
- Forward references to a later-z source resolve correctly.
- Dependency cycles fail with a diagnostic listing the involved node IDs.
- Final compositing remains in declared visual z-order regardless of evaluation order.
- Derived-on-derived dependency chains resolve deterministically.
- Each palette policy validates its own declared rules.
- `pixelsmith package verify` confirms Form A/B/C consistency.
- Aseprite reader/writer tests remain green.
- Existing RGBA scenes preserve legacy behavior.
- No hidden palette conversion occurs only in one export form.

### Exit gate

The rebuilt scene has visually coherent occlusion, moving shadow, reflection, and palette behavior; existing package parity remains exact for the declared mode; native-size reviewers prefer the upgraded scene to the frozen baseline.

## Wave 3 — Scene Review, Calibrated Temporal QA, Agent Workflow, and Blind Benchmark

**Priority:** P1  
**Purpose:** turn quality into an inspectable, repeatable production practice and prove improvement beyond one tuned scene.

### Work

1. Extend the existing `review_pack.py` to support `pixelsmith-scene/1`.
2. Add scene playback, frame stepping, layer toggles, focal crops, A-B-A heatmaps, per-layer delta charts, palette/dither diagnostics, and lighting/reflection inspection.
3. Extend temporal QA with:
   - contract-driven Motion Coverage Integrity diagnostics (Tier 2 only for explicitly protected regions; Tier 3 for inferred candidates);
   - raw and motion-compensated Temporal Pixel Churn reporting, calibrated separately by effect class;
   - uncompensated screen-space A-B-A;
   - motion-compensated/object-space flicker;
   - calibrated step-velocity spikes;
   - palette drift;
   - dither instability;
   - seam/phase continuity;
   - intentional-effect exemptions.
4. Add an `oversized-continuous-patch` Tier 3 diagnostic for repeated high-volume manual patches on continuous scene roles (`sky`, `water`, `atmosphere`, `vfx`). It must be advisory at first, consider the role and number of repeated per-frame edits, allow explicit rationale/exemption, and never fail solely because a patch file exceeds a raw line count.
5. Update `skills/pixelsmith/SKILL.md` and `references/scene-animation.md` to enforce:
   - inspect existing scene operators before patching;
   - use one shared environmental field where appropriate;
   - define quiet zones and motion hierarchy;
   - inspect native 1× output after each meaningful pass;
   - use review-pack evidence to drive repairs.
6. Run fresh-agent tests with equivalent briefs and constraints.
7. Run blind comparison on separate frozen held-out tasks:
   - current Pixelsmith baseline;
   - upgraded Pixelsmith;
   - Pixelcore.
8. Do not use Morning Park as held-out evidence because it is the development target.
9. Use at least three independent raters for serious comparative claims. Record per-axis scores, minimum/median/spread, defect notes, and disagreements.

### Required tests

- `review_pack.py` animation workflows remain backward-compatible.
- Scene review pack renders all frame timings correctly.
- A-B-A diagnostics catch injected shimmer and do not over-flag intentional effects.
- Coverage diagnostics catch injected holes in declared protected regions and do not fail intentional openings or legacy scenes.
- Churn diagnostics are reproducible, disclose their metric definitions, and distinguish raw movement from residual redraw where compensation is valid.
- Motion-compensated and screen-space metrics are reported separately.
- Oversized patch diagnostic catches constructed anti-patterns and does not flag valid hand-authored exceptions.
- Frozen held-out data remains unchanged.
- Blind ratings and output hashes are archived.

### Exit gate

The scene review workflow makes the causes of quality defects visible; temporal QA has measured recall/false-positive behavior; fresh agents use the new scene capabilities; held-out blind results show a real quality gain. If the gain is not demonstrated, stop and revise the architecture instead of adding features.

# 16. Work package details and module ownership

This table reflects the supplied v1.2.0 snapshot and the intended limited scope of new work.

| Module | Existing responsibility | Planned treatment |
|---|---|---|
| `motion_plan.py` | Closed `pixelsmith-motion-plan/1`, field/operator validation, `MotionEvalContext` | Reuse; make only evidence-backed additive spatial-field changes |
| `motion_ops.py` | RK4 spring, motion fields, hysteresis, deformation, provenance-aware motion, bake | Reuse existing solver; extend spatial field sampling while preserving legacy behavior |
| `anim.py` | `AnimSpec`, frame resolution, integration with `evaluate_motion_pipeline()` | Preserve authoritative path; no second resolver |
| `choreo.py` | Choreography V1, all 13 phases and action contracts | Verify and reuse; no rebuild |
| `anatomy.py` | M1 semantic anatomy/topology | Preserve; fix only a reproduced defect |
| `layers.py` | M2 layer ownership/underpainting | Preserve; fix only a reproduced defect |
| `scene.py` | Scene graph, periodic/detail operators, scene-layer rendering | Main implementation target for spatial-field adapter, dependency-ordered derived buffers, depth occlusion, shadows and reflection buffers |
| `dither.py` | Layer-anchored Bayer dithering and ramp-bound ambient operators | Clarify/add anchoring semantics only after reproducing the relevant temporal defect |
| `compositor.py` | Generic Aseprite-parity compositing | Keep generic; avoid scene-specific depth/lighting logic here |
| `qa.py` | Four-tier and scene temporal QA | Add calibrated scene temporal detectors and evidence |
| `review_pack.py` | Existing AnimSpec review pack and acceptance artifacts | Extend to scene specs; preserve animation behavior |
| `provenance.py` | Pixel/operation lineage | Extend only if the scene adapter needs traceable spatial transformations |
| `repair.py` | Bounded repair and dependency handling | Extend scene dependencies only if actual repairs require it |
| `visual_plan.py` | Visual contracts, focal and material planning | Place motion hierarchy here if compatible with current closed schema |
| `output_package.py` | Form A/B/C package and verification | Reuse; add tests for new scene palette/separability behavior |
| `aseprite_io.py` | Native Aseprite read/write | Reuse; no new writer wave |

## 16.1 Architecture prohibitions

- No second independent animation state machine.
- No new top-level motion schema duplicating `spec.json`, `scene.json`, `visual_plan.json`, or Choreography V1.
- No rebuilding the existing RK4 solver, M1/M2 ownership, deformation, review pack, or Aseprite pipeline without a reproduced defect.
- No patch-only representation for recurring environmental motion when a suitable operator exists.
- No untraceable pixel mutations.
- No generic nearest-RGB post-composite snap that breaks Form A/B/C parity.
- No blanket RotSprite adoption without a native-size feature-quality comparison.
- No universal motion thresholds or one-size-fits-all material oscillator.
- No requirement that every scene object move.

# 17. Acceptance gates and measurable targets

## 17.1 Gate categories

Every wave must pass four distinct gates:

1. **Technical gate** — tests, deterministic behavior, schema, output fidelity.
2. **Visual gate** — native-size and enlarged inspection.
3. **Temporal gate** — playback, stability, timing, loop behavior.
4. **Owner gate** — explicit human acceptance of the actual output.

A wave cannot pass by substituting one gate for another.

## 17.2 Initial target policy

The AI v3.0 plan proposes targets such as:

- composite colors at or below the declared 48-color palette;
- fewer than 500 composite A-B-A events;
- no pixel with three or more repeated A-B-A toggles;
- max/median step-change ratio at or below 1.6×;
- owner rating at least 4/5.

These are useful candidate targets for the Morning Park experiment, but they are not universally valid. The exact targets must be recalibrated after reproducing the baseline and defining intentional exceptions.

For the new diagnostics added in Revision 1.4:

- Motion Coverage Integrity may require zero missing pixels only inside an explicitly declared protected interior whose expected footprint is validated in each frame. It must not fail on inferred regions, intentional openings, fixed-coordinate Frame-0 comparisons, or frames with unavailable correspondence (`INDETERMINATE`). Declared underpainting/backing semantics must be honored; unrelated opaque backdrops are not valid backing.
- Temporal Pixel Churn remains report-only until the metric is reproduced and calibrated against clean, defective, and intentionally high-churn effect classes. No percentage in the secondary AI assessment is an accepted target yet.
- Blind A/B/C visual preference, ghosting/static-speck inspection, and native-size readability are required to select a canopy structure; a lower hole count alone is insufficient.

Use the following target classes:

- **Hard invariant:** must always hold, e.g. declared strict palette membership.
- **Contract target:** required for a specific scene or animation.
- **Calibrated heuristic:** threshold based on validation corpus.
- **Human acceptance:** cannot be replaced by an automated metric.

## 17.3 Minimum quality acceptance

For any flagship animation:

- action or atmospheric intent is immediately readable at 1×;
- no critical silhouette or anatomy defect;
- no unexplained pixel contamination;
- no unintentional flicker or palette drift;
- motion timing and spacing are judged convincing;
- loop is visually continuous where a loop is intended;
- all declared anchors and contacts hold;
- output can be reproduced;
- human reviewers can inspect the source and evidence.

For a serious benchmark claim:

- at least three independent raters;
- blind presentation;
- median and minimum scores reported;
- disagreement reported;
- held-out tasks untouched during tuning;
- no aggregate score that hides critical failures.

---

# 18. External research and design principles

## 18.1 Feature-aware pixel-art animation

Kuo, Yang, and Chu, *Feature-Aware Pixel Art Animation*, Computer Graphics Forum, 2016, DOI `10.1111/cgf.13038`.

The research is relevant because it treats pixel-art animation as a joint spatial and temporal optimization problem. It describes keyframe-based animation followed by feature-line optimization, including shape similarity, pixel-art line quality, junction quality, and temporal coherence.

Design implications for Pixelsmith:

- do not judge frames independently;
- preserve prominent feature lines and their junctions;
- measure temporal coherence at pixel/feature level;
- use keyframes as a starting point, not the final quality guarantee;
- refine transitions while preserving shape and pixel-art grammar.

The paper's approach should be studied and adapted, not copied wholesale. Its optimization assumptions and data representation may not match Pixelsmith's semantic anatomy and ownership model.

## 18.2 Pixelcore motion principles

Pixelcore's `references/motion.md` contributes useful ideas:

- one shared environmental cause can drive many different responses;
- hanging parts should lag rather than move rigidly with their parent;
- motion timing should be measured from observation where possible;
- cyclic motion and one-shot events should be represented differently;
- whole-pixel placement and held steps help avoid shimmer;
- loop closure and deterministic evaluation matter;
- material and object properties should determine response.

These ideas are adopted conceptually. Pixelsmith should not copy Pixelcore's implementation or assume that its full WebGL2 architecture is necessary.

## 18.3 Traditional animation principles translated to pixel art

Relevant principles include:

- staging;
- pose-to-pose;
- anticipation;
- timing and spacing;
- arcs;
- follow-through;
- overlapping action;
- secondary action;
- readable silhouettes;
- holds and settles.

Pixel art adds constraints: one-pixel changes can radically alter a shape, so animation needs deliberate cluster and feature-line continuity.

---

# 19. Risks, trade-offs, and failure modes

| Risk | Why it matters | Mitigation |
|---|---|---|
| Overengineering the motion engine | More abstractions may not improve output | Require a visual benchmark for every major capability |
| Physics makes motion generic | Natural motion is not always physically realistic | Use authored keys, stylization controls, and material-specific response |
| Shared field makes everything synchronized | Correlation can become uniformity | Vary response, lag, spatial phase, constraints, and material behavior |
| Pixel quantization causes chatter | Continuous motion can toggle discrete pixels | Hysteresis, quantization-aware planning, temporal diagnostics |
| Deformation damages topology | Broken outlines and joints are visually fatal | Ownership masks, constraints, feature-line checks, provenance |
| Scene and character pipelines diverge | Inconsistent behavior and duplicated bugs | One shared kernel, domain adapters |
| Palette snap damages shading | Nearest-color mapping can flatten materials | Ramp-aware palette mapping and explicit scene policies |
| QA overfits to demos | Metrics pass while general output remains weak | Frozen held-out tasks and independent mutant sets |
| Human ratings are inconsistent | Subjective judgments vary | Rubric, calibration examples, multiple raters, disagreement reporting |
| Agent ignores motion plan | Engine capability remains unused | Workflow compliance tests and output-based evaluation |
| Pixelcore imitation distracts | Copying a large engine adds complexity | Adopt only proven mechanisms that solve demonstrated Pixelsmith gaps |
| Benchmark task leakage | Tuning invalidates the result | Freeze inputs, prompts, and held-out split |
| Existing asset regressions | New motion can break old workflows | Baseline parity tests and representative regression corpus |

## 19.1 Explicitly reject or defer

### Reject: clone Pixelcore's complete renderer
A full WebGL2 renderer clone is disproportionate unless a future benchmark proves the current rendering model cannot meet a required visual capability.

### Reject: make all motion procedural
Primary action and expressive pose need authored artistic control.

### Reject: maximize frame count
Pose quality, timing, spacing, and pixel stability matter more than frame count.

### Reject: automatic hard failure based on patch length alone
A large patch may be valid for a specific authored effect. Use a calibrated Tier 3 diagnostic informed by role, repeated structure, and per-frame behavior.

### Reject: assume post-composite palette snapping is OD-F compatible
Prove Form A/B/C parity before adopting a palette pipeline.

### Defer: automatic rest-pose pixel healing (`heal_holes`)
Do not copy rest-pose colors into motion frames as a default repair. Such pixels may become visibly frozen, create ghosting, or carry colors that no longer match the frame lighting/material state. First test structural underpainting and a better motion-part decomposition. Any later automatic healing proposal requires a separately scoped opt-in experiment and blind native-size review.

### Reject: universal static-core or churn rules
A static canopy core, whole-shape cloud drift, fixed ray geometry, and any churn percentage are hypotheses for specific effect classes, not global authoring laws. Keep the successful behavior that the artwork and blind review support.

### Defer: video-reference curve fitting
Useful later, but not necessary for the initial spatial wind/ripple scene proof.

### Defer: new field families beyond wind, water/ripple, and the required impulse case
Do not build a general field catalog before the first use cases pass blind review.

### Defer: trajectory jerk dashboards
Keep raw motion measurements available for diagnosis, but do not make a large dashboard deliverable until human review demonstrates that it improves decisions beyond simpler trajectory/delta evidence.

### Defer: broad reference-library expansion
Improve quality and use of current references before adding more.

# 20. Owner decisions required before implementation

These decisions are intentionally few. The default recommendations below follow the independent assessment but leave unresolved engineering choices open for experiments.

| Decision | Recommended default | Reason |
|---|---|---|
| OD-01 — Existing motion schema | Keep `pixelsmith-motion-plan/1`; no new 15-key top-level schema | Avoid closed-schema collision and duplicated authorities |
| OD-02 — Spatial fields | Extend field semantics additively for spatial sampling; keep legacy scalar behavior unchanged | Enables shared environmental motion without breaking existing plans |
| OD-03 — Coordinate space | Sample in explicit scene/plane coordinates, not ambiguous per-layer local coordinates | Necessary for coherent propagation across separate layers |
| OD-04 — Scene scope | Prioritize Morning Park spatial wind/dither stability, then occlusion/shadow/reflection | Addresses the strongest measured visual-quality gap |
| OD-05 — Palette/OD-F | Do not choose the final strict-indexed strategy until opaque dithered cels and `baked_stage` are tested for visual quality and exact parity | Prevents Form A/B/C divergence |
| OD-06 — Rotation | Treat feature-aware/RotSprite-style rasterization as an experiment, not a default | Must prove better silhouette and cluster quality on small pixel art |
| OD-07 — QA | Separate screen-space motion from object-space shimmer; calibrate warnings by effect class | Prevent false positives on legitimate motion |
| OD-08 — Patch diagnostic | Tier 3 advisory first; never fail on raw line count alone | Avoid blocking valid authored pixel work |
| OD-09 — Character system | Verify Gate Q and reuse existing Choreography/M1/M2; no character-system rebuild | Implementation exists; visual acceptance status must be audited |
| OD-10 — Benchmark | Morning Park is development/validation only; use distinct frozen held-out tasks for competitive claims | Prevent benchmark leakage |
| OD-11 — Implementation start | No code until independent assessment findings are resolved and the owner explicitly approves | Preserve owner review process |
| OD-12 — Scene dependency model | Separate dependency evaluation order from visual z-order; use a cycle-checked DAG for derived buffers | Required for later-z source masks, shadows, occlusion, and reflections |
| OD-13 — Field sampling anchors | Frame-0 rest centroid for rigid entity-level readers; local/per-part samples for extended deformable entities | Avoids both unstable moving anchors and under-sampling of spatially extended forms |
| OD-14 — Stateful quantization | Require periodic-state closure and independent-frame equivalence; do not assume one warm-up pass is sufficient | Prevents false claims of order-independent deterministic output |
| OD-15 — Reference corpus hygiene | Preserve and curate useful references; delete only proven duplicates or explicitly unused material | Test cleanup must not reduce visual/reference quality |
| OD-16 — Plan approval path | Use `docs/plans/PLAN-pixelsmith-visual-quality-motion-intelligence.md` and the exact `APPROVED:` path required by `AGENTS.md` | Prevents an approval instruction that the repository workflow rejects |
| OD-17 — Coverage integrity | Use an opt-in, explicit region/layer coverage contract; hard-fail only declared protected interiors; validate final-composite impact | Prevents unintended tearing without flagging intentional alpha gaps or imposing a new requirement on legacy scenes |
| OD-18 — Temporal Pixel Churn | Add reproducible raw and motion-compensated reporting; keep report-only until effect-class calibration is complete | Distinguishes excessive redraw from legitimate translation and inherently high-churn effects |
| OD-19 — Foliage structure | Select between independent clumps, stable-core/sprigs, and topology-aware branches through blind native-size A/B/C review | Avoids turning a Sunrise-specific workaround into a universal art-authoring rule |
| OD-20 — Automated hole healing | Do not adopt rest-pose pixel copying as a default repair; consider only a later opt-in experiment after structural underpainting is evaluated | Avoids frozen pixels, ghosting, and invalid color/lighting reuse |
| OD-21 — Motion-aware coverage reference | Compare actual frame coverage against a protected region mask transported through validated per-frame transform/deformation correspondence; unsupported mapping is `INDETERMINATE` | Prevents legitimate object motion from being misclassified as tearing by a fixed Frame-0 screen-space mask |
| OD-22 — Semantic valid backing | Count lower-layer coverage as valid backing only through an explicit region-to-underpaint/backing relationship and actual frame coverage; unrelated opaque sky/ground does not qualify | Prevents opaque backgrounds from hiding a broken continuous form in composite-alpha checks |
| OD-23 — Churn metric integrity | Separate alpha churn, visible-color churn, composite churn, legacy raw RGBA ratio, and validated motion-compensated residual; ignore RGB under alpha zero for visible-color churn | Makes reported churn reproducible and prevents invisible bytes or unsupported compensation from distorting conclusions |
| OD-24 — Foliage experiment sequencing | Wave 0 A/B/C selects structural partition under matched periodic motion; final wind naturalness is reevaluated only after Wave 1 shared-field integration | Separates the effect of part topology/underpainting from the effect of a new motion driver |
| OD-25 — Independent coverage oracle | For multi-part continuous assemblies, define protected coverage on the united rest silhouette and transport it only through a validated assembly bulk transform; for non-rigid single-part cases, require an independent continuity oracle or return `INDETERMINATE`; treat morphological closing as experimental until negative controls pass | Prevents renderer-identical pointwise mask transport from becoming a self-validating, zero-miss detector and prevents morphology from erasing intentional openings |
| OD-26 — Visible-state A-B-A semantics | Measure alpha separately and compare visible premultiplied contribution; ignore RGB under alpha zero in visible A-B-A; report pixel-frame event occurrences separately from unique coordinates; keep source-buffer mutation out of metric normalization by default | Aligns flicker measurement with visible churn and prevents invisible-byte inflation or count mislabelling |
| OD-27 — Provisional owner-only structural gate | Allow blind owner-only native-1× selection solely to choose a bounded provisional Wave 1 prototype when independent raters are unavailable; preserve alternatives and require 3+ independent raters plus owner before flagship/default claims | Avoids an internal scheduling bottleneck without weakening independent validation or benchmark standards |

# 21. Final independent review disposition

The independent reviewer assessed Revision 1.2 as `APPROVE` (48/50). That reviewer stated that the watchouts in that revision were non-blocking and did not require another general architecture review. Revision 1.3 incorporated those earlier watchouts. That historical result does not waive the focused review gates added for Revisions 1.4–1.4.2.

A subsequent focused reviewer response to Revision 1.4 reported `APPROVE` (48/50) and supplied repository-specific findings. The plan-author disposition was **`ACCEPT WITH REQUIRED CLARIFICATIONS`** and is preserved in Appendix H.4. A second focused revalidation of Revision 1.4.1 reported `APPROVE WITH CONDITIONS` (48/50), identifying the pointwise monotone-warp tautology, alpha-zero RGB contamination in A-B-A counting, and the need for a provisional owner-only Wave 0 path. Those findings and their limitations are recorded in Appendix H.5 and incorporated into Revision 1.4.2.

Neither reviewer score is independently recalculated by the plan author, and neither is evidence that implementation or visual improvement has occurred. Revision 1.4.2 now requires focused independent revalidation of RC-01–RC-03, §§10.2 G–H and 10.3, Wave 0/Wave 1 fixtures, OD-21–OD-27, and Appendices H.4–H.5. This is a targeted methods recheck, not a reopening of the accepted Rev 1.3 architecture.

After that focused revalidation is complete and any critical findings are resolved, the owner may decide whether to authorize implementation by replying with the exact approval phrase:

`APPROVED: docs/plans/PLAN-pixelsmith-visual-quality-motion-intelligence.md`

Without that explicit owner response, the repository must remain in planning/review mode. The AI review verdict alone does not authorize source changes.
# 22. Implementation readiness checklist

Implementation is not ready until all of the following are complete.

## Evidence and baseline

- [ ] Current Git SHA recorded.
- [ ] Current working tree recorded.
- [ ] Relevant source modules audited.
- [ ] Existing plans reconciled.
- [ ] AI-reported Morning Park measurements reproduced or marked unverified.
- [ ] GIF/APNG sequences inspected as actual frame sequences.
- [ ] Baseline outputs and commands frozen.
- [ ] Existing test failures classified.

## Architecture

- [ ] One authoritative frame-resolution path identified.
- [ ] Existing motion-kernel boundaries audited and approved for additive extension only.
- [ ] Scene spatial-field adapter and coordinate-space mapping defined.
- [ ] Existing motion-plan schema reviewed; no conflicting top-level schema proposed.
- [ ] All 13 Choreography V1 phases verified and Gate Q owner-acceptance status recorded.
- [ ] Execution precedence defined.
- [ ] Existing M1/M2 deformation/provenance reused; scene-specific gaps identified.
- [ ] Deterministic scene quantization defined without invalid stateful carry-over.
- [ ] Palette/separability strategy proven against OD-F Form A/B/C parity.
- [ ] Loop/state determinism defined.

## Quality

- [ ] Nine-axis quality rubric accepted.
- [ ] Temporal metric contract defined for alpha churn, visible premultiplied-color contribution churn, composite churn, legacy raw RGBA ratio, A-B-A event units, and validated motion-compensated residual.
- [ ] Alpha-zero RGB, partial alpha, cel/layer opacity, support masks, denominators, loop seam, pixel-frame occurrences versus unique coordinates, and `INDETERMINATE` compensation cases covered by tests.
- [ ] Motion Coverage Integrity uses an independent expected-coverage oracle; renderer-identical pointwise transport cannot be used as its own continuity proof.
- [ ] Multi-part assembly, single-part non-rigid, intentional openings, injected tears, contour-reserve/vacuous-mask and morphological-closing negative controls pass; valid backing and `allow_holes` precedence are tested.
- [ ] Tier 3 calibration corpus frozen.
- [ ] Existing animation review pack verified; scene review extension specified.
- [ ] Native 1× review mandatory.
- [ ] Held-out benchmark preserved.
- [ ] Human raters and rubric prepared.

## Governance

- [ ] Independent reviewer report received.
- [ ] Critical/high findings from the independent review resolved.
- [ ] Owner decisions OD-01 through OD-27 resolved.
- [ ] Owner explicitly authorizes implementation.
- [ ] First implementation wave and rollback boundary selected.

---

# 23. Definition of done for the transformation

The transformation is complete only when:

1. The shared motion architecture is integrated without a parallel frame state machine.
2. Character and scene motion use common, deterministic motion semantics.
3. Primary action remains artistically controllable through authored poses and action contracts.
4. Secondary and environmental motion are coherent and material-aware.
5. Local deformation preserves pixel ownership, topology, and provenance.
6. Pixel quantization is stable and does not introduce visible chatter.
7. Palette, dither, lighting, occlusion, shadows, and reflections remain temporally coherent.
8. Temporal QA detects known defects and reports calibrated uncertainty.
9. Explicitly protected continuous regions are checked against motion-transported expected coverage; intentional openings, explicitly linked underpainting, unrelated backdrops, and indeterminate mappings are handled distinctly.
10. Temporal Pixel Churn is reproducible across alpha, visible color, composite, legacy raw RGBA, and validated motion-compensated views, and is interpreted by effect class without a universal false-positive-prone threshold.
11. Human reviewers can inspect actual motion at native size and diagnose defects.
12. The flagship Morning Park scene is visibly better than its frozen baseline.
13. Character animation Gate Q cases remain accepted or are improved.
14. Held-out benchmark results demonstrate generalization.
15. Blind human ratings show a meaningful quality improvement.
16. Exported output preserves intended visual and timing fidelity.
17. Any claim of superiority over Pixelcore is limited to what the benchmark actually proves.

---

# 24. Final recommendation

The independent review materially improves this plan. It shows that the right next step is not a broad reconstruction of Pixelsmith's animation architecture. The supplied repository already has much of the hard foundation: motion plans, RK4 springs, hysteresis, M1/M2 state, provenance-aware deformation, Choreography V1, native Aseprite I/O, package verification, and animation review.

The actual high-value gap is narrower and more specific:

- the scene renderer has its own periodic motion path;
- its current field sampler does not vary by spatial coordinates;
- dither anchoring and temporal QA need a clearer distinction between screen-space motion and object-space instability;
- scene lighting, moving shadows, and reflections need better coupling to geometry and motion;
- strict palette handling must respect three-form package parity;
- the scene workflow lacks the same mature review experience already available for animation specs;
- motion-induced coverage loss needs an explicit, scoped contract and diagnostic;
- temporal pixel churn needs a reproducible measurement that separates object movement from unstable redraw;
- foliage and continuous-effect motion structures need visual A/B evidence rather than fixed prescriptions.

The first meaningful proof should be a **small scene-animation vertical slice**, not an expansive rewrite:

1. Freeze and reproduce the Morning Park baseline.
2. Reconcile the new coverage/churn/operator/color metrics against the frozen output.
3. Run a no-source-change A/B/C experiment on foliage structure and underpainting before choosing a representation.
4. Extend the existing canonical field semantics to spatial wind propagation; do not introduce a parallel scene field schema.
5. Connect the field to foliage groups with different material/structural responses.
6. Add opt-in Motion Coverage Integrity and reproducible Temporal Pixel Churn diagnostics.
7. Stabilize dither and pixel quantization under deterministic frame evaluation.
8. Assess current rotation quality against feature-aware alternatives.
9. Connect canopy motion to shadow response and a simple water/ripple reflection case.
10. Preserve output-package parity.
11. Review the result at native 1× and blind-compare against the frozen baseline.

The first technical experiment must answer one question: **does sharing a spatial cause, while allowing different material/object responses, produce more convincing pixel-art motion than the existing independent periodic operators?**

If the answer is no, do not expand the field architecture. Reassess whether keyframe-assisted scene authoring, not procedural field motion, is the better abstraction for this class of output.

Pixelsmith should become more capable by making its current systems produce better art—not by growing the number of systems.

**This plan remains a draft. The prior 48/50 approval applies to Revision 1.2; a focused reviewer reported `APPROVE (48/50)` for Revision 1.4, and a subsequent focused revalidation reported `APPROVE WITH CONDITIONS (48/50)` for Revision 1.4.1. Revision 1.4.2 incorporates the RC-01/RC-02/RC-03 conditions, including independent coverage-oracle requirements, visible-state A-B-A semantics, and a provisional owner-only Wave 0 path. Focused independent revalidation of these corrections is still required. No implementation is authorized until that revalidation is resolved and the owner explicitly approves `docs/plans/PLAN-pixelsmith-visual-quality-motion-intelligence.md`.**

# Appendix A — Existing plans: retain, merge, revise, or defer

| Existing document/idea | Treatment in Revision 1.4.2 | Reason |
|---|---|---|
| `PLAN-motion-operator-system.md` Rev 2 | Retain and reuse | Existing MDS implementation is present; focus on spatial scene-field extension and gap verification |
| `PLAN-smoothness-and-brief.md` | Retain measured motion and blind-evaluation ideas | Avoid rebuilding its completed smoothness work; verify report/current branch status |
| `ASSESSMENT-smoothness-and-brief.md` | Retain as decision evidence | Preserve accepted scope and rejected approaches |
| `REPORT-smoothness-and-brief.md` | Reconcile actual completion evidence | Do not confuse completed tasks with plans |
| `W4_ANIMATION_AND_REPAIR.md` | Retain Choreography V1 and Gate Q review goals | Choreography code exists; owner acceptance must be checked |
| `PIXELSMITH_QUALITY_STANDARDS_AND_BENCHMARK.md` | Preserve four-tier QA and benchmark principles | Technical checks do not prove artistic quality |
| `PIXELSMITH_ARCHITECTURE_AND_FAILURE_AUTOPSY.md` | Retain as M1/M2/provenance baseline | Avoid duplicating existing topology and repair systems |
| `PLAN-scene-motion-and-lighting-v3.md` | Merge selectively | Shared spatial wind, scene occlusion, moving shadow/reflection, temporal diagnostics; revise palette proposal for OD-F parity |
| `PLAN-scene-motion-quality.md` (secondary AI draft) | Merge selectively in Revision 1.4; clarify measurement semantics in Revision 1.4.1 | Adopt contract-driven motion-coverage validation, temporal pixel-churn measurement, canopy structure A/B testing, and continuous-effect coherence experiments; reject a parallel scene-field schema, default `heal_holes`, global churn thresholds, and global timing changes |
| Pixelcore motion principles | Adapt selectively | Shared cause, distinct response, lag, material behavior, native-size review |
| Native Aseprite writer/reader | Already implemented | Do not schedule a duplicate build |
| `review_pack.py` animation review | Already implemented for AnimSpec | Extend to scenes rather than replace |

# Appendix B — Priority experiments

| Experiment | Question | Minimal scope | Evidence required |
|---|---|---|---|
| E-01 Spatial wind | Do 3 scene objects respond to one travelling field at distinct phases? | One oak, 3 branch/leaf groups, spatially separated anchors | Sampled trajectories and blind 1× preference |
| E-02 Material response | Do different gains/lag/damping make objects feel related but non-identical? | Same field, foliage groups with varied response | Human comparison; no generic synchronization |
| E-03 Quantization determinism | Can scene pixel emission remain stable under arbitrary/repeated rendering? | One moving leaf and one branch tip | Exact output comparison and temporal diagnostics |
| E-04 Dither anchoring | Which anchoring space matches the material and removes unwanted shimmer? | Mist and moving foliage | Side-by-side object/plane/screen anchor outputs |
| E-05 Rotation quality | Does an alternative raster rotation preserve line/cluster quality better than current nearest-neighbor? | Thin branch, 1px leaf vein, small cluster, compact detail | Native 1× blind preference and shape metrics |
| E-06 Shadow coupling | Does moving canopy cast a coherent shadow without excessive visual noise? | One canopy cluster and ground receiver | Native 1× review and source/receiver timing |
| E-07 Reflection coupling | Does water response remain linked to reflected source motion? | One puddle, one source, one ripple | Playback, palette stability, package parity |
| E-08 Palette/OD-F | Which palette strategy best balances visual quality, editability, and Form A/B/C parity? | Translucent mist/sunlight layers | `package verify`, Aseprite parity, blind visual rating |
| E-09 Patch advisory | Can QA identify repeated continuous-effect patch misuse without false alarms? | Synthetic bad and good patch fixtures | Recall/false-positive table, Tier 3 advisory only |
| E-10 Motion Coverage Integrity | Can the system detect unintended exposure inside explicitly protected continuous regions without flagging legitimate motion or intentional openings, while avoiding a self-referential coverage oracle? | Protected multi-part assembly; validated bulk transform plus differential child transforms; rigid translation; independent injected hole; intentional negative space; declared valid underpaint; unrelated opaque sky/ground; protected subregion inside `allow_holes: true`; non-rigid deformation; unsupported mapping; morphological-closing negative controls | Independent expected-coverage oracle; assembly-level expected/actual masks; valid-backing evidence; injected-defect recall and negative-control false positives; retained-area reporting; `INDETERMINATE` handling; zero legacy behavior change |
| E-11 Temporal Pixel Churn and A-B-A | Can we distinguish coherent object movement from excessive texture/redraw churn without counting invisible bytes or mislabelling event counts? | Cloud, rays, canopy, puddle, rigid-translation control, static control, changing RGB under alpha zero, partial alpha, cel/layer opacity change, patch sequence without transform metadata, intentional A-B-A effect | Reproducible alpha/visible-premultiplied-color/composite/legacy reports; A-B-A event occurrences versus unique coordinates; named denominators and thresholds; validated compensation or explicit `INDETERMINATE`; effect-class false-positive analysis |
| E-12 Foliage motion structure | Which partition gives the most convincing structure without tearing or ghosting? | A: independent clumps; B: stable core plus moving sprigs; C: topology-aware branches/leaf groups with underpainting; matched periodic motion before shared-field integration | Blind native-1× A/B/C review; three independent raters plus owner for final/default claims; owner-only provisional selection allowed solely for a bounded Wave 1 development prototype; identical timing/artwork constraints; structural defect notes; reassess wind naturalness after Wave 1 field integration |
| E-13 Continuous-effect coherence | Do shape-level cloud motion and stable ray structure reduce unwanted boiling while preserving the intended look? | Existing cloud/ray implementation versus coherent-shape/stable-pattern alternatives | Native-size blind review, raw/residual churn, palette/dither stability, loop continuity |

# Appendix C — External references

1. Kuo, Ming-Hsun; Yang, Yong-Liang; Chu, Hung-Kuo. “Feature-Aware Pixel Art Animation.” *Computer Graphics Forum*, Volume 35, Issue 7, 2016. DOI: `10.1111/cgf.13038`.  
   https://doi.org/10.1111/cgf.13038

2. Pixelcore public repository and its published architecture overview:  
   https://github.com/xikhar/pixelcore

3. Pixelcore motion reference (repository path):  
   `skills/pixelcore/references/motion.md`

4. Pixelcore workflow reference (repository path):  
   `skills/pixelcore/SKILL.md`

5. Pixel-art animation principles reference used for secondary-motion and timing examples:  
   https://github.com/ervareza/agent-skill-pixel-art/blob/v4.3.0/skills/pixel-art/references/animation_principles.md

6. Pixeli animation timing and secondary-motion references (supplementary practice material, not a substitute for peer-reviewed research):  
   https://pixeli.pebbly.space/knowledge/rules/05-animation  
   https://pixeli.pebbly.space/knowledge/rules/45-secondary-motion


---

# Appendix D — Independent reviewer findings and disposition

| Reviewer finding | Disposition | Plan change |
|---|---|---|
| B-01 closed-schema collision | **Accepted** | Retain `pixelsmith-motion-plan/1`; move loop/time to existing specs and motion hierarchy to visual plan |
| B-02 post-composite palette snap threatens OD-F parity | **Accepted as a critical design constraint; implementation choices remain experimental** | Require palette options to pass Form A/B/C parity; no composite-only snap |
| B-03 current field sampler lacks spatial coordinates | **Accepted** | Wave 1 spatial field API and explicit scene coordinate space |
| B-04 roadmap duplicates shipped capabilities and misstates Choreography V1 | **Accepted** | Correct 13-phase vocabulary; remove duplicate solver, review-pack, Aseprite build work |
| B-05 no executable gates and no patch guardrail | **Accepted with qualification** | Add runnable tests/commands to every wave; patch-size check is calibrated Tier 3 advisory, not raw line-count hard failure |
| RotSprite recommendation | **Needs experiment** | Compare alternatives; do not select by name alone |
| >95% A-B-A reduction | **Not accepted as universal target** | Use baseline-specific metrics and human review; preserve intentional motion |
| Defer video motion fitting and broad field catalogue | **Accepted** | Excluded from initial vertical slice |
| Morning Park as development target | **Accepted** | Never count it as held-out generalization evidence |


---

# Appendix E — Phase 2 reviewer conditions and owner-side technical disposition

The independent reviewer returned `APPROVE WITH CONDITIONS` (45/50), not unconditional approval. The following conditions are incorporated into the work specification. Their exact implementation details remain subject to Wave 0 evidence and Wave 1/2 design review.

## C-01 — Cycle-checked scene dependency graph (accepted, refined)

**Reviewer finding:** `render_scene_layers()` evaluates current layers in ascending z, but shadows/reflections/occlusion may depend on source geometry in a later-z layer.

**Disposition:** Accept the defect and the need for dependency-aware evaluation. Refine the proposed “two-stage” pass into a dependency DAG because future effects may depend on other derived effects.

**Required evidence/tests:**
- source in later visual z can be evaluated before a lower-z derived receiver;
- a shadow/reflection/occlusion node declares its source and required blockers;
- derived-on-derived chains resolve topologically;
- cycles produce `SpecError(code="scene-layer-cycle")` with involved IDs;
- final layer composition remains in exact declared z-order;
- legacy scenes without dependency declarations remain pixel-identical.

## C-02 — Shared field validator and Frame-0 coordinate contract (accepted, refined)

**Reviewer finding:** `scene.py` lacks top-level `fields` and operator `field_id` support; `motion_plan.py` already owns the field-definition rules. The reviewer proposes a shared validator and Frame-0 rest-pose centroid plus layer offset for field sampling.

**Disposition:** Accept one canonical validator and a deterministic coordinate contract. Do not duplicate `_FIELD_OPT`. Use a Frame-0 centroid only as the default entity-level anchor for rigid objects. Use local/per-part samples for extended deformable objects.

**Required evidence/tests:**
- exactly one canonical validator for field definitions;
- duplicate field IDs, unknown references, invalid coordinates, and unknown field kinds fail clearly;
- nested details and standalone offsets are transformed once, not double-applied;
- field sampling across different layer offsets and planes yields the expected spatial phase;
- rigid entity-level and extended deformable sampling are both tested;
- old field definitions and legacy scenes retain exact behavior.

## C-03 — `baked_stage` and OD-F semantics (accepted)

**Reviewer finding:** `separability: "baked_stage"` is currently accepted/recorded as metadata, but the package verifier recomposes layers using ordinary blend modes. The name does not prove that a special baked compositing path exists.

**Disposition:** Accept. Keep Option A (strict indexed with opaque/ramp-dithered cels) and Option C (RGBA) as viable experiments. Treat Option B (`baked_stage`) as unproven until its emitted representation and OD-F semantics are explicitly designed.

**Required evidence/tests:**
- Form A/B/C are compared against the same approved visual result;
- `package verify` passes all mandatory checks;
- Aseprite native reconstruction agrees with the exported composite;
- no composite-only palette snap creates a mismatch with editable layers;
- if `baked_stage` needs special verifier semantics, that must be a versioned OD-F decision, not a silent exception.

## C-04 — Gate Q path and reference-corpus triage (accepted with preservation condition)

**Reviewer finding:** the Gate Q target path is `examples/tree_enemy_remediated/anims/claw_strike_vslice`; `test_prompts.py` also reports unindexed visual references and a duplicate `visual.zip`.

**Disposition:** Correct the path. Triage the reference corpus, but preserve unique/useful material. Do not delete 102 raw reference files solely to make the tests green or shrink the package.

**Required evidence/tests:**
- all current reference files are inventoried and hashed;
- unique references are curated/indexed or explicitly classified as development-only;
- any removed archive is proven redundant;
- the `test_prompts.py` result is explained by a valid index/scan policy;
- Gate Q status distinguishes review-pack existence from signed human acceptance.

## C-05 — Cyclic hysteresis convergence (additional owner-side condition)

**Reviewer claim requiring qualification:** a deterministic pass over frames `0..n_frames-1` is described as making `quantize_hyst()` order-independent and seam-closed.

**Disposition:** Do not accept this as proven without a cyclic-state argument and tests. A chronological full-sequence build is deterministic for that traversal, but it does not automatically prove random-access equivalence or that the hysteresis state at the loop boundary equals its initial state.

**Required evidence/tests:**
- compare one-pass initialization, multi-cycle warm-up/convergence, and a pure deterministic quantizer;
- establish a documented fixed-point or periodic-state initialization for cyclic hysteresis;
- verify quantized state at loop end equals loop-origin state for cyclic channels;
- verify independently sampled frames match canonical full-sequence frames byte-for-byte;
- verify repeated loop playback does not introduce a first-cycle transient;
- report non-convergence rather than silently exporting a seam defect.

## C-06 — Field sampling granularity (additional owner-side condition)

**Reviewer proposal requiring qualification:** sampling every node at its Frame-0 opaque centroid is a good default for an entity-level response, but insufficient for every spatially extended deformable object.

**Disposition:** Accept centroid anchoring for rigid/detail entities. Require sampling granularity to be declared by response type.

**Required evidence/tests:**
- a rigid leaf cluster samples one stable rest anchor;
- a long branch or cloth-like object can sample multiple stable locations;
- an extended field produces continuous spatial variation without moving-anchor feedback;
- the same rest-space samples are used across all frames;
- no object silently redefines its field coordinates from its changing current bounding box.

## C-07 — Repository-required approval path (additional process correction)

The supplied `AGENTS.md` explicitly requires multi-step plans to use the three-phase process and implementation approval in the form `APPROVED: docs/plans/PLAN-<topic>.md`. The former target path omitted the `PLAN-` prefix and therefore did not match this requirement.

**Correct target path:**

`docs/plans/PLAN-pixelsmith-visual-quality-motion-intelligence.md`

Do not begin implementation until the owner explicitly approves that exact repository path after the independent review findings and all critical conditions are resolved.

---

# Appendix F — Historical review verdict interpretation (Revisions 1.1–1.3)

The initial review of Revision 1.1 returned `APPROVE WITH CONDITIONS` (45/50). The follow-up review of Revision 1.2 returned **`APPROVE` (48/50)** and stated that no further general review round is required.

The 48/50 score is a reviewer rubric result, not a calibrated visual-quality measurement and not proof of implementation success.

The status recorded here is historical and applies to the plan state through Revision 1.3:

- **Phase 2 plan assessment:** Revision 1.2 was approved by the independent AI reviewer.
- **Architecture direction:** accepted for the first scene vertical slice, with implementation details governed by the Wave 0 audit and wave-specific gates.
- **Implementation readiness at that time:** the plan no longer required another general architecture-review round; the owner still had to explicitly approve implementation. This statement is superseded for Revision 1.4 by the focused-review requirement in Appendix H.
- **Gate Q:** review-pack artifacts exist, but signed human acceptance records were absent from the supplied ZIP; no owner visual acceptance is inferred.
- **Palette strategy:** open experiment; no `baked_stage` or composite-only snap is assumed valid.
- **Rotation strategy:** open experiment; measured nearest-neighbor weaknesses on small foliage do not prove one alternative is universally superior.
- **Reference archive:** the Skill-side `visual.zip` is an exact duplicate of the repository-level 102-file `visual_raw` corpus according to the reviewer’s SHA-256 audit; retain the raw corpus and remove only the redundant shipped copy after local package/test verification.
- **Owner authorization:** not granted by the AI reviewer and not granted by this document.

**Historical note:** no implementation was authorized by Revision 1.3. Revision 1.4 adds a new independent-review gate before owner authorization; see Appendix H.

---

# Appendix G — Historical Phase 2 approval and implementation watchouts

## G.1 Final reviewer verdict

**`PHASE 2 COMPLETE: APPROVE` — 48/50.**

The independent reviewer verified Revision 1.2 against the supplied repository snapshot and awarded 48/50 across ten criteria. The lower scores were:
- Task quality: 4/5.
- Simplicity and reuse: 4/5.

All other listed criteria were scored 5/5. The reviewer stated that no blocking architecture, schema, or parity defect remains and that the noted watchouts do not require another review round.

## G.2 Non-blocking implementation watchouts

1. **Standalone detail offset:** when an anchor is computed from `nd.raw_rest_frames[0]`, the detail offset has already been applied by `_render_standalone_detail_frames()`. Do not add it twice.
2. **Cyclic springs:** reuse `solve_spring_cyclic_rk4()` and its bounded convergence contract; do not introduce a second solver in `scene.py`.
3. **Pure periodic scene motion:** where no state is needed, prefer deterministic closed-form sampling instead of invoking a stateful solver.
4. **Reference ZIP:** retain the repository-level `references/visual_raw/` corpus; the Skill-side `visual.zip` is reported byte-for-byte redundant (102/102 SHA-256 matches). Record the hash inventory, verify no consumer depends on the archive, run the prompt/reference and release-packaging tests, then remove only the redundant Skill-side archive if those checks pass.
5. **Local verification:** the AI review inspected source and test logic, but this document does not claim that the owner's local `pytest -q`, release build, or runtime playback has been executed during this review.

## G.3 Historical owner approval boundary — superseded by Revision 1.4

This subsection records the approval boundary that followed the Revision 1.2 assessment. It is retained for audit history only. It does not waive the focused independent review required for Revision 1.4.

Implementation may begin only after the owner has reviewed the independent assessment of Revision 1.4, resolved critical findings, and explicitly sends:

`APPROVED: docs/plans/PLAN-pixelsmith-visual-quality-motion-intelligence.md`

That approval authorizes the implementation workflow defined by this plan; it does not permit skipping Wave 0, evidence collection, regression tests, visual review, or the later owner acceptance gates.


---

# Appendix H — Scene Motion Quality integration and focused review dispositions (Revisions 1.4–1.4.1)

## H.1 Accepted contributions

Revision 1.4 selectively incorporates these ideas from the secondary AI assessment and its `PLAN-scene-motion-quality.md` draft:

1. **Motion Coverage Integrity:** explicit, opt-in protection for continuous regions, with per-layer diagnosis and final-composite visibility checks.
2. **Temporal Pixel Churn:** reproducible per-layer/composite measurements, split into raw and motion-compensated views where valid, initially report-only.
3. **Foliage structure A/B/C:** independent clumps versus stable-core/moving-sprigs versus topology-aware branches with underpainting.
4. **Continuous-effect coherence experiments:** compare cloud shape drift and stable ray geometry/pattern against current per-pixel redraw behavior.
5. **Metric reconciliation:** reconcile inconsistent operator, color, and hole counts before using them as a baseline.

## H.2 Contributions not adopted as written

- **No second scene field schema.** Scene motion must use the canonical field definition/validator and shared motion implementation already specified in Rev 1.3.
- **No default `heal_holes`.** Copying rest-pose colors into moving frames can create frozen pixels, ghosting, or lighting/material mismatch. Structural underpainting and better motion-part decomposition are evaluated first.
- **No universal churn threshold.** High churn can be legitimate for water, particles, and other effects. The metric remains diagnostic until calibrated by effect class.
- **No universal static canopy rule.** A stable core is one experiment, not the required architecture for all foliage.
- **No global timing change.** The 6-second/12-fps suggestion is not accepted as a default. Comparisons hold frame count, durations, and loop behavior constant unless timing is the independent variable.
- **No composite-only palette snap.** The prior OD-F Form A/B/C parity restriction remains unchanged.

## H.3 Historical Revision 1.4 review gate — superseded by H.4

- The earlier independent `APPROVE (48/50)` result applies to Revision 1.2.
- Revision 1.3 incorporated the previously identified non-blocking watchouts.
- Revision 1.4 added substantive coverage/churn/structure experiments that were not part of the Revision 1.2 score.
- The focused reviewer subsequently returned `APPROVE (48/50)` for Revision 1.4. The plan-author's technical response and required clarifications are recorded in H.4 and incorporated into Revision 1.4.1.
- No repository source implementation, schema migration, renderer change, automatic hole healing, or global timing change is authorized by this document.

The exact eventual owner approval path remains:

`APPROVED: docs/plans/PLAN-pixelsmith-visual-quality-motion-intelligence.md`

Do not use that approval phrase until the owner has reviewed the independent revalidation of Revision 1.4.1 and explicitly chooses to authorize implementation.

## H.4 Focused reviewer response to Revision 1.4 and Revision 1.4.1 corrections

### H.4.1 Findings accepted from the reviewer

The focused reviewer supplied code and output excerpts from `pixelsmith.zip` and reported the following useful reconciliations:

- **Operator scope:** 44 detail-level operators plus 2 layer-level operators equals 46 total; 44 operators contain `phase_rad`, with 39 distinct phase values.
- **Color-count scope:** the reported counts correspond to different artifacts: 272 RGB colors in the composite PNG, 163 in the primary output GIF, and 254 in the 2× preview GIF frame.
- **Legacy churn reproduction:** the reported 19.0% / 7.9% / 10.5% / 25.2% / 1.4% values reproduce under the specific formula `mean changed RGBA pixels per adjacent/wrap step / sequence-wide ever-opaque union`. This is retained as a named legacy ratio, not silently promoted to the canonical visible-color metric.
- **W-01 — semantic backing:** an opaque sky/ground layer can make the composite alpha fully opaque while an animated canopy gap reveals the wrong scene content. An arbitrary lower layer must not count as valid backing. A layer-wide `allow_holes: true` must not bypass a stricter explicit protected-region contract.
- **W-02 — compensation availability:** do not use heuristic optical flow as a substitute for absent pixel correspondence. For patch-driven sequences without reliable mapping, retain raw churn and mark motion-compensated residual `INDETERMINATE`.
- **W-03 — experiment sequencing:** Wave 0 canopy A/B/C evaluates part partitioning, tearing, underpaint ghosting, and readability under matched periodic motion. Final wind naturalness is reassessed after Wave 1's spatial field drives the selected structure.

These findings are accepted as review evidence and are encoded in §§1.6, 10.2 G–H, Wave 0/Wave 1, OD-21–OD-24, and Experiments E-10–E-12.

### H.4.2 Coverage measurement limitation identified during plan-author review

The reviewer's canopy script computes expressions equivalent to `eroded(Frame0 alpha mask) AND NOT current-frame alpha`. This holds the Frame-0 mask at fixed screen coordinates while foliage parts move or deform. A legitimate translation/deformation can therefore expose former Frame-0 coordinates without producing a tear. Erosion reduces edge sensitivity but does not correct this coordinate mismatch.

Consequently:

- the reported 3/72.8/154, 4/96.0/207, and 6/175.9/340 mask-dependent values are coverage-loss candidates under named fixed-coordinate methods, not confirmed tearing counts;
- the 1–8 px sealed-pinhole values are a separate topological detector and must not be conflated with expected-coverage loss;
- the earlier 72/107/169 and 122–282 summaries remain unreconciled until their exact scripts, masks, and aggregation are identified;
- a Tier 2 coverage failure requires an expected protected footprint transported through validated per-frame transform/deformation correspondence;
- if the correspondence cannot be established, the result is `INDETERMINATE` or Tier 3 advisory, never a hard failure.

### H.4.3 Churn metric limitation identified during plan-author review

The reviewer's raw comparison checks all RGBA bytes. PNG/RGBA pixels can carry changing RGB values while alpha remains zero; these differences are not visible and must not increase visible-color churn. The reproduced legacy ratio is therefore preserved for historical comparability but must be supplemented by:

- alpha/coverage churn;
- visible-color contribution churn that ignores RGB under alpha zero and accounts for partial alpha;
- final-composite churn;
- motion-compensated residual churn only where source-pixel correspondence is validated;
- explicit `INDETERMINATE` status when correspondence is unavailable.

Every report must name its threshold, support mask, denominator, alpha treatment, cel-opacity treatment, and loop-seam inclusion. No churn percentage becomes a global acceptance threshold.

### H.4.4 Backing and `allow_holes` contract

A lower layer is valid backing only when the protected region explicitly names or links that layer/region as its underpaint/backing source, and that source actually covers the candidate pixel in the relevant frame. An opaque sky, ground, or unrelated scene backdrop is not valid backing merely because composite alpha is nonzero. Material-label similarity alone is not a backing contract.

A layer-wide `allow_holes: true` may continue to allow undeclared gaps, but must not suppress an explicit protected subregion check. Tests must prove both behaviors and preserve all legacy scenes without new contracts.

### H.4.5 Review disposition and next gate

The focused reviewer reported `APPROVE (48/50)` for Revision 1.4. This score is recorded faithfully as the reviewer's assessment; it is not independently recalculated here. The plan-author disposition is **`ACCEPT WITH REQUIRED CLARIFICATIONS`** because the fixed-coordinate coverage metric, raw RGBA churn semantics, and semantic backing criteria needed tighter definitions before implementation planning could be considered sufficiently actionable.

Revision 1.4.1 incorporated those clarifications. The focused revalidation response and its additional RC-01–RC-03 findings are recorded in H.5; the current gate is defined there for Revision 1.4.2.

1. §10.2 G and E-10: transported expected coverage, intentional negative space, valid backing, `allow_holes` precedence, and `INDETERMINATE` behavior;
2. §10.2 H and E-11: alpha-zero RGB handling, partial alpha, denominators, cel-opacity separation, legacy ratio naming, and compensation availability;
3. Wave 0/Wave 1 sequencing and fixture coverage;
4. OD-21–OD-27 and the implementation-readiness checklist.

This revalidation does not reopen the accepted Rev 1.3 architecture or authorize source implementation. No implementation begins until the focused revalidation is resolved and the owner explicitly approves the exact repository plan path.



### H.5 Focused revalidation response to Revision 1.4.1 (RC-01–RC-03)

The subsequent focused reviewer reported **`APPROVE WITH CONDITIONS (48/50)`** for Revision 1.4.1. The response is accepted as evidence and as a set of implementation conditions, not as proof that the replacement detector has already been validated end-to-end. Revision 1.4.2 incorporates the following dispositions.

#### H.5.1 RC-01 — pointwise monotone-warp tautology and coverage-oracle separation

**Finding accepted:** for a subset mask `P0 ⊆ A0`, applying the same pointwise, inverse-lookup raster transport `T` to both can preserve `T(P0) ⊆ T(A0)`. Comparing those two outputs can therefore return zero missing pixels by construction, even when independent child transforms create gaps in a larger continuous assembly or when the renderer's own rasterization is the behavior under test.

**Required design distinction:**

- For a **multi-part continuous assembly**, author a protected interior on the united canonical rest-pose assembly silhouette. The expected footprint follows only a validated common/bulk assembly transform. Actual coverage is the union of rendered child parts after their differential transforms plus explicitly linked backing. The child differential transforms must not be applied to the expected assembly mask, or the expected mask may inherit the same seam.
- The protected interior must exclude authored negative space and intentional separations. Do not infer that all space inside an outer bounding box or foliage envelope must be filled.
- A contour reserve may account for maximum differential displacement and rasterization tolerance, but its size must be justified by evidence. Report original protected area, retained area, kernel/radius, and retained-area ratio. An empty or ineffectively small protected mask is `INDETERMINATE`, not a passing result.
- For a **single-part rigid transform**, the transformed canonical mask is a valid reference for the rigid-motion control, but the injected-defect test must remove pixels after reference generation. Passing the rigid control does not prove the detector can find every renderer-internal defect.
- For a **single-part non-rigid deformation**, a protected subset transported through the exact same pointwise inverse-lookup rasterizer as the rendered output is self-referential. Require an independent expected-coverage/continuity oracle based on authored support semantics, a validated continuous deformation model, a conservative swept-support model, or tested topology/connectivity invariants. Wave 0 must compare candidate methods on positive and negative fixtures; it must not select one solely because it reports zero holes.
- **Morphological closing is experimental only.** It may bridge raster-scale discontinuities, but can also erase intentional openings, bridge separate objects, or miss gaps larger than its structuring element. It is not a normative detector and cannot alone justify Tier 2 severity.
- If the expected-coverage oracle is derived from the same renderer raster operation being evaluated, label it `SELF_REFERENTIAL`; use Tier 3 diagnostic at most. If an independent, validated correspondence/oracle cannot be established, return `INDETERMINATE`.

**Mathematical wording correction:** in the reviewer’s toy example `round(5 * sin(2πy/4))`, the sampled row shifts are `0, +5, 0, -5, ...`. The maximum adjacent-row shift difference is 5 px; the difference between the +5 and -5 rows is 10 px. The reported 14 is the number of pixels returned by the morphological-closing expression, not a 14 px shear magnitude. This numerical correction does not change the monotone-warp finding.

#### H.5.2 RC-02 — visible-state A-B-A and churn normalization

**Findings accepted:** RGB bytes may change under alpha-zero pixels and distort raw RGBA A-B-A counts. Partial alpha also affects visible color contribution, so simply dropping alpha-zero RGB bytes is not a complete visible-state definition.

**Required semantics:**

- Use one documented visible-state representation across visible-color churn and visible-color A-B-A. The preferred candidate is integer premultiplied RGB contribution plus alpha, with explicit rounding, alpha epsilon, and color-distance threshold; another representation requires a written rationale and parity tests.
- Measure alpha/coverage transitions separately from visible-color contribution changes. For partial alpha, the visible-color comparison must account for alpha's contribution; straight RGB comparison alone is insufficient.
- Fully transparent pixels (at or below the declared alpha epsilon) contribute zero visible RGB for measurement. Preserve a separately named raw RGBA-byte metric only for historical diagnostics.
- Do not mutate source PNGs, renderer buffers, `masks.py`, or `dither.py` merely to normalize a metric. Any source canonicalization change is a separate proposal requiring provenance, output-package parity, and legacy hash tests, plus explicit owner approval.
- Report A-B-A **pixel-frame event occurrences** and **unique affected pixel coordinates** as separate quantities. The reviewer-reported `1,998` raw and `876` visible events are event occurrences summed across the tested sequence, not unique coordinate counts.
- The reported `5,420,647` non-zero RGB samples under alpha zero are counted across the inspected layer-frame array; label them pixel-frame samples, not unique spatial pixels.
- Keep screen-space A-B-A and motion-compensated object-space A-B-A distinct. The latter is `INDETERMINATE` when source-pixel correspondence is unavailable.
- Report cel/layer opacity changes separately, while retaining final-composite measurements that show their visible effect.

#### H.5.3 RC-03 — practical Wave 0 owner-only provisional gate

A blind native-1× owner review may be used as a **provisional development gate** when independent raters are temporarily unavailable, but only to select a bounded Wave 1 prototype path. The status must be recorded as `PROVISIONAL OWNER SELECTION`.

This path:

- does not validate the selected structure independently;
- does not permit deleting or discarding unselected A/B/C variants;
- does not establish a final default, flagship acceptance, benchmark result, or competitive-quality claim;
- must be followed by at least three independent raters plus owner review before default/flagship promotion or external quality claims;
- must be marked inconclusive if the owner cannot distinguish the variants reliably.

The owner-only path reduces an internal scheduling bottleneck; it does not lower the evidence standard for product claims.

#### H.5.4 Review disposition and next gate

The reviewer’s `APPROVE WITH CONDITIONS (48/50)` is recorded as the reviewer’s own rubric result. It does not mean RC-01's candidate continuity oracle has already passed all real-scene tests. The plan-author disposition is **`ACCEPT WITH REQUIRED IMPLEMENTATION TEST CONDITIONS`**.

The next focused revalidation should verify:

1. Multi-part assembly coverage uses a bulk expected footprint independent of child differential transforms and detects injected seams.
2. Single-part non-rigid coverage does not rely on renderer-identical pointwise mask transport; self-referential or unsupported cases are labelled and not hard-failed.
3. Morphological closing passes negative controls for intentional openings, adjacent objects, and gap sizes; otherwise it remains diagnostic-only or is rejected.
4. Contour reserve cannot silently erase the protected region and turn a failed detector into a pass.
5. Visible-state churn and A-B-A share the documented alpha/premultiplied-contribution semantics, including partial alpha and alpha-zero RGB.
6. A-B-A event occurrences are distinguished from unique coordinates; cel/layer opacity is reported separately.
7. Owner-only provisional selection is correctly separated from independent validation and benchmark claims.
8. OD-25–OD-27, Wave 0/Wave 1 sequencing, and the implementation-readiness checklist are consistent.

This is a focused methods revalidation, not a general architecture reopening. No source implementation, migration, or renderer change is authorized. The owner must still explicitly approve the exact repository plan path after the focused revalidation is resolved.

#### H.5.5 Focused Revalidation Record (2026-12-11 — Wave 0 Sync)

- **Owner-reported disposition:** `APPROVE (49/50)` from referenced report `Pasted text(20261211-131508).txt` ([OWNER-REPORTED]; referenced .txt file was not present in the repository or `Downloads` folder during Wave 0 verification, so its internal rubric breakdown is not independently re-read here).
- **Epistemic boundary:** This review score is recorded as review history only. It is **not** a runtime test result, visual sign-off, or substitute for the literal owner authorization line required by `AGENTS.md` (`APPROVED: docs/plans/PLAN-pixelsmith-visual-quality-motion-intelligence.md`) prior to `src/pixelsmith/` edits.
