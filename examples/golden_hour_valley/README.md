# Golden Hour — Sunset Over the Forgotten Valley (`pixelsmith-scene/1`)

Large-scale **640×360 native** (16:9, **64 PPU** target — `10 × 5.625` world units), **24-frame**, **8 FPS** (3.000 s seamless cyclic loop) animated pixel-art coastal sunset environment built with Pixelsmith's declarative scene engine (`pixelsmith-scene/1`), `pixelsmith clean` palette-locked hero sprites (`sprites/*.pgrid`), patch-derived `.pgrid` animation specs (`anims/*/spec.json` + `.patch`), Rev 4.1 multi-scale sub-layer `details[]` & micro-animation operators (`wave_sway`, `oscillate`, `brightness_pulse`, `pixel_pulse`, `opacity_pulse`), layer-anchored ordered Bayer dithering, and verified `OD-F` three-form output packaging.

## Specifications

| Property | Value |
|---|---|
| Native Canvas | `640 × 360` px (16:9, genuine native artwork — not 2× upscaled) |
| Target PPU | `64` pixels per Unity world unit (recorded in `style.json`, `brief.json`, `visual_plan.json`, and `anims/*/spec.json`) |
| Palette | 44 deliberate warm golden-hour & cool-shadow colors (`style.json` / `scene.json`) |
| Animation | 24 frames @ 125 ms/frame (8 FPS, 3.000 s seamless cyclic loop) |
| Camera | Static coastal landscape |
| Layers | 14 independently editable layers (`4` static + `10` animated) + 24 declared multi-scale `detail_hierarchy` entries |
| Output Contract | Verified `OD-F` three-form package (`out/`): Form A composite, Form B independent transparent layers + `manifest.json`, Form C editable `.aseprite` |

## Layer Decomposition (`z = 0..13`)

| `z` | Layer ID | Kind | Blend / Opacity | Role & Animation |
|---:|---|---|---|---|
| 0 | `sky_gradient` | `pgrid` (static) | `normal` / 255 | Twilight-violet zenith through rose-coral and apricot to warm golden solar radiance centered at `(234, 148)` with restrained ordered Bayer transition seams |
| 1 | `sun_and_clouds` | `sprite` (`spec.json`, 24f) | `normal` / 255 | Setting sun disc & breathing corona, 7 painterly golden-rimmed cumulus & cirrus cloud banks with smooth periodic drift and edge illumination shifts, 4 soaring coastal seabirds in closed loops |
| 2 | `distant_mountains` | `pgrid` (static) | `normal` / 255 | Two-tier atmospheric coastal mountain ranges framing the open sunset valley pass (`x=206..262`), lifted into warm hazy mauve-lavender for crisp depth separation |
| 3 | `horizon_mist` | `fog` + Bayer `dither` + `mask` | `screen` / 64 | Layer-anchored Bayer-dithered golden-peach horizon sea mist (`wisp_scale=6`, `wrap_drift dx=72` → 0.0% shimmer, 0 loop seam) |
| 4 | `far_coastline` | `pgrid` + `details[]` (3) | `normal` / 255 | Sculpted sunlit left headland cliff, coastal pines, whitewashed & terracotta hilltop lighthouse + keeper's cottage, far-right misty peninsula hamlet; animated lantern `brightness_pulse` & `screen` beacon `opacity_pulse` flare |
| 5 | `water_base` | `pgrid` (static) | `normal` / 255 | Deep twilight navy-to-muted-teal bay water with perspective horizontal wave clusters and headland cliff cast shadow |
| 6 | `water_reflections` | `sprite` (`spec.json`, 24f) | `screen` / 225 | Organic liquid golden-hour sun-reflection corridor anchored to `x=234` with dual-rhythm harmonic swells (1 & 2 cycles/loop), right-bay sunset cloud glints, and left-cove lighthouse shimmer |
| 7 | `village_background` | `pgrid` + `details[]` (3) | `normal` / 255 | Sweeping sunlit coastal valley hills, weathered dry-stone terrace walls, curved cove shoreline, weathered wooden fishing pier & boathouse; animated dock lantern `brightness_pulse` and gently bobbing moored rowboat (`oscillate`) |
| 8 | `village_foreground` | `sprite` (`spec.json`, 24f) + `details[]` (3) | `normal` / 255 | Large 64-PPU half-timber & stone Harbor Inn, Stone Coastal Cottage, and Bell-Tower Guildhouse with grounded diagonal cast shadows, sunset-tinted curling hearth chimney smoke, hanging tavern lantern shimmer (`brightness_pulse`), and staggered warm window variation (`pixel_pulse`) |
| 9 | `trees_and_vegetation` | `pgrid` + `details[]` (6) | `normal` / 255 | Grand framing coastal oaks, village oak, twin Mediterranean cypresses, and flowering shrubs; rock-solid static trunks with 5 phase-staggered swaying foliage crowns (`wave_sway`) |
| 10 | `sunlight_rays` | `sprite` (`spec.json`, 24f) | `screen` / 86 | 5 crisp pixel-art Bayer-dithered golden sun shafts fanning downward from cloud gaps across the bay, Harbor Inn roof, village terrace, and sunlit foreground path with gentle staggered breathing |
| 11 | `foreground_terrain` | `pgrid` (static) | `normal` / 255 | High-contrast painterly foreground meadow bank, cobblestone village doorway apron, silky S-curved sunlit dirt path with wheel ruts, continuous rustic split-rail wooden fence, carved trail signpost, mossy coastal boulders, and solid coherent long shadows |
| 12 | `foreground_grass` | `pgrid` + `details[]` (8) | `normal` / 255 | Anchored foreground clover patches plus 7 phase-staggered tall meadow grass, seed-head, and coral/cream wildflower clumps swaying in coastal wind waves (`wave_sway`) |
| 13 | `sunlit_particles` | `particles` + `mask` + `oscillate` | `screen` / 215 | 34 closed-loop warm golden-cream pollen/dust motes drifting gently through the sunlit valley and foreground meadow with twinkling cycles |

