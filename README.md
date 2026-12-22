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

**pixelsmith** replaces blurry AI generations and frame-to-frame drift with a deterministic dual-mode workspace: Stage-0 **Mode 1 (`pure_2d`)** vs. **Mode 2 (`hybrid_3d_2d`)** prompt-to-contract routing (`pixelsmith-work-order/1`), hard `ground_y` floor locks, indexed text grids (`.pgrid`), coordinate-addressed frame patches (`.patch`), optional headless Blender `>= 4.2` / pure-Python `python_25d` articulated rigs (`pixelsmith-rig25d/1`) with SHA-256 2-Stage Body Lock, anchor-tracked 4-beat combat VFX + tangent-space normal maps, declarative multi-layer scenes (`pixelsmith-scene/1`), read-only Definition-of-Done gating (`pixelsmith gate`), and native Aseprite-parity / Unity split-VFX export.

---

## How Pixelsmith Works

1. **Compile Intent, Choose Mode & Lock Contracts:** Compile EN/VI prompts into non-blocking `work_order.json` deliverables via `pixelsmith spec compile` / `spec resolve` (asking Stage-0 **Mode 1 `pure_2d`** vs. **Mode 2 `hybrid_3d_2d`** upfront for animated characters, enforcing `12+` frames, `ground_policy: "fixed_floor"`, `volumetric_2d`, HD native downscaling, and Aseprite handoff-only policy), then lock `brief.json` and `visual_plan.json`.
2. **Author, Rig & Lock Body Deterministically:** In **Mode 1 (`pure_2d`)**, paint/clean master `.pgrid` sprites, scaffold `12+`f animations (`anim new --with-contracts`), draft in-betweens (`anim draft`), rotate limbs (`rotate_part ... method rotsprite`), and layer 4-beat VFX (`vfx_*`). In **Mode 2 (`hybrid_3d_2d`)**, detect optional headless Blender (`backend detect`) or fall back to pure-Python `python_25d`, draft Pass-1 motion (`rig draft --backend auto` or `render3d ingest`), freeze Pass-1 body layers with SHA-256 digests (`anim lock-body`), and paint anchor-tracked `@weapon_tip` / `@ground_y` Pass-2 VFX & `detail_overlay` polish.
3. **Inspect, Validate & Gate Delivery:** Inspect annotated combat beat-strips (`pixelsmith anim beat-strip`), run 4-tier hybrid QA (`QA-1`..`QA-7`) enforcing `0px` downward `ground_y` penetration, `locked-body-layer-mutated`, anti-stiffness, depth/ground-contact, `--evidence-dir` crops, HTML review packs, and the read-only Definition-of-Done gate (`pixelsmith gate --profile deliver`).
4. **Export Verified Packages, Normals & Split-VFX:** Scene builds (`pixelsmith scene build`) output **Form A** (native `1x` PNG/GIF, plus optional `--apng`, `--sheet`, and `--export-scale K` sidecars), **Form B** (per-layer PNGs + SHA-256 `manifest.json` verified via `pixelsmith package verify`), and **Form C** (native editable `.aseprite`). Layered `anim build --normal-maps --aseprite --split-vfx --combat-events` exports `layers/` + `pixelsmith-layer-manifest/1`, OpenGL `+Y` `_normal.png`, 3 depth-split sheets (`_vfx_back`, `_body` + `_body_normal.png`, `_vfx_front` with `0px` composite parity), and `NAME_combat_events.json`.

---

## What's New in v1.6.0

