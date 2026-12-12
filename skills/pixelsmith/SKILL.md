---
name: pixelsmith
description: Engine-agnostic AI-powered pixel art and game-asset production skill for creating, cleaning, animating, repairing, validating, and exporting production-ready sprites, layered rigs, and editable Aseprite projects for any game engine. Use this whenever the user wants to create, fix, clean up, or animate pixel art, sprites, tilesets, UI, backgrounds, or VFX; turn an AI-generated image into clean pixel art; pick or manage color palettes; build smooth animations and sprite sheets; or export portable multi-layer packages and native `.aseprite` files. Do not draw pixels one by one through an Aseprite MCP; use this skill instead.
---

# pixelsmith

LLM agents are bad at placing pixels by coordinate and good at deciding what should change.
So scripts do the mechanical work, and you make the art decisions on a small text grid.

**Core rules**
1. Work on `.pgrid` text grids (one character per pixel, `.` = transparent); pixels stay on-palette. Derive frames by **patching** a base frame (`references/patch-format.md`), never redrawing from scratch.
2. Never invent colors or settings. They come from the user, `brief.json`, or `style.json`.
3. **Strict PASS reuse & invalidation:** Reuse a PASS only if **zero relevant inputs, patches, specs, rigs, masks, configuration, and generated outputs have changed** since it. Any relevant edit—including 1px pixel edits or timing changes—invalidates affected checks and requires rerunning them.
4. **No duplicate unchanged lints:** `pixelsmith anim build` runs animation lint by default. Do not run a duplicate `pixelsmith anim lint` after an unchanged successful build with equivalent inputs/options; use `anim lint` as a fast read-only check while iterating before rebuilding.
5. **Text-grid diagnosis vs. full-resolution visual review:** Use `pixelsmith show GRID --region X,Y,W,H` for bounded **text-grid/coordinate** inspection (prefer it over dumping large `.pgrid` files). It is **not** a cropped PNG preview and never replaces rendered full-resolution PNG review.
6. **Visually inspect, test, and rework before showing the user.** Review the master sprite at full resolution, every key pose at full resolution, all animation frames (never sample: inspect `*_contact.png`, `*_diff.png`, and individual `frames/*.png`), and the 5-panel `layers preview` for layered rigs. Verify silhouettes, proportions, and joint/attachment points stay consistent across rotation and motion (e.g., a hammer stays symmetric and never morphs into a hatchet). Rework flawed poses before publishing or asking for review.
7. **Load only needed references once:** Use the routing table below to load only the minimum references for the active task; do not reread unchanged references within the same task.
8. **Visual references (index-first, task-scoped):** For complete game-art decisions (sprites, game UI, backgrounds/environments, tilemaps/tilesets, color palettes, materials, pixel clusters/shading, silhouettes, animation, or VFX), identify the task first, read `references/visual-index.md` for task-to-category routing and category rules, select no more than 1–3 relevant references (never load all images or categories by default, or repeatedly inspect unchanged references during the same task), inspect bundled images directly (or consult `INSPIRATION ONLY` references when accessible without downloading, copying, or bundling them), and extract and apply only transferable principles without copying any artwork. Project constraints (canvas/tile dimensions, locked palette, PPU, camera/perspective, rendering rules such as no gradients/AA, layer architecture) always override external references, and references never replace full-resolution inspection or validation.
9. **Visual readability, materials & environments (`references/visual-discipline.md`):** Establish silhouette, form, and value grouping before surface texture; organize form-following pixel clusters with purposeful dithering and distinct material grammars; balance spatial detail by depth and terrain form; verify grounding, attachment, and occlusion before and after compositing; inspect at `--scale 1` and `--scale 8` in order: silhouette & structure → lighting & materials → clusters & 1px details.
10. **Adaptive multi-scale detail & micro-animation (`references/detail-and-micro-animation.md`):** Design meaningful detail across adaptive scales (`Primary → Secondary → Tertiary → Micro`) and assign explicit `static` / `dynamic` / `conditional` motion ownership without hardcoded object rules; animate sub-layer details via reusable CLI primitives (`details[]`, `oscillate`, `pivot_rotate`, `brightness_pulse`, `pixel_pulse`, `micro_motion`), promote only key hero parts to independent Form C layers (`promote_to_layer: true`), and inspect actual rendered frames, loops, and editability.
11. **Global visual coherence & hybrid QA-1..QA-7 (`references/visual-planning.md`, `references/palette-and-shading.md`, `references/pixel-art-failure-modes.md`):** Before authoring detailed components, establish the scene-wide visual contract (scale, perspective, depth/focal hierarchy, `motion.motion_hierarchy` quiet zones, material ownership, structured primary + ambient + secondary/emissive lighting, texture/contour rules) so every component fits the scene, not only in isolation. Validate with the hybrid model—CLI **ENFORCE** deterministic contracts, CLI **DETECT** suspicious defects with region/evidence, AI semantic **REVIEW** (color integrity, terrain balance, material/lighting coherence), and **Human** sign-off—across QA-1..QA-7; never auto-erase ambiguous pixels or equate passing CLI checks or palette membership with artistic quality.
12. **Coherent scene motion, natural motion taxonomy & lighting (`references/scene-animation.md`, `references/natural-motion-and-taxonomy.md`):** Classify every animated subject into the 4-category motion taxonomy (`Articulated`, `Environmental Drift`, `Mechanical`, `Fluid`) before picking operators. Animate vegetation hierarchically (`trunk → branches → clusters → petiole-pivoted leaves → curved distal tips`) with varied neighbor phases and explicit `coverage_contract.backing_layers`—never substitute horizontal pixel-row shifting or unanchored canopy sliding. Keep clouds and atmospheric mist slow, coherent, and seamless (`~0.5–1.5%` frame width per 6s loop, decoupled from vegetation wind and distinct from rising steam). Share spatial `fields[]` with material-specific spring profiles, avoid brute-force `.patch` dumps for continuous ambient effects, use DAG `occlude_by_layers` / `cast_shadow` / `planar_reflection`, and pass the mandatory animation quality checklist at native `1x` first via `pixelsmith scene review-pack`.

