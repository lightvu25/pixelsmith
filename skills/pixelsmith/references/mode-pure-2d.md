# Mode 1: Pure 2D Craft (`pure_2d`)

Use **Mode 1 (`pure_2d`)** when the user wants full hand-authored pixel craft (the evolved `v1.4.0` workflow), classic stylized 2D sprites, scenes, tilesets, UI, standalone VFX, or pixel-exact control over every pose without a 3D/2.5D motion pass.

> **Stage-0 choice:** Always ask the user whether they prefer **Mode 1 (`pure_2d`)** or **Mode 2 (`hybrid_3d_2d`)** before drafting character animations. Run `pixelsmith spec compile PROMPT -o work_order.json` to emit the batched Stage-0 question automatically, or pass `--pipeline-mode pure_2d` directly once confirmed.

## 1. Setup & Fixed Ground Plane (`ground_y`)

1. **Compile intent or init brief:**
   ```
   pixelsmith spec compile PROMPT -o work_order.json
   pixelsmith spec resolve work_order.json --answer pipeline_mode=pure_2d --accept-defaults
   ```
   Or scaffold an animation clip directly with an explicit fixed floor row:
   ```
   pixelsmith anim new attack --brief brief.json --master sprites/hero.pgrid --out anims/attack --pipeline-mode pure_2d --ground-policy fixed_floor --ground-y 43 --with-contracts --normal-maps
   ```
2. **Hard asymmetric `ground_y` invariant (`VR-008`):**
   - `ground_policy: "fixed_floor"` enforces **`0px` downward penetration** (`max_y <= ground_y`) across every frame `0..N-1` on all non-VFX body layers plus `detail_overlay`.
   - Upward jumps, hops, and run flight lifts (`max_y < ground_y`) are fully allowed.
   - All fixed-floor clips in the same character suite (`idle`, `run`, `attack`, `jump`, `death`) MUST share one `ground_y` (prefer storing shared `"ground_y"` in project `style.json` or explicitly in each `spec.json`); mismatched clips fail Tier-2 with `suite-ground-plane-mismatch`.
   - Use `--ground-policy unconstrained` only for floating/flying/top-down subjects with no floor plane.

## 2. Frame-0 Master & M1/M2 Rig Craft

1. **Create & inspect the Frame-0 master:**
   - From reference art: `pixelsmith clean IMG -o sprites/hero.pgrid --brief brief.json --preview /tmp/view.png --preview-scale 8` (or `pixelsmith ref analyze` -> `pixelsmith ref convert`).
   - From text/grid: author `.pgrid` on the locked palette with `>= 3` tonal values and coherent `2x2` clusters on large parts (`>= 80px` interior) to stay clean against `low-detail-large-part` (`VR-007`).
   - Render and visually inspect `pixelsmith from-grid sprites/hero.pgrid -o /tmp/hero_1x.png --scale 1` and `--scale 8`, run `pixelsmith lint sprites/hero.pgrid`, and get user approval before animating.
2. **Author semantic M1/M2 layers (recommended for `--split-vfx` & clean combat polish):**
   - Define `anatomy.json` (`master.parts`) and `layers.json` (`master.segments`) with dedicated `ephemeral_vfx: true` overlay layers (`vfx_back`, `detail_overlay`, `vfx_front`) ordered around your body layers (`vfx_back < body < detail_overlay < vfx_front`).
   - Validate and lock Frame 0:
     ```
     pixelsmith anatomy check anatomy.json --strict
     pixelsmith layers check layers.json --strict
     pixelsmith layers preview layers.json -o /tmp/layers_preview --scale 4
     pixelsmith anatomy lock anatomy.json --layers layers.json
     ```

## 3. Patching Poses, In-Betweens & 4-Beat Punchy VFX

1. **Key poses first:**
   - Stage whole-body torso bounce, lean, and limb counterbalance (avoid frozen-torso single-limb moves). Keep feet planted at or above `ground_y` on every pose—never shift feet below `ground_y` during squash or lunge.
   - Prefer `rotate_part ... method rotsprite` / `rotate_segment ... method rotsprite` for sharp blades and diagonal armor plates (`references/patch-format.md`).
   - Verify key silhouettes early:
     ```
     pixelsmith anim build anims/attack/spec.json --keys-only
     pixelsmith choreo review-pack anims/attack/spec.json --keys-only
     ```
2. **Draft in-betweens & timing:**
   - Populate empty gaps with `pixelsmith anim draft anims/attack/spec.json --curve ease-in-out --arc-lift 2`, then refine by hand.
   - Adjust snappy combat pacing (`~1.6x–2x` hit-stop hold on the `events: ["hit"]` strike frame) via `pixelsmith anim retime anims/attack/spec.json --hold-extremes 1.6`.
3. **Layer 4-beat punchy 2D VFX (`references/vfx-impact-craft.md`, `VR-006`, `VR-008`):**
   - Beat 1 (Anticipation): micro-charge glint at the blade tip + rear-foot `vfx_dust ... style pushoff` clamped at `ground_y`.
   - Beat 2 (Contact / Hit-Stop): sweeping `vfx_smear_fan ... style serrated erode 0.20 hot_edge` + `vfx_impact_flash ... style white_pop` on `vfx_front` + `vfx_impact_flash ... style rim_flare` on `detail_overlay` + `vfx_shockwave` clamped at `ground_y`.
   - Beat 3 (Follow-Through): eroded decaying smear (`erode 0.55` -> `0.78`), velocity `vfx_sparks` (`size 2` -> `size 1`), and hand-placed freehand `at` pixel glint/ember clusters.
   - Beat 4 (Recovery): dissipating embers, then `vfx_clear` (or clean frames) so recovery returns to a crisp silhouette.
   - Remember: when editing an M2 patch after body commands, reset active part ownership with `own -` before switching to `detail_overlay`, `vfx_front`, or `vfx_back` (`references/patch-format.md`).

## 4. Beat-Strip Inspection, Build & Deliver Gate

1. **Inspect the combat beat-strip & rendered sheets:**
   ```
   pixelsmith anim beat-strip anims/attack/spec.json -o /tmp/attack_beat_strip.png --scale 3
   ```
   Visually inspect `/tmp/attack_beat_strip.png` (check the green `ground_y` line for `0px` downward penetration, silhouette progression, and VFX read), plus native `1x` frames, `*_contact.png`, and `*_diff.png`.
2. **Build full deliverable package & run the Definition-of-Done gate:**
   ```
   pixelsmith anim build anims/attack/spec.json --strict --normal-maps --aseprite --split-vfx --combat-events
   pixelsmith gate anims/attack/spec.json --profile deliver
   ```
   Confirm `T1=PASS`, `T2=PASS`, `0px` ground penetration, `0px` split-VFX composite diff, `0px` normal & body-normal parity, and `0px` `.aseprite` parity.

## 5. Runnable Golden Recipe & Honest Boundaries

- **Reference implementation:** Inspect and run `examples/golden_pure_2d_slash/` (`48x48`, `12f` Mode-1 swordsman slash with fixed `ground_y`, 4-beat eroded 2D VFX, freehand pixel sparks, passing `--strict` build and `gate --profile deliver`).
- **Honest limits:** CLI gates prove deterministic invariants (`ground_y`, palette, compositing, normal/Aseprite parity), not live 60Hz artistic feel. Tier-4 human playback sign-off remains `PENDING_HUMAN_REVIEW` until a human reviews the live `.gif`/HTML review pack; Aseprite GUI handoff is external.
