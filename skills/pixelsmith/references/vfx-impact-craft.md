# Punchy 2D Combat VFX Craft & Anti-Sticker Guide

Use this playbook in **both Mode 1 (`pure_2d`) and Mode 2 (`hybrid_3d_2d`)** to turn mechanical attacks into crisp, high-impact pixel combat animation (`VR-006`, `VR-008`) without pasted-on "sticker" arcs.

## 1. The 4-Beat Impact Recipe (`VR-008`)

Great combat VFX follow four distinct visual beats synchronized to pose timing (`~1.6x–2x` hit-stop hold on contact):

| Beat | Timing / Role | Layer(s) | Recommended Directives & Hand Polish |
|---|---|---|---|
| **1. Anticipation** | `1–2f` hero / `3–4f` enemy telegraph | `vfx_back`, `vfx_front` | Micro-charge star or glint at `@weapon_tip` (`vfx_impact_flash @weapon_tip r 4 style star_burst`) + rear push-off dust (`vfx_dust @foot_r,@ground_y r 4 dir left style pushoff`). Keep small so contact explodes by contrast. |
| **2. Contact / Hit-Stop** | Peak strike (`events: ["hit"]`, `140–180ms` hold) | `vfx_back`, `detail_overlay`, `vfx_front` | 1) Bold white-hot leading-edge sweep: `vfx_trail @weapon_tip frames 3 width 6 colors C_HOT,C_MID,C_DEEP erode 0.20 hot_edge layer vfx_front` (Mode 2) or `vfx_smear_fan CX,CY r_in 6 r_out 22 from A0 to A1 style serrated erode 0.20 hot_edge colors C_HOT,C_MID,C_DEEP layer vfx_front` (Mode 1).<br>2) Contact burst: `vfx_impact_flash @weapon_tip r 8 style white_pop colors C_HOT,C_MID,C_ACCENT layer vfx_front`.<br>3) **Lighting tie-in on body:** `vfx_impact_flash @weapon_tip r 14 style rim_flare colors C_HOT,C_MID layer detail_overlay` wraps bright bounce light along the fighter's light-facing silhouette edge.<br>4) Floor-clamped `vfx_shockwave @foot_r,@ground_y rx 11 ry 3 debris 4` + optional under-arc on `vfx_back`. |
| **3. Follow-Through Decay** | `2–3f` fast decay (`65–95ms`) | `vfx_front`, `vfx_back` | Increase Bayer erosion (`erode 0.55` -> `0.78`) so the smear tail chips apart into pixel shards instead of vanishing cleanly in one frame. Emit velocity-aligned `vfx_sparks @weapon_tip dir DEG spread 45 count 7 size 2 len 12`, expand the floor-clamped `vfx_shockwave` (`rx 14 ry 3`), and add **freehand `v1.4.0` `at` / `set` pixel clusters** (2x2 glint chips, staggered trailing arcs). |
| **4. Recovery & Clean Clear** | `2–3f` settle (`95–140ms`) | `vfx_front` -> clear | Leave only 3–5 tiny cooling embers (`vfx_sparks ... size 1` or hand-placed 1px/2px `set` specks), then run `vfx_clear` (or leave recovery frames clean) so zero stray VFX linger into neutral guard. |

## 2. Mandatory `own -` Patch Protocol (Binding Condition C2d)

In M2 projects (especially Mode-2 clips after `rig draft` / `render3d ingest` + `pixelsmith anim lock-body`), Pass-1 patches leave `active_own` bound to the last body part. If you switch layers without resetting ownership first, Pixelsmith raises **`part-not-on-layer`**.

**Always follow this exact block structure when adding Pass-2 overlays or freehand clusters:**

```
own -
layer detail_overlay
own detail_overlay
vfx_impact_flash @weapon_tip r 14 style rim_flare colors 12,11 layer detail_overlay

own -
layer vfx_front
own vfx_front
vfx_trail @weapon_tip frames 3 width 6 colors 12,11,10 erode 0.25 hot_edge layer vfx_front
vfx_impact_flash @weapon_tip r 8 style white_pop colors 12,11,3 layer vfx_front
vfx_sparks @weapon_tip dir 15 spread 40 count 6 size 2 len 11 colors 12,11,4 layer vfx_front
at 36,24
~~cc
~cb~
```

- Always put `own -` before **every** `layer vfx_back`, `layer detail_overlay`, or `layer vfx_front` transition!
- Never target a locked Pass-1 body layer (`body`, `bg_limbs`, `fg_limbs`, `fg_weapon`); any write there fails Tier-1 with `locked-body-layer-mutated`.
- Keep all `detail_overlay` pixels at or above `ground_y` (`y <= ground_y`), because `detail_overlay` participates in the fixed floor contract.

## 3. Anti-Sticker Checklist (Why VFX Look Pasted-On & How to Fix Them)

Run `pixelsmith anim beat-strip SPEC -o /tmp/beat_strip.png --scale 3` and inspect every contact/follow-through frame against these 6 checks:

1. **Flat single-color polygon?** -> Use a 3-stop palette ramp (`colors C_HOT,C_MID,C_DEEP`) with `hot_edge` so the outer leading rim pops white-hot while the trailing belly steps down into mid/deep energy tones.
2. **Hard geometric cutoff on the trailing edge?** -> Add progressive Bayer erosion (`erode 0.20` on strike -> `0.55` on follow-through -> `0.78` on late decay) plus 2–4 hand-placed `2x2` / `1x1` detached trailing chips (`at` / `set`).
3. **Fighter looks unlit by their own giant flash?** -> Add `vfx_impact_flash @weapon_tip r 14 style rim_flare` on `detail_overlay` during the contact frame so the strike visibly bounces light onto the helmet, chest, and weapon arm.
4. **All VFX flattened on one layer in front of the character?** -> Split depth intentionally: put rear windup aura, far push-off dust, and back-swing glow on `vfx_back`; put silhouette rim bounce on `detail_overlay`; put leading slash arcs, `white_pop`, and flying sparks on `vfx_front`. Verify with `pixelsmith anim build SPEC --split-vfx`.
5. **Ground shockwave or dust clipping below the floor?** -> Anchor ground effects with `@foot_r,@ground_y` or `X,@ground_y`; fixed-floor specs automatically clamp `vfx_shockwave` and `vfx_dust` to `y <= ground_y` (never pass `--allow-below-ground` unless intentionally breaking the floor plane).
6. **VFX floating disconnected from the blade tip?** -> Anchor to `@weapon_tip` (or `@weapon_tip+dx,dy`) from `anchors.json` in Mode 2, or verify exact tip coordinates with `pixelsmith show` in Mode 1.
