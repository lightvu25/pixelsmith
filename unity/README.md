# Pixelsmith Unity importer (experimental)

A tiny editor script. When a PNG has a sidecar `NAME.json` produced by `pixelsmith anim build`,
it sets pixel-art import settings and slices the sheet, one sprite per frame (`NAME_0`, `NAME_1`, ...).

Applied on import:
- Texture Type Sprite, Sprite Mode Multiple, Pixels Per Unit from the JSON
- Filter Mode Point, Compression None, Mip Maps off, Clamp
- Pivot bottom-center (or center), slicing from the frame rectangles

## Install

**Most reliable:** copy `Editor/PixelsmithPostprocessor.cs` into any `Editor/` folder of your project.

**Package Manager (experimental):** Window > Package Manager > + > Add package from git URL:
`https://github.com/lightvu25/pixelsmith.git?path=/unity`

## Status

Written without a Unity install and **not compiled or tested in CI**. It uses
`TextureImporter.spritesheet`, which newer Unity versions mark obsolete but still support.
If it does not compile or import correctly on your version, please open an issue with your Unity version.

To opt a texture out, delete its sidecar `.json`. Settings are re-applied each time the texture is imported.
