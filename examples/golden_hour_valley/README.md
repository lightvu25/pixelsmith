# Golden Hour — Sunset Over the Forgotten Valley (`pixelsmith-scene/1`)

Large-scale **640×360 native** (16:9, **64 PPU** target — `10 × 5.625` world units), **24-frame**, **8 FPS** (3.000 s seamless cyclic loop) pixel-art coastal sunset environment built using Pixelsmith's declarative scene engine (`pixelsmith-scene/1`), patch-derived `.pgrid` animation specs (`spec.json` + `.patch`), layer-anchored ordered Bayer dithering, and verified `OD-F` three-form output pipeline.

## Specifications

| Property | Value |
|---|---|
| Native Canvas | `640 × 360` px (16:9, true native artwork — not upscaled) |
| Target PPU | `64` pixels per Unity world unit (recorded in `style.json`, `brief.json`, and `anims/*/spec.json`) |
| Palette | 42 deliberate golden-hour sunset & cool-shadow colors (`style.json` / `scene.json`) |
| Animation | 24 frames @ 125 ms/frame (8 FPS, 3.000 s seamless cyclic loop) |
| Camera | Static landscape |
| Layers | 13 independently editable layers (`5` static + `8` animated) |
| Output Contract | Verified `OD-F` three-form package (`out/`): Form A composite, Form B independent transparent layers + `manifest.json`, Form C editable `.aseprite` |

## Layer Decomposition (`z = 0..12`)

| `z` | Layer ID | Kind | Blend / Opacity | Role & Animation |
|---:|---|---|---|---|
| 0 | `sky_gradient` | `pgrid` (static) | `normal` / 255 | Stepped twilight-violet to golden-peach sunset sky with narrow 2×2 Bayer transitions and warm solar glow |
| 1 | `sun_and_clouds` | `sprite` (`spec.json`) | `normal` / 255 | Setting sun disc & breathing corona, sculpted golden-rimmed cumulus banks, drifting cirrus wisps, 4 soaring distant seabirds |
| 2 | `distant_mountains` | `pgrid` (static) | `normal` / 255 | Two-tier atmospheric coastal mountain ranges with faceted diagonal sun-lit ridges and cool lavender-purple shadows |
| 3 | `valley_horizon_mist` | `fog` + `dither` + `mask` | `screen` / 68 | Layer-anchored Bayer-dithered warm horizon sea mist (`wisp_scale=8`, `wrap_drift dx=80` → 0.0% shimmer, 0 seam) |
| 4 | `far_coastline` | `sprite` (`spec.json`) | `normal` / 255 | Left headland with hilltop lighthouse (gentle 24f rotating warm beacon) & keeper's cottage + far right coastline & hamlet silhouettes |
| 5 | `water_base` | `pgrid` (static) | `normal` / 255 | Deep twilight sea/bay water with strictly horizontal perspective wave clusters and contoured headland shadow |
| 6 | `water_reflections` | `sprite` (`spec.json`) | `screen` / 225 | Broad golden sun-reflection path, sparse sunset cloud water glints, and lighthouse shimmer animated with dual-rhythm horizontal wave ripples |
| 7 | `village_background` | `pgrid` (static) | `normal` / 255 | Rolling coastal valley hillsides, left hillside cottage, stone terrace walls, wooden fishing jetty & moored rowboat |
| 8 | `village_foreground` | `sprite` (`spec.json`) | `normal` / 255 | Large 64-PPU stone & half-timber village houses (Grand Inn, Waterfront Cottage, Bell-Tower Hall), long cast shadows, subtle warm window variation & curling chimney hearth smoke |
| 9 | `trees_and_vegetation` | `sprite` (`spec.json`) | `normal` / 255 | Sculpted scalloped-foliage village oaks, cypresses, hedgerows, and left/right foreground framing trees (static trunks, staggered wind-swaying outer canopies) |
| 10 | `sunlight_rays` | `sprite` (`spec.json`) | `screen` / 76 | 5 crisp pixel-art radial golden god rays fanning from the sun through cloud gaps across bay, village roofs, and valley with serene staggered breathing |
| 11 | `foreground_terrain` | `pgrid` (static) | `normal` / 255 | Sweeping foreground grassy banks, winding sunlit country dirt path, rustic wooden fence & wayfinder signpost, mossy boulders, and long diagonal cast shadows |
| 12 | `grass_and_particles` | `sprite` (`spec.json`) | `normal` / 255 | 12 foreground tall grass clumps swaying in staggered wind waves, selective nodding wildflowers, and 22 gentle sunlit golden dust/pollen motes |

## Build & Verify Commands

```powershell
# 1. Validate scene temporal QA (loop continuity & dither stability)
pixelsmith scene check examples/golden_hour_valley/scene.json --strict

# 2. Validate BG -> MG -> FG atmospheric depth separation
pixelsmith bg check `
  examples/golden_hour_valley/layers/sky_gradient.pgrid `
  examples/golden_hour_valley/layers/distant_mountains.pgrid `
  examples/golden_hour_valley/layers/village_background.pgrid `
  examples/golden_hour_valley/layers/foreground_terrain.pgrid `
  --no-seamless-x --strict

# 3. Build three-form output package (use --json; see known cli.py:1465 KeyError note)
pixelsmith scene build examples/golden_hour_valley/scene.json `
  -o examples/golden_hour_valley/out `
  --apng --sheet --qa --json `
  --aseprite-cli "D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe"

# 4. Run 9-point OD-F package integrity verification + real Aseprite CLI 0px parity
pixelsmith package verify examples/golden_hour_valley/out `
  --aseprite-cli "D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe"
```

## Outputs

- `out/golden_hour_valley.png` — Native `640×360` composite PNG (frame 0).
- `out/golden_hour_valley.gif` — Animated GIF preview (24 frames, 3 s loop).
- `out/golden_hour_valley.apng` — Lossless full-alpha animated PNG preview.
- `out/golden_hour_valley_sheet.png` (+ `.json`) — 5×5 contact sheet showing all 24 frames (`3200×1800`).
- `out/composite_frames/000.png..023.png` — Authoritative lossless per-frame RGBA composites.
- `out/layers/00_sky_gradient/..12_grass_and_particles/` — Independent transparent layer PNGs & `layer.json` metadata.
- `out/manifest.json` — `pixelsmith-asset-manifest/2` portable manifest with SHA-256 checksums.
- `out/golden_hour_valley.aseprite` — Editable 13-layer, 24-frame native 32-bit RGBA Aseprite project.
- `previews/` — Native `1×` (`640×360`) and nearest-neighbor `2×` (`1280×720`) PNG and GIF review views derived from `out/`.
