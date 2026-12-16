---
name: pixelsmith
description: Engine-agnostic AI-powered pixel art and game-asset production skill for creating, cleaning, animating, repairing, validating, and exporting production-ready sprites, layered rigs, and editable Aseprite projects for any game engine. Use this whenever the user wants to create, fix, clean up, or animate pixel art, sprites, tilesets, UI, backgrounds, or VFX; turn an AI-generated image into clean pixel art; pick or manage color palettes; build smooth animations and sprite sheets; or export portable multi-layer packages and native `.aseprite` files. Never draw pixels through an Aseprite MCP; use Pixelsmith locally and hand off `.aseprite` only.
---

# pixelsmith

LLM agents are bad at placing pixels by coordinate and good at deciding what should change.
So scripts do the mechanical work, and you make the art decisions on a small text grid.

**Core rules**
1. **Aseprite MCP is handoff-only:** Even if an Aseprite MCP is connected, NEVER draw, paint, or edit frames pixel-by-pixel via Aseprite MCP. Build all sprites, rigs, animations, and scenes locally with Pixelsmith (`volumetric_2d` form by default) and export `.aseprite` via `--aseprite` / `scene build` for handoff only.
2. Work on `.pgrid` text grids (`.` = transparent); pixels stay on-palette. Derive frames by **patching** a base frame (`references/patch-format.md`), never redrawing from scratch.
3. Never invent colors or settings. They come from the user, `work_order.json`, `brief.json`, or `style.json`.
4. **Strict PASS reuse & invalidation:** Reuse a PASS only if **zero relevant inputs, patches, specs, rigs, masks, config, or outputs changed** since it; any 1px or timing edit invalidates affected checks.
5. **No duplicate unchanged lints:** `pixelsmith anim build` lints by default. Skip duplicate `pixelsmith anim lint` after an unchanged build; use `anim lint` only while iterating.
6. **Text-grid vs. full-resolution review:** Use `pixelsmith show GRID --region X,Y,W,H` for coordinates only—never as a PNG preview substitute. Inspect native `1x` and zoomed PNGs (`from-grid`, `clean --preview`, `*_contact.png`, `*_diff.png`, `frames/*.png`, 5-panel `layers preview`) and rework flaws before showing the user.
7. **Load only needed references once:** Read `references/visual-index.md` or run `pixelsmith ref pick --task "TASK" --max 3` for task-scoped schematics (`1–3` refs); do not reread unchanged refs or load all images by default. Project constraints override references.
8. **Visual readability, materials & detail (`references/visual-discipline.md`, `references/detail-and-micro-animation.md`):** Establish silhouette, form, and value grouping before texture; organize form-following clusters and distinct material grammars; design adaptive `Primary → Secondary → Tertiary → Micro` details via `details[]`, `oscillate`, `pivot_rotate`, `brightness_pulse`, `pixel_pulse`, `micro_motion`, and `promote_to_layer: true`.
9. **Global coherence & hybrid QA-1..QA-7 (`references/visual-planning.md`, `references/palette-and-shading.md`, `references/pixel-art-failure-modes.md`):** Lock `visual_plan.json` before detailed authoring. Hybrid QA: CLI **ENFORCE**, CLI **DETECT**, AI semantic **REVIEW**, and **Human** sign-off (`PENDING_HUMAN_REVIEW`, never fake approvals).
10. **Coherent scene motion & natural taxonomy (`references/scene-animation.md`, `references/natural-motion-and-taxonomy.md`):** Classify motion (`Articulated`, `Environmental Drift`, `Mechanical`, `Fluid`). Animate vegetation hierarchically (`trunk → branches → clusters → leaves → tips`) with `coverage_contract.backing_layers`; keep clouds/mist slow (`0.5–1.5%` width/6s loop), share `fields[]`, use `occlude_by_layers` / `cast_shadow` / `planar_reflection`, and review native `1x` via `pixelsmith scene review-pack`.

## 0. Settings: compile intent & ask, don't guess

Run `pixelsmith --version` once if CLI availability is unconfirmed (if missing, `pip install .` in this repo).
- **From a natural-language prompt:** Run `pixelsmith spec compile PROMPT -o work_order.json` (never reads stdin; splits bilingual multi-asset prompts characters-before-scenes, enforces `12+` frames for character animations and HD native scaling like `1920x1080 -> 480x270 @ 4x`, sets `aseprite_policy=handoff_only` if Aseprite is mentioned, and batches questions with defaults). Present open questions once, then run `pixelsmith spec resolve work_order.json --answer KEY=VAL` (or `--accept-defaults`) to materialize `brief.json` and `visual_plan.json` per deliverable.
- **Direct brief setup:** `pixelsmith brief init`, `pixelsmith brief ask` (batch questions to user), `pixelsmith brief set key=value ...`, `pixelsmith brief check`, `pixelsmith brief show` (`references/brief.md`). Palette defaults: `sweetie16`, `pico8`, `gameboy`, `extract:8` (`pixelsmith init <dir>` writes project `style.json`).

