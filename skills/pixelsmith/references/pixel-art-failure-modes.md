# Unified Visual QA Workflow (QA-1..QA-7), Failure Modes & Defect Evidence

Use this reference to run Pixelsmith's unified hybrid QA pipeline across static sprites, rigged characters, multi-layer scenes, and animations. Every enforceable or diagnostic check code maps directly to an implemented validator in Pixelsmith.

## 1. Hybrid Enforcement Model

Every quality criterion belongs to one of four responsibilities—never force the CLI to certify subjective aesthetics, and never leave deterministic invariants to documentation alone:

| Class | Owner | Behavior |
|---|---|---|
| **ENFORCE** (Class A) | CLI & schema (`T1`/`T2`) | Deterministic PASS/FAIL on schema validity, strict palettes, declared attachments, layer/mask ownership, compositing parity, and valid lighting contracts |
| **DETECT** (Class B) | CLI diagnostics (`T3`) | Region-scoped diagnostic warnings with evidence and confidence; **never auto-deletes or auto-recolors** ambiguous pixels |
| **AI VISUAL REVIEW** (Class C) | AI Agent (Skill) | Semantic & aesthetic inspection at native 1× and enlarged scales: material readability, terrain balance, lighting mood, silhouette, intentional vs. accidental clusters |
| **HUMAN REVIEW** (Tier 4) | Human partner | Final sign-off on ambiguous findings, live playback feel, and artistic acceptance (`master_acceptance.json` / `acceptance.json`) |

## 2. Unified Seven-Stage QA Pipeline (QA-1..QA-7)

Run QA-1..QA-6 plus cross-format QA-7 on **both static and animated** outputs. Temporal QA-7 checks apply **only to animated outputs** (`frames >= 2`)—never require temporal checks for static images.

### QA-1 — Semantic & Structural Integrity
- **Inspect:** Hierarchy, component/part/layer ownership, geometry, masks, structural attachments, joints, and component boundaries.
- **Defects:** Missing referenced layers/parts, empty component masks, broken joints or floating declared attachments, unowned pixels, cross-layer parent errors.
- **ENFORCE:** `pixelsmith plan check`, `pixelsmith anatomy check --strict`, `pixelsmith layers check --strict`, `scene-component-missing`, `structural-attachment-broken`, `invalid-connectivity-policy`, `joint-gap`, `wrong-contact-zone`, `grip-contact-insufficient`, `unowned-pixels`, `underpaint-incomplete`, `underpaint-overwrites-visible`, `ownership-swap-anomaly`.
- **DETECT:** `component-mask-empty`.
- **AI visual review:** Verify unmodeled construction logic (beams, rails, roofs, piers, limbs), grounding, and stylized abstraction vs. accidental structural breaks.
- **Human review:** Resolve ambiguous stylized attachments or intentional floating fantasy elements.
- **Evidence:** Component/layer/part ID, bbox, contact pixel count, expected vs. actual parent/child relationship.

