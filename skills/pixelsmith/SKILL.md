---
name: pixelsmith
description: Make clean, palette-limited pixel art sprites and consistent pixel animations for Aseprite and Unity 2D. Use this whenever the user wants to create, fix, clean up, or animate a sprite or pixel art; turn an AI-generated image into real pixel art (too many colors, noisy or stray pixels, blurry edges); pick or limit a color palette; make new animation frames (idle, walk, run, attack, hurt, death, or any custom motion described in a prompt); build a sprite sheet; or prepare sprites for Unity. Use it even if the user only says "draw me a sprite", "animate this character", or "my AI sprite looks messy". Do not draw pixels one by one through an Aseprite MCP; use this skill instead.
---

# pixelsmith

LLM agents are bad at placing pixels by coordinate and good at deciding what should change.
So scripts do the mechanical work, and you make the art decisions on a small text grid.

**Rules that make this work**
1. Work on `.pgrid` text grids (one character per pixel, `.` = transparent). A pixel can never be off-palette.
2. Derive frames by **patching** a base frame. Never redraw a frame from scratch; that causes drift.
3. After every step, run a lint command and fix only what it flags.
4. Never invent colors. The palette comes from the user or `style.json`.

## 0. Check the tool and the style

Run `pixelsmith --version`. If missing, install from this repo (`pip install .` in the repo root).

Look for `style.json` in the project. If there is none, **ask the user** (offer suggestions, don't assume):
- **Palette / color limit.** Suggest 2-3 options, for example `sweetie16` (16 colors, versatile), `pico8` (16), `gameboy` (4), or "N colors extracted from your reference" (`pixelsmith palette extract ref.png -n 8`). Fewer colors read as cleaner pixel art; 8-16 suits most game sprites.
- **Sprite size** (16, 32, 64...) and **Unity pixels-per-unit** (usually equals the sprite size).
- **Light direction** (default top-left) and **outline style**.

Then run `pixelsmith init <dir> --palette <name|file|hex,hex> --size 32x32 --ppu 32`. Every sprite follows this file so the whole game stays consistent.

## 1. Master sprite

Pick the route that fits:
- **User gave an image** (AI-generated or otherwise): `pixelsmith clean IMG -o sprites/name.pgrid --style . --remove-bg [--size WxH | --scale N]`. `--remove-bg` clears a solid background (most AI images have one). With no `--size` it tries to detect the pixel grid; if that fails it says so, then pass `--size`. Avoid `--despeckle` by default: it also erases intentional 1px details such as pupils and glints.
- **User gave only a description and you can generate images:** make a reference first (prompt tips in `references/reference-prompts.md`), then `clean` it.
- **Small sprite (up to about 32px) and no image tool:** write the `.pgrid` directly, then check it.

Then verify:
1. `pixelsmith from-grid sprites/name.pgrid -o /tmp/view.png --scale 8` and look at it if you can view images.
2. `pixelsmith lint sprites/name.pgrid`. It lists isolated pixels with coordinates. Decide per pixel: keep intentional details (pupils, glints), and remove real noise with `set X,Y C`. Add `--ignore orphan-pixels` once reviewed.
3. Fix problems with a patch (`pixelsmith patch GRID FILE.patch -o GRID`). Use `pixelsmith show GRID --region X,Y,W,H` to read coordinates; it prints rulers.

Get the user's approval of the master before animating. Every frame inherits its flaws.

## 2. Animation from a prompt

1. Translate the prompt into a template: `pixelsmith anim templates` (idle, walk, run, attack, hurt, death, or `custom --frames N`).
2. `pixelsmith anim new NAME --template T --master sprites/name.pgrid --out anims/NAME`. This writes `spec.json` and one `fN.patch` stub per frame, each with that frame's intent in a comment.
3. Fill the patches **one frame at a time**. Each patch says only what changes versus its base. Use `references/patch-format.md` for the commands and `references/animation-principles.md` for what to move per frame.
4. `pixelsmith anim build anims/NAME/spec.json`. Look at `*_contact.png` (all frames) and `*_diff.png` (magenta = new pixels, cyan = removed) if you can view images, and read the lint lines.
5. Fix warnings by editing patches, then rebuild. Stop after 3 rounds and show the user what remains.

Keep these constraints in mind while patching:
- Small moves: most frames change 10-40% of the sprite. A `redraw-suspected` warning means you rebuilt the character.
- The lowest row (feet or base) stays fixed unless the animation is a jump (`"anchor": "none"` in the spec).
- Use `duration_ms` for holds; never repeat identical frames.
- The last frame must lead smoothly back to the first for loops.
- Mark gameplay moments with `"events": ["hit"]` in the spec; they are exported for Unity.

## 3. Deliver

`anim build` writes to `anims/NAME/out/`: `NAME.gif` (preview), `NAME.png` + `NAME.json` (sprite sheet with frame timings, tags, events), `frames/` (PNG and `.pgrid` per frame). Tell the user which files to use:
- **Aseprite:** open the `.gif` (frames and timings import), or import the sheet. If an Aseprite MCP is connected, use it only to open, save, or export; do not draw through it.
- **Unity:** copy `NAME.png` and `NAME.json` into the project; see `references/unity-export.md`.

## Be honest about limits

Lint proves *consistency* (palette, stray pixels, drift, sliding, flicker, loop seam), not that the art looks good. Say what you checked, show the preview, and let the user judge the result. If the reference is poor, say so rather than polishing a bad base.

## References (read only when needed)
- `references/patch-format.md`: every patch command with examples
- `references/animation-principles.md`: per-animation guidance and timings
- `references/reference-prompts.md`: getting a usable reference image
- `references/unity-export.md`: importing into Unity, pivots, events
