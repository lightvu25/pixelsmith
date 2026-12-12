# Morning Park Sunrise — After Rain (`pixelsmith-scene/1`)

Large-scale **640×360 native** (16:9, **64 PPU** target — `10 × 5.625` world units), **24-frame**, **8 FPS** (3.000 s seamless cyclic loop) animated pixel-art post-rain morning sunrise environment built with Pixelsmith's declarative scene engine (`pixelsmith-scene/1`), `pixelsmith clean` palette-locked hero sprites (`sprites/*.pgrid`), patch-derived `.pgrid` animation specs (`anims/*/spec.json` + `.patch`), multi-scale sub-layer `details[]` & micro-animation operators (`wave_sway`, `oscillate`, `pivot_rotate`, `brightness_pulse`, `pixel_pulse`, `opacity_pulse`, `wrap_drift`), layer-anchored ordered Bayer dithering, and verified `OD-F` three-form output packaging.

## Specifications

| Property | Value |
|---|---|
| Native Canvas | `640 × 360` px (16:9, genuine native artwork — not 2× upscaled) |
| Target PPU | `64` pixels per Unity world unit (recorded in `style.json`, `brief.json`, `visual_plan.json`, and `anims/*/spec.json`) |
| Palette | 48 deliberate post-rain morning sunrise & cool-shadow colors (`style.json` / `scene.json`) |
| Animation | 24 frames @ 125 ms/frame (8 FPS, 3.000 s seamless cyclic loop) |
| Camera | Static 1-point park promenade view facing a middle-distance city skyline |
| Layers | 16 independently editable layers (`4` static + `12` animated) + 46+ independently animated foliage/leaf/scene `details[]` |
| Output Contract | Verified `OD-F` three-form package (`out/`): Form A composite, Form B independent transparent layers + `manifest.json`, Form C editable `.aseprite` |

## Layer Decomposition (`z = 0..15`)

| `z` | Layer ID | Kind | Blend / Opacity | Role & Animation |
|---:|---|---|---|---|
| 0 | `sky_gradient` | `pgrid` (static) | `normal` / 255 | Fresh post-rain cobalt-periwinkle zenith transitioning through cerulean, dawn lavender-rose, and apricot to warm butter-gold solar radiance at `(356, 126)` with restrained 4×4 ordered Bayer transitions |
| 1 | `sun_and_clouds` | `sprite` (`spec.json`, 24f) | `normal` / 255 | Rising morning sun disc with gently breathing solar corona, 4 painterly clearing post-rain cloud banks drifting in closed loops, and 4 distant morning swallows with 4-frame wingbeat cycles |
| 2 | `distant_city_skyline` | `pgrid` (static) | `normal` / 255 | Atmospheric far city skyscrapers, stepped towers, and civic silhouettes lifted into cool hazy periwinkle-lavender for crisp depth separation |
| 3 | `morning_city_mist` | `fog` + Bayer `dither` + `mask` | `screen` / 74 | Layer-anchored Bayer-dithered post-rain morning mist along the park-to-city horizon (`wisp_scale=6`, `wrap_drift dx=48` → exact 2 px/frame, 0.0% shimmer, 0 loop seam) |
| 4 | `mid_city_and_park_edge` | `pgrid` + `details[]` (4) | `normal` / 255 | Middle-distance brick/stone city apartments, church spire, water towers, and stone-and-iron park perimeter fence; animated rooftop morning steam wisps (`wave_sway`) and staggered sunlit window glints (`pixel_pulse`) |
| 5 | `park_ground_and_puddles` | `pgrid` (static) | `normal` / 255 | Rain-washed park lawn, perspective S-curved wet cobblestone promenade, 3 sculpted mirror rain-puddle basins (main mirror puddle, mid-path puddle, left drainpipe splash puddle), wet vintage park bench, Victorian lamppost, fallen leaves, and coherent long down-left morning shadows |
| 6 | `wet_puddle_reflections` | `sprite` (`spec.json`, 24f) | `screen` / 212 | Puddle-clipped dual-rhythm golden sunrise water reflections, warm lantern shimmer in the left drainpipe pool, and 5 staggered concentric expanding water-drip ripples synchronized frame-for-frame with falling raindrops |
| 7 | `old_building_corner` | `pgrid` + `details[]` (7) | `normal` / 255 | Weathered terracotta brick & mossy limestone quoin building corner on the left with shuttered window reflecting morning sky, timber eaves, cast-iron drainpipe, dry corner stone stoop, pulsing wrought-iron corner lantern (`brightness_pulse` + `screen` halo `opacity_pulse`), and 4 independently swaying climbing ivy sprigs |
| 8 | `cat_sitting` | `sprite` (`spec.json`, 24f) + `details[]` (1) | `normal` / 255 | Hero ginger tabby cat sitting neatly on the left building corner stone stoop looking ahead across the park toward the sunrise and city: rhythmic breathing chest, calm slow eye blink, staggered left-ear twitch, smoothly curling tail tip, and subtle sunlit cheek/whisker glint |
| 9 | `right_trees_trunks` | `pgrid` (static) | `normal` / 255 | Rock-solid static wet-bark grand park oak trunk, roots, overhanging boughs, and midground slender birch trunk anchored cleanly on the right park bank |
| 10 | `right_trees_canopy` | `pgrid` + `details[]` (14) | `normal` / 255 | Multi-layered right-side foliage canopies partitioned into 14 distinct organic leaf clusters (10 grand oak + 4 midground birch), each animated with its own unique `wave_sway` / `oscillate` phase, amplitude, wavelength, and frequency |
| 11 | `individual_leaves` | `sprite` (`spec.json`, 24f) + `details[]` (12) | `normal` / 255 | 12 separately articulated overhanging individual oak, maple, and dew-tipped leaf sprigs (`pivot_rotate`, `wave_sway`, `oscillate` with unique timing) plus 8 independently tumbling falling leaves drifting across the sunbeams and 2 gently rocking wet leaves floating on the main puddle |
| 12 | `morning_sun_rays` | `sprite` (`spec.json`, 24f) | `screen` / 116 | 6 crisp 4×4 Bayer-dithered diagonal golden morning light shafts fanning from `(356, 126)` through the right tree gaps across the park, puddles, bench, and ginger cat with staggered gentle breathing |
| 13 | `post_rain_drips` | `sprite` (`spec.json`, 24f) | `screen` / 220 | Glistening rainwater drops swelling and falling from the old building drainpipe spout, roof eave, and overhanging right tree leaf tips with splash crowns frame-synced to the puddle ripples |
| 14 | `foreground_grass_and_leaves` | `pgrid` + `details[]` (9) | `normal` / 255 | Anchored damp mossy curb borders plus 8 independently swaying foreground tall grass, clover/wildflower, arching fern, and mossy shrub tufts (`wave_sway`) |
| 15 | `sunlit_dew_motes` | `particles` + `mask` + `oscillate` | `screen` / 195 | 38 closed-loop golden-cream post-rain moisture & pollen motes drifting softly through the sunlit park corridor with gentle twinkling |