### QA-2 — Pixel & Color Integrity
- **Inspect:** Strict palette compliance, alpha crispness, isolated pixels, disconnected clusters (explicit opt-in `connectivity_policy`), 8-sealed alpha holes (`1..8px` via exact 1px-rim fast path with no opaque area cutoff, including translucent/non-normal sprite layers), broken contours, orphan color pixels, color contamination, and material-color mismatches (`references/palette-and-shading.md`).
- **Defects:** Off-palette colors under strict palette, unintended partial alpha on crisp layers, accidental 1–8px pinholes (outside valid per-frame alpha-dither provenance or scoped `allow_holes`), stray 1–3px floating fragments outside explicit `connectivity_policy` (`scatter` or dynamic `allow_animated_fragments`), broken single-color outlines, unexempted foreign-color specks, cross-material color bleed.
- **ENFORCE:** `scene-palette-violation`, `material-color-violation`, `deform-hole-created`, `deform-connectivity-broken`, `palette-exceeds-255`.
- **DETECT:** `scene-palette-drift`, `unexpected-partial-alpha`, `unexpected-alpha-hole`, `allow-holes-scope-ambiguous`, `dither-alpha-provenance-unavailable`, `disconnected-cluster`, `broken-contour`, `orphan-color-pixel`, `part-local-orphan`, `underpaint-boundary-orphan`, `material-color-mismatch`, `color-contamination`, `stray-fragments`, `near-duplicate-colors`.
- **AI visual review:** Apply the 4-way semantic classification (Intentional and valid / Potential inconsistency / Confirmed defect / Uncertain) before editing; verify intentional particles, stars, sparks, foliage tips, glints, `likely_alpha_stipple`, and architectural negative spaces (`allow_holes`, which is strictly orthogonal to `connectivity_policy`) are preserved. Note `composite_visibility_status` (`visible` | `occluded_by_higher_layers` | `layer_transparent_on_frame`) separates higher-stack occlusion from zero layer opacity, and alpha-dither exemption requires exact per-frame pixel provenance (no whole-layer bypass).
- **Human review:** Decide genuinely ambiguous decorative pixels, ambiguous multi-owner holes (`allow-holes-scope-ambiguous`), or subtle color accents.
- **Evidence:** Defect code, layer/part/component ID, sample & per-frame coords (`visible_coords`, `occluded_coords`), `composite_visibility_status`, `occluding_layers`, bbox, offending hexes, Lab `delta_ab`/`delta_e`, foreign material matches.

### QA-3 — Material & Texture Integrity
- **Inspect:** Material recognition (shape, cluster grammar, surface orientation, contrast), purposeful dithering, checkerboard overuse, repetitive tiling noise, cluster scale consistency, and texture density transitions (`references/visual-discipline.md`).
- **Defects:** Large unintended 2x2 checkerboards, mechanical stamp repetition, uniformly scattered dot-noise, texture contradicting roof/terrain/wood surface planes, distinct materials merging visually.
- **ENFORCE:** Rigid-material deformation vetoes (`material-deform-violation`).
- **DETECT:** `excessive-checkerboard`, `repetitive-texture-pattern`, `cluster-anomaly`, `cluster-noise-regression`.
- **AI visual review:** Judge whether each material (rock, soil, grass, foliage, water, wood, roof, metal, cloth, skin) reads clearly at 1× and enlarged views and whether dithering serves an explicit tonal/atmospheric role.
- **Human review:** Approve stylized dithering or intentional repeating motifs.
- **Evidence:** Layer/material ID, bbox, 2x2 checkerboard count/ratio, periodic shift `(dx, dy)` & match ratio, active `dither_policy`.

### QA-4 — Composition & Spatial Integrity
- **Inspect:** Perspective consistency, FG/MG/BG depth separation, near-to-far detail & contrast hierarchy, spatial detail distribution across comparable regions, grounding, occlusion, and negative-space balance.
- **Defects:** Unexplained featureless patches adjacent to densely detailed same-depth regions, flattened depth planes, perspective contradictions, floating props, cluttered silhouettes blocking focal hierarchy.
- **ENFORCE:** `bg-depth-separation-weak`, `bg-horizontal-seam`, `tile-grid-indivisible`, `tile-seam-mismatch`, `ui-nine-slice-stretch-corrupt`, `ui-contrast-insufficient`.
- **DETECT:** `uneven-detail-distribution`, `silhouette-readability-1x`, `detail-hierarchy-shallow`, `bg-high-frequency-clutter`, `tile-repetition-risk`.
- **AI visual review:** Compare regions of equal depth/importance; preserve intentional negative space (sky corridors, calm water, readable paths); verify environment-specific rules (Sky/Clouds, Mountains/Hills, Water, Architecture, Vegetation, Paths/Fences).
- **Human review:** Judge overall focal composition, artistic balance, and style-specific abstraction.
- **Evidence:** Region/layer bboxes, flat vs. dense cell metrics, depth-plane Lab separation, 1× and zoomed renders.

