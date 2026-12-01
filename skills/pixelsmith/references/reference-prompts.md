# Getting a usable reference image

Image models don't draw on a pixel grid. They produce thousands of colors, soft edges, and
off-grid "pixels". That's fine: `pixelsmith clean` repairs it, but a better reference means
fewer repairs. Treat the reference as a *composition and color guide*, not a final asset.

## Prompt ingredients

- "pixel art sprite of <subject>", one character or object only
- "side view" or "front view", full body, centered, with margin around it
- "flat colors, hard edges, no anti-aliasing, no gradients, no blur, no dithering"
- "limited palette of N colors" (use the user's N)
- "solid plain flat background" (a single flat color, not a scene, gradient, or checkerboard)
- "no text, no frame, no shadow on the ground, no extra characters"

Example: `pixel art sprite of a green slime, front view, full body, centered, flat colors, hard
edges, no anti-aliasing, no gradients, 5-color palette, solid plain white background`

## After generating

1. `pixelsmith palette extract ref.png -n <N>` and show the colors to the user, or use the
   project palette. Extraction is a heuristic; merge near-duplicates by hand.
2. `pixelsmith clean ref.png -o sprites/name.pgrid --palette <palette> --remove-bg`
3. Grid detection fails on most generated images. Then pass `--size WxH` (the sprite size from `style.json`).
4. Render at `--scale 8`, compare with the reference, and fix with patches.

## Common failures

| Symptom | Cause | Fix |
|---|---|---|
| "could not detect a pixel grid" | Image isn't on a grid | Pass `--size` |
| Background survives | Gradient, checkerboard, or noisy background | Regenerate on a flat color; raise `--bg-tol` |
| Details vanish when downscaled | Features thinner than one sprite pixel | Pick a larger `--size`, or redraw the detail with `set`/`at` |
| Muddy colors | Palette too large or auto-extracted | Use a preset or a hand-picked palette |
| Wobbly outline or stray pixels | Model drew a soft outline | `lint` lists stray pixels; fix each with `set`. (`--despeckle` is a blunt tool: it also erases pupils and glints.) |

If the reference is poor, regenerate it. Cleaning can't add design that isn't there.