## 0. Settings: ask, don't guess

Run `pixelsmith --version` once per session if CLI availability is unconfirmed (if missing, `pip install .` in this repo). Then look for `brief.json`.

1. No brief yet: `pixelsmith brief init`.
2. `pixelsmith brief ask` lists every unset field with its options and default. **Put these to the user in one batch**, offering the defaults. Required: description, size, palette.
3. Record answers with `pixelsmith brief set key=value ...` (for example `size=32x32 palette=sweetie16 outline=selective style=smooth`), then `pixelsmith brief check`.
4. `pixelsmith brief show` prints effective settings (details: `references/brief.md`).

Palette advice to offer: `sweetie16` (16 colors, versatile), `pico8`, `gameboy` (4), or `extract:8` (from a reference). For a whole project, `pixelsmith init <dir> --palette ... --size ... --ppu ...` writes `style.json`; the brief fills unset values from it.

## 1. Master sprite

- **User gave an image:** `pixelsmith clean IMG -o sprites/name.pgrid --brief brief.json` (omit `IMG` if `init=PATH` is set in `brief.json`; add `--size WxH` if grid detection fails; pass `--no-remove-bg` to keep a background). Add `--preview PATH --preview-scale 8` (e.g., `pixelsmith clean ... --preview /tmp/view.png --preview-scale 8`) for a one-step full-resolution master PNG preview; you must still visually inspect the rendered PNG. Avoid `--despeckle`: it erases intentional 1px details such as pupils and glints.
- **Only a description, and you can generate images:** `pixelsmith brief prompt` composes the image prompt (`references/reference-prompts.md`); generate, then `clean`.
- **Small sprite (up to about 32px), no image tool:** write the `.pgrid` directly, then check it.

