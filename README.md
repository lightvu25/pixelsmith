# pixelsmith

**Let AI agents make clean, palette-limited, consistent pixel art and animations for Aseprite and Unity.**

[![CI](https://github.com/<your-username>/pixelsmith/actions/workflows/ci.yml/badge.svg)](https://github.com/<your-username>/pixelsmith/actions/workflows/ci.yml)
![license](https://img.shields.io/badge/license-MIT-blue)
![python](https://img.shields.io/badge/python-3.9%2B-blue)

<p align="center">
  <img src="assets/slime_idle.gif" width="192" alt="Smooth 6-frame idle of a green slime built from patches">
</p>

AI agents are bad at placing pixels by coordinate, and AI image generators hand you thousands of colors,
blurry edges and stray pixels instead of real pixel art. Frame-by-frame animation drifts: colors change,
feet float, the character grows.

pixelsmith fixes the *process*. Deterministic tools do the mechanical work, and the agent only makes art
decisions on a tiny text grid:

1. **Clean** a noisy image into an indexed sprite locked to a palette.
2. **Patch** frames: each new frame is the previous one plus a few validated edits, never a redraw.
3. **Lint** the result and fix only what is flagged.

It ships as a CLI plus an [agent skill](skills/pixelsmith/SKILL.md) (works with Claude Code and any agent that reads `SKILL.md`).
It does not replace Aseprite or an Aseprite MCP; it gives the agent a better way to produce the pixels,
and hands you files that Aseprite and Unity open directly.

## Cleaning AI-generated art

<p align="center"><img src="assets/clean_before_after.png" alt="A noisy 31,972-color image cleaned into a 16x16, 5-color sprite"></p>

```bash
pixelsmith clean ai_image.png -o slime.pgrid --colors 5 --remove-bg
# cleaned: 256x256 -> 16x16, detected-scale-16, 5 colors, background removed (47% of the image) -> slime.pgrid
```

The left image is **simulated** AI damage (blur, noise, and stray blotches from
[`examples/slime/make_dirty.py`](examples/slime/make_dirty.py), then composited onto a flat white background for the demo).
It is reproducible, not real model output. Real images are messier; see [Limitations](#limitations).

What `clean` does: snaps pixels to your palette (perceptual Lab distance), removes the background connected to the image
border, finds the hidden pixel grid (or takes `--size WxH`), and downscales by voting on the *core* of each block so that
1-pixel details like pupils survive blur.

## The sprite format agents actually edit

One character per pixel (`.` is transparent). An off-palette pixel is impossible, and a 32x32 sprite is about 1,000 characters.

```
$ pixelsmith show slime.pgrid --region 0,5,16,6
16x16  palette: 0=#1a1c2c  1=#257179  2=#38b764  3=#a7f070  4=#f4f4f4  .=transparent
   0         1
   0123456789012345
 5 ......0000......
 6 ....00322200....
 7 ...0332222220...
 8 ..032222222220..
 9 .02224422442220.
10 .02224022402220.
```

## Settings the agent asks you for

Like an AI sprite tool's "Create Image" dialog, pixelsmith keeps one settings file, `brief.json`: description, camera view,
direction, outline, detail, init image, output method, remove background, size, palette, and the animation's type, style and playback.
Unset fields are `null`, and the agent **asks you** for them instead of guessing:

```
$ pixelsmith brief ask --required-only
description (required) - what to make, e.g. 'cute wizard', 'medieval knight', 'fireball'
size (required) - sprite size in pixels, e.g. 32x32
palette (required) - preset name (sweetie16, pico8, gameboy, 1bit), a .hex/.gpl file, 'a,b,c' hex colors, or extract:N
$ pixelsmith brief set description="cute wizard" size=32x32 palette=sweetie16 camera=side dir=east outline=selective detail=high
$ pixelsmith brief prompt      # composes the image-generation prompt from the settings
```

See [`references/brief.md`](skills/pixelsmith/references/brief.md) for every field.

## Animating from a prompt

```bash
pixelsmith anim templates                      # types (idle, walk, run, attack, hurt, death, custom) and styles
pixelsmith anim new walk --template walk --style smooth --master slime.pgrid --out anims/walk
#   writes spec.json and one patch stub per frame (key poses f0..f5, in-betweens f0_1..), each with its intent
# the agent (or you) fills each patch with a few edits, for example:
#   move 0,5,16,7 by 0,-1        # raise the head and eyes one pixel
#   copy 0,12,16,1 to 0,11       # refill the vacated row
pixelsmith anim build anims/walk/spec.json --keys-only   # sketch pass: approve the key poses first
pixelsmith anim build anims/walk/spec.json               # frames, sheet, GIF, contact sheet, diff view, lint
pixelsmith anim retime anims/walk/spec.json --hold-extremes 1.6   # ease the timing, pixels untouched
```

### Animation styles

| Style | Built as |
|---|---|
| `sketch` | Key poses only, slow timing, relaxed checks, for approving motion |
| `limited` | Few frames and holds, retro feel |
| `smooth` (default) | Key poses plus in-between frames, eased timing, overlapping action |
| `snappy` | Fast frames, anticipation, long hit-stop on the impact |

### Why "smooth" needs its own checks

The first version of the example idle was 4 frames, moved ~0.5px per frame at constant speed, reversed instantly at the top and
bottom, gave every frame the same 140ms and repeated the neutral pose. The linter now catches that. The same character, checked
against the smooth style (left: the old idle, right: the new one):

<p align="center">
  <img src="assets/slime_idle_choppy.gif" width="160" alt="Old choppy 4-frame idle">
  &nbsp;&nbsp;&nbsp;
  <img src="assets/slime_idle.gif" width="160" alt="New smooth 6-frame idle">
</p>

```
$ pixelsmith anim lint examples/slime/anims/idle_choppy/spec.json
WARN [too-few-frames] 4 frames; the smooth style needs at least 6. ...
WARN [no-ease] frame 1 (f1) is an extreme where motion reverses with no slow-in/slow-out (140ms vs 180ms for a typical frame). Hold it about 250ms ...
WARN [no-ease] frame 3 (f3) is an extreme where motion reverses with no slow-in/slow-out (140ms vs 180ms for a typical frame). Hold it about 250ms ...
$ pixelsmith anim lint examples/slime/anims/idle/spec.json
OK: no consistency warnings
```

The new idle uses the techniques the checks look for: the face leads the body by a frame, the stretch and squash are held longer than the
frames between them, and the in-betweens are quick. **I could not watch the motion while building it** (only still frames and
numbers), so please judge the GIFs with your own eyes; the checks are heuristics, not taste.

`anim build` writes a GIF preview, a sprite sheet PNG, an Aseprite-style JSON (frame rects, durations, tags, events),
a contact sheet of all frames, and a **diff sheet** that highlights exactly which pixels changed between frames
(magenta = new, cyan = removed):

<p align="center"><img src="assets/slime_idle_diff.png" alt="Diff sheet: magenta marks new pixels, cyan marks removed pixels"></p>

## What the animation linter catches

`pixelsmith anim lint` on a deliberately broken animation
([`examples/slime/anims/idle_broken`](examples/slime/anims/idle_broken)):

```
slime_idle_broken: 4 frames, 560ms total
changed per step: 84%, 84%, 1% | loop seam 0%
WARN [redraw-suspected] frame 0->1 changes 84% of the sprite (budget 45%). Patch only what moves; avoid redrawing the character.
WARN [redraw-suspected] frame 1->2 changes 84% of the sprite (budget 45%). Patch only what moves; avoid redrawing the character.
WARN [baseline-moved] frame 1 (f1) lowest row is y=14 but frame 0 is y=15; feet/base appear to float or sink. Set anchor to 'none' for jumps.
WARN [flicker] frame 2 (f2): 1 isolated pixel(s) flip and revert: (2,2).
WARN [loop-duplicate] last frame equals first frame; the loop will pause. Drop one of them.
```

| Check | Catches |
|---|---|
| `redraw-suspected` | A frame rebuilt instead of patched |
| `baseline-moved` | Feet or base floating or sinking |
| `sliding` | Body drifting sideways in an in-place animation |
| `silhouette-drift` | Character growing or shrinking |
| `flicker` | Isolated pixels that flip on and off |
| `duplicate-frame`, `loop-duplicate`, `loop-seam` | Stutters and visible snaps at the loop point |
| `palette-drift` | Colors in later frames that frame 0 doesn't have (loose PNG frames) |
| `detached-part` | Frame splits into extra parts (`smooth` / `limited` styles), e.g. an unfilled gap after `move` |
| `part-pop` | Explicit opt-in (`checks.pop_check`): a part jumps farther than `max_step_px` in one step |
| `no-ease` | Motion reverses across centroid, spread, or conserved detail colors with no slow-in/slow-out (`smooth` style, including `pingpong` endpoints) |
| `too-few-frames`, `uniform-timing` | Too few frames for the style; every frame the same duration |
| `unfilled-patch`, `no-op-patch` | Stub or ineffective patches |

These measure **consistency, not quality**. Thresholds are heuristics you can tune per animation in the spec's `checks` block.

`pixelsmith anim lint-frames FOLDER [--style smooth] [--timings NAME.json]` runs the same checks on **any** PNG frames or `.gif`
(for example, ones an agent drew through an Aseprite MCP), so other workflows can be measured with the same yardstick.

## Install

```bash
git clone https://github.com/<your-username>/pixelsmith && cd pixelsmith
pip install .            # Python 3.9+, depends only on Pillow and numpy
pixelsmith --version
```

## Use it with an agent

Copy the skill into your agent's skills folder (for Claude Code: `~/.claude/skills/` or `<project>/.claude/skills/`):

```bash
cp -r skills/pixelsmith ~/.claude/skills/pixelsmith
```

Then ask for things like *"make a 32x32 slime sprite with an 8-color palette and a hop animation"* or
*"clean up this AI-generated knight and give me a 6-frame walk cycle"*. The skill makes the agent ask for a palette
and size first (or suggest options), keeps a per-project `style.json` so sprites stay consistent, and drives the commands above.

`SKILL.md` is short on purpose: detail lives in [`references/`](skills/pixelsmith/references) and is loaded only when needed.

## Unity

`anim build` writes `NAME.png` + `NAME.json` side by side. A small [editor script](unity/) applies pixel-art import settings
(Point filter, no compression, your pixels-per-unit, bottom pivot) and slices the sheet automatically. It is **experimental
and has not been compiled in a real Unity project** (see [`unity/README.md`](unity/README.md)). The manual settings are listed in
[`references/unity-export.md`](skills/pixelsmith/references/unity-export.md).

## Commands

| Command | Purpose |
|---|---|
| `init` | Create `style.json` (palette, size, pixels-per-unit, light, outline) |
| `brief init / ask / set / show / check / prompt / fill` | The settings file the agent asks you to fill in |
| `palette list / extract` | Presets, or suggest colors from an image |
| `clean` | Noisy image to clean indexed sprite |
| `show`, `lint`, `diff` | Read, check, and compare sprites |
| `to-grid`, `from-grid`, `patch` | Convert and edit |
| `anim new / build / retime / lint / lint-frames / templates` | The animation workflow |

## Limitations

Please read these before relying on it.

- **No published agent evaluation or human motion rating yet.** The tools have unit tests and a **synthetic/hand-crafted**
  regression corpus (`evals/corpus/`), but live evaluation of whether agents reliably follow `SKILL.md` (asking settings first,
  writing clean patches) and draw better than naive prompting has not been run yet, and visual smoothness claims await blind human
  ratings via [`evals/blind_pack.py`](evals/README.md).
- **The cleaning demo is simulated.** Real AI images often have no clean grid (then pass `--size`), gradient or
  checkerboard backgrounds (regenerate on a flat color), and details thinner than a sprite pixel.
- **Palette extraction is a heuristic.** It recovers the demo's colors, but review them or use a preset.
- **Lint is not taste.** It cannot tell you whether the art looks good or the motion feels good (I could not watch the animated
  playback in real time while building these checks — judge the GIFs with your own eyes). The motion checks remain **blind to
  limb arcs vs straight-line paths, self-occlusion across the torso, rotation, palette cycling, and rigid zero-overlap motion**
  when durations are eased.
- **In-betweens are still written by the agent.** pixelsmith scaffolds them, times them and checks them, but does not generate
  the pixels, so smoothness still depends on the agent's patches.
- **Aseprite integration is file-based.** It exports GIF (with `pingpong` specs expanded into back-and-forth preview frames),
  PNG and JSON (`direction: "pingpong"` with unique frames) that Aseprite opens. There is no native `.aseprite` writer yet, and
  the import steps and `brief` output hints are not verified against every Aseprite version in CI.
- **The Unity importer is untested in a real Unity project** (not compiled in CI).
- Tested locally on Linux and Windows with Python 3.12; macOS and Python 3.9 are configured in `.github/workflows/ci.yml`
  (the GitHub Actions matrix has not yet run on GitHub).

## Roadmap

- Agent evaluation results (naive vs pixelsmith) with a public gallery
- `.aseprite` export through Aseprite's Lua CLI
- Multi-direction sprites (4/8-way) and layered parts for large characters
- Engine adapters beyond Unity (for example Godot) built on the same engine-agnostic core

## Working on pixelsmith with an AI agent

[`prompts/`](prompts/README.md) holds a three-phase workflow for agents (Claude Code or similar): **write a plan, have it independently assessed,
then implement only after you approve.** It includes a shared project-context block, a hostile plan-review rubric, and a one-file
[`MEGA-PROMPT.md`](prompts/MEGA-PROMPT.md). Tests keep the prompts in sync with the code.

## Contributing

Issues and PRs are welcome, especially real failing images (with a license that lets them live in `fixtures/`), animation
templates, and evaluation runs. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT
