# Visual Planning (`visual_plan.json`), Scene Coherence & Execution Profiles

Create a **Visual Contract** (`pixelsmith-visual-plan/1`) before drawing, generating detailed components, or repairing non-trivial sprites or multi-layer environments so global visual coherence, material ownership, multi-source lighting, structural attachments, contextual pixel exceptions, and active domains are declared once and checked consistently.

A component is **never** visually correct merely because it looks attractive in isolation—it must conform to the scene-wide visual contract.

## 1. Scene-Wide Visual Coherence Contract

Before generating or refining individual components, establish the relevant global constraints in `visual_plan.json`:

- **Canvas & pixel scale:** `intent.canvas`, `intent.viewing_scale` (`"1x"`), `pixel_grammar.pixel_scale_notes`, or `scene_coherence.pixel_scale`.
- **Perspective & viewing angle:** `intent.perspective` / `scene_coherence.perspective` (e.g., side 2D, 3/4 view, top-down, parallax landscape).
- **Composition & focal hierarchy:** `intent.focal_hierarchy` / `scene_coherence.focal_hierarchy` and `shape.silhouette_goal`.
- **Depth structure & detail density:** `planes.depth_order`, `planes.depth_density`, `planes.layer_roles`, `scene_coherence.depth_structure`, and `scene_coherence.detail_density_rules`.
- **Material & semantic ownership:** `materials`, `semantic_components`, `detail_hierarchy`, and `structural_attachments`.
- **Palette & semantic color roles:** `palette_light.palette_source`, `palette_light.strict_palette`, and per-material `palette_chars` / `palette_hex` / `palette_roles`.
- **Global lighting contract:** `palette_light.light_dir` plus optional structured `palette_light.lighting`.
- **Texture, dithering & contours:** `pixel_grammar.dither_policy`, `dither_layers`, `no_dither_layers`, `contour_rules`, `intentional_1px`, `intentional_clusters`, and `allowed_holes`.

## 2. Nine Visual Construction Domains (Backward Compatible with Rev 4.1)

Only populate domains relevant to the asset; unused domains (`planes`, `anatomy`, `form`, `motion`) may declare `"mode": "not_applicable"` with a `"reason"`. All schema objects enforce strict closed-key validation (`check_closed_keys`).

1. **Intent & Visual Contract (`intent`)**: `subject`, `role`, `viewing_scale` (`"1x"`), optional `canvas`, `brief_ref`, `style_ref`, `hard_constraints`, `acceptance_criteria`, `perspective`, `focal_hierarchy`.
2. **Plane & Spatial Structure (`planes`)**: `mode` (`flat` | `layered` | `parallax` | `not_applicable`), optional `layers_ref`, `depth_order`, `depth_density` (map of plane/region -> density guidance), `layer_roles` (map of `layer_id -> semantic_role` such as `sky`, `terrain`, `water`, `architecture`, `vegetation`, `props`, `atmosphere`, `vfx`).
3. **Anatomy & Topology (`anatomy`)**: `mode` (`none` | `semantic_parts` | `rigged` | `not_applicable`), optional `anatomy_ref`, `parts_summary`, `attachment_notes`.
4. **Shape (`shape`)**: `silhouette_goal`, `proportion_notes`, `negative_space_cues`, `key_readability_features`.
5. **Form (`form`)**: `mode` (`flat_cel` | `volumetric_2d` | `not_applicable`), `primary_masses`, `plane_breaks`.
6. **Material (`materials`)**: map of `material_id` -> object requiring `surface_class` (`matte`, `metal`, `foliage`, `bark`, `cloth`, `skin`, `leather`, `glass`, `stone`, `emissive`, `vfx`, `liquid`, `wood`, `bone`, `soil`, `grass`, `cloud`, `atmosphere`, `ceramic`, `ice`, `fabric`) and at least one of `palette_chars` (1-char indices cross-checked against locked palette) or `palette_hex` (`["#rrggbb", ...]`). Optional general ownership & behavior fields:
   - `assigned_parts` (character `anatomy.json` parts, cross-checked when `anatomy_ref` is present),
   - `assigned_layers` (scene `layers[].id`, cross-checked in `scene check`),
   - `assigned_details` (scene `details[].id` / `detail_hierarchy[].id`),
   - `assigned_components` (`semantic_components[].id`, cross-checked when declared),
   - `palette_roles` (e.g., `{"shadow": [...], "mid": [...], "highlight": [...]}`),
   - `strict_palette` (`bool`: `true` enforces Tier-2 FAIL `material-color-violation` on scene layers/components; `false`/omitted emits Tier-3 diagnostic `material-color-mismatch` so contextual accents like moss or reflected light are reviewed rather than hard-failed),
   - `texture_conventions` (string or `{dither_allowed?, cluster_scale?, allow_repetition?, pattern_notes?}`),
   - `lighting_response` (string or `{response_type?, emissive?, specular?, shadow_tint?, notes?}`).