## 1. Master sprite

- **From image:** `pixelsmith clean IMG -o sprites/name.pgrid --brief brief.json --preview /tmp/view.png --preview-scale 8` (add `--size WxH` or `--no-remove-bg`; avoid `--despeckle`; use `pixelsmith ref analyze` / `pixelsmith ref convert` for confidence-gated decomposition).
- **From text:** `pixelsmith brief prompt` (`references/reference-prompts.md`), generate, then `clean` (or write `.pgrid` directly up to ~32px).
- Inspect `pixelsmith from-grid GRID -o /tmp/view_1x.png --scale 1` and `--scale 8`, run `pixelsmith lint GRID`, rework flaws, and get user sign-off on the master before animating.

## 2. Animation

Character production cycles (`smooth`/`snappy`) default to **`12+` frames** (`16+` for `attack_enemy`, `14+` for `death`; `sketch`/`limited` stay compact). Inspect pose schematics first via `pixelsmith ref pick --task "ACTION" --max 3` (`references/visual-index.md`, `references/animation-principles.md`).
1. **Scaffold & key-pose sketch:** `pixelsmith anim new NAME --brief brief.json --master sprites/name.pgrid --out anims/NAME --with-contracts` (supports `--frames N`, `--style-file style.json`). Author key poses with whole-body torso bounce + limb counterbalance (avoid frozen-torso/single-limb stiffness), then run `pixelsmith anim build SPEC --keys-only` and `pixelsmith choreo review-pack SPEC --keys-only` to verify key silhouettes at `1x`.
2. **Draft in-betweens, arcs & crunchy combat VFX:** Populate unfilled in-betweens via `pixelsmith anim draft SPEC --curve ease-in-out --arc-lift 2`, use contour-preserving `rotate_part ... method rotsprite` in `.patch`, stage high-to-low melee attacks with giant `vfx_smear_fan` (`style serrated`), `vfx_speed_lines`, `vfx_impact` (`style splash|slash_hit`), `vfx_dust` (`style pushoff`), 3-frame smear decay, `~2x` hit-stop holds, and `vfx_clear` on `ephemeral_vfx: true` layers (`VR-006`), and wire contracts (`pixelsmith choreo init`, `pixelsmith choreo check`, `pixelsmith motion init`, `pixelsmith motion check`).
3. **2.5D articulated rigs & 2D-skin mode (optional):** For complex crossing limbs, multi-angle yaw, UV-locked 2x2 micro-detail clusters + inter-part depth AO (`VR-007`), run `pixelsmith rig init rig.json --archetype humanoid` (`heavy_boss`, `quadruped`, `slime_blob`), verify non-clamping IK (`pixelsmith rig check rig.json`), and emit an editable 12+ frame M2 project (`pixelsmith rig draft rig.json --action attack --out anims/attack --normal-maps`, or pass `--skin-master MASTER.pgrid --part-map MAP.json` with `--mode rigid` or `--mode soft-mold` for zero cumulative melt).
4. **Hybrid Soft Mold (Mode M) & Pass-3 2D Polish (`references/mold-and-2d-polish.md`):** For `>=48px`, `>=10f` dynamic M2 characters & weapon swings, run `pixelsmith mold init SPEC --attach` -> author 3-segment Bézier spine, child squash & 3D prop yaw/Z-crossings -> `pixelsmith mold check SPEC --strict` -> `pixelsmith mold inspect SPEC -o guide/` (`*_mold_guide.png`, `mold_landmarks.json`), polish 4–6 key/breakdown/impact/overshoot frames via `FrameSpec.role` + Pass-3 Polish DSL inside `FrameSpec.override_patch` (use `pixelsmith mold bake SPEC -o baked/` for standalone patches), and enforce anti-stiffness gates via `pixelsmith gate SPEC --profile deliver` (stoic rigs opt out via `choreography.json` `part_roles["torso"] = "quiet"` or `"pinned_anchor"`).
5. **Build, inspect & repair:** `pixelsmith anim build SPEC` (inspect `*_contact.png`, `*_diff.png`, `frames/*.png`). Repair from lint codes/coordinates up to 3 rounds; adjust timing via `pixelsmith anim retime SPEC --hold-extremes 1.6` / `--curve` / `--fps`.

