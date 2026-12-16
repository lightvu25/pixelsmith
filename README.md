# pixelsmith

**Engine-agnostic AI pixel-art production CLI and agent skill for designing, animating, validating, and exporting crisp sprites and editable multi-layer `.aseprite` / Unity projects.**

[![CI](https://github.com/lightvu25/pixelsmith/actions/workflows/ci.yml/badge.svg)](https://github.com/lightvu25/pixelsmith/actions/workflows/ci.yml)
![version](https://img.shields.io/badge/version-1.6.0-brightgreen)
![python](https://img.shields.io/badge/python-3.12%2B-blue)
![license](https://img.shields.io/badge/license-MIT-blue)
![export](https://img.shields.io/badge/output-Form%20A%20%7C%20Form%20B%20%7C%20Form%20C%20.aseprite-orange)

<p align="center">
  <img src="assets/forge_logo.gif" width="160" alt="32x32 Pixelsmith forge logo animation built with pixelsmith">
</p>

<p align="center">
  <a href="#how-pixelsmith-works">How It Works</a> •
  <a href="#whats-new-in-v160">What's New in v1.6.0</a> •
  <a href="#examples">Examples</a> •
  <a href="#install">Install</a> •
  <a href="#quick-start">Quick Start</a> •
  <a href="#commands">Commands</a>
</p>

**pixelsmith** replaces blurry AI generations and frame-to-frame drift with a deterministic workspace: EN/VI prompt-to-contract compilation (`pixelsmith-work-order/1`), indexed text grids (`.pgrid`), coordinate-addressed frame patches (`.patch`), `12+`-frame smooth templates with palette-locked rotation & combat VFX, `pixelsmith-rig25d/1` articulated rigs, declarative multi-layer scenes (`pixelsmith-scene/1`), read-only Definition-of-Done gating (`pixelsmith gate`), and native Aseprite-parity export.

---

## How Pixelsmith Works

1. **Compile Intent & Lock Contracts:** Compile EN/VI prompts into non-blocking `work_order.json` deliverables via `pixelsmith spec compile` / `spec resolve` (enforcing `12+` frames, `volumetric_2d`, HD native downscaling, and Aseprite handoff-only policy), then lock `brief.json` and `visual_plan.json`.
2. **Author, Draft & Rig Deterministically:** Paint or clean master `.pgrid` sprites, scaffold `12+` frame animations (`anim new --with-contracts`), draft eased key-to-key in-betweens (`anim draft`), rotate limbs (`rotate_part`), stamp ephemeral combat VFX (`vfx_*`), or rasterize 2.5D articulated rigs (`rig init` / `rig draft`) and multi-layer scenes (`scene.json`).
3. **Validate & Gate Delivery:** Run 4-tier hybrid QA (`QA-1`..`QA-7`) including whole-body anti-stiffness, 3D depth/ground-contact, `--evidence-dir` crops, HTML review packs, and the read-only Definition-of-Done gate (`pixelsmith gate --profile deliver`).
4. **Export Verified Three-Form Packages:** Scene builds (`pixelsmith scene build`) output **Form A** (native `1x` PNG/GIF, plus optional `--apng`, `--sheet`, and `--export-scale K` sidecars), **Form B** (per-layer PNGs + SHA-256 `manifest.json` verified via `pixelsmith package verify`), and **Form C** (native editable `.aseprite`), while layered `anim build --aseprite` exports `layers/` + `pixelsmith-layer-manifest/1` verified via `pixelsmith layers check-manifest`.

---

## What's New in v1.6.0

- **Mode M Soft Mold (`mold.py`, `cage25d.py`, `pixelsmith mold`):** Adds pure-Python `pixelsmith-mold/1` (`mode: "master_cage25d"`) with 3-segment Bézier spine flexion, child-propagated directional squash/stretch, 2-bone IK limbs, 3D rigid weapon projection, vectorized contour-preserving MLS soft warp, cylinder-yaw UV shifting, swept-volume smear hulls, analytic Layer-2 normal synthesis, and `pixelsmith mold init|check|inspect|bake` (`rig draft --skin-master --mode soft-mold`).
- **Dynamic Per-Frame Z-Order End-to-End:** Adds `FrameSpec.layer_z_override` across M2 compositing, depth-shielding predicates, `UNDERPAINT_REVEAL` provenance, Tier-1 QA, `--hide-layer` replay, `manifest.json` `"z_order"`, and `.aseprite` cel `z_index` round-trips (`0px` diff).
- **Pass-3 2D Creative Polish DSL (`polish2d.py`):** Runs `limb_smear`, `sculpt_ribbon`, `sculpt_contour`, `relight_clusters`, `vfx_speed_lines`, `impact_flash`, and `pixel_craft_clean` through `FrameSpec.override_patch` with `polish:*` provenance and post-Pass-3 `--normal-maps` parity.
- **Intent-Aware Frame-Role QA & Strict `deliver` Anti-Stiffness Gate:** Adds bounded M1/M2/`animlint` exemptions for declared `breakdown_smear` / `impact_squash` / `overshoot` frames, `excessive-deform-role-ratio` anti-gaming guard, and 6 Era-1/Era-2 checks (`part-missing`, `weapon-limb-length-drift`, `uncontrolled-calm-shimmer`, `rigid-spine-in-dynamic-motion`, `disconnected-attack-smear`, `weak-attack-anticipation-or-impact`) calibrated at `8/8` on frozen `evals/corpus/held_out_v16/` and enforced as Tier-2 FAIL on `gate --profile deliver` (`choreography.json` `part_roles["torso"]="quiet"` opts out stoic/mechanical rigs).

### Previous: v1.5.1

- **Dead Cells-Style Tangent-Space Normal Maps (`normal-map`, `--normal-maps`):** Synthesize pure-Python OpenGL `+Y`-up normal maps (`O(H*W)` distance transform + micro-relief + flat `(128,128,255)` VFX) with Unity 2D URP `_NormalMap` secondary-texture metadata, analytic `rig25d` caching, `export_{K}x/` scaled normals, and Tier-1 0px alpha-parity gating.
- **High-Detail Surface Craft, Scale3x RotSprite & `--skin-master`:** Adds vectorized UV-locked `2×2` micro-detail clusters, depth AO, and stepped rim lighting in `rig25d`, Scale3x `method rotsprite` rotation with aliasing orphan despeckling (`rotate.py`), and `rig draft --skin-master` (`base: "f0"` single-resample Rigid & Split-Ready 2-bone IK rigs).
- **Crunchy High-to-Low Combat VFX & Verified Showcases (`showcase`):** Adds `vfx_smear_fan`, `vfx_speed_lines`, `--over`, and `style serrated|splash|slash_hit|wisp|pushoff`, high-to-low `rig25d` attack presets with `~2.5×` hit-stop, MIT schematics `VR-006..VR-007`, and `pixelsmith showcase` (`--name`, `--normal-side-by-side`, `--verify`) with hero Frame-0 verification.
- **Empirically Calibrated Craft QA & Gate Enforcement:** Enforces `low-detail-large-part`, `attack-missing-smear-trail`, `attack-cramped-reach`, `torso-teleport-spike`, `loop-seam-exceeds-step`, provenance-scoped `deform-shimmer-budget`, `collapse-mass-loss`, `trailing-static-pad`, Tier-1 normal parity, and Tier-2 `*_showcase.gif` verification.

### Previous: v1.5.0

- **Prompt-Independent Spec Compiler (`spec compile|resolve`):** Splits EN/VI prompts into characters-before-scenes `pixelsmith-work-order/1` deliverables with interactive/non-blocking defaults, `12+`-frame character cycles (`16+` for `attack_enemy`, `14+` for `death`), `1920x1080 -> 480x270 @ 4x` scene scaling, `volumetric_2d` planning, and `aseprite_policy="handoff_only"`.
- **Rotation, Ephemeral VFX & Eased In-Betweens:** Adds palette-locked 3×3 outline-priority `rotate_part` / `rotate_segment` with seam welding and cumulative state (`rotate.py`), `vfx_smear_arc` / `vfx_swoosh` / `vfx_impact` / `vfx_dust` / `vfx_clear` on `ephemeral_vfx: true` targets (`vfx_ops.py`, `LINEAGE_VFX_SMEAR = 8`), and automated key-to-key easing (`pixelsmith anim draft`) while preserving `STYLE_CHECKS["smooth"]["min_frames"] == 6` for legacy specs.
- **Anti-Stiffness & 3D Depth QA + Definition-of-Done `gate`:** Adds Tier-2/Tier-3 checks (`frozen-torso-in-active-motion`, `single-limb-only-motion`, calibrated `high-frame-static-inflation`, `attack-missing-vfx-or-arc`, `receding-limb-contrast-flat`, `bg-flat-depth-planes`, `bg-missing-ground-contact`), additive `--export-scale K` (`export_{K}x/` sidecars), and read-only `pixelsmith gate --profile deliver` (`VALIDATION_REPORT.md`, Tier-4 stays `PENDING_HUMAN_REVIEW`).
- **2.5D Rig Drafter, MIT Schematics & Evaluation:** Adds `pixelsmith rig init|check|draft` (`pixelsmith-rig25d/1` for `humanoid`, `heavy_boss`, `quadruped`, `slime_blob`, `--deform`/`deform_clear` `LINEAGE_LOCAL_DEFORM = 10`, Z-buffered capsule rasterizer emitting editable M2 projects), 5 MIT pose schematics (`VR-001..VR-005`), synthetic offline benchmarks ([`evals/short_prompt_bench.py`](evals/short_prompt_bench.py), `evals/corpus/held_out_v15/`), and `kind="scene"` (`NOT_APPLICABLE` motion axis) support in [`evals/score_9axis.py`](evals/score_9axis.py).

---

## Examples

### Multi-Layer Animated Scenes (`pixelsmith-scene/1`)

<table>
  <tr>
    <td align="center" colspan="2">
      <strong>Botanical Research Biodome</strong> (<code>480x270</code>, 72f @ 12 FPS, 31 layers, 58 colors — 124 articulated botanical segments &amp; slow unidirectional mist)<br>
      <img src="assets/botanical_biodome.gif" width="760" alt="Botanical Research Biodome 480x270 72-frame animated pixel-art conservatory scene">
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <strong>Golden Hour Valley</strong> (<code>640x360</code>, 24f, 14 layers)<br>
      <img src="assets/golden_hour_valley.gif" width="400" alt="Golden Hour Valley 640x360 animated sunset">
    </td>
    <td align="center" width="50%">
      <strong>Cyberpunk Neon Alley</strong> (<code>320x180</code>, 16f, 13 layers)<br>
      <img src="assets/cyberpunk_neon_alley.gif" width="400" alt="Cyberpunk Neon Alley 320x180 animated rain scene">
    </td>
  </tr>
  <tr>
    <td align="center" colspan="2">
      <strong>Clockwork Console</strong> (<code>80x64</code> @ 3x, 8f)<br>
      <img src="assets/clockwork_console_demo.gif" width="240" alt="Clockwork Console Demo">
    </td>
  </tr>
</table>

### Multi-Scale Character Animation Showcases (`16x16` – `128x128`)

<table>
  <tr>
    <td align="center" width="50%">
      <strong>Celestial Archmage</strong> (<code>128x128</code>, 11 animations)<br>
      <img src="assets/celestial_archmage.gif" width="400" alt="Celestial Archmage 128x128 11-animation showcase reel">
    </td>
    <td align="center" width="50%">
      <strong>Moonblade Sentinel</strong> (<code>64x64</code> lineless, 10 animations)<br>
      <img src="assets/moonblade_sentinel.gif" width="400" alt="Moonblade Sentinel 64x64 lineless 10-animation showcase grid">
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <strong>Arcane Mechanist</strong> (<code>32x32</code>, 8 animations)<br>
      <img src="assets/arcane_mechanist.gif" width="400" alt="Arcane Mechanist 32x32 8-animation showcase grid">
    </td>
    <td align="center" width="50%">
      <strong>Clockwork Beetle Knight</strong> (<code>16x16</code>, 9 animations)<br>
      <img src="assets/clockwork_beetle_knight.gif" width="340" alt="Clockwork Beetle Knight 16x16 9-animation showcase grid">
    </td>
  </tr>
  <tr>
    <td align="center" colspan="2">
      <strong>Shadow Rogue</strong> (<code>16x16</code> lineless, 7 animations)<br>
      <img src="assets/shadow_rogue.gif" width="460" alt="Shadow Rogue 16x16 lineless 7-animation showcase grid">
    </td>
  </tr>
</table>

Explore runnable example sources under [`examples/`](examples/) (`golden_hour_valley`, `cyberpunk_neon_background`, `clockwork_console_demo`, `tree_enemy_remediated`, `player_rigged`, `player`, `slime`).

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

> `pixelsmith-skill-v<version>.zip` contains only `SKILL.md`, `references/`, and the 7 bundled MIT pose/motion/craft schematics (`VR-001..VR-007`); install the CLI wheel above so your agent can run `pixelsmith` commands.

### From Source

```bash
git clone https://github.com/lightvu25/pixelsmith.git && cd pixelsmith
pip install -e ".[dev]"
cp -r skills/pixelsmith ~/.claude/skills/pixelsmith
```

---

## Quick Start

### Example Agent Prompts

- **Short or bilingual multi-asset prompt:** *"Create a swordsman with run, idle, attack, and die animations (12+ frames), plus a 1920x1080 village background."* (`spec compile` splits characters before scenes and maps `1920x1080` to `480x270` `@ 4x`.)
- **2.5D articulated rig & combat VFX:** *"Initialize a `humanoid` `pixelsmith-rig25d/1` rig, draft a 12-frame `attack` with torso yaw, rotating limbs, and crescent `vfx_smear_arc` / `vfx_clear` layers, then validate with `pixelsmith gate --profile deliver`."*
- **Animated scene:** *"Build a 320x180 16-frame rainy cyberpunk street in `pixelsmith-scene/1` with anchored Bayer mist, synced puddle reflections, Form A/B/C `.aseprite` export, `--export-scale 4` sidecars, and `--evidence-dir` QA crops."*

### Core CLI Flow

```bash
# Compile natural-language prompt or initialize project & visual contract
pixelsmith spec compile "Create a knight with walk and a 1920x1080 village scene" -o work_order.json --non-interactive
pixelsmith init . --palette sweetie16 --size 32x32 --ppu 32
pixelsmith brief init && pixelsmith plan init --brief brief.json --style style.json -o visual_plan.json
pixelsmith plan check visual_plan.json --strict

# Clean/inspect master sprite, draft 12+f animation or 2.5D rig, and run DoD gate
pixelsmith clean raw_ref.png -o sprites/hero.pgrid --brief brief.json
pixelsmith anim new idle --brief brief.json --master sprites/hero.pgrid --out anims/idle --with-contracts
pixelsmith anim draft anims/idle/spec.json --curve ease-in-out --arc-lift 2
pixelsmith anim build anims/idle/spec.json --export-scale 4
pixelsmith rig init hero_rig.json --archetype humanoid && pixelsmith rig draft hero_rig.json --action attack --out anims/attack
pixelsmith gate anims/idle/spec.json --profile deliver --report VALIDATION_REPORT.md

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
| `init`, `spec`, `brief`, `plan`, `palette`, `ref` | Initialize project style, compile prompts (`spec compile` / `resolve`), manage briefs, 9-domain `visual_plan.json`, palettes, and references |
| `clean`, `to-grid`, `from-grid`, `patch`, `show`, `lint`, `diff` | Convert, clean, inspect, lint, and coordinate-patch `.pgrid` sprites |
| `anim`, `mold`, `motion`, `choreo`, `rig`, `normal-map`, `showcase` | Scaffold/draft/build/retime/lint `12+`f `.patch` animations (`--normal-maps`), author/inspect/bake `pixelsmith-mold/1` soft molds (`mold init/check/inspect/bake`), bake procedural motion, manage choreography, init/check/draft `pixelsmith-rig25d/1` rigs (`--skin-master --mode soft-mold`), synthesize tangent-space normal maps, and assemble verified hero-Frame-0 showcase GIFs |
| `anatomy`, `layers` | Rig multi-part `anatomy.json` locks and verify `layers.json` underpainting & 5-panel previews |
| `scene check / build`, `package verify`, `import-aseprite` | Build & verify `pixelsmith-scene/1` Form A/B/C `.aseprite` packages (with optional `--export-scale`) and import `.aseprite` files |
| `qa`, `gate`, `trace`, `repair` | Unified 4-tier QA with `--evidence-dir` crops, read-only Definition-of-Done `gate`, pixel provenance tracing, and bounded repair checks |
| `tile check`, `bg check`, `ui check`, `vfx check` | Domain validators for tilesets, parallax depth separation, nine-slice UI contrast, and VFX ramps |

---

## Notes & License

- **Visual review stays essential:** Automated QA and synthetic offline benchmarks ([`evals/short_prompt_bench.py`](evals/short_prompt_bench.py), `evals/corpus/held_out_v15/`, `evals/corpus/held_out_v16/`) check structure, coverage, expressiveness, and temporal stability, not artistic taste—Tier-4 stays `PENDING_HUMAN_REVIEW` until inspected via native 1x playback, review packs, and blind 9-axis human scoring ([`evals/blind_pack_9axis.py`](evals/blind_pack_9axis.py), [`evals/score_9axis.py`](evals/score_9axis.py) with `kind="scene"` support, and [`evals/blind_pack.py`](evals/README.md)).
- **Platform & handoff:** Exports native 32-bit RGBA `.aseprite` directly (live `--aseprite-cli` 0px parity verification is optional). Verified locally on Windows (Python 3.14); CI targets `ubuntu-latest`, `windows-latest`, and `macos-latest` on Python 3.12.
- **Contributing:** See [CONTRIBUTING.md](CONTRIBUTING.md) and [`prompts/`](prompts/README.md).
- **License:** MIT
