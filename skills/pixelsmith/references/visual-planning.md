# Visual Planning (`visual_plan.json`) & Execution Profiles

Create a **Visual Contract** (`pixelsmith-visual-plan/1`) before drawing or repairing non-trivial assets so materials, lighting, intentional 1px features, anatomy clearances, and active domains are declared once and verified deterministically.

## Nine Visual Construction Domains

Only populate domains relevant to the asset; unused domains (`planes`, `anatomy`, `form`, `motion`) may declare `"mode": "not_applicable"` with a `"reason"`.

1. **Intent & Visual Contract (`intent`)**: `subject`, `role`, `viewing_scale` (`"1x"`), optional `canvas`, `brief_ref`, `style_ref`, `hard_constraints`, `acceptance_criteria`.
2. **Plane & Spatial Structure (`planes`)**: `mode` (`flat` | `layered` | `parallax` | `not_applicable`), optional `layers_ref`, `depth_order`.
3. **Anatomy & Topology (`anatomy`)**: `mode` (`none` | `semantic_parts` | `rigged` | `not_applicable`), optional `anatomy_ref`, `parts_summary`, `attachment_notes`.
4. **Shape (`shape`)**: `silhouette_goal`, `proportion_notes`, `negative_space_cues`, `key_readability_features`.
5. **Form (`form`)**: `mode` (`flat_cel` | `volumetric_2d` | `not_applicable`), `primary_masses`, `plane_breaks` (no 3D or normal-map requirement).
6. **Material (`materials`)**: map of `material_id -> {palette_chars, surface_class, assigned_parts}`. `palette_chars` are cross-checked against the locked palette; `assigned_parts` are cross-checked against `anatomy.json` when present.
7. **Palette, Value & Light (`palette_light`)**: `palette_source`, `light_dir`, `outline_mode` (`selective` | `single_color` | `lineless`), `value_hierarchy`, `hue_shift_notes`.
8. **Pixel Grammar (`pixel_grammar`)**: `cluster_strategy`, `dither_policy` (`none` | `selective` | `ordered`), `intentional_1px` (declare genuine 1px eye glints/pupils with coordinates so QA distinguishes them from accidental noise), `contour_rules`.
9. **Motion & Choreography (`motion`)**: `mode` (`none` | `static_anim_ready` | `animated` | `not_applicable`), `action_intent`, `anticipated_clearance_parts`.

Never put `"approved"` or `"approval*"` keys inside `visual_plan.json`. Human master approval lives strictly in a separate SHA-256 bound `master_acceptance.json`.

## CLI Commands

```bash
pixelsmith plan init --brief brief.json --style style.json -o visual_plan.json
pixelsmith plan check visual_plan.json --strict
pixelsmith plan show visual_plan.json
pixelsmith plan route --brief brief.json --spec anims/attack/spec.json --json
pixelsmith plan verify-master-gate sprites/master.pgrid --strict
```

## Four Execution Profiles (`--profile`)

All four profiles run the **same unified pipeline engine**:

- **`quick`**: fast iteration for small/simple sprites (`<=32px`); skips heavy sidecars while **never disabling Tier-1 invariants**. Auto-escalates to `standard` if `anatomy.json` or `layers.json` is active.
- **`standard`**: default production authoring; enforces Tier-1 invariants + Tier-2 declared contracts + Tier-3 warnings. Auto-escalates to `advanced` when repair scopes, choreography, or QA defects are active.
- **`advanced`**: requires `visual_plan.json`; enables provenance traces, bounded repair locks, motion-compensated diffs, and HTML review packs.
- **`export`**: release gate; enforces `--require-lock`, verifies SHA-256 `master_acceptance.json`, and prints a deterministic bundle `sha256` digest.

Pass `--profile quick|standard|advanced|export` on `pixelsmith anim build`, `pixelsmith anim lint`, `pixelsmith lint`, or `pixelsmith clean`.
