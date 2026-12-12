# Multi-Scale Detail Artistry & Micro-Animation (`detail_hierarchy` & `details[]`)

Produce richly structured pixel art at multiple detail scales and animate meaningful internal components down to pixel clusters and purposeful individual pixels—without hardcoded object lists or flattening complex forms into static silhouettes.

## 1. Separation of Responsibilities (Theme-Agnostic)

- **AI Agent / Skill:** Analyze the requested theme, materials, structure, and lighting; design the adaptive multi-scale detail hierarchy; decide which components are `static`, `dynamic`, or `conditional`; and assign parent-child relationships and motion diversity.
- **Pixelsmith CLI:** Deterministically extract sub-layer details, resolve pixel ownership and backfill, compose rigid parent-child transforms, execute reusable motion operators, export Form A/B/C packages, and enforce QA contracts.

Never rely on fixed decorative object lists when designing detail depth; derive detail scales from each subject's construction and material properties, while strictly following the physical motion categories, leaf/branch articulation hierarchy, and speed budgets in `references/natural-motion-and-taxonomy.md`.

## 2. Adaptive Multi-Scale Detail Hierarchy

Organize subjects across up to four connected visual scales in `visual_plan.json` (`detail_hierarchy[]`):

1. **`primary`** — Major silhouettes, structural masses, and overall readability.
2. **`secondary`** — Structural sub-forms that define construction and identity.
3. **`tertiary`** — Fine crafted features, surface variations, trim, fittings, and material cues.
4. **`micro`** — Purposeful pixel clusters and 1px highlights, accents, joints, or indicators.

**Adaptive rule:** Do not force all four levels onto every asset. Adapt depth to canvas dimensions, viewing scale, art direction, and subject complexity. On `>=48x48` non-`flat_cel`, non-`minimal_style` assets where `detail_hierarchy` is explicitly declared, declaring only `primary` entries triggers the Tier-3 advisory `detail-hierarchy-shallow` (set `pixel_grammar.minimal_style: true` for intentionally minimalist styles). Never add noisy single pixels merely to increase pixel density.

## 3. Semantic Detail-to-Motion Inventory

Each entry in `visual_plan.json` (`detail_hierarchy[]`) or `scene.json` (`layers[].details[]`) declares explicit motion ownership:

- **`motion_role: "static"`** — Must exhibit zero independent local pixel or cel-opacity drift across frames (`static-detail-drift`, Tier-2 `FAIL`), though it may rigidly follow a moving ancestor.
- **`motion_role: "dynamic"`** — Must exhibit intentional local motion on animated assets (`n_frames >= 2`; `dynamic-detail-unanimated`, Tier-2 `FAIL`). Optionally refine with `motion_kind`:
  - `"any"` (default): satisfied by either geometric or appearance change.
  - `"geometric"`: requires actual post-rasterization discrete pixel motion (`has_geom_local_motion`), isolating sub-pixel deadband motions (e.g. tiny oscillations that round to `0px`) and ignoring appearance-only changes or parent-inherited movement.
  - `"appearance"`: requires rest-pose color/brightness/ramp or local cel-opacity change, ignoring pure rigid movement.
- **`motion_role: "conditional"`** — Context-triggered motion with optional `condition` (string) and `condition_active` (`true` validated like `dynamic`; `false` validated like `static`; omitted emits an explicit `INDETERMINATE` check record if unchanged, never a false fail or silent pass).

## 4. Sub-Layer Extraction, Parenting & Deterministic Backfill

Sub-layer `details[]` in `scene.json` execute within their owning layer's local coordinate space:

- **Same-layer parenting:** `parent_id` may reference only the owning layer ID or another detail inside the same owning layer (global `layer.id` + `detail.id` uniqueness; acyclic graph; cross-layer parenting raises `cross-layer-parent-unsupported`).
- **Selection & standalone details:** Target parent pixels via `mask` (dict or `[x, y, w, h]` shorthand), `pixels` (`[[x, y], ...]`), and/or `colors` (`+ color_tolerance`), OR author a standalone detail buffer using either `source` (`.pgrid`/`.png` with optional `offset`) or `color` (requires `mask` or `pixels`; `source` and `color` are mutually exclusive).
- **Disjoint pixel ownership:** Siblings compete in ascending `(z_sub, declaration_index)` order—higher `(z_sub, declaration_index)` entries win overlapping pixels; nested children extract from their immediate parent's claimed buffer so zero pixels are duplicated or double-blended.
- **Deterministic backfill:** When an extracted detail moves, is hidden, changes opacity/blend/dither, or is promoted, vacated parent pixels are filled using `backfill` (default is `"neighbor"` when an extracted detail has `operators` or `promote_to_layer: true`, and `"transparent"` otherwise):
  - `"transparent"` — leave vacated pixels empty.
  - `"neighbor"` — synchronous cardinal-first 8-neighbor dilation from unvacated parent pixels (up to 16 dilation passes, `max_passes=16`).
  - `"solid"` — fill with `backfill_color`.
  - `"underpaint"` — copy from contained `underpaint_source`.

