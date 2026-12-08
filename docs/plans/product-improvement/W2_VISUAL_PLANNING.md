# WAVE 2 — VISUAL PLANNING, WORKFLOW ROUTING & EXECUTION PROFILES

**Document Role:** Wave 2 Subplan (2 of 6)  
**Parent Plan:** [PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md)  
**Upstream Dependency:** **Gate W1** ([W1_FOUNDATION_AND_FORENSICS.md](file:///D:/pixelsmith/docs/plans/product-improvement/W1_FOUNDATION_AND_FORENSICS.md))  
**Exit Gate:** **Gate W2** (Nine-Domain Visual Contract + Unified Profile Engine Operational)

---

## 1. Objective

Close the P0 Visual Planning gap by introducing a structured, testable **Visual Contract (`visual_plan.json`)** spanning Pixelsmith's **nine visual construction domains**, paired with a **single unified workflow & execution-profile engine** (`Quick`, `Standard`, `Advanced`, `Export`) that routes tasks cleanly across the four authoring workflows (Direct Pixel, Reference-Assisted, Animation, Repair) without forcing every asset through unnecessary domains or duplicating pipeline code.

## 2. Scope

- **In Scope:**
  - Closed schema `pixelsmith-visual-plan/1` (`src/pixelsmith/visual_plan.py`) modeling active domains from the 9-domain architecture and linking cleanly to `brief.json`, `style.json`, `anatomy.json`, `layers.json`, and `spec.json` (without mutating frozen `pixelsmith-choreography/1`).
  - Unified execution-profile configuration and workflow router (`src/pixelsmith/profiles.py`) implementing `Quick`, `Standard`, `Advanced`, and `Export` through one shared execution engine with explicit escalation rules.
  - CLI commands: `pixelsmith plan init|check|show|route` and `--profile quick|standard|advanced|export` flag on authoring/build/lint commands.
  - Formal **Master Acceptance Gate** contract (`master_acceptance.json`, schema `pixelsmith-master-acceptance/1`) verifying input SHA-256 hashes before animation authoring starts.
  - Updating `SKILL.md` (staying `<=110` lines) and concise reference docs (`references/visual-planning.md`) so AI agents produce and verify Visual Contracts consistently.
- **Not In Scope:** Per-pixel provenance rasters & Repair Scope Lock execution (Wave 3), new Tier-3 heuristic image detectors (Wave 3), Choreography V1 motion engine (Wave 4), automated Reference Intelligence extraction (Wave 5).

## 3. Current Dependencies

- **Gate W1** passed (`pytest` 100% green, single-pass `anim build`, frozen 12-task pilot).
- Existing [brief.py](file:///D:/pixelsmith/src/pixelsmith/brief.py), [palette.py](file:///D:/pixelsmith/src/pixelsmith/palette.py), [anim.py](file:///D:/pixelsmith/src/pixelsmith/anim.py), [anatomy.py](file:///D:/pixelsmith/src/pixelsmith/anatomy.py) (`check_closed_keys`, `check_no_approval_keys`, `canonical_sha256`), and [cli.py](file:///D:/pixelsmith/src/pixelsmith/cli.py).
- Backward compatibility invariant: existing `brief.json`, `style.json`, `spec.json`, `anatomy.json`, and `layers.json` files without `visual_plan.json` MUST keep working identically (emitting `INDETERMINATE` only for contract checks that require missing `visual_plan` fields).

## 4. Proposed Architecture

```mermaid
flowchart TB
  IN["brief.json + style.json +<br/>optional master / ref / spec"] --> ROUTE["profiles.py: route_workflow_and_profile()<br/>(Size = initial heuristic only; semantic overrides supported)"]
  ROUTE --> WF{"Authoring Workflow<br/>(A: Direct | B: Ref-Assisted |<br/>C: Animation | D: Repair)"}
  ROUTE --> PC["ProfileConfig<br/>(Quick | Standard | Advanced | Export)<br/>Single Unified Engine — Zero Duplication"]
  WF --> VP["visual_plan.py<br/>pixelsmith-visual-plan/1<br/>(Only active domains populated)"]
  VP --> ORACLE["Contract Oracle Exports<br/>(materials -> W3 Tier-2;<br/>light_dir -> W3 Tier-3;<br/>motion_intent -> W4 Choreo;<br/>master_acceptance -> Tier-4 Gate)"]
  PC --> EXEC["Unified PipelineRunner<br/>(Calls existing clean/anim/anatomy/layers/export)"]
  ORACLE --> EXEC
```

### Key Design Principles
1. **No Dead Metadata:** Every field in `visual_plan.json` maps to at least one concrete consumer (CLI authoring default, W3 Tier-2/3 validator oracle, W4 choreography contract, or Tier-4 visual review checklist item).
2. **Optionality by Construction:** Domains 2 (Plane), 3 (Anatomy), 5 (Form), and 9 (Motion) can be explicitly marked `{"mode": "not_applicable", "reason": "..."}` for simple static icons/sprites so a 16×16 potion bottle never fills out dummy parallax or skeletal joints.
3. **Pixel-Size Thresholds Are Initial Heuristics Only:** `route_workflow_and_profile()` uses canvas area (`<= 32×32` without reference → default suggestion `Direct Pixel / Quick-or-Standard`; `>= 48×48` or `init_image.use=true` → default suggestion `Reference-Assisted / Standard`) strictly as an explainable starting recommendation overridable by explicit complexity flags (`multi_part`, `layered`, `rigged`, `has_animation`, or `--workflow`/`--profile`).
4. **No AI Self-Certification:** Consistent with existing `check_no_approval_keys` ([anatomy.py:144-153](file:///D:/pixelsmith/src/pixelsmith/anatomy.py#L144-L153)), `visual_plan.json` rejects embedded `"approved"`/`"approval*"` keys; human master approval lives strictly in a separate `master_acceptance.json` bound by canonical SHA-256 of `master.pgrid` + `visual_plan.json`.

## 5. Detailed Work Packages

### WP2.1 — Nine-Domain Visual Contract (`src/pixelsmith/visual_plan.py`)
- Implement closed schema `pixelsmith-visual-plan/1` with 9 top-level domain blocks:
  1. `intent`: subject, role, viewing_scale (`1x` gameplay target), brief_ref, style_ref, hard_constraints, acceptance_criteria.
  2. `planes`: `mode` (`flat` | `layered` | `parallax`), `layers_ref` (optional), depth ordering notes.
  3. `anatomy`: `mode` (`none` | `semantic_parts` | `rigged`), `anatomy_ref` (optional), key parts & critical attachment notes (including forward-looking animation clearances when `motion.mode != "none"`).
  4. `shape`: silhouette_goal, proportion_notes, negative_space_cues, key_readability_features.
  5. `form`: `mode` (`flat_cel` | `volumetric_2d`), primary volume masses & plane breaks (zero mandatory 3D/normal-map requirement).
  6. `materials`: dictionary mapping `material_id` → `palette_chars` (validated strictly against the locked palette!), `surface_class` (`matte`, `metal`, `foliage`, `bark`, `cloth`, `skin`, `glass`, `emissive`, `vfx`), `assigned_parts` (validated against `anatomy.json` when present).
  7. `palette_light`: `palette_source`, `light_dir` (`top-left`, `top-right`, `top`, `front`, `side-left`, `side-right`, `ambient`, `none`), `value_hierarchy`, `outline_mode` (`selective` | `single_color` | `lineless`), `hue_shift_notes`.
  8. `pixel_grammar`: `cluster_strategy`, `dither_policy` (`none` | `selective` | `ordered`), `intentional_1px` (list of labeled intentional 1px features like `eye_glint`, `pupil` so W3 orphan checks do not false-positive), `contour_rules`.
  9. `motion`: `mode` (`none` | `static_anim_ready` | `animated`), `action_intent`, `choreography_ref` (optional), `anticipated_clearance_parts` (links Domain 9 back to Domains 2–3 during master creation).
- Implement `init_visual_plan(brief_path, style_path, ...)`, `load_visual_plan(path, workspace_root=...)`, `validate_visual_plan(plan, palette=..., anatomy_spec=..., layers_spec=...)`, and compact LLM-facing `format_visual_plan(plan)`.

### WP2.2 — Unified Workflow Router & Execution Profiles (`src/pixelsmith/profiles.py`)
- Define `WorkflowKind = Literal["direct_pixel", "reference_assisted", "animation", "repair"]` and `ProfileName = Literal["quick", "standard", "advanced", "export"]`.
- Define declarative `ProfileConfig` dataclass controlling:
  - `require_visual_plan`, `enable_trace`, `enable_mc_diff`, `enable_hide_layer_replay`, `enable_review_pack`, `enforce_scope_lock`, `require_lock`, `require_master_acceptance`, `tier1_blocking`, `tier2_blocking`, `tier3_mode`, `emit_export_bundle`.
- Implement `route_task(brief, spec, anatomy, layers, repair_scope, explicit_workflow, explicit_profile)` returning a `RoutingDecision` with deterministic `escalations: List[str]` (e.g., `"escalated quick -> standard: spec declares layers.json"`, `"escalated standard -> advanced: repair_scope active"`).
- Wire `--profile` into `anim build`, `anim lint`, `clean`, and `lint` in [cli.py](file:///D:/pixelsmith/src/pixelsmith/cli.py) via a single unified runner path (no duplicated build code).

### WP2.3 — Master Acceptance Gate Contract
- Implement `master_acceptance.py` (or submodule inside `visual_plan.py`) for `pixelsmith-master-acceptance/1`:
  - Records `master_path`, `master_sha256`, `visual_plan_sha256` (optional), `reviewed_scales` (`["1x", "8x"]`), `reviewer`, `date`, `rating` (`1..5`), `verdict` (`accepted` | `rejected`), `notes`.
  - Provide `pixelsmith plan verify-master-gate MASTER [--acceptance PATH]` returning `PASS` (hash matches & `accepted`), `FAIL` (hash drifted or `rejected`), or `INDETERMINATE` (no acceptance record).
  - Never auto-generated as `accepted` by an AI agent (`--require-master-acceptance` enforces human artifact presence in `Export` / strict animation workflows).

### WP2.4 — CLI & Agent Skill Integration
- Add `pixelsmith plan init|check|show|route` subcommands to [cli.py](file:///D:/pixelsmith/src/pixelsmith/cli.py).
- Author `skills/pixelsmith/references/visual-planning.md` and add one concise routing row to [SKILL.md](file:///D:/pixelsmith/skills/pixelsmith/SKILL.md) (verifying `len(SKILL.md) <= 110` lines via `test_skill_and_readme_stay_lean_and_accurate`).
- Author working `visual_plan.json` instances for pilot tasks `B01`, `B03`, `B08` (`tree_enemy` master), and `B13` to prove non-trivial real-world usability.

## 6. Implementation Sequence

1. Implement `visual_plan.py` schema, validator, and `palette`/`anatomy` cross-checks with positive & negative unit tests.
2. Implement `profiles.py` (`ProfileConfig`, `route_task`, escalation engine) and wire into `cli.py` single unified build/lint path.
3. Implement Master Acceptance hash verification gate.
4. Add `pixelsmith plan` CLI commands and update `SKILL.md` + `references/visual-planning.md`.
5. Author & validate `visual_plan.json` on pilot tasks `B01`, `B03`, `B08` (`tree_enemy`) and run full regression suite.

## 7. Interfaces and Data Contracts

- **Closed schema `pixelsmith-visual-plan/1`:** Strictly rejects unknown top-level keys, `bool`-as-`int`, off-palette characters inside `materials.*.palette_chars`, unknown part names when `anatomy_ref` is provided, and any `"approved"` / `"approval*"` keys.
- **Routing Decision JSON (`pixelsmith plan route --json`):**
  ```json
  {
    "workflow": "animation",
    "requested_profile": "quick",
    "effective_profile": "advanced",
    "escalations": ["quick -> standard: spec uses layers.json", "standard -> advanced: choreography.json active"],
    "active_domains": ["intent", "planes", "anatomy", "shape", "material", "palette_light", "pixel_grammar", "motion"],
    "skipped_domains": ["form"],
    "required_validations": ["tier1_invariants", "tier2_anatomy", "tier2_layers", "tier2_materials", "tier3_heuristics", "tier4_review"]
  }
  ```

## 8. Acceptance Criteria (Observable Outcomes & Required Evidence)

1. **Nine-domain Visual Contract validated end-to-end:** `pixelsmith plan check` accepts valid 9-domain plans (`B01`, `B03`, `B08`) and rejects (exit code `2`) unknown keys, off-palette material chars, invalid part refs, and forbidden `approved` fields. *Evidence:* `tests/test_visual_plan.py`.
2. **Optionality proven:** A 16×16 static icon (`B01`) passes `plan check --strict` with `planes.mode="flat"`, `anatomy.mode="none"`, `motion.mode="none"` (zero forced parallax/rig fields). *Evidence:* `test_simple_sprite_skips_irrelevant_domains`.
3. **Single unified profile engine proven:** `Quick`, `Standard`, `Advanced`, and `Export` route through one `ProfileConfig` + one `build()`/`lint()` call graph; automatic escalation rules fire deterministically (e.g., `quick` + `layers.json` → `standard`; `standard` + `repair_scope` → `advanced`; `export` + lock drift → exit `2`). *Evidence:* `tests/test_profiles.py`.
4. **Master Acceptance Gate hash-bound:** Editing 1 pixel in `master.pgrid` after `master_acceptance.json` is written causes `verify-master-gate` to return `FAIL [master-hash-mismatch]`. *Evidence:* negative/positive tests in `tests/test_visual_plan.py`.
5. **Backward compatibility & skill budget preserved:** `pytest -q` passes with `0 failed`, `len(SKILL.md.splitlines()) <= 110`, and all legacy specs without `visual_plan.json` build identically. *Evidence:* `pytest -rA` log.

## 9. Required Tests and Evidence

- `tests/test_visual_plan.py`: closed schema validation, off-palette material rejection, anatomy part-name cross-check, no-approval-key guard, optional domain skipping, Master Acceptance SHA-256 invalidation.
- `tests/test_profiles.py`: all 4 workflows × 4 profiles routing matrix, size-heuristic override test (proving 32×32 rigged sprite can route to `Advanced` and 64×64 simple sprite can route to `Direct Pixel`), escalation chains, zero pipeline duplication check.
- `tests/test_prompts.py`: passes including `SKILL.md` line count and new `pixelsmith plan` CLI command validation.

## 10. Risks and Mitigations

- **Risk (R-05):** `visual_plan.json` feels overly verbose for small sprites. *Mitigation:* `plan init --profile quick` emits minimal defaults with unused domains set to `mode: "not_applicable"`; `plan show` prints compact 10-line summary for LLMs.
- **Risk (R-06):** Profile flags diverge from existing `--strict` / `--keys-only` CLI flags. *Mitigation:* Explicit precedence table (`explicit CLI flag > profile default > spec default`, except security/lock invariants which can never be weakened).

## 11. Rollback or Fallback Strategy

- `visual_plan.py` and `profiles.py` are strictly additive modules. If a routing heuristic causes friction, `--workflow` and `--profile` explicit overrides bypass auto-routing cleanly, and legacy commands without `--profile` default to backward-compatible behavior.

## 12. Owner Decisions Required

- Confirm `visual_plan.json` filename convention (recommended: `visual_plan.json` beside `brief.json` / `master.pgrid`) and whether `--require-master-acceptance` should be opt-in or default-on in `Export` profile (recommended: opt-in during W2–W3, default-on at Gate Q / W4+).

## 13. Explicit Out-of-Scope Items

- Implementing the actual pixel-level material/shading/orphan/cluster validators that consume `visual_plan.json` (Wave 3 — W2 establishes the contract & oracle loader).
- Multi-hop pixel provenance rasters or Repair Scope Lock enforcement (Wave 3).
- Choreography V1 schema/planner/renderer (Wave 4).
- Automatic Reference-Assisted decomposition populating `visual_plan.json` from raw PNGs (Wave 5).