### QA-5 — Lighting Integrity
- **Inspect:** Primary light direction & elevation, highlight placement on oriented surfaces, cast-shadow direction & length, contact/occlusion shadows, ambient fill, local emissive sources, material illumination response, and atmospheric depth.
- **Defects:** Contradictory primary light declarations, components lit opposite the scene light with no secondary source, symmetric pillow-shading under directional light, missing contact shadows, emissive accents behaving incoherently.
- **ENFORCE:** `lighting-contract-contradiction` (in `pixelsmith plan check`), `vfx-emissive-hierarchy`.
- **DETECT:** `lighting-direction-mismatch`, `shading-direction`, `pillow-shading`.
- **AI visual review:** Verify cast-shadow geometry/length against light elevation, contact shadows at ground intersections, material-specific specular/diffuse response, and coherent separation of sunlight, ambient light, and local emissive sources.
- **Human review:** Approve dramatic mood lighting, stylized rim lights, or complex multi-source lighting aesthetics.
- **Evidence:** Primary/secondary light source IDs, layer bbox, lit vs. shadow luminance means, visual highlight/shadow audit.

### QA-6 — Final Compositing Integrity
- **Inspect:** The fully composited 1× and zoomed image across every distinct composited state (`scene-qa-v3`) after all layers, masks, blend modes, and atmospheric effects stack together.
- **Defects:** Blank composites, layer z-order/occlusion errors, emergent high-contrast 1px seam pixels or hard-edged translucent overlay artifacts (inspected across all layer kinds unless `allow_hard_overlay_edges: true`), background leaks, atmospheric rays cutting implausibly across foreground silhouettes.
- **ENFORCE:** `empty-composite`, `layer-composite-mismatch`, `composite-mismatch-f0`, `motion-layer-collision`.
- **DETECT:** `composite-boundary-artifact`, manifest promotion warnings (`promoted-z-order-change`, `promoted-blend-backdrop-change`, `promoted-translucent-overlap`).
- **AI visual review:** Inspect the final composite alongside individual layers (`--evidence-dir DIR`) to catch overlap seams, occlusion errors, and cross-layer contrast clashes invisible in isolated layers.
- **Human review:** Final visual sign-off on the integrated scene.
- **Evidence:** Composite local coordinates, bbox, visible & `occluding_layers` IDs, rendered composite + isolated per-layer zoomed crops (`overview_f{fi}.png` + `finding_*_f*_c*.png`).

### QA-7 — Cross-Format & Temporal Integrity
- **Inspect:** Form A composite, Form B independent component PNGs + `manifest.json`, and Form C editable `.aseprite` parity (`references/production-handoff.md`). For animated scenes (`frames >= 2`), **Adaptive Exhaustive Multi-Frame QA** validates every distinct layer and composite raster state across all frames (7 dependency-hashed caches + bit-exact `R=1`/`R=3` delta rescanning + motion/mask identity cross-frame tracking, recorded in `metrics.frame_coverage`), alongside temporal loop closure, timing, motion smoothness, dither stability, and detail coverage.
- **ENFORCE:** `pixelsmith package verify OUT` (all 9 OD-F checks), `pixelsmith layers check-manifest`, `dynamic-detail-unanimated`, `static-detail-drift`, `repair-scope-violation`, `downstream-base-regression`.
- **DETECT:** `loop-seam-continuity`, `dither-shimmer`, `uniform-detail-motion`, `pose-distinctness`, `body-participation`, `arc-continuity`, `material-color-conservation`, `pixel-conservation-anomaly`, `operator-quantization-chatter`, `loop-velocity-discontinuity`, `secondary-lag-absent`.
- **AI visual review:** Inspect contact sheets, `*_diff.png` / `*_mcdiff.png`, optional `--evidence-dir DIR` zoomed crop packs (synchronized with `--ignore`), every frame PNG, `.aseprite` layer structure, and the mandatory Vegetation, Clouds/Atmosphere, and General Animation quality gates in `references/natural-motion-and-taxonomy.md` (stable leaf attachment & pivot articulation, slow seamless cloud/mist drift, loop position & velocity continuity).
- **Human review:** Judge live `.gif` / `.apng` playback and interactive Aseprite editability.
- **Evidence:** Package verification JSON, SHA-256 manifest, `metrics.frame_coverage`, per-frame `evidence_index.json` (when `--evidence-dir` is passed), seam metrics, contact/diff sheets.