- **Dual-Mode Stage-0 Router & Hard `ground_y` Floor Lock:** `pixelsmith spec compile` emits an upfront, non-blocking choice between **Mode 1 (`pure_2d`)** and **Mode 2 (`hybrid_3d_2d`)** for animated characters (scenes/tilesets/UI/VFX stay `pure_2d`). `ground_policy: "fixed_floor"` enforces **`0px` downward penetration** (`max_y <= ground_y`) across all non-VFX body layers + `detail_overlay` while allowing upward jumps/lifts (`ground-plane-penetration`, multi-clip `suite-ground-plane-mismatch`, `VR-008`).
- **Flexible Blender `>= 4.2` / Pure-Python Hybrid Bridge (`backend detect`, `render3d ingest`, `rig draft --backend`):** Auto-detects optional headless Blender (verified locally on Blender `5.3.1` on Windows) for zero-compositor 3-pass orthographic Diffuse + View-Space Normal + Part-ID rendering from unified `rig.json` (`attachments`, `style_3d`) or `.blend`/`.glb`/`.gltf`/`.fbx` models—falling back seamlessly to pure-Python `python_25d` with zero hard Blender dependency. Defaults to **`joint_shading: "seamless"`** (`--joint-shading seamless|articulated` on `render3d ingest`, explicit `"articulated"` opt-out for mechanical joints) with C¹ 2D-SDF limb fusion (`python_25d`), welded 11-ring smooth limb tubes + non-swimming cel shaders (`draft_rig`), `.glb` `custom_normal` clearing + `< 55°` smoothing (`render3d ingest`), and pre-outline angle/Lab-gated normal continuity (`blender_bridge.py`).
- **2-Stage Body Lock & Anchor-Tracked 4-Beat 2D VFX (`anim lock-body`, `pixelsmith-anchors/1`):** Freezes Pass-1 body layers with per-(frame, layer) SHA-256 digests (`locked-body-layer-mutated`), provisions collision-free `vfx_back` / `detail_overlay` / `vfx_front` overlays, tracks `@weapon_tip` / `@foot_r` / `@ground_y` anchors via `vfx_trail`, `vfx_impact_flash` (`white_pop`, `rim_flare`, `star_burst`), floor-clamped `vfx_shockwave`, `vfx_sparks`, and Bayer `erode` / `hot_edge`, while preserving exact Pass-1 body normals via `body_sha256` reconciliation.
- **Combat Beat-Strip, 3-Sheet `--split-vfx`, `--combat-events` & Golden Recipes:** Adds `pixelsmith anim beat-strip` (annotated floor/anchor/VFX strip), atomic 3-sheet `--split-vfx` export (`_vfx_back`, `_body` + `_body_normal.png`, `_vfx_front` at `0px` composite diff), `--combat-events` (`pixelsmith-combat-events/1` with `ground_pivot_norm_unity`), runnable Golden Recipes ([`examples/golden_pure_2d_slash/`](examples/golden_pure_2d_slash/), [`examples/golden_hybrid_combat/`](examples/golden_hybrid_combat/)), and unseen synthetic validation corpus `evals/corpus/held_out_v16/` (`6/6` precision & recall).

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

Explore runnable example sources under [`examples/`](examples/) (`golden_pure_2d_slash`, `golden_hybrid_combat`, `golden_hour_valley`, `cyberpunk_neon_background`, `clockwork_console_demo`, `tree_enemy_remediated`, `player_rigged`, `player`, `slime`).

---

## Install

Requires **Python 3.12+** (`Pillow>=10.0` and `numpy>=1.24` install automatically).

### From GitHub Releases (Recommended)

```bash
# 1. Install the Python CLI wheel from GitHub Releases
pip install pixelsmith-<version>-py3-none-any.whl
pixelsmith --version

# 2. Extract the AI agent skill ZIP (pixelsmith + 7 sibling /ps-* skills) into your skills folder
unzip pixelsmith-skill-v<version>.zip -d ~/.claude/skills/   # Claude Code
unzip pixelsmith-skill-v<version>.zip -d .agent/skills/      # Gemini / Antigravity
# PowerShell: Expand-Archive -Path pixelsmith-skill-v<version>.zip -DestinationPath $HOME\.claude\skills\
```

> `pixelsmith-skill-v<version>.zip` contains `pixelsmith/` (`SKILL.md`, `references/`, and the 8 bundled MIT pose/motion/craft schematics `VR-001..VR-008`) plus 7 sibling `/ps-*` slash-command skills (`ps-prepare`, `ps-draft`, `ps-build`, `ps-vfx`, `ps-comment`, `ps-review`, `ps-export`) — one unzip installs all 8 side-by-side. Install the CLI wheel above so your agent can run `pixelsmith` commands.

### From Source