Verify: inspect the master PNG at both native resolution (`pixelsmith from-grid GRID -o /tmp/view_1x.png --scale 1`) and nearest-neighbor enlargement (`pixelsmith from-grid GRID -o /tmp/view.png --scale 8` if not already rendered via `clean --preview`) in order—silhouette & anatomical separation → lighting & materials → pixel clusters & 1px details (`references/visual-discipline.md`)—and run `pixelsmith lint GRID` (keep purposeful 1px details like pupils; remove real noise with `set X,Y C`, using bounded `pixelsmith show GRID --region X,Y,W,H` to read coordinates). Rework visual flaws before showing the user.

Get the user's approval of the master before animating. Every frame inherits its flaws.

## 2. Animation

The brief's `animation.style` decides how it is built: **sketch** (rough key poses, relaxed checks), **limited** (few frames, retro), **smooth** (in-betweens, eased timing; default), **snappy** (fast, long hit-stop, anticipation). Details, timings, and lint codes: `references/animation-principles.md`; object-specific motion taxonomy, vegetation articulation, cloud drift budgets, and animation quality gates: `references/natural-motion-and-taxonomy.md`.

1. `pixelsmith anim new NAME --brief brief.json --master sprites/name.pgrid --out anims/NAME` (add `--style-file style.json` to inherit project `ppu`). Writes `spec.json` and patch stubs (`f0, f1...` keys; `f1_1...` in-betweens).
2. **Sketch pass first.** Fill the *key* patches only, then `pixelsmith anim build anims/NAME/spec.json --keys-only`. Visually inspect `keys/*_contact.png` and every key pose at full resolution for consistent shape, volume, and attachment points; rework flawed poses before showing the user or writing in-betweens.
3. Fill the in-between patches (`references/patch-format.md`, `references/animation-principles.md`).
4. `pixelsmith anim build anims/NAME/spec.json` (runs animation lint by default; do not run a duplicate `anim lint` if nothing changed). Validate all frames: visually inspect `*_contact.png`, `*_diff.png` (magenta = new, cyan = removed), and individual `frames/*.png`, and read the lint lines. Verify every frame's anatomy and arc before delivering.
5. **Evidence-driven repair:** Diagnose each warning or defect from its lint code and coordinates, `*_diff.png`, or bounded `show --region` output; make a targeted patch or timing edit; rerun affected checks (use read-only `pixelsmith anim lint SPEC` while iterating before rebuilding if helpful) plus the required final `anim build` and full-resolution PNG review. Stop after at most 3 distinct rounds—or sooner if no new evidence exists—and show the user what remains.

Timing fixes are automatic: `pixelsmith anim retime SPEC --hold-extremes 1.6` holds reversals; `--curve ease-in-out --from fA --to fB` eases a segment; `--fps 12` sets a constant rate.

## 3. Deliver & Layered Export

