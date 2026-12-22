# Mode 2: Hybrid 3D/2.5D Motion + 2D VFX & Detail Pass (`hybrid_3d_2d`)

Use **Mode 2 (`hybrid_3d_2d`)** when a character needs complex crossing limbs, dynamic 3D torso yaw/foreshortening, fast multi-clip motion consistency, or 3D-derived tangent-space normal maps—paired with hand-crafted, punchy 2D pixel VFX and silhouette-hugging `detail_overlay` polish on top of a SHA-256 locked body.

> **Stage-0 choice:** Always confirm **Mode 2 (`hybrid_3d_2d`)** vs. **Mode 1 (`pure_2d`)** with the user upfront via `pixelsmith spec compile PROMPT -o work_order.json` or an explicit prompt question before drafting.

## 1. Detect Available Motion Backend

Run `pixelsmith backend detect` once per workspace to check whether headless Blender (`>= 4.2`, verified on Blender `5.3.1`) is installed:

```
pixelsmith backend detect --json
```

- When Blender `>= 4.2` is present, `--backend auto` selects `blender` automatically for true orthographic 3D Diffuse + View-Space Normal + Part-ID rendering.
- When Blender is absent (or older than `4.2`), `--backend auto` falls back seamlessly to Pixelsmith's deterministic pure-Python `python_25d` renderer—zero hard Blender dependency.

## 2. Pass 1 — Input Routing (Choose One Path)

All three Pass-1 paths emit an editable M2 animation project with `ground_policy: "fixed_floor"`, explicit `ground_y`, `anchors.json` (`pixelsmith-anchors/1`), `normals/normal_cache.json` (`body_sha256` Pass-1 normal preservation), and `0px` downward ground penetration:

| User input | Pass-1 command | How it works |
|---|---|---|
| **Existing 2D master sprite** | `pixelsmith rig draft rig.json --action attack --out anims/attack --skin-master master.pgrid --part-map map.json --backend auto --normal-maps` | Drives the hand-crafted 2D master via `base: "f0"` `method rotsprite` patches (zero cumulative pixel melt) and extracts `anchors.json`. |
| **Text prompt / procedural rig** | `pixelsmith rig init rig.json --archetype humanoid --size 64x64`<br>`pixelsmith rig check rig.json`<br>`pixelsmith rig draft rig.json --action attack --out anims/attack --frames 14 --backend auto --normal-maps` | Unified `pixelsmith-rig25d/1` rig with `attachments` (`blade`, `staff`, `shield`, `cape`, `horn`, `pauldron`) and `style_3d` (`outline`, `cel_bands`, `surface_detail`, `joint_shading`). Runs on Blender `>= 4.2` or falls back to `python_25d`. |
| **User-supplied 3D model** | `pixelsmith render3d ingest MODEL.glb -o anims/attack --size 64x64 --frames 12 --normal-maps --joint-shading seamless` | Headless Blender 3-pass orthographic ingest for `.blend`, `.glb`, `.gltf`, or `.fbx` into 4 clean un-holed layers (`vfx_back`, `body`, `detail_overlay`, `vfx_front`) + `anchors.json` + exact 3D normals (`--joint-shading seamless|articulated`, default `seamless`). |

### Seamless Joint Shading (`joint_shading`, default `"seamless"`)

Organic characters and imported `.blend`/`.glb`/`.gltf`/`.fbx` meshes default to `joint_shading: "seamless"` across every character archetype (`humanoid`, `heavy_boss`, `quadruped`, `slime_blob`) and `render3d ingest`. Set `"articulated"` explicitly only for mechanical/robotic joints (`rig25d.style_3d.joint_shading`, `rig25d.surface_detail.joint_shading`—setting both to conflicting values fails validation—or `--joint-shading articulated` on `pixelsmith render3d ingest`).