```bash
git clone https://github.com/lightvu25/pixelsmith.git && cd pixelsmith
pip install -e ".[dev]"
mkdir -p ~/.claude/skills && cp -r skills/* ~/.claude/skills/
```

PowerShell: `Copy-Item -Recurse skills\* $HOME\.claude\skills\`

---

## Quick Start

### Slash Commands (`/ps-*`)

| Command | Stage | Purpose |
|---|---|---|
| `/ps-prepare` | Plan | Prepares a `work_order.json`, `brief.json`, and `visual_plan.json` with one batched question set (2 hard stops; no sprites). |
| `/ps-draft` | Pass 1 | Drafts a master sprite and Pass-1 animation motion preview for approval (forbids `lock-body` before approval). |
| `/ps-build` | Complete | Completes in-betweens, Pass-2 VFX, retiming, review gating, and showcase preview after `/ps-draft` approval. |
| `/ps-vfx` | VFX | Adds or refines 2D VFX and `rim_flare` overlays without mutating locked Pass-1 body layers. |
| `/ps-comment` | Revise | Applies scoped revisions from user feedback (pose, joint, timing, floor drift, or VFX) with snapshot diffing and fresh validation. |
| `/ps-review` | Audit | Runs a 100% read-only QA audit covering ground lock, suite parity, body lock, normal/VFX parity, and Tier-4 status. |
| `/ps-export` | Ship | Builds canonical native `1x` engine/handoff exports, showcase GIFs, 3-form scene packages, and delivery reports. |

> Follows the portable sibling `skills/<name>/SKILL.md` convention across Antigravity, Claude Code, Cursor, Codex, and Gemini CLI (live IDE `/` menu UX and multi-turn stop-gate compliance remain `PENDING_HUMAN_REVIEW`).

### Example Agent Prompts

- **Short or bilingual multi-asset prompt (Stage-0 Mode choice):** *"Create a swordsman with run, idle, attack, and die animations (12+ frames), plus a 1920x1080 village background."* (`spec compile` asks Mode 1 `pure_2d` vs. Mode 2 `hybrid_3d_2d` for the character, splits characters before scenes, and maps `1920x1080` to `480x270` `@ 4x`.)
- **Mode 2 hybrid motion + locked Pass-2 VFX:** *"Detect Blender (`backend detect`), draft a 14-frame grounded `attack` via `rig draft --backend auto --normal-maps`, lock Pass-1 body layers with `anim lock-body`, add `@weapon_tip` `vfx_trail` + `rim_flare` + `@ground_y` `vfx_shockwave`, inspect with `anim beat-strip`, and export `--split-vfx --combat-events`."*
- **Animated scene (`pure_2d`):** *"Build a 320x180 16-frame rainy cyberpunk street in `pixelsmith-scene/1` with anchored Bayer mist, synced puddle reflections, Form A/B/C `.aseprite` export, `--export-scale 4` sidecars, and `--evidence-dir` QA crops."*

### Core CLI Flow

```bash
# Stage-0 prompt routing & backend probe (optional Blender >= 4.2, automatic python_25d fallback)
pixelsmith spec compile "Create a 64x64 swordsman with idle, run, attack" -o work_order.json
pixelsmith backend detect --json

# Mode 1 (pure_2d): grounded master sprite, 12+f animation, in-betweens & DoD gate
pixelsmith init . --palette sweetie16 --size 48x48 --ppu 32
pixelsmith brief init && pixelsmith plan init --brief brief.json --style style.json -o visual_plan.json
pixelsmith clean raw_ref.png -o sprites/hero.pgrid --brief brief.json
pixelsmith anim new attack --brief brief.json --master sprites/hero.pgrid --out anims/attack --pipeline-mode pure_2d --ground-policy fixed_floor --with-contracts
pixelsmith anim draft anims/attack/spec.json --curve ease-in-out --arc-lift 2

# Mode 2 (hybrid_3d_2d): procedural rig or 3D model ingest -> SHA-256 Body Lock -> Pass-2 VFX
pixelsmith rig init hero_rig.json --archetype humanoid && pixelsmith rig draft hero_rig.json --action attack --out anims/attack --backend auto --normal-maps
pixelsmith render3d ingest hero.glb -o anims/attack --size 64x64 --frames 12 --normal-maps --joint-shading seamless
pixelsmith anim lock-body anims/attack/spec.json