7. **Palette, Value & Light (`palette_light`)**: `palette_source`, `light_dir` (`top-left` | `top-right` | `top` | `front` | `side-left` | `side-right` | `bottom` | `ambient` | `none`), `outline_mode` (`selective` | `single_color` | `lineless`), optional `value_hierarchy`, `hue_shift_notes`, `strict_palette` (`bool`), and optional structured **`lighting`** contract:
   - `sources` (non-empty list of unique-`id` light sources: `kind`: `directional` | `point` | `area` | `emissive` | `ambient` | `reflected`, optional `role`: `primary` | `secondary` | `local` | `accent`, `direction` string or non-zero `[dx, dy]` vector pointing **toward the light source** in screen space where `+x` is right and `+y` is down, matching `"top-left"` = `[-0.707, -0.707]`, `position: [x, y]`, `elevation_deg` in `[-90, 90]`, `intensity` in `[0, 2]`, `color: "#rrggbb"`, `casts_shadow`, `shadow_dir`, `shadow_length`: `none|short|medium|long`, `affects_layers`, `affects_components`, `notes`),
   - `ambient` (`{color?, intensity?, notes?}`), `cast_shadows` (`{enabled?, direction?, length?, color_notes?, notes?}`), `contact_shadows` (`{enabled?, expected_on?, notes?}`), `atmospheric_perspective` (`{enabled?, far_tint?, contrast_falloff?, notes?}`).
   - Multiple legitimate sources (sunlight + ambient + local emissive lamps/windows + bounce light) are supported; contradictory primary directional sources (string or vector) fail validation (`lighting-contract-contradiction`).
8. **Pixel Grammar (`pixel_grammar`)**: `cluster_strategy`, `dither_policy` (`none` | `selective` | `ordered`), optional:
   - `intentional_1px` (`[{coords, label?, part?, layer_id?, reason?}]`),
   - `intentional_clusters` (`[{label?, layer_id?, part?, mask?, coords?, kind?: particles|foliage_tips|stars|sparks|accent|negative_space|decorative|smoke|dust|wisp|foliage, reason?}]`) — contextual allowlist preventing false positives on intentional detached details (explicit `connectivity_policy` and `intentional_clusters` remain separate from `allow_holes`),
   - `allowed_holes` (`[{label?, layer_id?, mask?, bbox?, reason?}]`) — explicit allowlist for valid interior negative space (archways, windows, lattice cutouts),
   - `dither_layers` / `no_dither_layers` (disjoint layer ID lists controlling per-layer checkerboard tolerance),
   - `contour_rules`, `max_lone_px_ratio`, `minimal_style` (`bool`), `pixel_scale_notes`.
9. **Motion & Choreography (`motion`)**: `mode` (`none` | `static_anim_ready` | `animated` | `not_applicable`), `action_intent`, `anticipated_clearance_parts`.

## 3. Optional Top-Level Scene Extensions