What `"seamless"` does across all three Pass-1 engines:
- **`python_25d` (`rig25d.py`):** Renders 2-bone limbs with C¹ 2D-SDF polynomial smooth-min fusion (`nz >= 0.25` rim floor), disables internal `rim_out` and transverse crease bands in favor of longitudinal `u_chain` form detail, honors explicit `style_3d.cel_bands` and `cel_only`/`surface_detail=False` (`flat_cel`), skips same-plane `limbs_front <-> torso_core` socket AO (while preserving `limbs_back` AO), and runs a 1px torso-to-near-limb normal join **before** rasterizing attachments.
- **Blender `draft_rig` (`render_pixel_rig.py`):** Builds fixed-topology 11-ring UV-mapped welded smooth limb tubes with outward right-handed winding (`segs=12`), smooth organic torso/head meshes (keeping attachments crisp/flat), non-swimming cylindrical-UV (limbs) / Object-space (torso/head) clamped anisotropic 3D noise cel shading (directional-light-dominant with lit-side-only rim, zero `TexBrick`/joint rings), honors explicit vs. omitted `cel_bands`, and resets `matrix_world` before 3-pass floor `lift`.
- **Blender `render3d ingest` (`render_pixel_rig.py`) + Bridge (`blender_bridge.py`):** Deduplicates shared `Mesh` datablocks, removes `"custom_normal"` attributes, safely welds split flat faces (`bmesh.ops.remove_doubles(dist=1e-5)` when `shape_keys is None`), applies `< 55°` edge smoothing, and runs pre-outline/pre-hole-fill normal-only continuity filtering strictly gated by `dot(N_a, N_b) >= cos(55°)` and CIE Lab proximity (`hypot(Δa*, Δb*) <= 16.0`, `|ΔL*| <= 24.0` same part / `18.0` cross part—no unconditional `same Part-ID` bypass).

### Custom AI-Agent Blender Scripting Rules (DO / DON'T)

- **DO** build organic limbs as welded continuous smooth-shaded tubes (`poly.use_smooth = True`), drive cel shading from smooth normals in unified character space, and clear `custom_normal` + weld split vertices before `< 55°` smoothing on `.glb` imports.
- **DON'T** stack separate flat-shaded frustums + loose joint sphere caps + local `TexBrick` / `LayerWeight` Fresnel cuffs around knees, elbows, or shoulders.
- **DO** preserve depth and material separation between near vs. far limbs and distinct materials or attachments (bone spikes, weapons, shields).

Inspect the Pass-1 body motion first with `pixelsmith anim beat-strip anims/attack/spec.json -o /tmp/pass1_beat_strip.png --scale 3` to verify silhouette, timing, and `0px` floor penetration before locking.

## 3. Lock the Pass-1 Body (`anim lock-body`)

Once Pass-1 body silhouettes look clean, freeze every non-VFX body layer with per-(frame, layer) SHA-256 digests:

```
pixelsmith anim lock-body anims/attack/spec.json
```

What `anim lock-body` guarantees:
- Computes SHA-256 digests for all Pass-1 body layers across every frame and writes `spec.json["body_lock"]`.
- Ensures all three Pass-2 overlay layers (`vfx_back`, `detail_overlay`, `vfx_front`) exist with collision-free `z` values (`vfx_back < body < detail_overlay < vfx_front`) and distinct `ephemeral_vfx: true` anatomy parts + segments.
- Synchronizes sibling `visual_plan.json["planes"]["depth_order"]`, `motion_plan.json["part_compliance"]`, and Policy B `anatomy.lock.json` automatically.
- Enforces Tier-1 invariant **`locked-body-layer-mutated`**: any accidental Pass-2 pixel mutation on a locked body layer fails build/QA immediately.
- To intentionally re-author Pass-1 body poses later, unlock explicitly with `pixelsmith anim lock-body anims/attack/spec.json --unlock`, re-draft/edit, then lock again.

## 4. Pass 2 — Mandatory `own -` Overlay Protocol & Anchor-Tracked VFX

> **Binding Condition C2d (`own -` protocol):** Pass-1 patches emitted by `rig draft` or `render3d ingest` end with `active_own` still bound to the last body part (e.g., `weapon` or `arm_r`). Switching layers without clearing ownership first triggers **`part-not-on-layer`**. **ALWAYS** emit `own -` before switching to `vfx_back`, `detail_overlay`, or `vfx_front`—and before appending Pass-2 VFX directives!

