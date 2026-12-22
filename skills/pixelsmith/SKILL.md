---
name: pixelsmith
description: Engine-agnostic AI-powered pixel art and game-asset production skill for creating, cleaning, animating, repairing, validating, and exporting production-ready sprites, layered rigs, and editable Aseprite projects for any game engine. Use this whenever the user wants to create, fix, clean up, or animate pixel art, sprites, tilesets, UI, backgrounds, or VFX; turn an AI-generated image into clean pixel art; pick or manage color palettes; build smooth animations and sprite sheets; or export portable multi-layer packages and native `.aseprite` files. Never draw pixels through an Aseprite MCP; use Pixelsmith locally and hand off `.aseprite` only.
---

# pixelsmith

LLM agents are bad at placing pixels by coordinate and good at deciding what should change.
So scripts do the mechanical work, and you make the art decisions on a small text grid.

**Core rules**
1. **Aseprite MCP is handoff-only:** Even if an Aseprite MCP is connected, NEVER draw, paint, or edit frames pixel-by-pixel via Aseprite MCP. Build all sprites, rigs, animations, and scenes locally with Pixelsmith (`volumetric_2d` form by default) and export `.aseprite` via `--aseprite` / `scene build` for handoff only.
2. **Stage-0 Mode Choice (MANDATORY before character animation):** Always ask the user to choose **Mode 1 (`pure_2d`, Pure 2D Craft)** or **Mode 2 (`hybrid_3d_2d`, Hybrid 3D/2.5D Motion + 2D VFX & Detail Pass)** via `pixelsmith spec compile` or an upfront question before drafting character animations. Never silently pick a mode for animated characters (scenes/tilesets/UI/VFX stay `pure_2d`).
3. **Hard `ground_y` floor lock (`VR-008`):** Grounded characters (`ground_policy: "fixed_floor"`) enforce **`0px` downward penetration** (`max_y <= ground_y`) on non-VFX body layers + `detail_overlay`; upward jumps/runs are allowed. All fixed-floor clips in one character suite MUST share one `ground_y`.
4. Work on `.pgrid` text grids (`.` = transparent); pixels stay on-palette. Derive frames by **patching** (`references/patch-format.md`), never redrawing from scratch. Never invent colors or settings—they come from the user, `work_order.json`, `brief.json`, or `style.json`.
5. **Strict PASS reuse & no duplicate lints:** Reuse a PASS only if **zero relevant inputs, patches, specs, rigs, masks, config, or outputs changed**; any 1px or timing edit invalidates affected checks. `pixelsmith anim build` lints by default—use `anim lint` only while iterating.
6. **PNG review beats text grids:** Use `pixelsmith show GRID --region X,Y,W,H` for coordinates only—never as a PNG preview substitute. Inspect native `1x` & zoomed PNGs (`from-grid`, `clean --preview`, `anim beat-strip`, `*_contact.png`, `*_diff.png`, 5-panel `layers preview`) and rework flaws before showing the user.
7. **Load only needed references once:** Run `pixelsmith ref pick --task "TASK" --max 3` or scan `references/visual-index.md` (`1–3` refs); never load all images by default. Project constraints override references.
8. **Visual discipline, QA-1..QA-7 & scene motion (`references/visual-discipline.md`, `references/natural-motion-and-taxonomy.md`, `references/pixel-art-failure-modes.md`):** Lock `visual_plan.json` before detailed authoring; use `>= 3` tones + coherent `2x2` clusters on large parts (`VR-007`), `details[]` micro-animation, hierarchical vegetation + `0.5–1.5%` clouds/mist, and 4-tier hybrid QA (`PENDING_HUMAN_REVIEW` for human sign-off—never fake approvals).

## 0. Settings & Stage-0 Mode Router

Run `pixelsmith --version` once if CLI availability is unconfirmed (`pip install .` in this repo if missing).
- **From a natural-language prompt:** Run `pixelsmith spec compile PROMPT -o work_order.json` (never reads stdin; asks Mode 1 `pure_2d` vs. Mode 2 `hybrid_3d_2d`, splits bilingual multi-asset prompts characters-before-scenes, enforces `12+` frames for character animations and HD native scaling like `1920x1080 -> 480x270 @ 4x`, sets `aseprite_policy=handoff_only` when Aseprite is mentioned). Present batched questions once, then run `pixelsmith spec resolve work_order.json --answer KEY=VAL` (or `--accept-defaults`).
- **Direct brief setup:** `pixelsmith brief init`, `pixelsmith brief ask`, `pixelsmith brief set key=value ...`, `pixelsmith brief check`, `pixelsmith brief show` (`references/brief.md`). Palette defaults: `sweetie16`, `pico8`, `gameboy`, `extract:8` (`pixelsmith init <dir>` writes `style.json`).

