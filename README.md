# pixelsmith

**Engine-agnostic AI game-asset production system (CLI + AI agent skill) for designing, animating, validating, repairing, and packaging crisp pixel art and editable multi-layer Aseprite/Unity projects.**

[![CI](https://github.com/lightvu25/pixelsmith/actions/workflows/ci.yml/badge.svg)](https://github.com/lightvu25/pixelsmith/actions/workflows/ci.yml)
![version](https://img.shields.io/badge/version-1.2.0-brightgreen)
![python](https://img.shields.io/badge/python-3.12%2B-blue)
![license](https://img.shields.io/badge/license-MIT-blue)
![export](https://img.shields.io/badge/output-Form%20A%20%7C%20Form%20B%20%7C%20Form%20C%20.aseprite-orange)

<p align="center">
  <img src="assets/forge_logo.gif" width="192" alt="32x32 Pixelsmith forge logo animation built with pixelsmith">
</p>

<p align="center">
  <a href="#how-pixelsmith-works">How It Works Board</a> •
  <a href="#examples-showcase">Examples Showcase</a> •
  <a href="#install">Install</a> •
  <a href="#how-to-prompt">How to Prompt</a> •
  <a href="#cli-workflows">CLI Workflows</a> •
  <a href="#command-summary">Commands</a>
</p>

AI image generators output blurry edges and thousands of noisy colors, while LLM agents drift when redrawing frames from scratch. **pixelsmith** gives agents a deterministic workspace built on indexed text grids (`.pgrid`), coordinate-addressed frame patches (`.patch`), strict 9-domain visual contracts (`visual_plan.json`), declarative multi-layer scenes (`pixelsmith-scene/1`), and **Adaptive Exhaustive Multi-Frame QA** backed by nearest-neighbor visual evidence crops.

---

## How Pixelsmith Works

Pixelsmith separates **intent & visual contracts** from **pixel editing**, routes sprites, rigged characters, and multi-layer environments through one shared **Aseprite-parity compositor**, enforces deterministic contracts in code while leaving semantic/aesthetic judgment to AI and human review, and ships a verified three-form package (**Form A** composite PNG/GIF/APNG + sheet, **Form B** transparent per-layer PNGs + SHA-256 `manifest.json`, **Form C** native editable `.aseprite`).

```mermaid
flowchart TB
  subgraph S1["1. Visual Contract & Planning"]
    B["Brief & Style Contract - pixelsmith brief / init"]
    VP["9-Domain Visual Plan - pixelsmith plan check --strict"]
    B --> VP
  end

  subgraph S2["2. Authoring & Compositing Pipelines"]
    direction LR
    subgraph SP["Sprite & Rigged Track (M1 / M2 / M3-A)"]
      CLN["Master Grid & Clean - pixelsmith clean / to-grid"]
      RIG["Anatomy & Underpaint - anatomy / layers"]
      PAT["Patch & Motion Ops - anim build / motion / choreo"]
      CLN --> RIG --> PAT
    end
    subgraph SC["Declarative Scene Track (pixelsmith-scene/1)"]
      LAY["Layers, Masks & Anchored Bayer Dither"]
      DET["Sub-Layer Details[] & Rigid/Harmonic Operators"]
      CMP["Shared Aseprite-Parity Compositor"]
      LAY --> DET --> CMP
    end
  end

  subgraph S3["3. Hybrid QA Board (QA-1..QA-7, scene-qa-v3)"]
    ADAPT["Adaptive Exhaustive Multi-Frame Engine - 7 Orthogonal Caches + R=1/R=3 Delta"]
    CLS["Class A ENFORCE (T1/T2) vs Class B DETECT (T3) + QA-7 Temporal"]
    EVID["Visual Evidence, Trace & Repair - qa --evidence-dir / trace / repair"]
    ADAPT --> CLS --> EVID
  end

  subgraph S4["4. Verified Three-Form Export"]
    FA["Form A: Native PNG, GIF, APNG & Contact/Diff Sheets"]
    FB["Form B: Independent Layer PNGs & SHA-256 manifest.json"]
    FC["Form C: Native Editable Multi-Layer .aseprite"]
    VER["9-Point Integrity Verification - pixelsmith package verify"]
    FA --> VER
    FB --> VER
    FC --> VER
  end

  VP --> CLN
  VP --> LAY
  PAT --> ADAPT
  CMP --> ADAPT
  EVID --> FA
  EVID --> FB
  EVID --> FC
```

### Hybrid QA Enforcement Board (`QA-1`..`QA-7`)

Instead of trusting either blind numeric heuristics or visual eyeballing alone, every quality rule has an explicit owner:

| Stage | Inspect Scope | Class A: ENFORCE (`T1`/`T2` Fail) | Class B: DETECT (`T3` Warning + `--evidence-dir`) | Class C / Tier 4: AI & Human Review |
|---|---|---|---|---|
| **QA-1** Structural | Ownership, masks, rigs, attachments | `invalid-connectivity-policy`, `structural-attachment-broken`, `joint-gap`, `unowned-pixels` | `component-mask-empty`, unattached non-rigid limb cues | Construction logic (beams, joints, stylized abstraction) |
| **QA-2** Pixel & Color | Strict palette, connectivity, holes, orphans | `scene-palette-violation`, `material-color-violation`, `palette-exceeds-255` | `unexpected-alpha-hole` (exact 1px-rim + `allow_holes` + pixel-provenance alpha-dither), `disconnected-cluster`, `orphan-color-pixel`, `color-contamination` | Intentional sparkles, foliage tips, negative spaces vs. accidental defects |
| **QA-3** Material & Texture | Surface grammar, dithering, repetition | `material-deform-violation` | `excessive-checkerboard`, `repetitive-texture-pattern`, `cluster-anomaly` | Material readability at 1x and zoomed inspection |
| **QA-4** Composition & Space | Depth planes, detail density, perspective | `bg-depth-separation-weak`, `tile-seam-mismatch`, `ui-contrast-insufficient` | `uneven-detail-distribution`, `detail-hierarchy-shallow`, `silhouette-readability-1x` | Near-to-far detail balance, negative-space flow, focal read |
| **QA-5** Global Lighting | Primary/secondary/emissive sources | `lighting-contract-contradiction` | `lighting-direction-mismatch`, `shading-direction`, `pillow-shading` | Cast-shadow length, contact shadows, artistic mood lighting |
| **QA-6** Compositing | Post-stack visibility, blend seams | `empty-composite`, `layer-composite-mismatch`, `motion-layer-collision` | `composite-boundary-artifact` (zero blanket overlay exclusions; Bayer FP filter) | Overlap seams, occlusion clarity (`occluding_layers` vs. `self_eff_opacity=0`) |
| **QA-7** Cross-Format & Temporal | Form A/B/C parity & multi-frame loops | `package verify` (OD-F), `layers check-manifest`, `dynamic-detail-unanimated`, `static-detail-drift` | `loop-seam-continuity`, `dither-shimmer`, `pose-distinctness`, `arc-continuity`, `uniform-detail-motion` | Live `.gif`/`.apng` motion feel, Look-Round Review Pack, `.aseprite` editability |

---

## Examples Showcase

### Multi-Layer Animated Environments (`pixelsmith-scene/1`)

<table>
  <tr>
    <td align="center" width="50%">
      <strong>Golden Hour Valley</strong> (<code>640x360</code>, 24 frames, 14 layers)<br>
      <sub>24 sub-layer <code>details[]</code> (<code>wave_sway</code> oak crowns &amp; meadow grass, chimney smoke, rowboat <code>oscillate</code>, anchored horizon mist)</sub><br><br>
      <img src="examples/golden_hour_valley/out/golden_hour_valley.gif" width="420" alt="Golden Hour Valley 640x360 24-frame animated coastal sunset">
    </td>
    <td align="center" width="50%">
      <strong>Cyberpunk Neon Alley</strong> (<code>320x180</code>, 16 frames, 13 layers)<br>
      <sub>Rainy night 1-pt perspective, Bayer-dithered drifting alley haze, synced puddle neon reflections, HUD scanline &amp; <code>screen</code> rain</sub><br><br>
      <img src="examples/cyberpunk_neon_background/out/cyberpunk_neon_alley.gif" width="420" alt="Cyberpunk Neon Alley 320x180 16-frame animated rain scene">
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <strong>Clockwork Astronomical Console</strong> (<code>80x64</code> @ 3x, 8 frames)<br>
      <sub>Rev 4.1 sub-layer <code>details[]</code> promotion, spinning brass <code>pivot_rotate</code> gears, pendulums, and staggered <code>pixel_pulse</code> LEDs</sub><br><br>
      <img src="assets/clockwork_console_demo.gif" width="288" alt="Clockwork Console Demo 3x preview with rotating gears and pulsing indicator lamps">
    </td>
    <td align="center" width="50%">
      <strong>Botanical Greenhouse</strong> (<code>96x64</code> @ 3x, 8 frames)<br>
      <sub>Volumetric <code>sunlight</code> shafts, drifting Bayer <code>fog</code>, closed-loop spores (<code>particles</code>), blend modes &amp; 3-form <code>OD-F</code> package</sub><br><br>
      <img src="assets/greenhouse_demo.gif" width="288" alt="Greenhouse Demo 3x preview with volumetric sunlight, fog, and drifting spores">
    </td>
  </tr>
</table>

### Rigged Multi-Layer Characters & Core Sprites (`M1` / `M2` / `M3-A`)

<table>
  <tr>
    <td align="center" width="50%">
      <strong>Rigged Player — Sword Slash</strong> (<code>32x32</code>, <code>M1</code> + <code>M2</code> + <code>M3-A</code>)<br>
      <sub>6-part hierarchy (<code>anatomy.json</code>), underpaint reveal, 6-frame arc &amp; 5-panel layer verification</sub><br><br>
      <img src="examples/player_rigged/anims/sword_slash/out/sword_slash.gif" width="128" alt="Rigged player 6-frame sword slash animation">
      &nbsp;&nbsp;
      <img src="examples/player_rigged/out/layers_preview/layers_preview_5panel.png" width="240" alt="Player rigged 5-panel M2 layer and underpaint preview">
    </td>
    <td align="center" width="50%">
      <strong>Tree Enemy Remediated — Hide-Layer Parity</strong> (<code>48x48</code>)<br>
      <sub>Left: full composite <code>claw_strike_vslice</code>. Right: <code>--hide-layer front_arms</code> proving intact torso/root underpainting!</sub><br><br>
      <img src="examples/tree_enemy_remediated/anims/claw_strike_vslice/out/claw_strike_vslice.gif" width="128" alt="Tree enemy claw strike composite animation">
      &nbsp;&nbsp;
      <img src="examples/tree_enemy_remediated/anims/claw_strike_vslice/out/hidden_front_arms/claw_strike_vslice.gif" width="128" alt="Tree enemy claw strike with front_arms hidden revealing clean torso underpainting">
      &nbsp;&nbsp;
      <img src="examples/tree_enemy/out/layers_preview/layers_preview_5panel.png" width="144" alt="Tree enemy 5-panel M2 layer preview">
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <strong>Master Cleaning &amp; Solid Shading</strong><br>
      <sub>Noisy AI / downscaled input cleaned into an indexed palette-locked <code>.pgrid</code></sub><br><br>
      <img src="assets/forge_logo_master.png" width="120" alt="32x32 solid-shaded master sprite">
      &nbsp;&nbsp;&nbsp;&nbsp;
      <img src="assets/clean_before_after.png" height="120" alt="Noisy image cleaned into an indexed sprite">
    </td>
    <td align="center" width="50%">
      <strong>Timing &amp; Easing Comparison (<code>anim lint</code>)</strong><br>
      <sub>Choppy linear 4-frame loop (left) vs. eased 6-frame overlap verified by <code>pixelsmith anim lint</code> (right)</sub><br><br>
      <img src="assets/slime_idle_choppy.gif" width="112" alt="Choppy 4-frame slime idle">
      &nbsp;&nbsp;&nbsp;
      <img src="assets/slime_idle.gif" width="112" alt="Smooth 6-frame slime idle">
    </td>
  </tr>
</table>

### Runnable Examples Catalog

All 9 worked examples under [`examples/`](examples/) can be inspected, linted, verified, or exported into evidence packs directly:

| Example | Spec / Size | Highlights | Try It |
|---|---|---|---|
| [Golden Hour Valley](examples/golden_hour_valley/README.md) | `640x360`, 24f, 14L | Flagship 64-PPU sunset valley, 24 `details[]`, `visual_plan.json`, Form C `.aseprite` | `pixelsmith qa examples/golden_hour_valley/scene.json --evidence-dir out/ghv_ev` |
| [Cyberpunk Neon Alley](examples/cyberpunk_neon_background/README.md) | `320x180`, 16f, 13L | Rainy alley, synced puddle reflections, Bayer haze, `bg check` depth separation | `pixelsmith scene build examples/cyberpunk_neon_background/scene.json -o out/cyberpunk --apng --sheet --qa` |
| [Clockwork Console](examples/clockwork_console_demo/scene.json) | `80x64`, 8f, `details[]` | Promoted spinning gears (`pivot_rotate`), pendulums, `pixel_pulse`, strict `visual_plan` | `pixelsmith scene build examples/clockwork_console_demo/scene.json -o out/clockwork --visual-plan examples/clockwork_console_demo/visual_plan.json --qa` |
| [Greenhouse Demo](examples/greenhouse_demo/README.md) | `96x64`, 8f, 4+ layers | Volumetric `sunlight` shafts, drifting Bayer `fog`, closed-loop `particles` | `pixelsmith scene build examples/greenhouse_demo/scene.json -o out/greenhouse --apng --sheet --qa` |
| [Tree Enemy Remediated](examples/tree_enemy_remediated/) | `48x48`, 7f, `M1`/`M2`/`M3-A` | Multi-part rigged boss with `visual_plan.json`, `choreo`, &amp; remediated underpaint | `pixelsmith qa examples/tree_enemy_remediated/anims/claw_strike_vslice/spec.json` |
| [Tree Enemy (Baseline)](examples/tree_enemy/) | `48x48`, `M1`/`M2`/`M3-A` | Layered claw reach (`manifest.json` + `--hide-layer`), 5-panel preview | `pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o out/tree_m3 --strict --require-lock` |
| [Player Rigged](examples/player_rigged/) | `32x32`, `M1`/`M2`/`M3-A` | Sword slash &amp; breathing idle with isolated limb layers &amp; locked anatomy | `pixelsmith anim build examples/player_rigged/anims/sword_slash/spec.json -o out/player_m3 --strict --require-lock` |
| [Player (Single-Layer)](examples/player/) | `32x32`, 6f | Clean single-layer idle reference with `brief.json` &amp; key-pose workflow | `pixelsmith anim build examples/player/anims/idle/spec.json -o out/player` |
| [Slime](examples/slime/README.md) | `16x16`, 4f vs 6f | Minimal `.pgrid` + `.patch` starter comparing linear vs. eased idle motion | `pixelsmith anim lint examples/slime/anims/idle/spec.json --style smooth` |

---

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

### 3. Release assets vs. full repository source archive

- **Curated Release assets** (`*.whl`, `pixelsmith-skill-v*.zip`, `SHA256SUMS.txt`) contain only the minimal runtime components end users need—no tests, examples, evaluation corpora, or planning docs.
- **Full repository source** (GitHub's automatic `Source code` archives or `git clone`) includes the complete development tree (`tests/`, `examples/`, `evals/`, `fixtures/`, `prompts/`, `docs/plans/`, `.github/`):

```bash
git clone https://github.com/lightvu25/pixelsmith.git && cd pixelsmith
pip install .            # or pip install -e ".[dev]" for running pytest
pixelsmith --version

# Or copy the skill directly from a local clone:
cp -r skills/pixelsmith ~/.claude/skills/pixelsmith
cp -r skills/pixelsmith .agent/skills/pixelsmith
```

---

## How to Prompt

Once the skill is loaded, describe what you want—if anything required is missing, the agent uses `pixelsmith brief ask` and creates a `visual_plan.json` contract before drawing.

### Example prompts

- **Create & animate a sprite from scratch**
  > *"Make a 32x32 pixel art animation of a blacksmith hammer smashing an anvil with sparks. Use 10 colors, solid cel shading, selective non-black outlines, no outline on sparks, and a real radial swing arc. Put outputs in `forge_out/`."*

- **Clean up an AI-generated image & animate it**
  > *"Clean `knight_raw.png` into a 32x32 sprite with the `sweetie16` palette, remove the background, and build a smooth 6-frame walk cycle."*

- **Build a rigged multi-layer character (`M1`/`M2`/`M3-A`)**
  > *"Build a 48x48 boss sprite with `anatomy.json` parts, verified torso/arm underpainting in `layers.json`, a `visual_plan.json` contract, and a 7-frame claw strike exported as layered PNGs plus an interactive review pack."*

- **Compose a multi-layer animated environment & export to Aseprite**
  > *"Build a 320x180 16-frame rainy cyberpunk street using `pixelsmith-scene/1` with anchored Bayer fog, independent window `details[]`, synced puddle reflections, Form A/B/C `.aseprite` output, and `--evidence-dir` QA crops."*

- **Diagnose & surgically repair defects on an existing animation**
  > *"Run `pixelsmith qa` with `--evidence-dir` on `scene.json`, trace any orphan pixel with `pixelsmith trace`, declare intentional smoke scatter explicitly, and apply a bounded patch verified with `pixelsmith repair check`."*

### Prompting tips & Execution Profiles

1. **Specify canvas size, PPU, and palette count** (`16x16`, `32x32`, `320x180`; `8`–`28` colors or `sweetie16`, `pico8`, `gameboy`). Fewer colors and **solid cel shading** read sharpest at 1x.
2. **State outline & shading rules**: `selective` (darker shade of each material, no pure black), `single_color`, or `lineless`.
3. **Describe motion physically**: e.g. *"rotate the hammer arm around the elbow on a circular arc"*, *"stagger canopy sway phases"*, or *"use spring lag on the scarf"*.
4. **Pick a style & profile**: `smooth`, `snappy`, `limited`, or `sketch`; pass `--profile iterate|review|deliver` (or `quick|standard|advanced|export`) on `pixelsmith anim build`, `pixelsmith anim lint`, `pixelsmith lint`, and `pixelsmith clean`.
5. **Inspect visual checkpoints early**: review Frame 0 master art, `--keys-only` key poses, 5-panel `layers preview`, and `--evidence-dir` crops before final polish.

---

## CLI Workflows

### 1. Brief, Style & 9-Domain Visual Plan

```bash
pixelsmith init . --palette sweetie16 --size 32x32 --ppu 32
pixelsmith brief init
pixelsmith brief set description="blacksmith hammer and anvil" size=32x32 palette=sweetie16 outline=selective style=smooth
pixelsmith plan init --brief brief.json --style style.json -o visual_plan.json
pixelsmith plan check visual_plan.json --strict
```

`visual_plan.json` (`pixelsmith-visual-plan/1`) captures global coherence (`scene_coherence`, `planes.depth_density`, `materials`, `semantic_components`, `structural_attachments`, `detail_hierarchy`, multi-source `palette_light.lighting`, and `pixel_grammar` allowlists) so every component conforms to one shared visual contract.

### 2. Build or Clean the Master Sprite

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

### 3. Animate by Patching, Motion Operators & Linting

Scaffold an animation (`idle`, `walk`, `run`, `attack`, `hurt`, `death`, or `custom`), author frame `.patch` files (`move`, `copy`, `at`, `set`, `fill`, `replace`, `shift`, `flip x`) or procedural `motion_plan.json` operators (`anchored_shear`, `squash_stretch`, `wave_ripple`, `micro_motion`, `motion_field`), and build:

```bash
pixelsmith anim templates
pixelsmith anim new forge_logo --brief brief.json --master sprites/logo_master.pgrid --out anims/forge_logo
pixelsmith anim build anims/forge_logo/spec.json --keys-only
pixelsmith anim build anims/forge_logo/spec.json
pixelsmith anim retime anims/forge_logo/spec.json --hold-extremes 1.6
```

`anim build` outputs a **contact sheet** and **diff sheet** (`magenta` = added pixels, `cyan` = removed, plus motion-compensated `*_mcdiff.png` in advanced profiles):

<p align="center">
  <img src="assets/forge_logo_contact.png" alt="8-frame contact sheet of the Pixelsmith forge logo">
</p>
<p align="center">
  <img src="assets/forge_logo_diff.png" alt="8-frame diff sheet showing per-step pixel changes">
</p>

To lint loose PNG frames or a GIF from any external tool: `pixelsmith anim lint-frames FOLDER --style smooth`.

### 4. Rigged Multi-Layer Characters (`M1` / `M2` / `M3-A`) & Choreography

- **Semantic Anatomy (`M1`):** `anatomy.json` + `.parts` enforce part ownership, joints, attachment contacts, sockets, and `anatomy.lock.json` (`pixelsmith anatomy check` / `preview` / `lock`).
- **Render Layers & Underpainting (`M2`):** `layers.json` + `.segments` + `.mask` route parts onto z-ordered layers with verified underpainting (`pixelsmith layers propose` / `check` / `preview`), preventing missing torso/bark gaps when foreground limbs swing.
- **Layered Export & Choreography (`M3-A`):** `pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o out_m3 --strict --require-lock` writes `manifest.json`, flattened frames, and independent `layers/<id>/frame_NNN.png` with exact `0px` RGBA equivalence plus `--hide-layer <id>` replay checks. Validate beats/silhouettes with `pixelsmith choreo check` / `silhouettes` / `review-pack`.

### 5. Declarative Multi-Layer Scenes (`pixelsmith-scene/1`) & Three-Form `.aseprite` Packaging

`pixelsmith-scene/1` (`scene.json`) composes static/animated `.pgrid`, `.png`, sprite animations, volumetric `sunlight`, `fog`, `lighting`, closed-loop `particles`, and `post_processing` layers, plus hierarchical sub-layer `details[]` (`oscillate`, `pivot_rotate`, `brightness_pulse`, `pixel_pulse`, `wave_sway`, `wrap_drift`, `dither_pulse`, `opacity_pulse`, `palette_cycle`, `ramp_shift`, `offset_frames`) with exact Aseprite blend parity and layer-anchored Bayer dithering:

```bash
pixelsmith scene check examples/clockwork_console_demo/scene.json --visual-plan examples/clockwork_console_demo/visual_plan.json --strict
pixelsmith scene build examples/clockwork_console_demo/scene.json -o out/clockwork --visual-plan examples/clockwork_console_demo/visual_plan.json --apng --sheet --qa
pixelsmith package verify out/clockwork
```

Outputs a three-form verified package (`OD-F`):
- **Form A:** composite `NAME.png`, `NAME.gif`, optional `NAME.apng`, `NAME_sheet.png` + `.json`, and `composite_frames/*.png`
- **Form B:** `layers/<id>/...` independent transparent PNGs + SHA-256 `manifest.json` (`pixelsmith-asset-manifest/2`)
- **Form C:** native editable multi-layer 32-bit RGBA `.aseprite` (`aseprite_io.py`, plus optional `--aseprite-cli` live round-trip 0px parity verification)

### 6. Adaptive Exhaustive Multi-Frame QA (`scene-qa-v3`), Evidence Export, Trace & Bounded Repair

`pixelsmith qa`, `pixelsmith scene check`, and `pixelsmith scene build --qa` run static QA-1..QA-6 across **every distinct rendered state across all frames** via 7 dependency-hashed caches (`layer_qa`, `layer_hole`, `layer_island`, `hole_occlusion`, `region_mat`, `attach`, `composite_qa`) and bit-exact `R=1`/`R=3` delta rescanning—while keeping explicit opt-in connectivity (`connectivity_policy`), 3-layer `allow_holes` scoping, and per-frame pixel-provenance alpha-dither masks intact:

```bash
# Run QA + export nearest-neighbor zoomed crops, per-frame overviews, and evidence_index.json
pixelsmith qa examples/clockwork_console_demo/scene.json --visual-plan examples/clockwork_console_demo/visual_plan.json --evidence-dir out/evidence --evidence-scale 6 --evidence-max-clusters 0

# Trace exact source/patch provenance of a suspect pixel before editing
pixelsmith trace anims/forge_logo/spec.json --frame f01 --at 16,12

# Edit safely inside a bounded repair scope without regressing approved base art
pixelsmith repair snapshot anims/forge_logo/spec.json -o before.npz
pixelsmith repair check anims/forge_logo/spec.json --scope repair_scope.json --before before.npz
```

### 7. Specialized Game-Asset Validators & Engine Handoff

- **Tilemaps / Backgrounds / UI / VFX:** `pixelsmith tile check`, `pixelsmith bg check` (BG/MG/FG Lab depth separation & seamless edges), `pixelsmith ui check` (nine-slice & contrast), `pixelsmith vfx check` (emissive ramp hierarchy).
- **Aseprite:** Open the generated Form C `.aseprite` directly with intact layers and frame durations, or import external `.aseprite` files with `pixelsmith import-aseprite`.
- **Unity:** Import `NAME.png` + `NAME.json` (or `out/layers/`) into `Assets/` with Point filtering, no compression, and `Multiple` sprite slicing—details in [`skills/pixelsmith/references/unity-export.md`](skills/pixelsmith/references/unity-export.md).

---

## Command Summary

| Command | Purpose |
|---|---|
| `init` | Create project `style.json` (`--palette`, `--size`, `--ppu`) |
| `brief init / ask / set / show / check / prompt / fill` | Manage `brief.json` settings and compose generation prompts |
| `plan init / check / show / route / verify-master-gate` | Create & strictly validate 9-domain `visual_plan.json` contracts and master locks |
| `palette list / extract` | List built-in presets (`sweetie16`, `pico8`, `gameboy`, `1bit`) or extract N colors from art |
| `ref pick / analyze / convert` | Select local reference visuals, inspect Lab materials/clusters, convert PNG refs to `.pgrid` |
| `clean` | Snap noisy/AI art to locked palette, remove border background, downscale to pixel grid |
| `to-grid`, `from-grid`, `patch` | Convert PNG to/from `.pgrid` and apply coordinate-addressed `.patch` edits |
| `show`, `lint`, `diff` | Print coordinate windows, run static checks, diff two grids |
| `anim new / build / retime / lint / lint-frames / templates` | Scaffold, build, retime, and lint `.patch` animations (`--require-lock`, `--hide-layer`, `--profile`) |
| `motion init / check / bake` | Validate & bake procedural `motion_plan.json` displacement operators into clean `.pgrid` patches |
| `anatomy check / preview / lock` | Validate `anatomy.json` rigs, render overlay previews, write Policy B `anatomy.lock.json` |
| `layers propose / check / preview / check-manifest` | Validate `layers.json` underpainting, render 5-panel preview, verify standalone `manifest.json` |
| `choreo init / check / silhouettes / verify-acceptance / review-pack` | Author multi-frame choreography specs, check action distinctness, export HTML review packs |
| `scene check / build` | Check & build `pixelsmith-scene/1` packages with Form A/B/C `.aseprite` & optional `--evidence-dir` |
| `qa` | Unified 4-tier hybrid QA across `.pgrid`, `spec.json`, and `scene.json` (`--strict`, `--ignore`, `--evidence-dir`) |
| `trace` | Trace pixel/cluster lineage across frames and patch operations to identify root edits |
| `repair snapshot / check` | Enforce bounded repair scopes without regressing downstream/base frames |
| `package verify` | Run 9-point `OD-F` package integrity check + optional live Aseprite CLI 0px parity |
| `import-aseprite` | Inspect/extract frames & layer PNGs from existing `.aseprite` source files |
| `tile check`, `bg check`, `ui check`, `vfx check` | Domain-specific checks for tilesets, parallax backgrounds, nine-slice UI contrast, and VFX ramps |

---

## Notes & Limitations

- **QA checks consistency & structure, not artistic taste.** Always review rendered contact sheets, 5-panel `layers preview` renders, `--evidence-dir` crops, and `.gif`/`.apng` playback visually (and blind-rate smoothness via [`evals/blind_pack.py`](evals/README.md)); heuristic detectors flag anomalies with confidence levels rather than auto-deleting or auto-recoloring ambiguous pixels.
- **Reference cleaning works best on flat backgrounds.** Pass `--size WxH` when an AI image has no true pixel grid, and prefer small hand-picked palettes over large auto-extracted ones.
- **File-based handoff & platform notes.** Native Form C 32-bit RGBA `.aseprite` export works directly alongside `.gif`, `.apng`, layered PNGs, and JSON manifests; live Aseprite CLI 0px round-trip verification (`--aseprite-cli`) is optional. Tested on Windows with Python 3.14; trust-boundary export verification uses POSIX pinned `dir_fd`/`os.rename` on POSIX hosts (exercised via simulation on Windows) and static symlink/junction checks with `os.replace` on Windows.
- **Contributing & repo development:** Planned multi-step code changes follow the three-phase workflow in [`prompts/`](prompts/README.md). Issues and PRs welcome—see [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT
