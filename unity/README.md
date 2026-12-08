# Pixelsmith Unity Importer (`com.pixelsmith.unity`)

Unity Editor importer package supporting both **flat sprite sheets** (`NAME.png` + `NAME.json`) and **M2 layered animation bundles** (`manifest.json` `pixelsmith-layer-manifest/1` + `frames/` + `layers/<layer_id>/`).

## Capabilities

- **Flat Sprite Sheet Importer (`Editor/PixelsmithPostprocessor.cs`):**
  - Configures `TextureImporterType.Sprite`, `SpriteImportMode.Multiple`, exact `spritePixelsPerUnit` (`ppu`), `FilterMode.Point`, `TextureImporterCompression.Uncompressed`, `mipmapEnabled = false`, `TextureWrapMode.Clamp`.
  - Slices sprite rects via modern `ISpriteEditorDataProvider` (`com.unity.2d.sprite`, zero obsolete `TextureImporter.spritesheet` calls) and preserves deterministic sub-asset Sprite GUIDs via `ISpriteNameFileIdDataProvider` (`{name}_0`, `{name}_1`, ...) across re-imports.
- **Layered Manifest Importer (`Editor/PixelsmithLayeredImporter.cs`):**
  - Strictly validates `manifest.json` (`pixelsmith-layer-manifest/1`), ascending `z` order, `opacity == 255`, and referenced PNG dimensions. Fails loudly via `Debug.LogError("[Pixelsmith] ...")` on any contract violation.
  - Automatically applies `Point`, `Uncompressed`, exact `ppu`, and `pivot_norm_unity` to every PNG inside `frames/` and `layers/<layer_id>/`.
- **AnimationClip & Layered Prefab Builder (`Editor/PixelsmithClipBuilder.cs`):**
  - Right-click any `manifest.json` → **Assets → Pixelsmith → Build Layered Clips & Prefab from manifest.json**.
  - Generates `{name}.anim` (flattened), `{name}_layered.anim` (per-layer child bindings), and `{name}_layered.prefab` (ascending `z` → Unity `SortingOrder`), expanding `pingpong` keyframes and attaching exact `AnimationEvent` callbacks (`swing`, `hit`, `land`).

## Requirements

- Unity `2022.3 LTS` or Unity `6` (`6000.x`)
- `com.unity.2d.sprite` (`1.0.0`)

## Verification Status

- **Local Unity Verification:** Verified locally on **Windows 11**, **2026-12-08**, **Unity 6000.3.28f1** (`-batchmode -nographics -runTests -testPlatform EditMode`) against exported `sword_slash` (3 layers) and `claw_strike_vslice` (5 layers) bundles:
  - **0 C# compiler errors, 0 C# compiler warnings** in `Pixelsmith.Editor` and `Pixelsmith.Editor.Tests`.
  - **4/4 EditMode tests passed** (`Test_FlatSheetImport_ISpriteEditorDataProvider_AndGuidStability`, `Test_LayeredManifestImport_SwordSlash_And_ClawStrike`, `Test_MalformedManifest_FailsLoudly`, `Test_PingPongPlaybackExpansion`).
- **Cloud CI Status:** Python-side contract tests (`tests/test_unity_contract.py`) run in CI; Unity Editor C# compilation and EditMode tests are **not compiled or tested in CI** (no Unity runner configured in GitHub Actions).