## Build & Verify Commands

```powershell
# 1. Validate 9-domain visual contract & adaptive multi-scale detail hierarchy
pixelsmith plan check examples/golden_hour_valley/visual_plan.json --strict

# 2. Validate BG -> MG -> FG atmospheric depth separation
pixelsmith bg check `
  examples/golden_hour_valley/layers/sky_gradient.pgrid `
  examples/golden_hour_valley/layers/distant_mountains.pgrid `
  examples/golden_hour_valley/layers/village_background.pgrid `
  examples/golden_hour_valley/layers/foreground_terrain.pgrid `
  --no-seamless-x --strict

# 3. Validate scene temporal QA, dither stability, and sub-layer detail contracts
pixelsmith scene check examples/golden_hour_valley/scene.json `
  --visual-plan examples/golden_hour_valley/visual_plan.json --strict

# 4. Build verified three-form output package (Form A + Form B + Form C)
pixelsmith scene build examples/golden_hour_valley/scene.json `
  -o examples/golden_hour_valley/out `
  --visual-plan examples/golden_hour_valley/visual_plan.json `
  --apng --sheet --qa `
  --aseprite-cli "D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe"

# 5. Run 9-point OD-F package integrity verification + real Aseprite CLI 0px parity
pixelsmith package verify examples/golden_hour_valley/out `
  --aseprite-cli "D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe"
```

## Outputs

- `out/golden_hour_valley.png` — Native `640×360` composite PNG (frame 0).
- `out/golden_hour_valley.gif` — Animated GIF preview (24 frames, 3.0 s loop).
- `out/golden_hour_valley.apng` — Lossless full-alpha animated PNG preview.
- `out/golden_hour_valley_sheet.png` (+ `.json`) — 5×5 contact sheet showing all 24 frames (`3200×1800`).
- `out/composite_frames/000.png..023.png` — Authoritative lossless per-frame RGBA composites.
- `out/layers/00_sky_gradient/..13_sunlit_particles/` — 14 independent transparent layer PNGs & `layer.json` metadata.
- `out/manifest.json` — `pixelsmith-asset-manifest/2` portable manifest with SHA-256 checksums and `sub_details` metadata.
- `out/golden_hour_valley.aseprite` — Editable 14-layer, 24-frame native 32-bit RGBA Aseprite project.
- `previews/` — Native `1×` (`640×360`) and nearest-neighbor `2×` (`1280×720`) PNG and animated GIF review views derived from `out/`.