- **Flat build:** `anim build` writes `anims/NAME/out/`: `NAME.gif` (preview), `NAME.png` + `NAME.json` (sprite sheet with timings, tags, events), `frames/`.
- **Anatomy & layered rigs (`references/anatomy-and-layers.md`):** Keep M1 semantic anatomy and M2 render-layer checks distinct—verify both `pixelsmith anatomy check anatomy.json --strict` (M1 parts, joints, 1px attachment/pin checks) and `pixelsmith layers check layers.json --strict` (M2 segments, underpainting contracts), visually review the 5-panel `pixelsmith layers preview layers.json`, lock static assets with `pixelsmith anatomy lock anatomy.json --layers layers.json`, then build with `pixelsmith anim build SPEC -o OUT --strict --require-lock` (use `--hide-layer ID` to inspect occluded layers and `pixelsmith layers check-manifest MANIFEST --workspace-root DIR` to verify standalone exports). Multi-layer builds emit `manifest.json` (`pixelsmith-layer-manifest/1`) and `layers/<layer_id>/frame_NNN.png` verified for exact `0px` RGBA equivalence against `frames/`.
- **Multi-layer scenes, review packs & unified QA (`references/scene-animation.md`, `references/pixel-art-failure-modes.md`):** Validate `visual_plan.json` (`pixelsmith plan check visual_plan.json --strict`), run static QA-1..QA-6 plus temporal QA-7 via `pixelsmith scene check scene.json --visual-plan visual_plan.json`, build verified Form A/B/C packages with `pixelsmith scene build scene.json -o OUT --visual-plan visual_plan.json --qa`, generate an interactive native-`1x` HTML review pack via `pixelsmith scene review-pack scene.json -o OUT/review_pack`, verify hash-bound owner sign-off via `pixelsmith scene verify-acceptance scene.json ACC.json`, and check cross-format parity via `pixelsmith package verify OUT`.
- **Handoff:** Build with `--aseprite` (on `anim build`) or `scene build` to emit a native editable multi-layer/multi-frame `NAME.aseprite` project alongside composite PNG/GIF/JSON sheets and Form B `layers/` + `manifest.json` (`references/production-handoff.md`; see `references/unity-export.md` for Unity import notes). If an Aseprite MCP is connected, use it only to open, save, or export; do not draw through it.

## Be honest about limits

Lint proves *consistency and structural invariants*, not artistic quality—always inspect the rendered full-resolution PNGs (`from-grid` / `clean --preview`, `*_contact.png`, `*_diff.png`, individual `frames/*.png`, and 5-panel `layers preview`) and rework flawed poses before showing the user. Let the user judge live `.gif` playback. External standalone strict artifacts require `--workspace-root DIR` (preserving workspace trust boundaries). If the reference is poor, say so rather than polishing a bad base.

## Reference routing (load only what the task needs; read once per task)

| Task / trigger | Load reference |
|---|---|
| Brief setup (`brief.json`) or ask protocol | `references/brief.md` |
| Nine-domain `visual_plan.json`, scene-wide coherence contract, multi-source lighting, attachments, or profiles | `references/visual-planning.md` |
| Image generation prompts or fixing `clean` issues | `references/reference-prompts.md` |
| Static sprite / `.patch` commands or coordinate edits | `references/patch-format.md` |
| Animation motion, timing, or resolving lint codes | `references/animation-principles.md` |
| Object motion taxonomy (vegetation articulation, cloud/mist drift speed, mechanical, fluid) & animation quality checklist | `references/natural-motion-and-taxonomy.md` |
| Procedural secondary motion (`motion_plan.json`), springs, wind fields, or `pixelsmith motion check anims/NAME/spec.json` | `references/motion-operators.md` |
| Multi-part `anatomy.json` / `layers.json`, locks, manifests, security | `references/anatomy-and-layers.md` |
| Readability, terrain detail balance, material/texture grammar, grounding/occlusion, or environment validation | `references/visual-discipline.md` |
| Color integrity (orphan colors, contamination, mismatches), material ramps, or global multi-source lighting | `references/palette-and-shading.md` |
| Unified QA-1..QA-7 workflow, hybrid enforcement matrix, defect severities/evidence, provenance, or repair | `references/pixel-art-failure-modes.md` |
| Complete game-art references & task routing (UI, Background, Tilemap, ColorPalette, Material Rendering, Pixel Clusters Shading, Silhouette, Animation, VFX) | `references/visual-index.md` |
| Declarative multi-layer scenes (`scene.json`), masks, Bayer dithering, fog/sunlight/particles, or `pixelsmith scene build` | `references/scene-animation.md` |
| Multi-scale detail hierarchy (`detail_hierarchy`), sub-layer `details[]`, micro-animation, backfill, or promotion | `references/detail-and-micro-animation.md` |
| Engine-agnostic three-form output contract (composite + component PNGs + `.aseprite`) and `pixelsmith package verify` | `references/production-handoff.md` |
| Unity import (PPU, pivots, events) or Aseprite handoff | `references/unity-export.md` |
