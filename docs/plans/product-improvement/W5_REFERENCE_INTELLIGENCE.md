# WAVE 5 — REFERENCE INTELLIGENCE & REFERENCE-ASSISTED AUTHORING (PART 6)

**Document Role:** Wave 5 Subplan (5 of 6)  
**Parent Plan:** [PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md)  
**Upstream Dependencies:** **Gate W2** (Visual Contract) + **Gate W3** (Provenance & QA) + **Gate Q** (core visual quality proven before expanding reference pipelines; read-only licensing curation by owner may prepare earlier without blocking W1–W4)  
**Exit Gate:** **Gate W5** (Reference-Assisted Authoring + Confidence-Gated Conversion + Clean Curated Reference Library)

---

## 1. Objective

Transform Pixelsmith's reference handling from a blunt downscaler (`clean.py`) plus an unindexed 9 MB raw folder (`skills/pixelsmith/references/visual/`) into a disciplined **Reference-Assisted Authoring & Reference Intelligence** capability that:
1. Ingests external references (user-provided or generated), decomposes them into inspectable visual hypotheses (silhouette, proportions, material/palette clusters, semantic part & topology candidates) with **explicit confidence & uncertainty scores**.
2. Converts reviewed hypotheses into **editable Pixelsmith native structures** (`.pgrid`, `visual_plan.json`, draft `.parts`/`.segments`/`anatomy.json`)—always feeding Pixelsmith's own semantic and pixel-level controls rather than bypassing them.
3. Restores a legally verified, lean, task-scoped visual reference library (`visual-index.md` + `pixelsmith ref pick`) where every reference links to concrete authoring rules, QA checks, or review criteria.

## 2. Scope

- **In Scope:**
  - Reference-Assisted Authoring analyzer (`src/pixelsmith/ref_intel.py`): deterministic visual decomposition (foreground/background separation diagnostics, silhouette & proportion metrics, material-cluster & palette-ramp analysis, color-region candidate segmentation, symmetry & topology hypotheses) with per-property confidence scores (`0.0–1.0`, `high | medium | low`) and mandatory human review checkpoints.
  - Closed schema `pixelsmith-ref-analysis/1` (`ref_analysis.json`) and draft converter emitting editable `.pgrid`, draft `visual_plan.json`, and draft `.parts` (marking low-confidence boundaries explicitly as `?` `PART_UNKNOWN` for mandatory human/agent review before `anatomy check`!).
  - Curated visual reference retrieval CLI (`pixelsmith ref pick --task <task> --max 3`, `pixelsmith ref analyze IMG --brief brief.json`, `pixelsmith ref convert ref_analysis.json -o <dir>`).
  - Resolving owner-curated licensing for `skills/pixelsmith/references/visual-index.md` (`Explicitly confirmed` vs `INSPIRATION ONLY`), removing duplicate `visual.zip`, and enforcing a core skill package size budget (`< 500 KB` excluding opt-in external reference packs).
  - Knowledge-to-Capability docs (`references/palette-and-shading.md`, `references/pixel-art-failure-modes.md`, extended `visual-discipline.md` & `animation-principles.md`) where every section links to a concrete W2/W3/W4 check code or `visual_plan` field.
- **Not In Scope:** Training ML models/LoRAs, shipping unverified third-party copyrighted images inside the Skill ZIP, bypassing `visual_plan.json` or Master Acceptance Gate, native `.aseprite`/Unity exporters (Wave 6).

## 3. Current Dependencies