# Inspect beat-strip, build split-VFX + normals + combat events + .aseprite, and run deliver gate
pixelsmith anim beat-strip anims/attack/spec.json -o out/beat_strip.png --scale 3
pixelsmith anim build anims/attack/spec.json --normal-maps --aseprite --split-vfx --combat-events --export-scale 4
pixelsmith gate anims/attack/spec.json --profile deliver --report VALIDATION_REPORT.md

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
| `init`, `spec`, `brief`, `plan`, `palette`, `ref`, `backend` | Initialize project style, compile prompts with Stage-0 mode routing (`spec compile` / `resolve`), manage briefs, 9-domain `visual_plan.json`, palettes, references, and probe optional Blender (`backend detect`) |
| `clean`, `to-grid`, `from-grid`, `patch`, `show`, `lint`, `diff` | Convert, clean, inspect, lint, and coordinate-patch `.pgrid` sprites |
| `anim`, `motion`, `choreo`, `rig`, `render3d`, `normal-map`, `showcase` | Scaffold/draft/lock-body/beat-strip/build/retime/lint `12+`f `.patch` animations (`--normal-maps`, `--split-vfx`, `--combat-events`), bake procedural motion, manage choreography, init/check/draft `pixelsmith-rig25d/1` rigs (`--backend`, `--skin-master`), ingest 3D models (`render3d ingest`), synthesize tangent-space normals, and assemble verified hero-Frame-0 showcase GIFs |
| `anatomy`, `layers` | Rig multi-part `anatomy.json` locks and verify `layers.json` underpainting & 5-panel previews |
| `scene check / build`, `package verify`, `import-aseprite` | Build & verify `pixelsmith-scene/1` Form A/B/C `.aseprite` packages (with optional `--export-scale`) and import `.aseprite` files |
| `qa`, `gate`, `trace`, `repair` | Unified 4-tier QA with `--evidence-dir` crops, read-only Definition-of-Done `gate`, pixel provenance tracing, and bounded repair checks |
| `tile check`, `bg check`, `ui check`, `vfx check` | Domain validators for tilesets, parallax depth separation, nine-slice UI contrast, and VFX ramps |

---

## Notes & License

- **Visual review & synthetic fixture boundaries:** Automated QA, Golden Recipes (`examples/golden_pure_2d_slash/`, `examples/golden_hybrid_combat/`), and synthetic offline corpora ([`evals/short_prompt_bench.py`](evals/short_prompt_bench.py), `evals/corpus/held_out/`, `evals/corpus/held_out_v15/`, `evals/corpus/held_out_v16/`) verify deterministic invariants (`ground_y`, SHA-256 body lock, compositing, normal/Aseprite parity), not live 60Hz artistic feel—Tier-4 remains `PENDING_HUMAN_REVIEW` until inspected via native 1x playback, `anim beat-strip`, review packs, and blind human scoring ([`evals/blind_pack_9axis.py`](evals/blind_pack_9axis.py), [`evals/score_9axis.py`](evals/score_9axis.py), [`evals/blind_pack.py`](evals/README.md)).
- **Platform, Blender & engine handoff boundaries:** Core runtime uses pure Python (`Pillow` + `numpy`); headless Blender (`>= 4.2`, verified locally on Blender `5.3.1`) is optional for Mode 2 (`rig draft --backend auto` falls back to `python_25d`, while `render3d ingest` requires Blender). Exports native 32-bit RGBA `.aseprite` directly; interactive Aseprite GUI editing, optional live `--aseprite-cli` round-trip, and Unity 2D URP C# / shader compilation in Unity Editor remain external to Python-only verification. Verified locally on Windows (Python 3.14.2); non-Windows CI (`ubuntu-latest`, `macos-latest`, Python 3.12) is external to local runs.
- **Contributing:** See [CONTRIBUTING.md](CONTRIBUTING.md) and [`prompts/`](prompts/README.md).
- **License:** MIT