## 3. Deliver & Layered Export

- **Native `1x`, normal maps & scaled sidecars:** Keep Form A/B/C canonical at native `1x`; pass `--export-scale K` on `pixelsmith anim build` or `pixelsmith scene build` to emit nearest-neighbor `export_{K}x/` sidecars (e.g., `480x270 --export-scale 4` -> `1920x1080`). Pass `--normal-maps` on `pixelsmith anim build` (or run `pixelsmith normal-map INPUT -o OUT_normal.png`) to emit pixel-snapped OpenGL `+Y` tangent-space `_normal.png` frames, sheets, and Unity 2D URP `_NormalMap` metadata (`references/unity-export.md`).
- **Hero-Frame-0 Showcases:** Assemble multi-clip reels via `pixelsmith showcase TARGET -o OUT_DIR --verify` (add `--normal-side-by-side` for split diffuse + normal reels); never emit blank or text-only title cards on Frame 0.
- **Rigs, scenes & packages:** Verify M1/M2 (`pixelsmith anatomy check --strict`, `pixelsmith layers check --strict`, 5-panel `pixelsmith layers preview`, `pixelsmith anatomy lock`, `pixelsmith anim build SPEC --strict --require-lock --aseprite`, `pixelsmith layers check-manifest`), scenes (`pixelsmith plan check --strict`, `pixelsmith scene check`, `pixelsmith scene build --qa`, `pixelsmith scene review-pack`, `pixelsmith scene verify-acceptance`), and 3-form handoff (`pixelsmith package verify OUT`, `references/production-handoff.md`, `references/unity-export.md`).
- **Definition-of-Done Gate:** Run `pixelsmith gate TARGET --profile deliver` (`--build` builds missing `out/`, `--report VALIDATION_REPORT.md` writes summary, `--require-human-acceptance` enforces signed Tier-4 acceptance; otherwise Tier-4 stays `PENDING_HUMAN_REVIEW`).

## Be honest about limits

Automated QA proves consistency and structural contracts, not artistic appeal, live 60Hz `.gif` playback feel, interactive Aseprite GUI opening, or external Unity URP rendering—inspect native `1x` & zoomed PNGs and leave Tier-4 as `PENDING_HUMAN_REVIEW` until the user signs acceptance. Standalone strict artifacts outside a repo require `--workspace-root DIR`.

## Reference routing (load only what the task needs; read once per task)

| Task / trigger | Load reference |
|---|---|
| Brief setup (`brief.json`) or ask protocol | `references/brief.md` |
| Nine-domain `visual_plan.json`, coherence, lighting, attachments | `references/visual-planning.md` |
| Image generation prompts or fixing `clean` issues | `references/reference-prompts.md` |
| Static sprite / `.patch` commands, Pass-3 Polish DSL, or coordinate edits | `references/patch-format.md` |
| Animation motion, timing, `FrameSpec.role`, or resolving lint codes | `references/animation-principles.md` |
| Mode M Soft Mold (`mold.json`), Pass-3 2D Polish DSL, & `deliver` anti-stiffness gates | `references/mold-and-2d-polish.md` |
| Object motion taxonomy (vegetation, clouds, mechanical, fluid) & quality gates | `references/natural-motion-and-taxonomy.md` |
| Procedural secondary motion (`motion_plan.json`), springs, `pixelsmith motion check` | `references/motion-operators.md` |
| Multi-part `anatomy.json` / `layers.json`, locks, manifests, security | `references/anatomy-and-layers.md` |
| Readability, terrain detail balance, material grammar, grounding/occlusion | `references/visual-discipline.md` |
| Color integrity, material ramps, global multi-source lighting | `references/palette-and-shading.md` |
| Unified QA-1..QA-7 workflow, hybrid matrix, defect severities, repair | `references/pixel-art-failure-modes.md` |
| Game-art references & pose schematics (`VR-001`..`VR-007`) | `references/visual-index.md` |
| Declarative multi-layer scenes (`scene.json`), masks, Bayer dither, `pixelsmith scene build` | `references/scene-animation.md` |
| Multi-scale detail hierarchy, sub-layer `details[]`, micro-animation, promotion | `references/detail-and-micro-animation.md` |
| Engine-agnostic three-form output contract & `pixelsmith package verify` | `references/production-handoff.md` |
| Unity import (PPU, pivots, events) or Aseprite handoff | `references/unity-export.md` |