```
# --- Pass-2 VFX & Detail Overlay (append after Pass-1 commands) ---
own -
layer vfx_back
own vfx_back
vfx_dust @foot_r,@ground_y r 5 dir left style pushoff colors 13,14 layer vfx_back

own -
layer detail_overlay
own detail_overlay
vfx_impact_flash @weapon_tip r 14 style rim_flare colors 12,11 layer detail_overlay

own -
layer vfx_front
own vfx_front
vfx_trail @weapon_tip frames 3 width 6 colors 12,11,10 erode 0.25 hot_edge layer vfx_front
vfx_impact_flash @weapon_tip r 8 style white_pop colors 12,11,3 layer vfx_front
vfx_shockwave @foot_r,@ground_y rx 12 ry 3 debris 5 colors 12,11 layer vfx_front
vfx_sparks @weapon_tip dir 15 spread 45 count 7 size 2 len 12 colors 12,11,4 layer vfx_front
```

Key Pass-2 rules:
- **Anchor tokens (`anchors.json`):** Use `@weapon_tip`, `@weapon_tip+2,-1`, `@foot_r`, `@foot_r,@ground_y`, `@torso_center`, and `@ground_y` so VFX track the exact 3D/2.5D motion path across frames (`vfx_trail` follows sequential frame order `f4 -> f5 -> f6`, never collapsing to `base: "f0"`).
- **Normal-map preservation:** Pixelsmith reconciles Pass-1 `normals/normal_cache.json` via `body_sha256`—untouched locked body pixels keep their exact 3D/analytic Pass-1 normals, `detail_overlay` pixels (like `rim_flare`) use 2D EDT + luminance-relief normal synthesis (`synthesize_normal_map_2d`) onto the body normal sheet, and `vfx_back` / `vfx_front` pixels encode flat `(128, 128, 255, 255)`.
- **Ground-lock on `detail_overlay`:** `detail_overlay` counts toward the `ground_y` floor mask—never paint `detail_overlay` pixels below `ground_y`! `vfx_dust` and `vfx_shockwave` clamp to `y <= ground_y` automatically unless `--allow-below-ground` is passed.
- Pair procedural primitives with hand-placed freehand pixel clusters (`at` / `set` after `own -` + `layer vfx_front` + `own vfx_front`) following `references/vfx-impact-craft.md` and `VR-008`.

## 5. Beat-Strip Inspection, Split-VFX Build & Deliver Gate

1. **Visual check via combat beat-strip:**
   ```
   pixelsmith anim beat-strip anims/attack/spec.json -o /tmp/hybrid_beat_strip.png --scale 3
   ```
   Inspect `/tmp/hybrid_beat_strip.png` to confirm crisp body poses, exact anchor alignment, punchy non-sticker VFX, and `0px` red penetration alerts below the green `ground_y` line.
2. **Build 3-sheet split-VFX + normal maps + combat events + `.aseprite`:**
   ```
   pixelsmith anim build anims/attack/spec.json --normal-maps --aseprite --split-vfx --combat-events
   pixelsmith gate anims/attack/spec.json --profile deliver
   ```
   Verifies `T1=PASS`, `T2=PASS`, `0` `locked-body-layer-mutated`, `0px` ground penetration, `0px` split-VFX composite diff (`_vfx_back` + `_body` + `_vfx_front` == canonical sheet), `0px` `_normal.png` & `_body_normal.png` parity, `0px` `.aseprite` diff, and valid `<name>_combat_events.json` (`references/unity-export.md`).

## 6. Runnable Golden Recipe & Honest Boundaries

- **Reference implementation:** Inspect and run `examples/golden_hybrid_combat/` (`64x64`, `14f` unified `rig.json` with `blade` attachment & `style_3d`, plus committed SHA-256 locked Pass-1/Pass-2 clip in `anims/attack/`).
- **Honest limits:** Headless Blender (`>= 4.2`) is optional; without it, `rig draft --backend auto` uses `python_25d` while `render3d ingest` requires Blender. Live 60Hz gameplay feel requires human review (`PENDING_HUMAN_REVIEW`); Unity URP shader/C# runtime hooks and Aseprite GUI editing are external to Pixelsmith.
