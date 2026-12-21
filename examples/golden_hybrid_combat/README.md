# Golden Recipe 2 — Mode 2 Hybrid 3D/2.5D Combat + Locked Pass-2 VFX (`64x64`, `14f`)

Runnable reference example for **Mode 2 (`hybrid_3d_2d`)** (`skills/pixelsmith/references/mode-hybrid-3d-2d.md`, `skills/pixelsmith/references/vfx-impact-craft.md`, `VR-007`, `VR-008`).

## What This Example Demonstrates

- **Unified `rig.json` (`pixelsmith-rig25d/1`):** `64x64` armored arcane swordsman with `blade` + `pauldron_r` attachments, `style_3d`, `surface_detail`, `ground_y: 56`, and `0` unreachable IK targets across all actions. Runs cleanly via `--backend auto` (headless Blender `>= 4.2` when installed, or automatic pure-Python `python_25d` fallback).
- **Pass-1 Body Lock (`spec.json["body_lock"]`):** Committed 14-frame M2 clip in `anims/attack/` with per-(frame, layer) SHA-256 digests freezing `limbs_back`, `torso_core`, and `limbs_front`, plus collision-free Pass-2 overlay layers (`vfx_back`, `detail_overlay`, `vfx_front`), `anchors.json`, `normals/normal_cache.json` (`body_sha256` Pass-1 normal preservation), `visual_plan.json`, `choreography.json`, `motion_plan.json`, and Policy B `anatomy.lock.json`.
- **Pass-2 Anchor-Tracked 4-Beat VFX (`own -` Protocol):** Every Pass-2 block clears active ownership with `own -` before switching to `vfx_back`, `detail_overlay`, or `vfx_front` (Binding Condition C2d), tracking `@weapon_tip`, `@torso_center`, `@foot_l`, `@foot_r`, and `@ground_y`:
  1. **Anticipation (`f2..f4`):** Rear-foot push-off dust on `@foot_l,@ground_y` + `star_burst` micro-charge at `@weapon_tip`.
  2. **Contact / Hit-Stop (`f5..f6`, `160ms` `hit` hold):** Sweeping `@weapon_tip` `vfx_trail` (`erode 0.18..0.25`, `hot_edge`), `vfx_smear_fan`, `white_pop` burst, silhouette-hugging `rim_flare` on `detail_overlay`, floor-clamped `vfx_shockwave`, `vfx_sparks`, and freehand glint clusters.
  3. **Follow-Through (`f7..f8`):** Progressive Bayer erosion (`erode 0.55` -> `0.78`), expanding floor-clamped shockwave, and flying sparks.
  4. **Recovery (`f9..f13`):** Cooling embers followed by `vfx_clear` and clean guard recovery.

## Rebuild & Verify (Outputs Stay Out of Git)

Check available backends, validate the unified rig, and rebuild into a temporary directory (never commit `out/`):

```powershell
pixelsmith backend detect
pixelsmith rig check examples/golden_hybrid_combat/rig.json
pixelsmith anim build examples/golden_hybrid_combat/anims/attack/spec.json -o $env:TEMP\golden_hybrid_out --normal-maps --aseprite --split-vfx --combat-events
pixelsmith anim beat-strip examples/golden_hybrid_combat/anims/attack/spec.json -o $env:TEMP\golden_hybrid_beat_strip.png --scale 3 --max-frames 14
```

To re-draft Pass 1 from `rig.json` using `--backend auto` (Blender `>= 4.2` or pure-Python `python_25d` fallback):

```powershell
pixelsmith rig draft examples/golden_hybrid_combat/rig.json --action attack --out $env:TEMP\golden_hybrid_redraft --frames 14 --backend auto --normal-maps
pixelsmith anim lock-body $env:TEMP\golden_hybrid_redraft\spec.json --workspace-root $env:TEMP\golden_hybrid_redraft
```