## Build & Verify Commands

```powershell
# 1. Validate 9-domain visual contract & adaptive multi-scale detail hierarchy
pixelsmith plan check examples/morning_park_sunrise/visual_plan.json --strict

# 2. Validate BG -> MG -> FG atmospheric depth separation
pixelsmith bg check `
  examples/morning_park_sunrise/layers/sky_gradient.pgrid `
  examples/morning_park_sunrise/layers/distant_city_skyline.pgrid `
  examples/morning_park_sunrise/layers/mid_city_and_park_edge.pgrid `
  examples/morning_park_sunrise/layers/park_ground_and_puddles.pgrid `
  --no-seamless-x --strict

# 3. Validate scene temporal QA, dither stability, and sub-layer detail contracts
pixelsmith scene check examples/morning_park_sunrise/scene.json `
  --visual-plan examples/morning_park_sunrise/visual_plan.json

# 4. Build verified three-form output package (Form A + Form B + Form C)
pixelsmith scene build examples/morning_park_sunrise/scene.json `
  -o examples/morning_park_sunrise/out `
  --visual-plan examples/morning_park_sunrise/visual_plan.json `
  --apng --sheet --qa `
  --aseprite-cli "D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe"

# 5. Run 9-point OD-F package integrity verification + real Aseprite CLI 0px parity
pixelsmith package verify examples/morning_park_sunrise/out `
  --aseprite-cli "D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe"
```

## Outputs

- `out/morning_park_sunrise.png` — Native `640×360` composite PNG (frame 0).
- `out/morning_park_sunrise.gif` — Animated GIF preview (24 frames, 3.0 s loop).
- `out/morning_park_sunrise.apng` — Lossless full-alpha animated PNG preview.
- `out/morning_park_sunrise_sheet.png` (+ `.json`) — 5×5 contact sheet showing all 24 frames (`3200×1800`).
- `out/composite_frames/000.png..023.png` — Authoritative lossless per-frame RGBA composites.
- `out/layers/00_sky_gradient/..15_sunlit_dew_motes/` — 16 independent transparent layer PNGs & `layer.json` metadata.
- `out/manifest.json` — `pixelsmith-asset-manifest/2` portable manifest with SHA-256 checksums and `sub_details` metadata.
- `out/morning_park_sunrise.aseprite` — Editable 16-layer, 24-frame native 32-bit RGBA Aseprite project.
- `previews/` — Native `1×` (`640×360`) and nearest-neighbor `2×` (`1280×720`) PNG and animated GIF review views derived from `out/`.