## 1. Master sprite (Mode 1 or 2D-skin input)

- **From image:** `pixelsmith clean IMG -o sprites/name.pgrid --brief brief.json --preview /tmp/view.png --preview-scale 8` (avoid `--despeckle`; use `pixelsmith ref analyze` / `pixelsmith ref convert` for confidence-gated decomposition).
- **From text:** `pixelsmith brief prompt` (`references/reference-prompts.md`), generate, then `clean` (or author `.pgrid` directly).
- Inspect `pixelsmith from-grid GRID -o /tmp/view_1x.png --scale 1` and `--scale 8`, run `pixelsmith lint GRID`, and get user sign-off before animating.

## 2. Dual-Mode Animation

Character production cycles (`smooth`/`snappy`) default to **`12+` frames** (`16+` `attack_enemy`, `14+` `death`). Inspect pose/VFX schematics first (`pixelsmith ref pick --task "ACTION" --max 3`, `VR-001..VR-008`).

### Mode 1 — Pure 2D Craft (`references/mode-pure-2d.md`, `examples/golden_pure_2d_slash/`)
1. **Scaffold & keys:** `pixelsmith anim new NAME --brief brief.json --master sprites/name.pgrid --out anims/NAME --pipeline-mode pure_2d --ground-policy fixed_floor --with-contracts` (supports `--frames N`, `--ground-y GY`, `--style-file style.json`). Author whole-body key poses keeping `max_y <= ground_y`; inspect `pixelsmith anim build SPEC --keys-only` & `pixelsmith choreo review-pack SPEC --keys-only`.
2. **In-betweens & 4-beat VFX:** Populate gaps with `pixelsmith anim draft SPEC --curve ease-in-out --arc-lift 2`, use `rotate_part ... method rotsprite`, layer 4-beat punchy VFX (`vfx_smear_fan ... erode ... hot_edge`, `vfx_impact_flash`, `vfx_shockwave`, `vfx_sparks`, `vfx_dust`, `vfx_clear`; `references/vfx-impact-craft.md`), and validate contracts (`pixelsmith choreo init/check`, `pixelsmith motion init/check`).

### Mode 2 — Hybrid 3D/2.5D Motion + 2D VFX & Detail (`references/mode-hybrid-3d-2d.md`, `examples/golden_hybrid_combat/`)
1. **Detect backend & draft Pass 1:** Run `pixelsmith backend detect` (auto-detects optional Blender `>= 4.2`, with automatic pure-Python `python_25d` fallback). Route by input:
   - **Existing 2D master:** `pixelsmith rig draft rig.json --action ACTION --out anims/ACTION --skin-master MASTER.pgrid --part-map MAP.json --backend auto --normal-maps` (drives 2D master via `base: "f0"` `method rotsprite`).
   - **Text / procedural rig:** `pixelsmith rig init rig.json --archetype humanoid` + `attachments`/`style_3d` -> `pixelsmith rig check rig.json` -> `pixelsmith rig draft rig.json --action ACTION --out anims/ACTION --backend auto --normal-maps`.
   - **3D model (`.blend/.glb/.gltf/.fbx`):** `pixelsmith render3d ingest MODEL.glb -o anims/ACTION --size 64x64 --frames 12 --normal-maps`.
2. **2-Stage Body Lock & Pass-2 VFX:** Lock Pass-1 body layers with SHA-256 digests (`pixelsmith anim lock-body SPEC`) so Pass-2 edits never mutate body layers (`locked-body-layer-mutated`). Always reset ownership with `own -` before switching to `vfx_back`, `detail_overlay` (`rim_flare`), or `vfx_front` (`@weapon_tip` `vfx_trail`, `white_pop`, `@ground_y` `vfx_shockwave`, `vfx_sparks`, freehand clusters).

### Inspect & polish (both modes)
Run `pixelsmith anim beat-strip SPEC -o /tmp/beat_strip.png --scale 3` to inspect ground lock, anchors, and VFX read; build (`pixelsmith anim build SPEC`), repair from lint codes up to 3 rounds, and adjust pacing via `pixelsmith anim retime SPEC --hold-extremes 1.6`.

## 3. Deliver, Split-VFX & Gate

