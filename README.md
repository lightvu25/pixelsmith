# pixelsmith

**Engine-agnostic AI pixel-art production CLI and agent skill for designing, animating, validating, and exporting crisp sprites and editable multi-layer `.aseprite` / Unity projects.**

[![CI](https://github.com/lightvu25/pixelsmith/actions/workflows/ci.yml/badge.svg)](https://github.com/lightvu25/pixelsmith/actions/workflows/ci.yml)
![version](https://img.shields.io/badge/version-1.2.0-brightgreen)
![python](https://img.shields.io/badge/python-3.12%2B-blue)
![license](https://img.shields.io/badge/license-MIT-blue)
![export](https://img.shields.io/badge/output-Form%20A%20%7C%20Form%20B%20%7C%20Form%20C%20.aseprite-orange)

<p align="center">
  <img src="assets/forge_logo.gif" width="160" alt="32x32 Pixelsmith forge logo animation built with pixelsmith">
</p>

<p align="center">
  <a href="#how-pixelsmith-works">How It Works</a> •
  <a href="#examples">Examples</a> •
  <a href="#install">Install</a> •
  <a href="#quick-start">Quick Start</a> •
  <a href="#commands">Commands</a>
</p>

**pixelsmith** replaces blurry AI generations and frame-to-frame drift with a deterministic workspace: indexed text grids (`.pgrid`), coordinate-addressed frame patches (`.patch`), declarative multi-layer scenes (`pixelsmith-scene/1`), shared spatial motion fields, and native Aseprite-parity export.

---

## How Pixelsmith Works

1. **Plan & Lock Contracts:** Capture intent in `brief.json` and `visual_plan.json` (palette, depth planes, materials, attachments, and lighting rules).
2. **Author & Animate Deterministically:** Paint or clean master `.pgrid` sprites, rig multi-layer characters (`anatomy.json` + verified underpainting in `layers.json`), or compose multi-layer scenes (`scene.json`) with shared spatial wind/water fields, RK4 spring physics, depth-occluded lighting, cast shadows, planar reflections, and anchored Bayer dithering.
3. **Validate & Repair:** Run 4-tier hybrid QA (`QA-1`..`QA-7`) for deterministic invariants, motion-coverage integrity, and temporal churn/A-B-A diagnostics, backed by nearest-neighbor `--evidence-dir` crops, HTML review packs, pixel-lineage `trace`, and bounded `repair`.
4. **Export Verified Three-Form Packages:** Every build outputs **Form A** (native PNG, GIF, APNG, spritesheet), **Form B** (independent per-layer PNGs + SHA-256 `manifest.json`), and **Form C** (native editable multi-layer `.aseprite`) verified via `pixelsmith package verify`.

---

## Examples

### Multi-Layer Animated Scenes (`pixelsmith-scene/1`)

<table>
  <tr>
    <td align="center" width="50%">
      <strong>Golden Hour Valley</strong> (<code>640x360</code>, 24f, 14 layers)<br>
      <img src="examples/golden_hour_valley/out/golden_hour_valley.gif" width="400" alt="Golden Hour Valley 640x360 animated sunset">
    </td>
    <td align="center" width="50%">
      <strong>Cyberpunk Neon Alley</strong> (<code>320x180</code>, 16f, 13 layers)<br>
      <img src="examples/cyberpunk_neon_background/out/cyberpunk_neon_alley.gif" width="400" alt="Cyberpunk Neon Alley 320x180 animated rain scene">
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <strong>Clockwork Console</strong> (<code>80x64</code> @ 3x, 8f)<br>
      <img src="assets/clockwork_console_demo.gif" width="240" alt="Clockwork Console Demo">
    </td>
    <td align="center" width="50%">
      <strong>Botanical Greenhouse</strong> (<code>96x64</code> @ 3x, 8f)<br>
      <img src="assets/greenhouse_demo.gif" width="240" alt="Greenhouse Demo">
    </td>
  </tr>
</table>

### Rigged Characters & Sprites (`M1` / `M2` / `M3-A`)

<table>
  <tr>
    <td align="center" width="50%">
      <strong>Rigged Player — Sword Slash</strong> (<code>32x32</code>)<br>
      <img src="examples/player_rigged/anims/sword_slash/out/sword_slash.gif" width="112" alt="Rigged player sword slash">
      &nbsp;&nbsp;
      <img src="examples/player_rigged/out/layers_preview/layers_preview_5panel.png" width="220" alt="Player rigged 5-panel layer preview">
    </td>
    <td align="center" width="50%">
      <strong>Tree Enemy — Hide-Layer Underpaint Parity</strong> (<code>48x48</code>)<br>
      <img src="examples/tree_enemy_remediated/anims/claw_strike_vslice/out/claw_strike_vslice.gif" width="112" alt="Tree enemy claw strike">
      &nbsp;&nbsp;
      <img src="examples/tree_enemy_remediated/anims/claw_strike_vslice/out/hidden_front_arms/claw_strike_vslice.gif" width="112" alt="Tree enemy with front_arms hidden revealing torso underpainting">
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <strong>Reference Cleaning</strong> (<code>pixelsmith clean</code>)<br>
      <img src="assets/forge_logo_master.png" width="104" alt="32x32 master sprite">
      &nbsp;&nbsp;
      <img src="assets/clean_before_after.png" height="104" alt="Noisy image cleaned into an indexed sprite">
    </td>
    <td align="center" width="50%">
      <strong>Timing &amp; Easing</strong> (<code>pixelsmith anim lint</code>)<br>
      <img src="assets/slime_idle_choppy.gif" width="104" alt="Choppy 4-frame slime idle">
      &nbsp;&nbsp;
      <img src="assets/slime_idle.gif" width="104" alt="Smooth 6-frame slime idle">
    </td>
  </tr>
</table>

Explore all runnable examples under [`examples/`](examples/) (`golden_hour_valley`, `cyberpunk_neon_background`, `clockwork_console_demo`, `greenhouse_demo`, `morning_park_sunrise`, `tree_enemy_remediated`, `player_rigged`, `player`, `slime`).

---

## Install

Requires **Python 3.12+** (`Pillow>=10.0` and `numpy>=1.24` install automatically).

### From GitHub Releases (Recommended)

```bash
# 1. Install the Python CLI wheel from GitHub Releases
pip install pixelsmith-<version>-py3-none-any.whl
pixelsmith --version

# 2. Extract the AI agent skill ZIP into your agent's skills folder
unzip pixelsmith-skill-v<version>.zip -d ~/.claude/skills/   # Claude Code
unzip pixelsmith-skill-v<version>.zip -d .agent/skills/      # Gemini / Antigravity
```

> `pixelsmith-skill-v<version>.zip` contains only `SKILL.md` and `references/`; install the CLI wheel above so your agent can run `pixelsmith` commands.

### From Source

```bash
git clone https://github.com/lightvu25/pixelsmith.git && cd pixelsmith
pip install -e ".[dev]"
cp -r skills/pixelsmith ~/.claude/skills/pixelsmith
```

---

## Quick Start

### Example Agent Prompts

- **Sprite & animation:** *"Create a 32x32 blacksmith hammer smashing an anvil with 10 colors, solid cel shading, selective outlines, and a smooth 6-frame swing arc in `forge_out/`."*
- **Clean AI art:** *"Clean `knight_raw.png` to a 32x32 `sweetie16` sprite, remove the background, and build a 6-frame walk cycle."*
- **Animated scene:** *"Build a 320x180 16-frame rainy cyberpunk street in `pixelsmith-scene/1` with anchored Bayer mist, synced puddle reflections, Form A/B/C `.aseprite` export, and `--evidence-dir` QA crops."*

### Core CLI Flow

```bash
# Project & visual contract
pixelsmith init . --palette sweetie16 --size 32x32 --ppu 32
pixelsmith brief init && pixelsmith plan init --brief brief.json --style style.json -o visual_plan.json
pixelsmith plan check visual_plan.json --strict

# Clean/inspect master sprite & animate via patches
pixelsmith clean raw_ref.png -o sprites/hero.pgrid --brief brief.json
pixelsmith anim new idle --brief brief.json --master sprites/hero.pgrid --out anims/idle
pixelsmith anim build anims/idle/spec.json && pixelsmith anim lint anims/idle/spec.json --style smooth

# Build multi-layer scene, run QA + review pack, verify three-form package
pixelsmith scene build examples/clockwork_console_demo/scene.json -o out/clockwork --apng --sheet --qa
pixelsmith qa examples/clockwork_console_demo/scene.json --evidence-dir out/evidence
pixelsmith package verify out/clockwork
```

For Unity spritesheet / layer import settings, see [`skills/pixelsmith/references/unity-export.md`](skills/pixelsmith/references/unity-export.md).

---

## Commands

| Command | Purpose |
|---|---|
| `init`, `brief`, `plan`, `palette`, `ref` | Initialize project style, briefs, 9-domain `visual_plan.json`, palettes, and references |
| `clean`, `to-grid`, `from-grid`, `patch`, `show`, `lint`, `diff` | Convert, clean, inspect, lint, and coordinate-patch `.pgrid` sprites |
| `anim`, `motion`, `choreo` | Scaffold/build/retime/lint `.patch` animations, bake procedural motion, generate choreography & review packs |
| `anatomy`, `layers` | Rig multi-part `anatomy.json` locks and verify `layers.json` underpainting & 5-panel previews |
| `scene check / build`, `package verify`, `import-aseprite` | Build & verify `pixelsmith-scene/1` Form A/B/C `.aseprite` packages and import `.aseprite` files |
| `qa`, `trace`, `repair` | Unified 4-tier QA with `--evidence-dir` crops, pixel provenance tracing, and bounded repair checks |
| `tile check`, `bg check`, `ui check`, `vfx check` | Domain validators for tilesets, parallax depth separation, nine-slice UI contrast, and VFX ramps |

---

## Notes & License

- **Visual review stays essential:** Automated QA checks structure, coverage, and temporal stability, not artistic taste—always inspect native 1x playback, review packs, and blind comparisons ([`evals/blind_pack.py`](evals/README.md)).
- **Platform & handoff:** Exports native 32-bit RGBA `.aseprite` directly (live `--aseprite-cli` 0px parity verification is optional). Tested on Windows with Python 3.14 alongside POSIX trust-boundary checks.
- **Contributing:** See [CONTRIBUTING.md](CONTRIBUTING.md) and [`prompts/`](prompts/README.md).
- **License:** MIT
