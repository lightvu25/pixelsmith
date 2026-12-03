# pixelsmith

**CLI + AI agent skill for clean, palette-locked pixel art and consistent animations for Aseprite and Unity.**

[![CI](https://github.com/lightvu25/pixelsmith/actions/workflows/ci.yml/badge.svg)](https://github.com/lightvu25/pixelsmith/actions/workflows/ci.yml)
![license](https://img.shields.io/badge/license-MIT-blue)
![python](https://img.shields.io/badge/python-3.12%2B-blue)

<p align="center">
  <img src="assets/forge_logo.gif" width="192" alt="32x32 Pixelsmith forge logo animation built with pixelsmith">
</p>

AI image generators output blurry edges and thousands of noisy colors, and agents drift when redrawing frames from scratch. **pixelsmith** gives agents a deterministic workflow on compact text grids (`.pgrid`): lock the palette, patch only what moves, visually verify every pose, and lint every step.

## Install

**Requirements:** Python **3.12+** with runtime dependencies **`Pillow>=10.0`** and **`numpy>=1.24`** (installed automatically by `pip`).

### 1. Install the Python CLI from a Release wheel (Recommended)

Download `pixelsmith-<version>-py3-none-any.whl` (and verify against `SHA256SUMS.txt`) from [GitHub Releases](https://github.com/lightvu25/pixelsmith/releases):

```bash
pip install pixelsmith-<version>-py3-none-any.whl
pixelsmith --version
```

### 2. Install the AI Agent Skill from the Skill ZIP

Download `pixelsmith-skill-v<version>.zip` from [GitHub Releases](https://github.com/lightvu25/pixelsmith/releases) and extract its `pixelsmith/` directory (`SKILL.md`, `references/`, and `INSTALL.txt`) into your agent's skills directory:

```bash
# Claude Code -> creates ~/.claude/skills/pixelsmith/SKILL.md
unzip pixelsmith-skill-v<version>.zip -d ~/.claude/skills/

# Gemini / Antigravity / project-local -> creates .agent/skills/pixelsmith/SKILL.md
unzip pixelsmith-skill-v<version>.zip -d .agent/skills/
```

> **Note:** `pixelsmith-skill-v<version>.zip` contains only the skill prompt and references—it does **not** bundle the Python CLI. Install the `pixelsmith` CLI wheel (above) separately so your agent can run CLI commands.

### 3. Optional Unity integration (Experimental)

Unity integration is **not** bundled into the CLI wheel or Skill ZIP. Download `pixelsmith-unity-experimental-v<version>.zip` from [GitHub Releases](https://github.com/lightvu25/pixelsmith/releases) (or see [`unity/`](unity/README.md) in the repository) to install `Editor/PixelsmithPostprocessor.cs` into Unity 2021.3+. This package is **experimental and not compiled or tested in CI**.

### 4. Release assets vs. full repository source archive

- **Curated Release assets** (`*.whl`, `pixelsmith-skill-v*.zip`, optional `pixelsmith-unity-experimental-v*.zip`, `SHA256SUMS.txt`) contain only the minimal runtime components end users need—no tests, examples, evaluation corpora, or planning docs.
- **Full repository source** (GitHub's automatic `Source code` archives or `git clone`) includes the complete development tree (`tests/`, `examples/`, `evals/`, `fixtures/`, `prompts/`, `docs/plans/`, `.github/`):

```bash
git clone https://github.com/lightvu25/pixelsmith.git && cd pixelsmith
pip install .            # or pip install -e ".[dev]" for running pytest
pixelsmith --version

# Or copy the skill directly from a local clone:
cp -r skills/pixelsmith ~/.claude/skills/pixelsmith
cp -r skills/pixelsmith .agent/skills/pixelsmith
```

## How to Prompt

Once the skill is loaded, just tell your agent what sprite or animation you want. You do not need to memorize CLI flags—if anything required is missing, the agent uses `pixelsmith brief ask` to confirm settings before drawing.

### Example prompts

- **Create & animate from scratch**
  > *"Make a 32x32 pixel art animation of a blacksmith hammer smashing an anvil with sparks. Use 10 colors, solid cel shading, selective non-black outlines, no outline on sparks, and a real radial swing arc. Put outputs in `forge_out/`."*

- **Clean up an AI-generated image & animate it**
  > *"Clean `knight_raw.png` into a 32x32 sprite with the `sweetie16` palette, remove the background, and build a smooth 6-frame walk cycle."*

- **Add a combat or custom action to an existing sprite**
  > *"Using `sprites/hero.pgrid`, make a snappy 5-frame attack animation with wind-up anticipation, a fast swing smear, and hit-stop on impact."*

- **Keep a whole game consistent**
  > *"Set up `style.json` for a 16x16 top-down RPG using `pico8` and `ppu=16`, then make idle and hurt animations for a green slime."*

### Prompting tips for best results

1. **Specify size and color count** (`16x16`, `32x32`; `8`–`16` colors or presets like `sweetie16`, `pico8`, `gameboy`). Fewer colors and **solid shading** read sharpest at small sizes.
2. **State your outline style**: `selective` (darker shade of each component, no pure black), `single_color`, or `lineless`.
3. **Describe the physics, not just the label**: e.g. *"rotate the hammer around the wrist on a circular arc"* or *"let hair/cape lag by 1 frame"*.
4. **Pick an animation style**: `smooth` (in-betweens + eased timing), `snappy` (fast action + hit-stop), `limited` (retro), or `sketch` (key poses only).
5. **Use the checkpoints**: the agent previews the **master sprite** (Frame 0) and key poses before finishing in-betweens—ask for shape or palette changes right at Frame 0 so every frame inherits the clean base.

---

## How to Use (CLI Workflow)

You or your agent can also drive every step directly from the terminal.

### 1. Configure a brief (or project `style.json`)

```bash
pixelsmith brief init
pixelsmith brief ask --required-only
pixelsmith brief set description="blacksmith hammer and anvil" size=32x32 palette=sweetie16 outline=selective style=smooth
pixelsmith brief show
```

For multi-sprite projects, `pixelsmith init . --palette sweetie16 --size 32x32 --ppu 32` creates `style.json` defaults.

### 2. Build or clean the master sprite

Clean a noisy AI reference image into an indexed `.pgrid`, or inspect and lint a `.pgrid` directly:

<p align="center">
  <img src="assets/forge_logo_master.png" width="160" alt="32x32 solid-shaded master sprite">
  &nbsp;&nbsp;&nbsp;&nbsp;
  <img src="assets/clean_before_after.png" height="160" alt="Noisy image cleaned into an indexed sprite">
</p>

```bash
pixelsmith clean raw_ref.png -o sprites/hero.pgrid --brief brief.json
pixelsmith show sprites/hero.pgrid --region 0,0,16,16   # coordinate rulers + palette legend
pixelsmith lint sprites/hero.pgrid                      # check stray/orphan pixels & palette
pixelsmith from-grid sprites/hero.pgrid -o preview.png --scale 8
```

### 3. Animate by patching & linting

Scaffold an animation (`idle`, `walk`, `run`, `attack`, `hurt`, `death`, or `custom`), edit compact `.patch` files (`move`, `copy`, `at`, `set`, `fill`, `replace`, `shift`, `flip x`), and build:

```bash
pixelsmith anim templates
pixelsmith anim new forge_logo --brief brief.json --master sprites/logo_master.pgrid --out anims/forge_logo
pixelsmith anim build anims/forge_logo/spec.json --keys-only   # 1. verify key poses first
pixelsmith anim build anims/forge_logo/spec.json               # 2. build full sheet, GIF, contact & diff
pixelsmith anim retime anims/forge_logo/spec.json --hold-extremes 1.6
```

`anim build` outputs a **contact sheet** to inspect pose consistency across every frame and a **diff sheet** (`magenta` = added pixels, `cyan` = removed) alongside consistency lint checks:

<p align="center">
  <img src="assets/forge_logo_contact.png" alt="8-frame contact sheet of the Pixelsmith forge logo">
</p>
<p align="center">
  <img src="assets/forge_logo_diff.png" alt="8-frame diff sheet showing per-step pixel changes">
</p>

Comparing choppy constant-speed motion vs. eased timing & overlap checked by `pixelsmith anim lint`:

<p align="center">
  <img src="assets/slime_idle_choppy.gif" width="128" alt="Choppy 4-frame idle">
  &nbsp;&nbsp;&nbsp;
  <img src="assets/slime_idle.gif" width="128" alt="Smooth 6-frame idle">
</p>

To lint loose PNG frames or a GIF from any external tool: `pixelsmith anim lint-frames FOLDER --style smooth`.

### 4. Export to Aseprite & Unity (plus Layered M1/M2/M3-A Workflow)

`anim build` writes `out/NAME.gif`, `out/NAME.png`, `out/NAME.json`, and `out/frames/*.png`:
- **Aseprite:** Open `NAME.gif` directly (imports all frames and frame durations) or open `frames/NAME_00.png`.
- **Unity:** Copy `NAME.png` + `NAME.json` into `Assets/`. Use Point filter, no compression, Multiple mode sliced by `cellWidth` × `cellHeight`, or use the optional experimental postprocessor in [`unity/`](unity/README.md) (details in [`references/unity-export.md`](skills/pixelsmith/references/unity-export.md)).

For multi-part rigs and overlapping limbs, see [`skills/pixelsmith/references/anatomy-and-layers.md`](skills/pixelsmith/references/anatomy-and-layers.md):
- **Semantic Anatomy (`M1`)**: `anatomy.json` + `.parts` distinguish **parts** (hierarchy, joints, attachment units, mirrors, contacts) from **render segments** (`layers.json` + `.segments` in `M2`), which route parts onto z-ordered layers with verified underpainting masks (`.mask`, inspected via 5-panel `pixelsmith layers preview`) so concealed bark/torso detail reveals cleanly when foreground limbs move.
- **Layered PNG Export & Manifest (`M3-A`)**: Running `pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o out_m3 --strict --require-lock` writes `manifest.json` (`pixelsmith-layer-manifest/1`), `frames/NAME_kk.png`, and `layers/<layer_id>/frame_NNN.png` alongside the standard sheet/GIF/contact/diff outputs, verifying **exact `0px` RGBA composite equivalence** across every frame and supporting `--hide-layer <id>` isolated replay checks.
- **Trust Boundaries**: Source inputs (`anatomy.json`, `layers.json`, `anatomy.lock.json`) and standalone `pixelsmith layers check-manifest` fail closed outside a repository unless `--workspace-root` is given (`trusted_workspace_root`), while `anim build -o <out>` uses a separate `isolated_export_root` verifier (POSIX pinned `dir_fd`/`os.rename`; Windows static symlink/junction checks via `os.replace`, non-race-free against concurrent local writers in shared temp folders).

## Command Summary

| Command | Purpose |
|---|---|
| `init` | Create project `style.json` (`--palette`, `--size`, `--ppu`) |
| `brief init / ask / set / show / check / prompt / fill` | Manage `brief.json` settings and compose reference prompts |
| `palette list / extract` | List presets (`sweetie16`, `pico8`, `gameboy`, `1bit`) or extract N colors |
| `clean` | Snap noisy/AI art to palette, remove border background, downscale to grid |
| `to-grid`, `from-grid`, `patch` | Convert PNG ↔ `.pgrid` and apply single patch files |
| `show`, `lint`, `diff` | Print coordinate windows, run static checks, compare two sprites |
| `anim new / build / retime / lint / lint-frames / templates` | Scaffold, build, retime, and lint animations (supports `--require-lock`, `--hide-layer`, `--workspace-root`) |
| `anatomy check / preview / lock` | Validate `anatomy.json`, render overlay preview, write Policy B lock |
| `layers propose / check / preview / check-manifest` | Propose/check `layers.json`, render 5-panel preview, verify standalone `manifest.json` |

## Notes & Limitations

- **Lint checks consistency, not art taste.** Always inspect the rendered contact sheets, 5-panel `layers preview`, and `.gif` previews visually (and blind-test smoothness via [`evals/blind_pack.py`](evals/README.md)); heuristic checks do not judge silhouette appeal or rotational arcs on their own.
- **Reference cleaning works best on flat backgrounds.** Pass `--size WxH` when an AI image has no true pixel grid, and prefer small hand-picked palettes over large auto-extracted ones.
- **File-based handoff & platform notes.** Exports standard `.gif`, `.png`, layered PNGs, and `.json` (tested on Windows with Python 3.14; POSIX `dir_fd` paths exercised both on POSIX hosts when available and via deterministic simulation on Windows; native `.aseprite` writing is deferred and CI-compiled Unity tests are not included).
- **Contributing & repo development:** Planned multi-step code changes use the workflow in [`prompts/`](prompts/README.md). Issues and PRs welcome—see [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT
