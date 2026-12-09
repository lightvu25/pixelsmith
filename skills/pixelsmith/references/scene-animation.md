# Declarative Multi-Layer Scenes & Ambient Animation (`pixelsmith-scene/1`)

Use `pixelsmith-scene/1` (`scene.json`) when composing multi-layer pixel-art scenes, atmospheric effects (fog, volumetric sunlight, lighting grades, bounded closed-loop particles), or combining `.pgrid` / `.png` / animated sprite layers with exact Aseprite blend modes.

## Supported Layer Kinds & Blend Modes

- **Layer kinds:** `solid`, `gradient`, `image`, `pgrid`, `sprite`, `fog`, `sunlight`, `lighting`, `particles` (`<=256` deterministic closed-loop stamps), `post_processing` (`separability`: `independent_layer` | `bake_only` | `baked_fallback`).
- **Blend modes (exact Aseprite 1.3.x parity):** `normal`, `multiply`, `screen`, `overlay`, `darken`, `lighten`, `addition`.
- **Masks (`masks.py`):** Attach optional `mask` (`rect`, `ellipse`, `polygon`, `linear_gradient`, `radial_gradient`, `shaft`, `png`, `pgrid`, `composite` + `feather`/`invert`) to any layer.
- **Ordered Bayer dithering (`dither.py`):** Attach optional `dither` (`matrix`: `2|4|8`, `levels`, `strength`, optional `palette`, `anchor_uv: true` default) so moving layers never shimmer.
- **Ambient operators:** `wrap_drift` (seamless integer periodic roll), `opacity_pulse`, `wave_sway` (harmonic `cycles_per_loop`), `offset_frames`, `dither_pulse`, `palette_cycle`, `ramp_shift`.

## Commands

```bash
pixelsmith scene check scene.json --strict
pixelsmith scene build scene.json -o out/my_scene --apng --sheet --qa
pixelsmith package verify out/my_scene
```

`scene check` runs `evaluate_scene_qa`, reporting `loop-seam-continuity` (loop snap detection) and `dither-shimmer` (motion-compensated flicker on unanchored dithered layers) in standard `pixelsmith-qa-report/1` format.
