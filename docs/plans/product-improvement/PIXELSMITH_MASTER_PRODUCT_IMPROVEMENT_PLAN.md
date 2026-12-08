# PIXELSMITH — MASTER PRODUCT IMPROVEMENT PLAN (REV3)

**Document Role:** Core Master Plan (1 of 4 Core Documents + 6 Wave Subplans)  
**Revision:** REV3 — Architecture & Quality Transformation Plan  
**Status:** `PROPOSED — READY FOR INDEPENDENT REVIEW (NO IMPLEMENTATION AUTHORIZED)`  
**Repository Audited:** `D:\pixelsmith` (version `0.2.0` declared in [pyproject.toml](file:///D:/pixelsmith/pyproject.toml#L6-L7))  
**Baseline Test Run:** `288 passed, 3 failed, 2 skipped` (`pytest -q -p no:cacheprovider -rA`, 68.72s)  
**Operating Rule:** Planning-only deliverable. Zero source code, tests, assets, prompts, or owner-authored documents were modified. Implementation requires independent AI assessment and explicit owner approval (`APPROVED: ...`).

---

## 1. Document Set & Revision Lineage

### 1.1 Relationship to Prior Planning Documents (Preserved Intact)

Two prior strategy documents exist in [docs/plans/](file:///D:/pixelsmith/docs/plans/) and are preserved untouched:

| Existing Document | Role & History | How REV3 Relates to It |
|---|---|---|
| [MASTER PRODUCT IMPROVEMENT & QUALITY TRANSFORMATION PLAN.md](file:///D:/pixelsmith/docs/plans/MASTER%20PRODUCT%20IMPROVEMENT%20%26%20QUALITY%20TRANSFORMATION%20PLAN.md) | Owner-authored master proposal (Vietnamese; 10 master deliverables, 8 Parts, 6 Waves, 6 Pixelcore concepts extended with game-art concerns). | REV3 operationalizes the owner's strategic direction into the owner-approved **9 Visual Construction Domains + 3 Cross-Cutting Technical Systems**, consolidates documentation into **4 core documents + 6 Wave subplans**, grounds Part 0 in direct inspection of `D:\pixelsmith`, and tightens epistemic QA tiers and Gate Q conditions. |
| [PLAN-competitive-edge.md](file:///D:/pixelsmith/docs/plans/PLAN-competitive-edge.md) | Earlier v2 competitive roadmap referencing a separate Choreography clone (Gate 0), `RotSprite` rotation, an `impact` phase, and distribution tracks (`Track A–H`). | **Superseded in scope and sequencing by REV3.** REV3 removes any dependency on external Git clones/history, rejects automatic rotation/warping/blur as default, strictly preserves frozen `pixelsmith-choreography/1` (excluding any `Impact` phase/field), and gates Aseprite/Unity integration and distribution strictly downstream of **Gate Q**. |

### 1.2 REV3 Planning Document Set (Exact Structure)

**Core Planning Documents (4):**
1. **Master Plan (this document):** [PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md)
2. **Part 0 Audit, Forensic Autopsy & Data Model:** [PIXELSMITH_ARCHITECTURE_AND_FAILURE_AUTOPSY.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_ARCHITECTURE_AND_FAILURE_AUTOPSY.md)
3. **Part 1 QA Standards & 30-Task Benchmark:** [PIXELSMITH_QUALITY_STANDARDS_AND_BENCHMARK.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_QUALITY_STANDARDS_AND_BENCHMARK.md)
4. **Cross-Wave Risks, Dependencies & Owner Decisions:** [PIXELSMITH_WAVE_RISK_REGISTER.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_WAVE_RISK_REGISTER.md)

**Wave Implementation Subplans (6):**
- **W1:** [W1_FOUNDATION_AND_FORENSICS.md](file:///D:/pixelsmith/docs/plans/product-improvement/W1_FOUNDATION_AND_FORENSICS.md) — Foundation, repo baseline hygiene, forensics completion, Part 1 QA standard, 30-task benchmark & 12-task pilot.
- **W2:** [W2_VISUAL_PLANNING.md](file:///D:/pixelsmith/docs/plans/product-improvement/W2_VISUAL_PLANNING.md) — Nine-domain Visual Contract (`visual_plan.json`), unified workflow router, and four execution profiles (`Quick`, `Standard`, `Advanced`, `Export`).
- **W3:** [W3_PROVENANCE_AND_QA.md](file:///D:/pixelsmith/docs/plans/product-improvement/W3_PROVENANCE_AND_QA.md) — Multi-hop `operation_id` provenance extending `M1FrameState`/`M2FrameState`, two-level repair scope & `FrameSpec.base` DAG protection, four-tier epistemic QA, fault-injection verification.
- **W4:** [W4_ANIMATION_AND_REPAIR.md](file:///D:/pixelsmith/docs/plans/product-improvement/W4_ANIMATION_AND_REPAIR.md) — Choreography V1 (`pixelsmith-choreography/1`) integration directly in `D:\pixelsmith`, action-specific motion contracts, Look-Round HTML review & repair workflow, remediation and owner acceptance of the three rejected animation cases (**Gate Q**).
- **W5:** [W5_REFERENCE_INTELLIGENCE.md](file:///D:/pixelsmith/docs/plans/product-improvement/W5_REFERENCE_INTELLIGENCE.md) — Reference-Assisted Authoring pipeline (decomposition, part/silhouette/material/topology hypotheses with explicit confidence & human review), visual reference library curation & retrieval (`ref pick`).
- **W6:** [W6_INTEGRATION_AND_EXPANSION.md](file:///D:/pixelsmith/docs/plans/product-improvement/W6_INTEGRATION_AND_EXPANSION.md) — Post-Gate-Q native `.aseprite` reader/writer, Unity layered C# importer, full 30-task benchmark expansion, formal C2 evaluation (kept separate/deferred), and specialized game-art workflows (tilesets, UI, backgrounds, VFX).

---

## 2. Executive Summary & Strategic Diagnosis

### 2.1 Core Product Problem

Direct inspection of `D:\pixelsmith` confirms a stark gap between **structural verification** and **actual visual/motion quality**:

- **Strong structural core already exists:** Deterministic `.pgrid` indexed grids ([grid.py](file:///D:/pixelsmith/src/pixelsmith/grid.py)), line-numbered `.patch` editing ([patch.py](file:///D:/pixelsmith/src/pixelsmith/patch.py)), CIE Lab palette snapping and core-weighted cleaning ([palette.py](file:///D:/pixelsmith/src/pixelsmith/palette.py), [clean.py](file:///D:/pixelsmith/src/pixelsmith/clean.py)), multi-channel reversal linting ([animlint.py](file:///D:/pixelsmith/src/pixelsmith/animlint.py)), Level-1 semantic anatomy ([anatomy.py](file:///D:/pixelsmith/src/pixelsmith/anatomy.py), 3,439 LOC), Level-2 render layers & underpainting contracts ([layers.py](file:///D:/pixelsmith/src/pixelsmith/layers.py), 3,534 LOC), and Level-3 layered PNG + `manifest.json` export with `0px` RGBA composite verification ([export_layers.py](file:///D:/pixelsmith/src/pixelsmith/export_layers.py), 1,089 LOC).
- **Yet bad artwork and poor motion pass with `OK: no consistency warnings`:**
  - `examples/tree_enemy/anims/claw_reach_layered/spec.json` passes `anim lint --require-lock` with **0 warnings**, yet at peak (`f3`) silhouette IoU vs `f0` is `0.9573` (a 3px rigid arm slide on a 128×128 canvas while trunk, head, canopy, vines, left arm, and roots stay 100% frozen), AND reveals a **brand-new isolated 1px orphan pixel at `(45, 71)`** caused by underpaint color mismatch (`#1a1c2c` painted next to `#5d275d`), silently masked by `animlint.py:313`'s `o > base_orphans + 2` slack!
  - `examples/tree_enemy/master.pgrid` itself carries **10 isolated orphan pixels** and **15 cross-material cool blue/teal canopy pixels inside warm bark parts** (including two dangling blue pixels `(46, 77)–(46, 78)` beneath the right armpit).
  - `examples/player/anims/idle/spec.json` and `examples/tree_enemy/anims/idle/spec.json` both disable `"ease_check": 0` and relax `"max_changed_ratio": 0.72` to let 48–65% full-body redraw patches pass, while `player/anims/idle` drops the sword's cyan glow color (`#73eff7`) completely on `f1` (17px → 0px).
  - **Choreography and the three rejected animation cases are NOT in `D:\pixelsmith`:** Exhaustive search confirms zero `choreo` modules/commands/tests, zero `player_rigged` assets, and absence of `tree_enemy/anims/claw_strike_vslice`, `player_rigged/anims/sword_slash`, and `player_rigged/anims/idle_breathe`.
  - **Provenance today is ephemeral and single-hop:** `M1FrameState.prov` / `origin_coord` and `M2FrameState.layer_prov` / `layer_origin` exist in memory, but `inherit_m1_state` and `inherit_m2_state` reset provenance on every frame hop, discard `operation_id` identity, and never persist traces for coordinate diagnosis or scoped repair.

### 2.2 Strategic Recommendation

Adopt a **Quality-First, Six-Wave Product Transformation** anchored on **Gate Q**:
1. **Do NOT build exporters (`.aseprite`, Unity layered importer) or expand to tileset/UI/VFX workflows until Gate Q passes.**
2. **Extend—do not replace—Pixelsmith's existing `.pgrid`, `.patch`, `M1FrameState`, `M2FrameState`, and `export_layers.py` architecture.**
3. **Separate technical validity from artistic quality via four epistemic QA tiers** (`Tier 1` Deterministic Invariants, `Tier 2` Contract-Based Validation, `Tier 3` Calibrated Heuristic Signals, `Tier 4` Artistic Judgment) with mandatory `INDETERMINATE` verdicts when authoritative contracts are absent.
4. **Build Choreography V1 (`pixelsmith-choreography/1`) natively inside `D:\pixelsmith` (W4)** on top of the W2 Visual Contract and W3 Provenance/Scope/QA foundations, then rebuild, visually review, and obtain explicit owner acceptance on all three rejected action archetypes (`idle_breathe`, `sword_slash`, `claw_strike_vslice`) before opening W5/W6.

---

## 3. Target Product Architecture: Nine Visual Construction Domains + Three Cross-Cutting Technical Systems

Pixelsmith is organized around **what it understands and controls visually** (Nine Visual Construction Domains) supported by **how it guarantees correctness, traceability, and editability** (Three Cross-Cutting Technical Systems). This is Pixelsmith's own architecture—not a copy of Pixelcore's WebGL2 procedural-scene stack.

```mermaid
flowchart TB
  subgraph USERS["Inputs & Authoring Interfaces"]
    B["Brief / Style / Natural Language"]
    R["External Reference Images (Optional)"]
    H["Owner Visual Review & Acceptance"]
  end

  subgraph ROUTER["Workflow & Execution Profile Engine (Single Unified Engine)"]
    WF["4 Authoring Workflows:<br/>Direct Pixel | Reference-Assisted | Animation | Repair"]
    PR["4 Execution Profiles:<br/>Quick | Standard | Advanced | Export"]
  end

  subgraph DOMAINS["Nine Visual Construction Domains (What Pixelsmith Understands & Controls)"]
    direction LR
    D1["1. Intent &<br/>Visual Contract"]
    D2["2. Plane &<br/>Spatial Structure"]
    D3["3. Anatomy &<br/>Topology"]
    D4["4. Shape"]
    D5["5. Form"]
    D6["6. Material"]
    D7["7. Palette, Value<br/>& Light"]
    D8["8. Pixel Grammar<br/>(Continuous)"]
    D9["9. Motion &<br/>Choreography"]
  end

  subgraph SYSTEMS["Three Cross-Cutting Technical Systems (Foundational Infrastructure)"]
    SA["A. Provenance<br/>(operation_id, multi-hop lineage, .ptrace)"]
    SB["B. Editability & Scope Control<br/>(ownership, scope lock, base DAG rebuild)"]
    SC["C. Quality Assurance<br/>(4 Epistemic Tiers + INDETERMINATE)"]
  end

  subgraph DELIVERY["Delivery & Evaluation (Post-Gate Q Expansion)"]
    OUT["PNG / GIF / Sheet / Layered PNG + Manifest"]
    EXP["W6: Native .aseprite + Unity Layered Importer"]
    BM["30-Task Master Benchmark (12-Task Pilot Subset)"]
  end

  B --> WF
  R --> WF
  WF --- PR
  PR --> DOMAINS
  DOMAINS <--> SYSTEMS
  SYSTEMS --> OUT
  OUT --> H
  H -->|"Gate Q Passed"| EXP
  OUT --> BM
```

### 3.1 Nine Visual Construction Domains

| # | Domain | What Pixelsmith Understands & Controls | Authoritative Artifacts | Scope Flexibility / Guardrails |
|---|---|---|---|---|
| **1** | **Intent & Visual Contract** | Requested asset, gameplay purpose, camera/view, art style, canvas/PPU, viewing conditions, hard constraints, acceptance criteria. | `brief.json`, `style.json`, `visual_plan.json` (`pixelsmith-visual-plan/1`) | Lightweight contract in `Quick`; full contract in `Standard`/`Advanced`. |
| **2** | **Plane & Spatial Structure** | Depth planes, z-ordered layers, foreground/midground/background occlusion order, underpaint exposure boundaries, spatial hierarchy. | `layers.json`, `master.segments`, `underpaint/*.mask`, `visual_plan.planes` | **Optional depth complexity:** Simple flat sprites use a single implicit plane; never require parallax or multi-layer rigs for a 16×16 slime. |
| **3** | **Anatomy & Topology** | Semantic parts, parent-child hierarchy, joints, attachment units, pivots, mirror pairs, allowed/forbidden contacts, cavity/occlusion contracts. | `anatomy.json`, `master.parts`, `anatomy.lock.json` | Optional for simple static props/icons; required for rigged/articulated animations and scoped part repairs. |
| **4** | **Shape** | Silhouette readability at 1×, contour clarity, proportions, shape language, negative space, inter-part silhouette separation. | `visual_plan.shape`, silhouette masks, 1×/N× previews | Checked early at silhouette block-in and at key poses via silhouette strips. |
| **5** | **Form** | Perceived volume, surface orientation, major planes, curvature, structural solidity across poses. | `visual_plan.form` (volume cues, plane breaks) | **No mandatory 3D/normal maps:** Form is authored and checked through 2D pixel value grouping and plane logic, not forced 3D rendering. |
| **6** | **Material** | Material classes (bark, foliage, steel, cloth, skin, leather, glow/VFX), allowed palette subsets per material, surface texture/pattern rules. | `visual_plan.materials`, material-to-part & material-to-palette-ramp maps | Enables detecting cross-material color leaks (e.g., canopy blue `#29366f` inside bark `trunk`) when contracted. |
| **7** | **Palette, Value & Light** | Locked palette compliance, value hierarchy, hue-shifted ramps within locked palette, global/local light direction, highlights, cast/core shadows. | `palette` (`.pgrid`/`style.json`), `visual_plan.lighting` (`light_dir`, ramp specs) | Lighting must obey pixel-art readability and never introduce off-palette colors or unrequested gradients/AA. |
| **8** | **Pixel Grammar** | Coherent pixel clusters, cluster-size variation, edge rhythm, contour consistency (selective/single/lineless), color transitions, isolated 1px detail discipline, density restraint, noise suppression. | Continuous checks across master blocking, shading, clean, and every animation frame | **Checked throughout construction, never deferred only to a final cleanup pass.** Distinguishes intentional 1px glints/pupils from noise. |
| **9** | **Motion & Choreography** | Action intent, poses, V1 phases, timing & spacing, anticipation, action/strike, follow-through, recovery, part roles (driver/supporting/counterbalance/secondary/pinned), temporal consistency. | `choreography.json` (`pixelsmith-choreography/1`), `spec.json`, `*.patch`, `motion_contract` | **Optional for static assets**, but animation-relevant structural needs (limb clearance, underpaint seams, joint overlap) are surfaced during initial Domain 1–3 planning when the brief declares animation intent. |

### 3.2 Three Cross-Cutting Technical Systems

These three systems are **foundational infrastructure** shared across all domains and workflows—never treated as Domains 10–12:

| System | Responsibilities | Core Mechanisms |
|---|---|---|
| **A. Provenance** | Track where every pixel came from, which semantic part and render layer own/display it, and which stable operation produced it. Support coordinate lookup, motion-compensated diff, and reproducible repair history. | Extends `M1FrameState` & `M2FrameState` with stable `operation_id`, compact per-pixel `op_id_grid` + `root_origin` raster, per-build `op_table`, `.ptrace` sidecars, and `pixelsmith trace` CLI. |
| **B. Editability & Scope Control** | Enforce ownership, attachment, permitted edit regions, coupled masks, layer isolation, and downstream `FrameSpec.base` DAG consistency. Prevent silent edits to unrelated regions. | `RepairScope` lock (`Target Region ∪ PermittedCoupledMask`), layer-aware composite-vs-underpaint-reveal rules, `FrameSpec.base` topological dependency rebuild & invariant check. |
| **C. Quality Assurance** | Evaluate outputs across **four epistemic QA tiers** (`Tier 1` Deterministic Invariants, `Tier 2` Contract-Based Validation, `Tier 3` Calibrated Heuristic Signals, `Tier 4` Artistic Judgment) with explicit `INDETERMINATE` verdicts and visual evidence. | Unified `QAFinding` record, separate per-tier verdicts (never a single collapsed global PASS), fault-injection mutant suites, HTML Look-Round Review Pack, signed `acceptance.json`. |

---

## 4. Model vs. Workflow & Execution Profiles

### 4.1 Strict Separation of Concerns

- **Nine Domains (Model):** Describe *what* visual concepts Pixelsmith represents, constrains, and validates.
- **Four Authoring Workflows (Process):** Describe *how* a specific user task selects and sequences the relevant domains.
- **Four Execution Profiles (Depth):** Control *how rigorously* the single unified engine runs stages, checks, and evidence generation—without duplicating pipeline code.

No asset is forced through all nine domains in a fixed linear sequence (for example, a 16×16 static coin icon uses Domains 1, 4, 6, 7, 8 with no Domain 2 multi-layer stack, no Domain 3 joint tree, and no Domain 9 choreography).

### 4.2 Four Authoring Workflows

| Workflow | Trigger / Typical Assets | Domains Activated | Core Steps & Gates |
|---|---|---|---|
| **A. Direct Pixel Authoring** | Simple or small sprites (initial heuristic: `<= 32×32`, simple prop/character, no external reference; **size is an initial heuristic, never a hard-coded cutoff**—a complex 32×32 multi-part boss can route to Reference-Assisted or Advanced). | D1 → D4 (silhouette) → D7 (value/color masses) → D5/D6 (form/material) → D8 (clusters & details, continuous) → optional D2/D3 if animating. | 1. Brief & Visual Contract → 2. Silhouette block-in + 1× check → 3. Color masses & value grouping → 4. Shading, material cues, cluster refinement → 5. Continuous Pixel Grammar & QA → 6. Master Acceptance Gate. |
| **B. Reference-Assisted Authoring** | Large or complex assets (`>= 48×48` heuristic, detailed creatures/characters, or any task with user/generated reference images). | D1 → Reference Intelligence (W5) → D4/D6/D7 (clean/snap) → D2/D3 (part/layer segmentation) → D8 (localized pixel repair) → Master Acceptance. | 1. Brief & Visual Contract → 2. Reference ingest & decomposition (with confidence scores) → 3. Deterministic `clean` / grid projection → 4. Human-reviewed segmentation (`.parts`/`.segments`/underpaint) → 5. Localized Pixel Grammar & material repair → 6. Master Acceptance Gate. |
| **C. Animation Authoring** | Any animated asset built on an **accepted master** and semantic structure (flat or M1/M2 rigged). | D1 + D3/D2 (from master) + D9 (Choreography & Motion Contract) + D4 (pose silhouette) + D8 (per-frame pixel grammar) + Systems A/B/C. | 1. Verify accepted Master + Lock (`--require-lock` if rigged) → 2. Action-specific Motion Contract & `choreography.json` → 3. Key poses (`--keys-only`) + silhouette strip & visual review → 4. In-betweens & secondary motion (hybrid rigid + ownership-aware discrete pixel poses) → 5. Four-Tier QA + Provenance/MC-Diff → 6. HTML Look-Round Review & Owner Acceptance. |
| **D. Repair Workflow** | Fixing any defect identified by QA, forensic trace, or owner visual review on an existing static sprite or animation. | Systems A (diagnose) → B (scope lock & dependency graph) → targeted Domain(s) → System C (re-validate) → Review. | 1. Diagnose pixel/region via `trace` & defect catalog → 2. Declare `RepairScope` (`frame`, `layer`/`part`, `target_region`, `permitted_coupled_mask`) → 3. Apply bounded patch → 4. Level-1 invariant check on edited `(frame, layer)` outside scope → 5. Level-2 topological rebuild & check of downstream `FrameSpec.base` dependents → 6. Before/After evidence review. |

### 4.3 Four Unified Execution Profiles

All four profiles execute through **one shared pipeline engine** parameterized by a declarative `ProfileConfig` dataclass—eliminating duplicate pipeline code.

| Profile | Selection / Routing | Inputs | Active Validations | Skipped / Deferred Operations | Outputs | Automatic Escalation Rules |
|---|---|---|---|---|---|---|
| **`Quick`** | Small static sprites, rough `--keys-only` exploration, or rapid patch iteration. | `brief.json` (required fields) or `.pgrid` / `spec.json`. | Tier 1 invariants + lightweight Tier 3 static/sketch checks (`lint`, `sketch` anim profile). Tier 2 runs only for already-attached contracts. | Full `visual_plan.json` form/material sections; `--trace` sidecars; HTML review pack; `--hide-layer` replay; layered manifest export. | `.pgrid`, 1×/N× PNG, or `keys/` contact/diff/GIF. | Auto-escalates to **`Standard`** if spec includes `anatomy.json`/`layers.json`, canvas `>= 48×48` with multi-part motion, or Tier 1/2 failure requires provenance diagnosis. |
| **`Standard`** | Default production authoring for sprites and animations. | `brief.json`, `visual_plan.json` (core domains), master `.pgrid`, optional `anatomy.json`/`layers.json`, `spec.json`. | Full Tier 1 + Tier 2 (all declared contracts) + Tier 3 calibrated signals + mandatory visual inspection prompts (Tier 4). | Deep per-pixel `.ptrace` sidecars unless defect/repair triggered; `--hide-layer` multi-replay unless layers changed; W6 external engine exports. | Standard `out/` (`frames/`, sheet, JSON, GIF, contact, diff, `manifest.json` + `layers/` if M2) + structured QA JSON. | Auto-escalates to **`Advanced`** if any Tier 1/2/3 warning fires during build, if repair scope lock is invoked, or if `choreography.json` is active. |
| **`Advanced`** | Rigged multi-layer animations, Choreography V1 authoring, forensic diagnosis, and scoped repairs. | Full `visual_plan.json`, `anatomy.json`, `layers.json`, `anatomy.lock.json`, `choreography.json`, `spec.json`, optional `repair_scope.json`. | All Tier 1–3 checks + full multi-hop provenance (`--trace`), motion-compensated diff (`*_mcdiff.png`), `--hide-layer` replay, Repair Scope Lock (Level 1 + Level 2 DAG check), silhouette strip, HTML Look-Round Review Pack. | None within authoring/QA; external W6 exporters remain opt-in (`Export`). | All `Standard` outputs + `trace/` (`.ptrace.npz` + `op_table.json`), `*_mcdiff.png`, `*_silhouettes.png`, `review_pack/index.html`, `qa_report.json`. | Cannot skip to `Export` while any Tier 1/2 FAIL or unresolved Tier 4 owner rejection exists. |
| **`Export`** | Final engine/editor handoff after visual acceptance. | Accepted assets + verified `acceptance.json` (when required by policy) + `--require-lock` (if rigged). | Re-verifies lock digests, `0px` RGBA composite equivalence, `manifest.json` containment, deterministic build hashes, and (post-Gate-Q W6) `.aseprite` / Unity round-trip checks. | Authoring/scaffolding/retiming mutations (read-only export + verification). | Production bundle: sheet + JSON + GIF + `layers/` + `manifest.json` + (W6) `.aseprite` + Unity package metadata + reproducibility digest. | Hard blocks (`exit 2`) on lock drift, composite mismatch, or missing prerequisite Gate Q / acceptance when `--require-acceptance` is set. |

---

## 5. Six-Wave Development Roadmap & Inter-Wave Gates

```mermaid
flowchart LR
  W1["Wave 1<br/>Foundation & Forensics<br/>(Part 0, Part 1, Pilot)"]
  G1{"Gate W1<br/>Green Baseline +<br/>Frozen Pilot"}
  W2["Wave 2<br/>Visual Planning<br/>(9 Domains, Profiles)"]
  G2{"Gate W2<br/>Contract Oracle +<br/>Unified Router"}
  W3["Wave 3<br/>Provenance & QA<br/>(Trace, Scope Lock, 4 Tiers)"]
  G3{"Gate W3<br/>Fault-Injection Verified +<br/>0 Unknown Trace"}
  W4["Wave 4<br/>Animation & Repair<br/>(Choreo V1, 3 Cases Fixed)"]
  GQ{"GATE Q<br/>Visual & Owner<br/>Acceptance Gate"}
  W5["Wave 5<br/>Reference Intelligence<br/>(Part 6, Library Curation)"]
  G5{"Gate W5<br/>Confidence &<br/>Library Integrity"}
  W6["Wave 6<br/>Integration & Expansion<br/>(Aseprite, Unity, 30-Task)"]
  G6{"Gate W6<br/>Production Round-Trip +<br/>Competitive Proof"}

  W1 --> G1 --> W2 --> G2 --> W3 --> G3 --> W4 --> GQ
  GQ -->|"Unlocks"| W5 --> G5 --> W6 --> G6
  W5 -.->|"Curation & Read-Only Research<br/>May Prep After G2 (Non-Blocking)"| G5
```

### 5.1 Wave Summary Table

| Wave | Subplan Link | Primary Focus | Key Deliverables | Exit Gate |
|---|---|---|---|---|
| **W1** | [W1_FOUNDATION_AND_FORENSICS.md](file:///D:/pixelsmith/docs/plans/product-improvement/W1_FOUNDATION_AND_FORENSICS.md) | Repository hygiene, Part 0/forensics closure, Part 1 quality standard, 30-task benchmark & 12-task pilot freeze. | Fix 3 failing baseline tests (owner-approved resolution for `master_x4.png` & visual library triage), fix `np.int64` message bug & stale `out/anatomy/` cleanup, freeze 12-task pilot subset (`P ⊂ M`), preserve all existing corpora. | **Gate W1** |
| **W2** | [W2_VISUAL_PLANNING.md](file:///D:/pixelsmith/docs/plans/product-improvement/W2_VISUAL_PLANNING.md) | Nine-domain `visual_plan.json`, unified workflow router, 4 execution profiles (`Quick`/`Standard`/`Advanced`/`Export`), `brief.py` linkage. | `visual_plan.py` (`pixelsmith-visual-plan/1`), `profiles.py`, CLI `plan init/check/show`, Master Acceptance Gate contract, non-duplicative profile execution. | **Gate W2** |
| **W3** | [W3_PROVENANCE_AND_QA.md](file:///D:/pixelsmith/docs/plans/product-improvement/W3_PROVENANCE_AND_QA.md) | Multi-hop `operation_id` provenance on `M1FrameState`/`M2FrameState`, two-level Repair Scope Lock + `FrameSpec.base` DAG rebuild, 4-tier epistemic QA + `INDETERMINATE`, fault-injection mutant suite. | `provenance.py`, `qa.py`, `repair.py`, `pixelsmith trace`, `*_mcdiff.png`, calibrated Tier-3 detectors (`material-mismatch`, `part-local-orphan`, `silhouette-readability`, `shading-direction`, `cluster-anomaly`), mutant recall/FP table. | **Gate W3** |
| **W4** | [W4_ANIMATION_AND_REPAIR.md](file:///D:/pixelsmith/docs/plans/product-improvement/W4_ANIMATION_AND_REPAIR.md) | Native Choreography V1 (`pixelsmith-choreography/1`, V1 phase vocabulary, no `Impact`), action-specific motion contracts, Look-Round HTML review pack, remediation of `tree_enemy` master + 3 target animation archetypes. | `choreo.py`, `review_pack.py`, `pixelsmith choreo init/check/plan/review-pack`, remediated `tree_enemy` (`claw_strike_vslice`) & `player_rigged` (`idle_breathe`, `sword_slash`) with signed `acceptance.json`. | **Gate Q** |
| **W5** | [W5_REFERENCE_INTELLIGENCE.md](file:///D:/pixelsmith/docs/plans/product-improvement/W5_REFERENCE_INTELLIGENCE.md) | Reference-Assisted Authoring (visual decomposition, part/silhouette/material/topology hypotheses with confidence & review gates), curated `visual-index.md` & `pixelsmith ref pick`. | `ref_intel.py`, `pixelsmith ref analyze/pick/check`, `reference_hypothesis.json`, human-reviewed conversion into `.pgrid`/`.parts`/`visual_plan.json`, skill size budget (`< 500 KB` core skill without duplicated `visual.zip`). | **Gate W5** |
| **W6** | [W6_INTEGRATION_AND_EXPANSION.md](file:///D:/pixelsmith/docs/plans/product-improvement/W6_INTEGRATION_AND_EXPANSION.md) | Strictly post-Gate-Q Aseprite native `.aseprite` writer/reader, Unity layered C# importer verified locally, full 30-task benchmark, separate/deferred formal C2, specialized workflows (tileset/UI/background/VFX). | `aseprite_io.py`, upgraded `unity/Editor/PixelsmithLayeredImporter.cs`, local Aseprite & Unity batch verification logs, 30-task blind evaluation, deferred C2 protocol runner, domain-specific workflow extensions. | **Gate W6** |

### 5.2 Gate Q — Mandatory Visual Quality & Release Gate (Between W4 and W6)

**Gate Q is the primary product gate.** Aseprite/Unity integration (W6) and any public launch/distribution claims MUST remain blocked until **all six Gate Q conditions** are satisfied with archived evidence:

1. **Accepted Static Visual Quality Baseline:** Remediated `tree_enemy` master (zero unapproved cross-material bark leaks, zero accidental orphans, clean underpaint seam) and `player_rigged` master pass Tier 1–3 QA and receive explicit owner visual approval at 1× and nearest-neighbor zoom.
2. **Validated Structural & Pixel-Level QA:** Four-tier epistemic QA (`qa_report.json`) runs cleanly with separate verdicts (`TIER1_INVARIANT`, `TIER2_CONTRACT`, `TIER3_HEURISTIC`, `TIER4_ART_HUMAN`), zero `UNKNOWN` provenance on all target cases, and fault-injection mutant suite proves recall/FP targets on frozen mutants without threshold weakening.
3. **Verified Provenance & Repair Safety:** Both Level-1 direct `(frame, layer)` scope invariants (outside `Target Region ∪ PermittedCoupledMask`, accounting for valid underpaint reveal) and Level-2 downstream `FrameSpec.base` DAG rebuilds pass automated and adversarial tests.
4. **Successful Owner Visual Review of All Three Remediated Animation Cases:** `tree_enemy/anims/claw_strike_vslice`, `player_rigged/anims/sword_slash`, and `player_rigged/anims/idle_breathe` are inspected live in the HTML Look-Round Review Pack (1×, 3×, 6×, 0.5× slow loop, frame strip, silhouette strip, motion-compensated diff) and receive signed `acceptance.json` with owner rating `>= 4/5`, `0` confirmed stray-pixel defects, and clear perceived action readability.
5. **Zero Critical Regressions on Frozen Corpora:** `evals/corpus/anatomy_held_out/` (`8/8`), `evals/corpus/held_out/` (`12/12`), `evals/corpus/anatomy_calibration/` (`10/10`), and the W1 12-task pilot subset show zero critical regressions; `pytest` is 100% green on Windows and POSIX (with POSIX-only kernel tests verified running, not silently skipped, in CI).
6. **Documented Evidence & Explicit Owner Sign-Off:** Complete evidence bundle archived under `docs/plans/product-improvement/evidence/gate-q/` and signed off by the owner. **A 100% automated test pass rate NEVER substitutes for Gate Q visual acceptance.**

---

## 6. Key Binding Architectural Decisions

1. **Extend `M1FrameState` & `M2FrameState`, Never Fork State:** Provenance (`op_id_grid`, `root_origin`, `prov_class`) attaches directly to [anatomy.py](file:///D:/pixelsmith/src/pixelsmith/anatomy.py#L1354-L1383) and [layers.py](file:///D:/pixelsmith/src/pixelsmith/layers.py#L1192-L1223) with compact numpy rasters + an operation table—no parallel provenance engine and no bloated per-pixel JSON dumps.
2. **Choreography V1 Compatibility Locked:** Schema identifier stays `pixelsmith-choreography/1`. Accepted V1 phase vocabulary is preserved (`neutral`, `anticipation`, `strike`, `follow_through`, `recovery`—no `Impact` phase or schema field added). Hybrid discrete pixel motion (rigid translation + ownership-aware localized discrete pixel poses) stays the default; automatic rotation, warping, and motion blur are explicitly prohibited as defaults.
3. **Action-Specific Motion Contracts:** Attacks, idles, walks, and stoic poses each carry tailored motion contracts. No universal rule forces torso displacement or an identical swing arc on every action.
4. **C2 Formal Evaluation Stays Separate and Deferred:** Exploratory review-pack ratings never substitute for formal C2, and formal C2 does not block W1–W5 core quality improvements.
5. **Preserved Zero-Dependency Core Runtime:** Runtime dependencies remain `Pillow>=10.0` and `numpy>=1.24` (Python 3.12+) per [pyproject.toml](file:///D:/pixelsmith/pyproject.toml#L11-L12). No Node/Chrome/WebGL2 runtime added.
6. **Honest Handling of Unavailable Artifacts:** Because `claw_strike_vslice`, `sword_slash`, `idle_breathe`, `player_rigged`, C1/C2 logs, and Token Efficiency records are absent from `D:\pixelsmith`, REV3 treats them transparently as unavailable inputs (see [PIXELSMITH_ARCHITECTURE_AND_FAILURE_AUTOPSY.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_ARCHITECTURE_AND_FAILURE_AUTOPSY.md#L90-L154) and [PIXELSMITH_WAVE_RISK_REGISTER.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_WAVE_RISK_REGISTER.md#L56-L67)).

---

## 7. Governance & Absolute Stop Condition

Per [AGENTS.md](file:///D:/pixelsmith/AGENTS.md) and [prompts/README.md](file:///D:/pixelsmith/prompts/README.md):
- **Phase 1 (Complete upon delivery of these 10 documents):** Architecture audit, forensic autopsy, quality standards, benchmark design, risk register, and 6 Wave subplans. Zero code or asset mutations.
- **Phase 2 (Next — External):** Submit this REV3 document set to an independent AI reviewer for adversarial assessment.
- **Phase 3 (Blocked until Owner Approval):** Implementation begins only after the owner resolves the required decisions in [PIXELSMITH_WAVE_RISK_REGISTER.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_WAVE_RISK_REGISTER.md#L68-L80) and issues explicit authorization (`APPROVED: ...`), executing one Wave at a time with mandatory gate verification between Waves.