## 3. Defect Severity & Evidence Reporting Contract

Classify every reported visual defect consistently:

- **`critical`**: Output is structurally corrupted, empty, off-contract in indexed/compositing invariants, or unusable.
- **`high`**: Major visual inconsistency, strict palette/material/attachment violation, or obvious lighting/structural defect.
- **`medium`**: Noticeable local quality degradation (e.g., stray disconnected cluster, localized checkerboard patch, material mismatch, pinhole).
- **`low`**: Minor polish issue or uncertain anomaly requiring visual review.

Every reported finding must record (where applicable): **defect identifier / code**, **QA stage (`QA-1`..`QA-7`)**, **region/component (`layer`, `component`, `bbox`, `coords`)**, **category**, **severity**, **disposition (`confirmed_violation` | `suspected_defect` | `review_required`)**, **confidence (`high` | `medium` | `low`)**, **description & why defective**, **supporting evidence**, and **recommended corrective principle**.

**Symptom vs. root-cause discipline:** Never invent pipeline root causes from a rendered PNG alone. Report observed visual symptoms separately from confirmed source/lineage defects traced via `pixelsmith trace` or layer inspection.

## 4. Check-Linked Remediation Catalog (`DEF-01`..`DEF-05`)

- **`DEF-01` Cross-material color bleed (`material-color-violation`, `material-color-mismatch`, `color-contamination`):** Inspect via `pixelsmith ref analyze` and `pixelsmith qa` / `pixelsmith scene check`, classify semantically, then recolor only confirmed defects inside a bounded repair scope.
- **`DEF-02` Underpaint boundary orphan (`underpaint-boundary-orphan`):** Trace exact root op with `pixelsmith trace SPEC --frame F --at X,Y`, fix `underpaint/*.pgrid`, and verify zero new orphans.
- **`DEF-03` Accidental 1px specks vs. intentional details (`part-local-orphan`, `orphan-color-pixel`):** Never run blind `--despeckle`. Declare purposeful 1px highlights/accents in `visual_plan.pixel_grammar.intentional_1px` / `intentional_clusters` and repair only confirmed stray specks via targeted patches.
- **`DEF-04` Near-static / frozen-body action (`pose-distinctness`, `body-participation`, `arc-continuity`):** Validate `choreography.json` with `pixelsmith choreo check SPEC --strict` and inspect `pixelsmith choreo silhouettes SPEC -o silhouettes.png`.
- **`DEF-05` Material/glow dropout & override masking (`material-color-conservation`, `AUDIT: overridden checks`):** Run `pixelsmith qa SPEC` to catch sudden color disappearance and surface relaxed `spec.checks` overrides.
- **Bounded repairs (`repair-scope-violation`, `downstream-base-regression`):** Snapshot via `pixelsmith repair snapshot SPEC -o before.npz`, edit only inside `repair_scope.json`, and verify with `pixelsmith repair check SPEC --scope repair_scope.json --before before.npz`.
- **Low-confidence reference pixels (`?` `PART_UNKNOWN`):** Resolve every `?` emitted by `pixelsmith ref convert` before running `pixelsmith anatomy check`.
- **Live playback review:** Generate an HTML Look-Round Review Pack with `pixelsmith choreo review-pack SPEC -o review_pack` before final human acceptance, or build a verified multi-clip reel via `pixelsmith showcase TARGET -o OUT_DIR --verify`.