- **Gate W2** (`visual_plan.json` schema and `WorkflowKind="reference_assisted"` routing).
- **Gate W3** (`qa.py` material/orphan/cluster checks and `repair.py` localized repair).
- **Gate Q** (core sprite + animation quality proven before expanding reference pipelines).
- **Owner Decision `OD-05`:** Explicit legal/redistribution sign-off on any images bundled under `skills/pixelsmith/references/visual/` (`Explicitly confirmed` vs `INSPIRATION ONLY`).
- Existing [clean.py](file:///D:/pixelsmith/src/pixelsmith/clean.py), [palette.py](file:///D:/pixelsmith/src/pixelsmith/palette.py), [visual-index.md](file:///D:/pixelsmith/skills/pixelsmith/references/visual-index.md), and `validate_visual_reference_library` in [tests/test_prompts.py](file:///D:/pixelsmith/tests/test_prompts.py).

## 4. Proposed Architecture

```mermaid
flowchart LR
  IMG["Input Reference PNG<br/>(User / AI-Generated)"] --> ING["WP5.1 Ingestion & Pre-Diagnostics<br/>(Grid purity, BG ambiguity,<br/>alpha/halo detection, aspect)"]
  ING --> DEC["WP5.2 Deterministic Decomposition<br/>(Silhouette + Proportions +<br/>Lab Material Clusters +<br/>Candidate Part/Topology Hypotheses)"]
  DEC --> CONF["Confidence & Uncertainty Engine<br/>(Every inferred field tagged:<br/>confidence 0..1 + band + review_required)"]
  CONF --> REV["Mandatory Human / Agent Review Overlay<br/>(Side-by-side PNG: input, snapped grid,<br/>confidence heatmap, draft part boundaries)"]
  REV -->|"Human Confirms / Edits"| CONV["WP5.3 Native Editable Converter<br/>-> master.pgrid + visual_plan.json +<br/>draft master.parts (? on low-conf)"]
  CONV --> PIPE["Existing Pixelsmith Controls<br/>(W3 Localized Repair -> Master Acceptance -> M1/M2 Lock)"]
```

### Key Guardrails
1. **No Hallucinated Certainty:** Automated reference decomposition on noisy AI images is inherently heuristic. Every inferred attribute (background mask, grid scale, palette ramp, material class, part boundary, joint hypothesis, light direction) MUST emit `{value, confidence, band, evidence, review_required}`.
2. **Low Confidence Surfaces as Explicit `?` (`PART_UNKNOWN`) or `INDETERMINATE`:** When converting a hypothesis into `master.parts` or `visual_plan.json`, pixels below the confidence floor are written as `?` (`PART_UNKNOWN` — already supported natively by [anatomy.py:51,1391](file:///D:/pixelsmith/src/pixelsmith/anatomy.py#L51)!) so `anatomy check` refuses to pass or lock until the human/agent explicitly assigns ownership!
3. **Never Bypass Pixelsmith's Controls:** Reference Intelligence NEVER skips palette lock, `.pgrid` snapping, Pixel Grammar review, or Master Acceptance Gate.
4. **Zero New Heavy Dependencies:** Uses only Python 3.12 + `Pillow` + `numpy` (connected components, CIE Lab clustering, morphological edge/halo analysis, bounding-box symmetry, Sobel-like luminance gradients).

## 5. Detailed Work Packages

### WP5.1 — Reference Ingestion & Quality Pre-Diagnostics (`src/pixelsmith/ref_intel.py`)
- Analyze input PNG before cleaning:
  - Source resolution, alpha channel distribution (hard binary vs semi-transparent anti-aliasing halo ratio), corner background agreement score, `detect_scale` purity curve (flagging mixed/non-integer fake pixel grids), and color-count inflation ratio.
  - Emit actionable pre-clean verdict: `clean_ready` | `needs_explicit_size` | `noisy_bg_review` | `poor_reference_warn` (honoring `SKILL.md`: *"If the reference is poor, say so rather than polishing a bad base"*).

### WP5.2 — Visual Decomposition, Semantic Hypotheses & Uncertainty Scoring
- On the snapped/target-size working grid, compute structured, confidence-annotated hypotheses (`pixelsmith-ref-analysis/1`):
  1. **Silhouette & Proportions:** Solid silhouette mask, aspect ratio, head-to-body vertical band estimates, negative-space holes, left/right symmetry score, 1× readability estimate.
  2. **Palette & Material Analysis:** Group palette entries by CIE Lab hue/chroma/luminance ramps; map candidate ramps to spatial clusters (e.g., high-contrast warm vs cool clusters, isolated bright emissive candidates); flag near-duplicate colors (`delta_e < 6.0`) and cross-region quantization bleed candidates (like the 15 cool blue pixels inside `tree_enemy` bark!).
  3. **Semantic Part & Topology Hypotheses:** Superpixel/color-ramp connected region proposals merged via spatial proximity into candidate semantic parts (`cand_0`, `cand_1`, ...), adjacency graph (candidate parent-child joints + overlap zones), and explicit `low_confidence_boundary_mask` (pixels where two ramps mix or thin 1px bridges exist).
  4. **Lighting Hypothesis:** Aggregate luminance gradient over major interior masses → estimated `light_dir` + angular dispersion confidence (`low` if contradictory/flat/pillow-shaded).
- Render an inspectable **4-Panel Reference Analysis Preview PNG**: (1) Original Reference, (2) Snapped `.pgrid` 1×/zoomed, (3) Confidence Heatmap (green=high, amber=medium, red=low/ambiguous), (4) Candidate Part & Adjacency Overlay.

### WP5.3 — Reviewed Conversion into Editable Native Structures
- `pixelsmith ref convert ref_analysis.json -o <sprite_dir> [--accept-medium]` writes:
  - `master.pgrid` (strictly locked to brief/style palette)
  - Draft `visual_plan.json` (`pixelsmith-visual-plan/1`) with `source_ref_analysis` link and `mode`/`confidence` annotations
  - Draft `master.parts` (`pixelsmith-parts v1`) where uncertain boundary pixels are written as `?` (`PART_UNKNOWN`) so `anatomy check` forces explicit ownership resolution before locking
  - Draft `repair_todo.json` listing high-priority localized pixel-grammar repairs (cross-material bleed candidates, boundary orphans, halo pixels) feeding directly into **Workflow D (Repair Workflow)**.

### WP5.4 — Visual Reference Library Curation, `ref pick` & Knowledge-to-Capability Docs
- With owner licensing review (`OD-05`), populate [skills/pixelsmith/references/visual-index.md](file:///D:/pixelsmith/skills/pixelsmith/references/visual-index.md) using strict `Explicitly confirmed` vs `INSPIRATION ONLY` rules (no duplicate `visual.zip`; core skill directory kept `< 500 KB` via optional external visual pack separation if bundled images exceed budget).
- Implement `pixelsmith ref pick --task <task> --max 3 [--json]` parsing `visual-index.md` to return only the top 1–3 matching reference IDs, paths/URLs, transferable lessons, and cautions—preventing agents from loading the entire index into context.
- Author concise, check-linked reference docs:
  - `references/palette-and-shading.md` (links directly to `visual_plan.palette_light`, `material-color-violation`, `shading-direction`, `pillow-shading`)
  - `references/pixel-art-failure-modes.md` (links directly to Part 1 Defect Catalog `DEF-01`..`DEF-08+` and W3/W4 check codes)
  - Extend `references/visual-discipline.md` & `references/animation-principles.md` concisely (updating `SKILL.md` routing table while preserving `<= 110` lines).

## 6. Implementation Sequence

1. Confirm `OD-05` licensing policy and core skill size budget (`< 500 KB`).
2. Implement `ref_intel.py` ingestion diagnostics, decomposition, confidence engine, and 4-panel preview (`tests/test_ref_intel.py`).
3. Implement `ref convert` emitting `.pgrid`, draft `visual_plan.json`, `?`-marked draft `master.parts`, and `repair_todo.json`.
4. Implement `pixelsmith ref analyze|convert|pick|check` CLI commands and update `visual-index.md` + Knowledge-to-Capability references.
5. Validate end-to-end on Reference Clean benchmark tasks (`B07`, `B09`, `B10`, `B11`, `B12`).

## 7. Interfaces and Data Contracts

- **`ref_analysis.json` (`pixelsmith-ref-analysis/1`):**
  ```json
  {
    "schema": "pixelsmith-ref-analysis/1",
    "source_image": "refs/hero_raw.png",
    "source_sha256": "...",
    "ingestion_verdict": "needs_explicit_size",
    "silhouette": {"bbox": [12, 6, 40, 56], "symmetry": 0.42, "confidence": 0.91, "band": "high", "review_required": false},
    "lighting": {"light_dir": "top-left", "dispersion": 0.34, "confidence": 0.62, "band": "medium", "review_required": true},
    "materials": [{"id": "mat_0", "palette_chars": ["0","1","2","3"], "confidence": 0.78, "band": "medium", "review_required": true}],
    "part_hypotheses": [{"id": "cand_0", "pixel_count": 412, "adjacent_to": ["cand_1"], "confidence": 0.58, "band": "low", "review_required": true}],
    "low_confidence_pixels": 47
  }
  ```
- **Uncertainty invariant:** Any field with `confidence < 0.85` MUST set `review_required: true`; any pixel with assignment confidence `< 0.70` MUST map to `?` (`PART_UNKNOWN`) in draft `master.parts`.

## 8. Acceptance Criteria (Observable Outcomes & Required Evidence)

1. **Honest confidence & uncertainty enforcement:** On an adversarial blurry/anti-aliased reference (`B07`, `B09`, `B11`), `ref analyze` flags low-confidence boundaries (`low_confidence_pixels > 0`, `review_required: true`), and `ref convert` emits `?` (`PART_UNKNOWN`) at uncertain pixels so `anatomy check --strict` refuses to pass until a human/agent resolves them. *Evidence:* `tests/test_ref_intel.py` negative & positive fixtures.
2. **End-to-end Reference-Assisted workflow produces editable native artifacts:** Running `ref analyze → review → ref convert → localized W3 repair → master acceptance` on `B09` and `B10` yields locked-palette `.pgrid`, valid `visual_plan.json`, clean `master.parts`, and `0` Tier-1/Tier-2 failures. *Evidence:* archived pilot/val outputs + `qa_report.json`.
3. **Reference library integrity & size budget proven:** `test_visual_reference_and_discipline_integrity` passes with `0` errors, zero unindexed files, zero duplicate `visual.zip`, core skill directory size `< 500 KB` (tested automatically), and `pixelsmith ref pick --task attack --max 3` returns `<= 3` indexed references with exact lessons. *Evidence:* `tests/test_prompts.py` + `tests/test_release_packaging.py`.
4. **Knowledge-to-Capability traceability:** Automated test verifies every heading/rule in `pixel-art-failure-modes.md` and `palette-and-shading.md` references a valid CLI check code or `visual_plan.json` field. *Evidence:* `tests/test_prompts.py`.

## 9. Required Tests and Evidence

- `tests/test_ref_intel.py`: clean reference (high confidence) vs noisy/blended reference (low confidence + `?` emission + `review_required=true`), 4-panel preview rendering test, `ref convert` palette-lock preservation test (0 off-palette pixels), `ref pick` task-routing & `--max` cap test.
- `tests/test_release_packaging.py`: skill ZIP size budget test + determinism test + zero forbidden/unindexed files test.
- Held-out reference validation report on `B11` (quadruped) and `B12` (`gameboy` 4-color chest) reporting actual confidence calibration and human correction effort honestly.

## 10. Risks and Mitigations

- **Risk (R-11):** Heuristic region decomposition splits a single part into too many fragments on textured AI images. *Mitigation:* Always emit draft candidate IDs (`cand_*`) with explicit `review_required: true` and 4-panel confidence overlay—never auto-lock or auto-approve `anatomy.json`.
- **Risk (R-10):** Bundling large visual reference images inflates skill install size or introduces license uncertainty. *Mitigation:* Enforce `< 500 KB` core skill test; prefer `INSPIRATION ONLY` URLs for external art and ship any large owner-verified visual pack as an optional separate download.

## 11. Rollback or Fallback Strategy

- Reference Intelligence (`ref_intel.py`) wraps—never replaces—`clean.py`. If automated decomposition produces low confidence on a pathological input, the user/agent falls back seamlessly to `pixelsmith clean` + manual `visual_plan.json` and `.parts` authoring with zero workflow breakage.

## 12. Owner Decisions Required

- **`OD-05`:** Complete licensing classification (`Explicitly confirmed` vs `INSPIRATION ONLY` vs exclude) for curated visual references and confirm whether bundled visual packs should live in a separate release asset (`pixelsmith-visual-pack-vX.zip`) to keep the core skill `< 500 KB`.

## 13. Explicit Out-of-Scope Items

- Training or invoking external ML segmentation/diffusion APIs inside the Python CLI (runtime remains Pillow + numpy only).
- Automatic unreviewed locking of generated `anatomy.json` / `layers.json`.
- Native `.aseprite` writer/reader and Unity layered importer (Wave 6).