## 5. Transform Inheritance & General-Purpose Operators

- **Single-pass rigid inheritance:** Rigid operators (`oscillate`, `pivot_rotate`, `offset_frames`, `wrap_drift`) compose in declared order (`M_local = M_m ∘ ... ∘ M_1`, world `M_world = M_parent ∘ M_local`) and rasterize in **one** nearest-neighbor pass with exact right-angle snapping (`±90°`, `±180°`, `±270°`, `360°`) and zero antialiasing or subpixel blur.
- **Leaf-only non-rigid ops:** `wave_sway` (bbox-normalized by default on `details[]`) and `pixel_pulse(mode="shift")` cannot have descendant details (`non-rigid-ancestor-unsupported`) and must precede rigid transforms on the same node (`invalid-operator-order`). For articulated vegetation (branches, clusters, individual leaves, fronds, vines), prefer `parent_id` + `pivot_rotate` anchored at joints/petioles or discrete articulated pose `sprite` sequences rather than whole-plant horizontal `wave_sway` row shifting (`references/natural-motion-and-taxonomy.md`). Appearance-only `pixel_pulse(mode="brightness"|"ramp")` and `brightness_pulse` preserve normal parent-child inheritance.
- **Phase & motion diversity:** Vary amplitude, curve (`sine`, `triangle`, `step` + `duty_cycle`, `ease_in_out`), `cycles_per_loop`, `phase_rad`, and `phase_spread_rad` across dynamic siblings so scenes feel alive rather than mechanically uniform. Three or more dynamic siblings sharing identical normalized operator signatures (excluding spatial `pivot` coordinates) trigger the Tier-3 advisory `uniform-detail-motion` unless `"synchronized": true` is explicitly declared.

## 6. Sub-Layer vs. Promoted Layers & Form C Editability

- **`promote_to_layer: false` (default):** Non-promoted details render across all animation frames and composite into their parent layer's cels. In Form C (`.aseprite`), these details **remain pixel-editable across every frame** inside the parent layer, and retain stable semantic IDs and `sub_details` metadata in Form B `manifest.json` / `layer.json`—but they are **not** independently draggable as separate layers unless promoted.
- **`promote_to_layer: true`:** Promote key hero sub-components (e.g. a rotating mechanism or independent articulated accent) when standalone layer editing is genuinely useful. Promoted details emit independent Form B component directories (`layers/<nn>_<id>/`) and independently draggable Form C Aseprite layers, inheriting ancestor visibility, masks, transforms, and folded opacity.
- **Blend-mode promotion boundaries:**
  - Promoting under any strict ancestor with `blend_mode != "normal"` is rejected (`promote-under-non-normal-blend`).
  - Under `"normal"` ancestors, a promoted detail's own blend mode is supported, but bit-identical `0px` compositing equivalence is guaranteed only when the compositing backdrop and z-order are unchanged. When promotion alters stacking order, non-normal blend backdrop, or 3-way translucent overlap, Pixelsmith emits explicit deterministic manifest warnings: `promoted-z-order-change`, `promoted-blend-backdrop-change`, and `promoted-translucent-overlap`.

## 7. Pixel Integrity, Indexed Mode & Visual Verification

- In `color_mode: "indexed"`, partial alpha (`1..254`) from static opacity, sampled `opacity_pulse` frames, soft masks, or non-normal blend modes is rejected (`alpha-loss-in-indexed-mode`); transparent pixels stay pinned to palette slot `0` and opaque colors quantize strictly to opaque entries `1..N`.
- Automated QA checks contracts, never artistic taste. Validate and build with:

```bash
pixelsmith plan check visual_plan.json --strict
pixelsmith scene check scene.json --visual-plan visual_plan.json --strict
pixelsmith scene build scene.json -o out/scene --visual-plan visual_plan.json --apng --sheet --qa
pixelsmith package verify out/scene
```

Then visually inspect the rendered 1× composite frames, enlarged sprite sheet, `.apng`/`.gif` loop, Form B component layers, and Form C `.aseprite` editability before delivery.
