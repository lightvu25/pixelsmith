# Pixelsmith Motion Operator System (`pixelsmith-motion-plan/1`)

Layered, physics-grounded secondary motion and procedural detail evaluated cleanly on top of Pixelsmith's discrete poses, `anatomy.json`, and `layers.json`. Pair these mechanisms with the object-specific motion taxonomy, vegetation articulation rules, cloud drift speed budgets, and quality checklist in `references/natural-motion-and-taxonomy.md`.

## 1. Authoring & CLI Commands

- **Initialize a motion plan:** `pixelsmith motion init anims/NAME/spec.json --preset idle --attach`
  - Supported presets: `idle`, `walk`, `run`, `attack`, `hurt`, `death`, `custom`.
- **Validate & inspect 4-tier QA:** `pixelsmith motion check anims/NAME/spec.json --json`
- **One-way bake to standalone `.patch` files:** `pixelsmith motion bake anims/NAME/spec.json --out-dir out_baked`
  - Preserves exact 0px composite RGBA, per-layer RGBA, part/segment ownership, and frame timings.
  - Emits an explicit warning because baking non-rigid warps to `fill` + `at` loses Frame-0 `root_origin_xy` (`LINEAGE_PATCH_PAINT`).

## 2. Three-Pass Evaluation Order

When `spec.json` sets `"motion_plan": "motion_plan.json"` (or a frame sets `"override_patch": "overrides/f4.patch"`):

1. **Pass 1 (Primary):** Pass 1a `cycle_driver` moves primary rig parts (`move_part`), then Pass 1b `fs.patch` applies discrete hand-authored poses and contact swaps.
2. **Pass 2 (Procedural Motion Ops):**
   - Pass 2a: `motion_field` (`wind`, `gravity`, `impulse`, `water_current` — also shared as top-level `scene.fields[]` with spatial descriptors `direction_deg`, `origin_xy`, `wavelength_px` for coherent multi-object scene wind/water) and displacement-space RK4 `spring_follow` (two-parameter damping `zeta_rel` / `zeta_drag`, 5 ms quantization lattice).
   - Pass 2b: `anchored_shear`, `squash_stretch`, and `wave_ripple` (with locked anchor lines and slope clamp).
   - Pass 2c: Palette-locked `micro_motion` (`cluster_shift`, `ramp_shimmer`, `micro_beat`, and `pixel_pulse`). Supports legacy integer `phase_offset` alongside optional continuous periodic controls (`cycles_per_loop`, `phase_rad`, `phase_spread_rad`) and targeted `coords` / `region` selectors (including 1–2px thin details tracked on moving parts via trace-independent multi-hop Pass-1-snapshot Frame-0 `master_origin`).
3. **Pass 3 (Isolate Polish):** Per-frame `fs.override_patch` runs after Pass 2 without propagating along `FrameSpec.base`.

When both `motion_plan` and `override_patch` are absent, builds execute the untouched legacy path identically.

## 3. Pixel-Safety Contracts & Provenance

- **Rigid-material veto:** `metal`, `stone`, `bone`, and `glass` parts reject non-rigid shear/squash/ripple unless `allow_rigid_override: true` + `reason` are set.
- **Event recurrence:** Cyclic loops require `"recurrence": "periodic"` (or explicit `"pingpong_event_mode"`); non-cyclic specs require `"recurrence": "one_shot"`.
- **Geometry & collisions:** Post-transform masks reject new enclosed cavities (`deform-hole-created`), split connectivity (`deform-connectivity-broken`), and forbidden layer collisions (`motion-layer-collision`).
- **Provenance (`LINEAGE_LOCAL_DEFORM = 10`):** Multi-hop tracing preserves exact Frame-0 `root_origin_xy`, `temporal_dag` dependencies, ReviewPack input hashes, and royal-blue highlighting in `*_mcdiff.png`. `motion:pixel_pulse` pixels and declared `micro` detail coordinates are exempted from false orphan/cluster-noise findings (`part-local-orphan`, `cluster-anomaly`, `cluster-noise-regression`, `new-orphans`).