- **`scene_coherence`**: optional consolidated scene-wide contract (`pixel_scale`, `perspective`, `focal_hierarchy`, `depth_structure`, `detail_density_rules`, `silhouette_conventions`, `texture_conventions`, `notes`).
- **`semantic_components[]`**: general-purpose ownership for environmental or prop regions without character `anatomy.json`: required `id` (unique) and `category` (`terrain` | `sky` | `cloud` | `water` | `architecture` | `vegetation` | `path` | `fence` | `prop` | `character` | `vfx` | `ui` | `atmosphere` | `smoke` | `dust` | `particles` | `other`), optional `layer_id`, `detail_id`, `part`, `mask` (`[x,y,w,h]` or mask dict), `material` (cross-checked against `materials`), `depth_plane` (`background|midground|foreground|overlay`), `detail_density` (`low|medium|high|focal`), `connectivity_policy` (`connected` | `scatter` — explicit opt-in; role/category names never auto-exempt clusters, and contradictory `connectivity_policy` + `allow_disconnected` fail validation), `allow_disconnected`, `allow_holes` (strictly orthogonal to `connectivity_policy`; ambiguous Layer-3/multi-owner cavities emit `allow-holes-scope-ambiguous`), `grounded_on`, `attached_to`, `notes`.
- **`structural_attachments[]`**: declarative grounding/attachment contracts (`id`, `child`, `parent`, optional `relation`: `grounded_on|attached_to|supported_by|contained_in|spans`, `min_contact_px >= 1`, `max_gap_px` in `0..64`, `notes`) enforced in `pixelsmith scene check` (`structural-attachment-broken`).
- **`detail_hierarchy[]`**: multi-scale visual components (`primary` | `secondary` | `tertiary` | `micro`), motion ownership (`static` | `dynamic` | `conditional`), and optional `connectivity_policy` (`connected` | `allow_animated_fragments` | `scatter` — `allow_animated_fragments` requires active `dynamic`/`conditional` motion); see `references/detail-and-micro-animation.md`.

**Enforcement boundary:** `materials` ownership/palettes, `strict_palette`, `structural_attachments`, `palette_light.lighting` schema & primary-direction contradictions, and `pixel_grammar` allowlists are actively evaluated by the CLI (`pixelsmith plan check` / `scene check` / `qa`). Descriptive design contracts (`scene_coherence`, `planes.depth_density`, `palette_roles`, `cast_shadows`/`contact_shadows`/`atmospheric_perspective`, and `semantic_components[].grounded_on`/`attached_to`) are schema-validated by the CLI and verified during AI visual review (`QA-1`..`QA-6`).

Never put `"approved"` or `"approval*"` keys inside `visual_plan.json`. Human master approval lives strictly in a separate SHA-256 bound `master_acceptance.json`.

## 4. Backward Compatibility & Migration

- All Rev 4.1 `visual_plan.json` files (using only `light_dir` and `palette_chars` / `assigned_parts`) remain valid with identical behavior.
- Legacy `light_dir` remains required and authoritative when `palette_light.lighting` is omitted; when both are present, primary directional declarations must agree.
- Keep metadata proportional to the asset—do not invent per-pixel metadata when layer, detail, or component masks express ownership cleanly.

## 5. CLI Commands

```bash
pixelsmith plan init --brief brief.json --style style.json -o visual_plan.json
pixelsmith plan check visual_plan.json --strict
pixelsmith plan show visual_plan.json
pixelsmith plan route --brief brief.json --spec anims/attack/spec.json --json
pixelsmith plan verify-master-gate sprites/master.pgrid --strict
pixelsmith scene check scene.json --visual-plan visual_plan.json --strict --evidence-dir out/evidence
pixelsmith qa scene.json --visual-plan visual_plan.json --strict --evidence-dir out/evidence --evidence-scale 6 --evidence-max-clusters 0
```

## 6. Four Execution Profiles (`--profile`)

All four profiles run the **same unified pipeline engine**:

- **`quick`**: fast iteration for small/simple sprites (`<=32px`); skips heavy sidecars while **never disabling Tier-1 invariants**. Auto-escalates to `standard` if `anatomy.json` or `layers.json` is active.
- **`standard`**: default production authoring; enforces Tier-1 invariants + Tier-2 declared contracts + Tier-3 warnings. Auto-escalates to `advanced` when repair scopes, choreography, or QA defects are active.
- **`advanced`**: requires `visual_plan.json`; enables provenance traces, bounded repair locks, motion-compensated diffs, and HTML review packs.
- **`export`**: release gate; enforces `--require-lock`, verifies SHA-256 `master_acceptance.json`, and prints a deterministic bundle `sha256` digest.

Pass `--profile iterate|review|deliver` (canonical aliases for `standard|advanced|export`) or legacy `--profile quick|standard|advanced|export` on `pixelsmith anim build`, `pixelsmith anim lint`, `pixelsmith lint`, or `pixelsmith clean`.
