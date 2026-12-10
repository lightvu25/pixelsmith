# Declarative Multi-Layer Scenes & Ambient Animation (`pixelsmith-scene/1`)

Use `pixelsmith-scene/1` (`scene.json`) when composing multi-layer pixel-art scenes, atmospheric effects (fog, volumetric sunlight, lighting grades, bounded closed-loop particles), or combining `.pgrid` / `.png` / animated sprite layers with exact Aseprite blend modes.

## Supported Layer Kinds & Blend Modes

- **Layer kinds:** `solid`, `gradient`, `image`, `pgrid`, `sprite`, `fog`, `sunlight`, `lighting`, `particles` (`<=256` deterministic closed-loop stamps), `post_processing` (`separability`: `independent_layer` | `delta_overlay` | `baked_stage`).
- **Blend modes (exact Aseprite 1.3.x parity):** `normal`, `multiply`, `screen`, `overlay`, `darken`, `lighten`, `addition`.
- **Masks (`masks.py`):** Attach optional `mask` (`[x, y, w, h]` integer rect shorthand, or dict `rect`, `ellipse`, `polygon`, `linear_gradient`, `radial_gradient`, `shaft`, `png`, `pgrid`, `composite` + `feather`/`invert`) to any layer or sub-layer detail.
- **Ordered Bayer dithering (`dither.py`):** Attach optional `dither` (`matrix`: `2|4|8`, `levels`, `strength`, optional `palette`, `anchor_uv: true` default) so moving layers never shimmer.
- **Reusable layer & detail operators:** `wrap_drift` (seamless integer periodic roll), `opacity_pulse`, `wave_sway` (harmonic `cycles_per_loop`; `bbox_normalize: true` default on `details[]`, `false` on whole layers), `offset_frames`, `dither_pulse`, `palette_cycle`, `ramp_shift`, plus four general-purpose micro-animation operators:
  - `oscillate` (`amp_x`, `amp_y`, `cycles_per_loop`, `phase_rad`, `curve`: `sine|triangle|step|ease_in_out`, `duty_cycle`, `wrap`).
  - `pivot_rotate` (crisp nearest-neighbor single-pass rotation around explicit `[px, py]` or named bbox pivot `center|top|bottom|left|right`, `mode`: `oscillate|spin`, `angle_deg`, `cycles_per_loop`, `phase_rad`).
  - `brightness_pulse` (harmonic RGB `min_gain`/`max_gain` + optional `tint_color`/`tint_strength`, preserving exact alpha).
  - `pixel_pulse` (deterministic staggered 4-connected cluster or explicit-pixel `mode`: `brightness|shift|ramp` with `phase_spread_rad`, `cycles_per_loop`).
- **Sub-layer `details[]` (`references/detail-and-micro-animation.md`):** Attach same-layer hierarchical details to any layer via `mask` / `pixels` / `colors` extraction or standalone `source` / `color`, deterministic `backfill` (`transparent|neighbor|solid|underpaint`), optional `promote_to_layer: true` (default `false`), and `motion_role` / `motion_kind` / `synchronized` metadata.

## Commands

```bash
pixelsmith scene check scene.json --visual-plan visual_plan.json --strict
pixelsmith scene build scene.json -o out/my_scene --visual-plan visual_plan.json --apng --sheet --qa
pixelsmith package verify out/my_scene
```

`scene check` and `scene build --qa` run `evaluate_scene_qa` (returning exit code `1` on Tier-1/Tier-2 failure), reporting `loop-seam-continuity`, pre-detail `dither-shimmer` (covering `wrap_drift` and `oscillate(wrap=True)`), Tier-2 detail coverage (`dynamic-detail-unanimated`, `static-detail-drift`), and Tier-3 advisories (`uniform-detail-motion`, `detail-hierarchy-shallow`) in standard `pixelsmith-qa-report/1` format. Manifest warnings (`promoted-z-order-change`, `promoted-blend-backdrop-change`, `promoted-translucent-overlap`, `static-override-ignored-single-frame`) propagate into `manifest.json["warnings"]` and CLI output.
