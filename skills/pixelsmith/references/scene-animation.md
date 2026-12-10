# Declarative Multi-Layer Scenes & Ambient Animation (`pixelsmith-scene/1`)

Use `pixelsmith-scene/1` (`scene.json`) when composing static or animated multi-layer pixel-art scenes, atmospheric effects (fog, volumetric sunlight, lighting grades, bounded closed-loop particles), or combining `.pgrid` / `.png` / animated sprite layers with exact Aseprite blend modes.

## 1. Supported Layer Kinds, Blend Modes & Semantic Metadata

- **Layer kinds:** `solid`, `gradient`, `image`, `pgrid`, `sprite`, `fog`, `sunlight`, `lighting`, `particles` (`<=256` deterministic closed-loop stamps), `post_processing` (`separability`: `independent_layer` | `delta_overlay` | `baked_stage`).
- **Blend modes (exact Aseprite 1.3.x parity):** `normal`, `multiply`, `screen`, `overlay`, `darken`, `lighten`, `addition`.
- **Optional semantic & QA metadata on layers/details:**
  - On `layers[]`: `material` (links layer to `visual_plan.materials`), `semantic_role` (`sky`, `terrain`, `water`, `architecture`, `vegetation`, `props`, `atmosphere`, `vfx`, `smoke`, `dust`, `particles`, etc.), `connectivity_policy` (`"connected"` default | `"scatter"` — explicit opt-in; contradictory `connectivity_policy` + `allow_disconnected` fail validation), `allow_disconnected` (`bool`), `allow_holes` (`bool`, strictly orthogonal to `connectivity_policy`), `strict_palette` (`bool`), `allow_hard_overlay_edges` (`bool`: explicit opt-out for intentional crisp translucent/gradient edges in `composite-boundary-artifact`).
  - On `details[]`: `material`, `semantic_role`, `connectivity_policy` (`"connected"` | `"allow_animated_fragments"` | `"scatter"`; `allow_animated_fragments` requires an active `dynamic`/`conditional` motion configuration on that detail or its ancestor/parent, never from `semantic_role` alone), `allow_disconnected` (`bool`), `allow_holes` (`bool`).
  - **Alpha-dither pixel provenance (`dither_alpha: true`):** Both `dither` and `dither_pulse` capture the exact per-frame canvas pixels transitioning `alpha_before > 0` -> `alpha_after == 0` across rest, `wrap_drift`, `wave_sway(ref_bounds)`, and rigid transforms so static QA never broadly exempts a layer/bbox. When a transform (e.g., `pixel_pulse(mode="shift")` after rest dither) makes provenance non-invertible, QA flags `dither-alpha-provenance-unavailable` for review.
  - All fields are optional and backward compatible with Rev 4.1 `scene.json` files.
- **Masks (`masks.py`):** Attach optional `mask` (`[x, y, w, h]` integer rect shorthand, or dict `rect`, `ellipse`, `polygon`, `linear_gradient`, `radial_gradient`, `shaft`, `png`, `pgrid`, `composite` + `feather`/`invert`) to any layer or sub-layer detail.
- **Ordered Bayer dithering (`dither.py`):** Attach optional `dither` (`matrix`: `2|4|8`, `levels`, `strength`, optional `palette`, `anchor_uv: true` default) so moving layers never shimmer.
- **Reusable layer & detail operators:** `wrap_drift` (seamless integer periodic roll), `opacity_pulse`, `wave_sway` (harmonic `cycles_per_loop`; `bbox_normalize: true` default on `details[]`, `false` on whole layers), `offset_frames`, `dither_pulse`, `palette_cycle`, `ramp_shift`, plus four general-purpose micro-animation operators:
  - `oscillate` (`amp_x`, `amp_y`, `cycles_per_loop`, `phase_rad`, `curve`: `sine|triangle|step|ease_in_out`, `duty_cycle`, `wrap`).
  - `pivot_rotate` (crisp nearest-neighbor single-pass rotation around explicit `[px, py]` or named bbox pivot `center|top|bottom|left|right`, `mode`: `oscillate|spin`, `angle_deg`, `cycles_per_loop`, `phase_rad`).
  - `brightness_pulse` (harmonic RGB `min_gain`/`max_gain` + optional `tint_color`/`tint_strength`, preserving exact alpha).
  - `pixel_pulse` (deterministic staggered 4-connected cluster or explicit-pixel `mode`: `brightness|shift|ramp` with `phase_spread_rad`, `cycles_per_loop`).
