# Golden Recipe 1 — Mode 1 Pure 2D Grounded Slash (`48x48`, `12f`)

Runnable reference example for **Mode 1 (`pure_2d`)** craft (`skills/pixelsmith/references/mode-pure-2d.md`, `skills/pixelsmith/references/vfx-impact-craft.md`, `VR-006`, `VR-008`).

## What This Example Demonstrates

- **Canvas & Timing:** `48x48`, `12` snappy frames (`1200ms`, `170ms` hit-stop hold on `f5` with `events: ["hit"]`).
- **Hard Ground Lock:** `pipeline_mode: "pure_2d"`, `ground_policy: "fixed_floor"`, explicit `ground_y: 43` with `0px` downward penetration across all 12 frames.
- **Articulated M2 Rig & Clean Craft:** 8-layer M2 stack (`vfx_back`, `bg_cape`, `bg_limbs`, `body`, `fg_limbs`, `fg_weapon`, `detail_overlay`, `vfx_front`), contour-preserving `rotate_part ... method rotsprite`, `>= 3` tonal values with coherent clusters, Policy B `anatomy.lock.json`, `visual_plan.json`, `choreography.json`, and `anchors.json`.
- **4-Beat Punchy 2D VFX:**
  1. **Anticipation (`f1..f3`):** High-overhead coil, rear-foot push-off dust on `@ground_y`, and `star_burst` micro-charge at the blade tip.
  2. **Contact / Hit-Stop (`f4..f5`):** Giant high-to-low serrated `vfx_smear_fan ... erode 0.16..0.24 hot_edge`, `white_pop` on `vfx_front`, silhouette-hugging `rim_flare` on `detail_overlay`, floor-clamped `vfx_shockwave`, `vfx_sparks`, and freehand `at` pixel glint clusters.
  3. **Follow-Through (`f6..f7`):** Progressive Bayer erosion (`erode 0.55` -> `0.78`), expanding floor-clamped shockwave, sparks, and detached pixel chips.
  4. **Recovery (`f8..f11`):** Cooling embers followed by `vfx_clear` and clean return to combat guard.

## Rebuild & Verify (Outputs Stay Out of Git)

Run all build/diagnostic commands into a temporary directory (never commit `out/`):

```powershell
pixelsmith anim build examples/golden_pure_2d_slash/anims/attack/spec.json -o $env:TEMP\golden_pure_2d_out --strict --normal-maps --aseprite --split-vfx --combat-events
pixelsmith anim beat-strip examples/golden_pure_2d_slash/anims/attack/spec.json -o $env:TEMP\golden_pure_2d_beat_strip.png --scale 4 --max-frames 12
```

To run the full `deliver` gate cleanly without leaving generated files in the repo, copy `examples/golden_pure_2d_slash` to a temp directory, build `anims/attack/spec.json` with `--strict --normal-maps --aseprite --split-vfx --combat-events`, and run `pixelsmith gate <tmp>/anims/attack/spec.json --profile deliver --workspace-root <tmp>`.