## 5. Production Craft QA & Normal-Map Gate Codes (`v1.5.1`)

- **Detail density & shading (`low-detail-large-part`, T2 `>=64px` / T3 `48-63px`):** Large non-VFX parts (`>=80px` 4-connected interior) must use `>=3` interior tonal values and coherent `>=2px` pixel clusters (exempting `flat_cel`, `sketch`/`limited`, `slime`, `vfx`, `emissive`, `liquid`). Random 1px static noise and smooth 3-band low-poly cylinders both fail.
- **Crunchy melee attacks (`attack-missing-smear-trail` T2, `attack-cramped-reach` T2, `attack-weak-elevation-contrast` T3):** Non-thrust/non-projectile `>=10f`, `>=48px` melee attacks require bold smear VFX extending past `f0_bbox` and clear high-to-low strike elevation contrast (`VR-006`).
- **Temporal craft & loop integrity (`torso-teleport-spike`, `loop-seam-exceeds-step`, `deform-shimmer-budget`, `collapse-mass-loss`, `trailing-static-pad`):** Catches mid-clip torso teleports, rough forward-loop wrap seams, excessive per-frame `deform` shimmer/redraws on rigged clips, unintended silhouette mass collapse (`<78%` non-VFX area), and trailing static dead-pad frames on non-looping clips.
- **Normal-map & showcase deliverables (`missing-normal-maps`, `normal-map-parity-mismatch`, `showcase-frame0-blank`):** When `normal_maps` is enabled in `spec.json` or `work_order.json`, Tier-1 verifies packed sheet + every per-frame `_normal.png` exist with 0px alpha parity and valid `+Z` hemisphere; `*_showcase.gif` files discovered by `gate` must render a real hero sprite on Frame 0.

## 6. Hybrid Mold & Anti-Stiffness QA Codes (`v1.6.0`)

- **Era-1 Structural Contracts (Tier-2 `ENFORCE`):**
  - `part-missing`: Non-VFX part present on `f0` vanishes to `0px` on a later frame without an active `complete_occlusion` contract.
  - `weapon-limb-length-drift`: Rigid weapon/prop/bone principal-axis span drifts `>25%` from `f0` on a non-`breakdown_smear`, non-foreshortened frame without occlusion.
  - `uncontrolled-calm-shimmer`: `>=80%` of calm frames (`idle` clips, or `neutral` frames outside `breakdown_smear`/`impact_squash` adjacency on `>=6f` clips) show unexempted `part-local-orphan` or `flicker` outside `micro_motion`, `intentional_1px`, and `ephemeral_vfx`.
  - `excessive-deform-role-ratio`: `idle` clip declares any deform role (`breakdown_smear`, `impact_squash`, `overshoot`), or a `>=4f` clip declares deform roles on `>40%` of its frames.
- **Era-2 Anti-Stiffness & Combat Readability (Tier-3 `DETECT`, elevated to Tier-2 `FAIL` in `pixelsmith gate SPEC --profile deliver`):**
  - `rigid-spine-in-dynamic-motion`: Dynamic action lacks coherent spine flexion; animate coherent spine bend (`references/mold-and-2d-polish.md`) or opt out stoic/mechanical rigs explicitly via `choreography.json` `part_roles["torso"] = "quiet"` or `"pinned_anchor"` (never bare `rigid_skeleton`).
  - `disconnected-attack-smear`: Peak melee smear has `>=60%` of its pixels floating `>4px` away from the swept trajectory of strike limbs/weapons.
  - `weak-attack-anticipation-or-impact`: `>=10f`, `>=48px` melee attack lacks pre-strike anticipation coil/windup or post-strike impact compression/lunge/hit-stop hold.