- **Sub-layer `details[]` (`references/detail-and-micro-animation.md`):** Attach same-layer hierarchical details to any layer via `mask` / `pixels` / `colors` extraction or standalone `source` / `color`, deterministic `backfill` (`transparent|neighbor|solid|underpaint`), optional `promote_to_layer: true` (default `false`), and `motion_role` / `motion_kind` / `synchronized` metadata.

## 2. Adaptive Exhaustive Multi-Frame & Temporal Scene QA (`evaluate_scene_qa`)

`pixelsmith scene check`, `pixelsmith scene build --qa`, and `pixelsmith qa scene.json` execute the unified `pixelsmith-qa-report/1` engine (`scene-qa-v3`)—running static QA-1..QA-6 across **every distinct rendered layer and composited state across all frames** via seven dependency-hashed caches (`layer_qa`, `layer_hole`, `layer_island`, `hole_occlusion`, `region_mat`, `attach`, `composite_qa`) plus bit-exact `R=1`/`R=3` delta rescanning and `metrics.frame_coverage` telemetry. Findings move across frames using identity + motion/mask overlap (never proximity-only merging) while keeping per-frame coordinates intact:

- **Static / Per-State Scene QA (QA-1..QA-6, every distinct frame state):**
  - *QA-1 Structural:* `scene-component-missing`, `structural-attachment-broken`, `component-mask-empty`, `invalid-connectivity-policy`.
  - *QA-2 Pixel & Color Integrity:* `scene-palette-violation` (strict) / `scene-palette-drift`, `unexpected-partial-alpha`, `unexpected-alpha-hole` (exact 1px-rim 8-sealed cavities `1..8px` with no opaque cutoff, evaluated across opaque and translucent/non-normal sprite layers; 3-layer `allow_holes` scope emits `allow-holes-scope-ambiguous` on multi-owner or Layer-3 ambiguity; unverified alpha-dither emits `dither-alpha-provenance-unavailable`; reports `composite_visibility_status` separately from `occluding_layers`), `disconnected-cluster` (explicit opt-in `connectivity_policy`, separating `detail_orph_ex` from `layer_disc_ex`), `broken-contour`, `orphan-color-pixel` (`R=1` delta), `material-color-violation` / `material-color-mismatch`, `color-contamination`.
  - *QA-3 Material & Texture:* `excessive-checkerboard`, `repetitive-texture-pattern`.
  - *QA-4 Spatial Distribution:* `uneven-detail-distribution`, `detail-hierarchy-shallow`.
  - *QA-5 Global Lighting:* `lighting-direction-mismatch` (multi-light aware; respects secondary/local/emissive sources in `visual_plan.palette_light.lighting`).
  - *QA-6 Compositing:* `empty-composite`, `composite-boundary-artifact` (`R=3` delta, inspects all layer kinds via compositor visibility/gradients unless `allow_hard_overlay_edges: true`).
- **Temporal Scene QA (QA-7, runs only when `frames >= 2`):** `loop-seam-continuity`, pre-detail `dither-shimmer` (covering `wrap_drift` and `oscillate(wrap=True)`), Contract F detail coverage (`dynamic-detail-unanimated`, `static-detail-drift`), and `uniform-detail-motion`.

## 3. Commands & Evidence Export

```bash
pixelsmith plan check visual_plan.json --strict
pixelsmith scene check scene.json --visual-plan visual_plan.json --strict
pixelsmith qa scene.json --visual-plan visual_plan.json --json --evidence-dir out/evidence --evidence-scale 6 --evidence-max-clusters 0
pixelsmith scene build scene.json -o out/my_scene --visual-plan visual_plan.json --apng --sheet --qa --evidence-dir out/my_scene/evidence
pixelsmith package verify out/my_scene
```

`--evidence-dir DIR` (supported on `qa`, `scene check`, and `scene build --qa`; `--evidence-scale N >= 1`, `--evidence-max-clusters N >= 0`, `0` = all clusters) exports `evidence_index.json`, `overview_f{fi}.png`, and nearest-neighbor zoomed crops (`finding_{idx:03d}_f{fi:03d}_c{ci:02d}.png`) after `--ignore` filtering without touching source artwork; passing `--evidence-dir` to `scene build` without `--qa` exits `2` before building. `scene check`, `qa scene.json`, and `scene build --qa` return exit code `1` on Tier-1 or Tier-2 failure (and on Tier-3 diagnostics when `--strict` is set). Manifest warnings (`promoted-z-order-change`, `promoted-blend-backdrop-change`, `promoted-translucent-overlap`, `static-override-ignored-single-frame`) propagate into `manifest.json["warnings"]` and CLI output.
