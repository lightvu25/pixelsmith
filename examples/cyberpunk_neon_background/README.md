# Cyberpunk Neon Alley — Rainy Night (`pixelsmith-scene/1`)

Production-quality **320×180**, **16-frame**, **8 FPS** (2.000 s seamless cyclic loop) cyberpunk pixel-art animated background built entirely with Pixelsmith's declarative scene engine (`pixelsmith-scene/1`), patch-driven `.pgrid` animation specs (`spec.json` + `.patch`), layer-anchored ordered Bayer dithering, and verified three-form output contract (`OD-F`).

## Specifications

| Property | Value |
|---|---|
| Canvas | `320 × 180` px |
| Palette | 28 deliberate colors (`style.json` / `scene.json`) |
| Frames / Timing | 16 frames @ 125 ms/frame (8 FPS, 2.000 s seamless loop) |
| Camera | Static 1-point perspective (VP `160, 108`) |
| Layers | 13 independently editable layers (`5` static + `8` animated) |
| Output Contract | Three-form `OD-F` package (`out/`): Form A composite, Form B independent transparent layers + `manifest.json`, Form C editable `.aseprite` |

## Layer Decomposition (`z = 0..12`)

| `z` | Layer ID | Kind | Blend / Opacity | Role & Animation |
|---:|---|---|---|---|
| 0 | `background_skyline` | `pgrid` (static) | `normal` / 255 | Stepped Bayer-seamed twilight night sky, sculpted clouds, far arcologies, Megacorp pyramid spire, monorail viaduct |
| 1 | `distant_city_lights` | `sprite` (`spec.json`) | `normal` / 255 | Distant skyscraper window grids, asynchronous crimson aircraft warning beacons, distant passing monorail on viaduct |
| 2 | `distant_haze` | `fog` + `dither` + `mask` | `screen` / 92 | Layer-anchored Bayer-dithered atmospheric canyon mist (`wisp_scale=5`, `wrap_drift dx=64` → exact 4 px/frame, 0 shimmer) |
| 3 | `building_back` | `pgrid` (static) | `normal` / 255 | Deeper alley midground buildings, rooftop water tower, hologram emitter bracket, gantry arch, catenary cables |
| 4 | `building_front` | `pgrid` (static) | `normal` / 255 | Near alley facades, AC units, pipes, Ramen shop awning & stools, vending machine, Synth club entrance, exhaust vent |
| 5 | `street_ground` | `pgrid` (static) | `normal` / 255 | Perspective sidewalks, raised wet curbs, dark wet asphalt, glossy puddle basins, manhole steam grate, storm drains |
| 6 | `windows_lighting` | `sprite` (`spec.json`) | `normal` / 255 | Lit apartments, Ramen interior & hanging lanterns, vending screen, Synth doorway; 5 small independent periodic blink groups |
| 7 | `wet_ground_reflections` | `sprite` (`spec.json`) | `screen` / 185 | Puddle-anchored neon reflections strictly synced to overhead signs & sparks, harmonic water shimmer, 4 staggered raindrop ripples |
| 8 | `neon_signage` | `sprite` (`spec.json`) | `normal` / 255 | 6 mounted signs: flickering left magenta blade, `RAMEN` activation underline, chasing cyan chevrons, flickering `SYNTH` + electrical spark, 2 deep-alley signs |
| 9 | `hologram_effects` | `sprite` (`spec.json`) + `opacity_pulse` | `screen` / 215 | Floating translucent HUD billboard with sweeping 2 px/frame scanline, bobbing orbital diamond emblem, scrolling telemetry, 2-cycle brightness pulse |
| 10 | `steam_and_atmosphere` | `sprite` (`spec.json`) | `screen` / 150 | Sculpted rising pixel-art steam plumes from right exhaust vent, left street manhole grate, and Ramen counter |
| 11 | `rain_particles` | `sprite` (16 `.pgrid` frames) | `screen` / 205 | 78 consistent diagonal rain streaks (mid + near depth) and 12 awning/curb splash ticks wrapping cleanly off-canvas |
| 12 | `foreground_details` | `pgrid` (static) | `normal` / 255 | Extreme-corner framing silhouettes (utility box, bollards, cyber-crates, overhead conduits) with crisp neon rim highlights |

## Build & Verify Commands

```powershell
# 1. Validate scene temporal QA (loop continuity & dither stability)
pixelsmith scene check examples/cyberpunk_neon_background/scene.json --strict

# 2. Validate BG -> MG -> FG atmospheric depth separation
pixelsmith bg check `
  examples/cyberpunk_neon_background/layers/background_skyline.pgrid `
  examples/cyberpunk_neon_background/layers/building_back.pgrid `
  examples/cyberpunk_neon_background/layers/building_front.pgrid `
  examples/cyberpunk_neon_background/layers/foreground_details.pgrid `
  --no-seamless-x --strict

# 3. Build three-form output package (use --json; see known CLI bug note in report)
pixelsmith scene build examples/cyberpunk_neon_background/scene.json `
  -o examples/cyberpunk_neon_background/out `
  --apng --sheet --qa --json `
  --aseprite-cli "D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe"

# 4. Run 9-point OD-F package integrity verification + real Aseprite CLI 0px parity
pixelsmith package verify examples/cyberpunk_neon_background/out `
  --aseprite-cli "D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe"
```

## Outputs

- `out/cyberpunk_neon_alley.png` — Native `320×180` composite PNG (frame 0).
- `out/cyberpunk_neon_alley.gif` — Animated GIF preview (16 frames).
- `out/cyberpunk_neon_alley.apng` — Lossless full-alpha animated PNG preview.
- `out/cyberpunk_neon_alley_sheet.png` (+ `.json`) — 4×4 contact sheet showing all 16 frames (`1280×720`).
- `out/composite_frames/000.png..015.png` — Lossless per-frame composite RGBA PNGs.
- `out/layers/00_background_skyline/..12_foreground_details/` — Independent transparent layer PNGs & `layer.json` metadata.
- `out/manifest.json` — `pixelsmith-asset-manifest/2` portable manifest with SHA-256 digests.
- `out/cyberpunk_neon_alley.aseprite` — Editable 13-layer, 16-frame native 32-bit RGBA Aseprite project.
- `previews/` — Nearest-neighbor enlarged visual review exports (`cyberpunk_neon_alley_1x.png`, `cyberpunk_neon_alley_4x.png`, `cyberpunk_neon_alley_3x.gif`) derived directly from `out/` composites.
