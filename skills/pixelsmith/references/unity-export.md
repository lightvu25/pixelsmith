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
