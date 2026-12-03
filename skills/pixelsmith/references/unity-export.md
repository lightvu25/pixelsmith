# Getting sprites into Unity

`pixelsmith anim build` writes `NAME.png` (a sprite sheet) and `NAME.json` (frame rectangles,
durations, tags, events, pixels-per-unit, pivot) next to each other.

## Quick path (no package)

1. Copy `NAME.png` and `NAME.json` into your Unity project's `Assets/`.
2. Select the PNG in the Inspector and set:
   - Texture Type: **Sprite (2D and UI)**; Sprite Mode: **Multiple**
   - Pixels Per Unit: the `ppu` from your `style.json` (the JSON stores it)
   - Filter Mode: **Point (no filter)**; Compression: **None**; Generate Mip Maps: **off**
3. Open the Sprite Editor and slice by **Grid By Cell Size** using `cellWidth` x `cellHeight` from the JSON.

## Automatic path (optional editor script)

`unity/` is a small Unity package. Install it through the Package Manager
(**Add package from git URL**, `https://github.com/lightvu25/pixelsmith.git?path=/unity`)
or copy `unity/Editor/PixelsmithPostprocessor.cs` into any `Editor/` folder.
When a PNG has a sidecar `NAME.json` made by pixelsmith, it applies the settings above and slices
the sheet. See `unity/README.md`; this script has not been compiled in CI, so report problems.

## Notes

- Pixel-perfect rendering needs Point filtering and a consistent PPU across all sprites.
- Pivot defaults to bottom-center, which suits characters standing on the ground.
- `events` in the JSON (e.g. `hit`, `land`) list the frame index where gameplay code or an
  Animation Event should fire.
- Do not scale sprites by non-integer amounts or they will shimmer.

## Aseprite

- Open `NAME.gif`: frames and durations import as an animation.
- Or open the files in `frames/` together; Aseprite offers to treat them as a sequence.
- If an Aseprite MCP is connected, use it to open, save, and export. Do not draw with it.
