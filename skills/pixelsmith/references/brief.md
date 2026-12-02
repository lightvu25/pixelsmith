# The brief (settings file)

`brief.json` records what to make, modeled on AI sprite tools' "Create Image" dialog. Unset fields are `null`.
Never guess an unset field: run `pixelsmith brief ask`, put the questions to the user in one batch, then record the answers.

| Field (alias) | Values | Default |
|---|---|---|
| `description` | free text, e.g. "cute wizard" | required |
| `guidance.camera_view` (`camera`) | none, side, front, top-down, isometric | none |
| `guidance.direction` (`dir`) | south (faces camera), north, east, west, south-east, south-west, north-east, north-west | south |
| `guidance.outline` (`outline`) | lineless, single_color, selective | selective |
| `guidance.detail` (`detail`) | low, medium, high | medium |
| `init_image` (`init`) | a reference image path, or `none` | none |
| `general.output` (`output`) | new_file, new_frame, new_layer (hand-off hint for Aseprite) | new_file |
| `general.remove_background` (`remove_bg`) | yes / no | yes |
| `general.size` (`size`) | `WxH`, e.g. 32x32 | required |
| `general.palette` (`palette`) | preset, .hex/.gpl file, `a,b,c` hex list, or `extract:N` | required |
| `general.ppu` (`ppu`) | Unity pixels-per-unit | larger side of size |
| `animation.type` (`type`) | idle, walk, run, attack, hurt, death, custom | idle |
| `animation.style` (`style`) | sketch, limited, smooth, snappy | smooth |
| `animation.playback` (`playback`) | loop, once, pingpong | loop |
| `animation.frames` (`frames`) | count (custom type only) | template |
| `animation.fps` (`fps`) | constant rate; sets equal durations and disables `uniform-timing` and `no-ease` checks | unset |
| `animation.inbetweens` | 0-3 in-betweens per gap (smooth only) | 1 |

Camera view and direction are light guides, not strict rules (`camera=top-down` also defaults `anim new` `anchor` to `none`).

## Commands

```
pixelsmith brief init                      # all fields unset
pixelsmith brief ask [--required-only]     # unset fields as questions, with options and defaults
pixelsmith brief set size=32x32 palette=sweetie16 outline=selective
pixelsmith brief check                     # exit 1 if a required field is still unset
pixelsmith brief show                      # effective settings (including advanced.*)
pixelsmith brief prompt                    # an image-generation prompt composed from the brief
pixelsmith brief fill                      # interactive, for humans at a terminal
```

`clean --brief` (takes `init`, `palette`, `colors`, `size`, `remove_bg`; override with `--no-remove-bg`) and `anim new --brief [--style-file style.json]` read it. Explicit command-line flags beat the brief; the brief beats `style.json` defaults.
