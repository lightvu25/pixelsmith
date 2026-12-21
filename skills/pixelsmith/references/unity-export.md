# Getting sprites into Unity

`pixelsmith anim build` writes `NAME.png` (a sprite sheet) and `NAME.json` (frame rectangles,
durations, tags, events, pixels-per-unit, pivot) next to each other.

## Importing into Unity

1. Copy `NAME.png` and `NAME.json` into your Unity project's `Assets/`.
2. Select the PNG in the Inspector and set:
   - Texture Type: **Sprite (2D and UI)**; Sprite Mode: **Multiple**
   - Pixels Per Unit: the `ppu` from your `style.json` (the JSON stores it)
   - Filter Mode: **Point (no filter)**; Compression: **None**; Generate Mip Maps: **off**
3. Open the Sprite Editor and slice by **Grid By Cell Size** using `cellWidth` x `cellHeight` from the JSON.

## Notes

- Pixel-perfect rendering needs Point filtering and a consistent PPU across all sprites.
- Pivot defaults to bottom-center, which suits characters standing on the ground.
- `events` in the JSON (e.g. `hit`, `land`) list the frame index where gameplay code or an
  Animation Event should fire.
- Do not scale sprites by non-integer amounts or they will shimmer.

## Aseprite

- Preferred: open the native editable `NAME.aseprite` project emitted by `pixelsmith scene build` or `pixelsmith anim build --aseprite` (preserving exact Form C layers, blend modes, opacities, and frame durations; verified by `pixelsmith package verify`).
- Fallback: open `NAME.gif` or load `frames/` as a sequence if working from flat legacy exports.
- If an Aseprite MCP is connected, use it to open, save, and export. Do not draw with it.

## Tangent-Space Normal Maps (Unity 2D URP Dynamic Lighting)

Pass `--normal-maps` to `pixelsmith anim build` (or set `"normal_maps": true` in `spec.json` / `brief.json`) to emit pixel-snapped tangent-space normal maps alongside diffuse outputs:

- **Files written:** `out/<name>_normal.png` (packed sheet matching diffuse grid), `out/frames/<name>_NN_normal.png` (per-frame normals with exact 0px alpha parity), and scaled copies under `out/export_{K}x/` when `--export-scale K` is active.
- **Convention:** Defaults to OpenGL (`+Y` up, RGB `(128, 128, 255)` flat facing viewer) for Unity 2D URP & Godot; pass `--normal-y-convention directx` for `-Y` down engines. Ephemeral VFX pixels always encode flat `(128, 128, 255, 255)`.
- **Unity 2D URP setup:**
  1. Import `NAME.png` and `NAME_normal.png` with **Point (no filter)**, **Compression: None**, **Generate Mip Maps: off** (and **sRGB: off** on `NAME_normal.png`, Texture Type: **Default** or **Normal Map** per your 2D Sprite shader).
  2. Open **Sprite Editor -> Secondary Textures** on `NAME.png`, add Secondary Texture named **`_NormalMap`** (recorded in `NAME.json` under `meta.pixelsmith.unitySecondaryTexture`), and assign `NAME_normal.png`.
  3. Assign a **`Sprite-Lit-Default`** material and place a **2D Light (Point / Freeform / Global)** in the scene.
- **Standalone static sprites:** Run `pixelsmith normal-map sprite.pgrid -o sprite_normal.png [--anatomy anatomy.json --layers layers.json]`.

## Multi-Clip Showcase Reels

Build verified hero-Frame-0 presentation reels (optionally showing diffuse and normal maps side by side) with:

```
pixelsmith showcase anims/ -o exports --name character_showcase --normal-side-by-side --verify
```

`--verify` confirms Frame 0 displays the hero sprite inside the HUD-free viewport band rather than a blank or text-only title card.

## 3-Sheet `--split-vfx` Export & `--combat-events` Metadata

Pass `--split-vfx --combat-events --normal-maps` to `pixelsmith anim build SPEC` on M2 multi-layer specs to separate unlit emissive VFX from dynamically lit body normals:

```
pixelsmith anim build anims/attack/spec.json --normal-maps --aseprite --split-vfx --combat-events
```

### Depth-split sheets (`--split-vfx`)
- **`NAME_vfx_back.png` (SortingOrder `-1`):** Rear aura, back-swing trails, and push-off dust behind the character. Assign an **Unlit / Emissive** sprite material (optional Bloom in URP).
- **`NAME_body.png` (SortingOrder `0`) + `NAME_body_normal.png`:** Character body layers composited with `detail_overlay` (`rim_flare`), paired with a body-only tangent-space normal sheet (`0px` alpha parity against `NAME_body.png`, preserving Pass-1 3D normals under Pass-2 edits). Assign `Sprite-Lit-Default` with `_NormalMap` set to `NAME_body_normal.png`.
- **`NAME_vfx_front.png` (SortingOrder `+1`):** Leading slash crescents, `white_pop`, shockwaves, and sparks in front of the character. Assign an **Unlit / Emissive** sprite material.
- **Compositing invariant:** Alpha-compositing `NAME_vfx_back.png -> NAME_body.png -> NAME_vfx_front.png` matches the canonical `NAME.png` sheet with **`0px` diff** (enforced by `pixelsmith layers check-manifest` and `pixelsmith gate --profile deliver`).

### Combat events & floor-aligned pivot (`--combat-events`)
- Writes `NAME_combat_events.json` (`schema: "pixelsmith-combat-events/1"`) containing `ground_y`, `ground_offset_from_bottom_px`, `ground_pivot_norm_unity`, `hit_frames`, `vfx_layers` (`vfx_back` / `detail_overlay` / `vfx_front`), and per-frame `hitstop_ms`, `impact_xy`, `recoil_px`, and `screen_shake`.
- **Pivot compatibility:** `manifest.json["pivot_norm_unity"]` remains `[0.5, 0.0]` for backward compatibility with existing importers; read `NAME_combat_events.json["ground_pivot_norm_unity"]` (`[0.5, (H - (ground_y + 1)) / H]`) to align the Unity Sprite Pivot directly to the character's fixed floor plane (`ground_y`).
- **External engine boundary:** Unity C# Animation Event scripts, `SpriteRenderer` child sorting setup, and URP shader graphs are engine-side reference steps outside Pixelsmith's CLI runtime.