- **Native `1x`, normals, split-VFX & combat events:** Keep canonical exports at native `1x` (`--export-scale K` writes nearest-neighbor `export_{K}x/` sidecars). Pass `--normal-maps --aseprite --split-vfx --combat-events` on `pixelsmith anim build SPEC` (or `pixelsmith normal-map INPUT -o OUT_normal.png` for static sprites) to emit OpenGL `+Y` `_normal.png`, 3-sheet depth splits (`_vfx_back`, `_body` + `_body_normal.png`, `_vfx_front`), and `NAME_combat_events.json` (`references/unity-export.md`).
- **Hero-Frame-0 Showcases & Packages:** Assemble reels via `pixelsmith showcase TARGET -o OUT_DIR --verify` (`--normal-side-by-side` for diffuse + normal). Verify M1/M2 (`pixelsmith anatomy check --strict`, `pixelsmith layers check --strict`, `pixelsmith anatomy lock`, `pixelsmith layers check-manifest`), scenes (`pixelsmith plan check --strict`, `pixelsmith scene build --qa`, `pixelsmith scene review-pack`), and 3-form handoff (`pixelsmith package verify OUT`).
- **Definition-of-Done Gate:** Run `pixelsmith gate TARGET --profile deliver` (`--build`, `--report VALIDATION_REPORT.md`, `--require-human-acceptance`; otherwise Tier-4 stays `PENDING_HUMAN_REVIEW`).

## Slash Commands (`/ps-*` sibling skills)

| Command | Stage | Purpose |
|---|---|---|
| `/ps-prepare` | Plan | Compile work order, brief & visual plan (2 hard stops; no sprites). |
| `/ps-draft` | Pass 1 | Draft master sprite & Pass-1 motion preview for approval (no `lock-body`). |
| `/ps-build` | Complete | Run in-betweens, Pass-2 VFX, retiming, gate & showcase after approval. |
| `/ps-vfx` | VFX | Add/refine 2D VFX & rim-flare overlays without mutating locked body layers. |
| `/ps-comment` | Revise | Apply scoped user-feedback edits with snapshot diff & fresh validation. |
| `/ps-review` | Audit | 100% read-only QA audit (ground/body/normal/VFX parity, Tier-4 status). |
| `/ps-export` | Ship | Native `1x` exports, showcases, 3-form scene packages & delivery report. |

## Be honest about limits

Automated QA proves deterministic contracts (`ground_y`, body-lock SHA-256, palette, compositing, normal/Aseprite parity), not live 60Hz artistic feel—inspect native `1x`, zoomed PNGs, and `anim beat-strip`, and let the human approve live `.gif` playback. Unity C#/shader wiring and Aseprite GUI editing are external. Standalone strict artifacts outside a repo require `--workspace-root DIR`.

## Reference routing (load only what the task needs; read once per task)

| Task / trigger | Load reference |
|---|---|
| **Mode 1 (`pure_2d`) craft workflow & Golden Recipe** | `references/mode-pure-2d.md` |
| **Mode 2 (`hybrid_3d_2d`) Blender/2.5D + Body Lock + Pass-2 VFX** | `references/mode-hybrid-3d-2d.md` |
| **4-beat punchy 2D VFX, `own -` protocol & anti-sticker craft** | `references/vfx-impact-craft.md` |
| Brief setup (`brief.json`) or ask protocol | `references/brief.md` |
| Nine-domain `visual_plan.json`, coherence, lighting, attachments | `references/visual-planning.md` |
| Image generation prompts or fixing `clean` issues | `references/reference-prompts.md` |
| Static sprite / `.patch` commands, `@anchor`, `@ground_y`, `own -` | `references/patch-format.md` |
| Animation motion, timing, or resolving lint codes | `references/animation-principles.md` |
| Object motion taxonomy (vegetation, clouds, mechanical, fluid) & quality gates | `references/natural-motion-and-taxonomy.md` |
| Procedural secondary motion (`motion_plan.json`), springs, `pixelsmith motion check` | `references/motion-operators.md` |
| Multi-part `anatomy.json` / `layers.json`, locks, manifests, security | `references/anatomy-and-layers.md` |
| Readability, terrain detail balance, material grammar, grounding/occlusion | `references/visual-discipline.md` |
| Color integrity, material ramps, global multi-source lighting | `references/palette-and-shading.md` |
| Unified QA-1..QA-7 workflow, ground/body-lock failure modes, repair | `references/pixel-art-failure-modes.md` |
| Game-art references & pose/VFX schematics (`VR-001`..`VR-008`) | `references/visual-index.md` |
| Declarative multi-layer scenes (`scene.json`), masks, `pixelsmith scene build` | `references/scene-animation.md` |
| Multi-scale detail hierarchy, sub-layer `details[]`, micro-animation, promotion | `references/detail-and-micro-animation.md` |
| Engine-agnostic three-form output contract & `pixelsmith package verify` | `references/production-handoff.md` |
| Unity import (`--split-vfx`, `--combat-events`, normals, pivots) or Aseprite handoff | `references/unity-export.md` |
