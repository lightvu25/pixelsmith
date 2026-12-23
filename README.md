# pixelsmith

**Engine-agnostic pixel-art production kit (deterministic CLI + AI agent skills) for designing, animating, validating, and exporting crisp sprites and editable multi-layer `.aseprite` / Unity projects.**

[![CI](https://github.com/lightvu25/pixelsmith/actions/workflows/ci.yml/badge.svg)](https://github.com/lightvu25/pixelsmith/actions/workflows/ci.yml) ![version](https://img.shields.io/badge/version-1.6.0-brightgreen) ![python](https://img.shields.io/badge/python-3.12%2B-blue) ![license](https://img.shields.io/badge/license-MIT-blue) ![export](https://img.shields.io/badge/output-Form%20A%20%7C%20Form%20B%20%7C%20Form%20C%20.aseprite-orange)

<p align="center"><img src="assets/forge_logo.gif" width="120" alt="32x32 Pixelsmith forge logo animation"><br><a href="#how-it-works">How It Works</a> • <a href="#showcase">Showcase</a> • <a href="#install">Install</a> • <a href="#slash-commands">Slash Commands</a> • <a href="CHANGELOG.md">Changelog</a></p>

- **Dual-Mode Pipeline:** Pure 2D craft (`pure_2d`) or optional headless Blender `4.2+` / pure-Python `python_25d` hybrid motion (`hybrid_3d_2d`) with seamless joint shading by default.
- **Deterministic Quality Gates:** Hard `ground_y` floor lock (`0px` body penetration), SHA-256 2-Stage Body Lock, tangent-space normal maps (`+Y up`), and read-only `pixelsmith gate`.
- **Engine-Ready Handoff:** Native `1x` sprite sheets, atomic 3-sheet `--split-vfx`, `--combat-events`, and editable `.aseprite` / Unity exports.

---

## How It Works

**1. Clean & Palette Lock** — Turn blurry AI or reference art into crisp palette-indexed `.pgrid` sprites (`pixelsmith clean`):
<p align="center"><img src="assets/clean_before_after.png" width="680" alt="Blurry AI input cleaned into crisp palette-locked pixel sprite"></p>

**2. Multi-Layer Anatomy (`0px` Joint Holes)** — Separate occluding limbs and cloaks with verified underpainting (`Celestial Archmage`, `diff=0px`):
<p align="center"><img src="assets/celestial_archmage_layers_5panel.png" width="860" alt="5-panel layered underpainting breakdown proving zero seam holes"></p>

**3. Pass-1 Motion → Pass-2 Locked Body + 2D VFX** — Draft grounded Pass-1 motion (`ground_y=114 OK`, `0px` body penetration), freeze body layers via SHA-256 (`pixelsmith anim lock-body`), then add anchor-tracked 2D VFX (`Bone Fang Beast` 6 key beats; non-body `f7` spark pixel sits legally below the floor line):
<p align="center"><img src="assets/bone_fang_pass1_vs_pass2_6beats.png" width="860" alt="Bone Fang Beast 6-beat comparison from Pass-1 grounded motion to Pass-2 locked body plus fire-claw VFX"></p>

**4. Tangent-Space Normal Maps & Dynamic Relighting** — Synthesize or render OpenGL `+Y` normals for real-time 2D lighting (`Bone Fang Beast` Diffuse, Normal, and 3-angle relighting):
<p align="center"><img src="assets/bone_fang_normal_relight.png" width="860" alt="Bone Fang Beast diffuse, OpenGL normal map, and left/top/right dynamic relighting proof"></p>

---

## Showcase

### Characters (`16x16` – `128x128` & Diffuse / Normal)

<table>
  <tr><td align="center" width="50%"><strong>Bone Fang Beast</strong> (<code>128x128</code>, 5 anims Diffuse+Normal)<br><img src="assets/bone_fang_beast_showcase.gif" width="400" alt="Bone Fang Beast 128x128 Diffuse and Normal showcase"></td><td align="center" width="50%"><strong>Celestial Archmage</strong> (<code>128x128</code>, 11 anims)<br><img src="assets/celestial_archmage.gif" width="400" alt="Celestial Archmage 128x128 11-animation showcase"></td></tr>
  <tr><td align="center" width="50%"><strong>Moonblade Sentinel</strong> (<code>64x64</code> lineless, 10 anims)<br><img src="assets/moonblade_sentinel.gif" width="400" alt="Moonblade Sentinel 64x64 lineless 10-animation showcase"></td><td align="center" width="50%"><strong>Arcane Mechanist</strong> (<code>32x32</code>, 8 anims)<br><img src="assets/arcane_mechanist.gif" width="400" alt="Arcane Mechanist 32x32 8-animation showcase"></td></tr>
  <tr><td align="center" width="50%"><strong>Clockwork Beetle Knight</strong> (<code>16x16</code>, 9 anims)<br><img src="assets/clockwork_beetle_knight.gif" width="340" alt="Clockwork Beetle Knight 16x16 9-animation showcase"></td><td align="center" width="50%"><strong>Shadow Rogue</strong> (<code>16x16</code> lineless, 7 anims)<br><img src="assets/shadow_rogue.gif" width="400" alt="Shadow Rogue 16x16 lineless 7-animation showcase"></td></tr>
</table>

### Animated Scenes

<table>
  <tr><td align="center" colspan="2"><strong>Botanical Research Biodome</strong> (<code>480x270</code>, 72f, 31 layers)<br><img src="assets/botanical_biodome.gif" width="760" alt="Botanical Research Biodome 480x270 animated scene"></td></tr>
  <tr><td align="center" width="50%"><strong>Golden Hour Valley</strong> (<code>640x360</code>, 24f)<br><img src="assets/golden_hour_valley.gif" width="400" alt="Golden Hour Valley 640x360 animated sunset"></td><td align="center" width="50%"><strong>Cyberpunk Neon Alley</strong> (<code>320x180</code>, 16f)<br><img src="assets/cyberpunk_neon_alley.gif" width="400" alt="Cyberpunk Neon Alley 320x180 animated rain scene"></td></tr>
</table>

Explore runnable sources in [`examples/`](examples/) (including `golden_pure_2d_slash`, `golden_hybrid_combat`, `golden_hour_valley`, `cyberpunk_neon_background`, and `clockwork_console_demo`).

---

## Install

Requires **Python 3.12+** (`Pillow>=10.0` and `numpy>=1.24` install automatically).

```bash
# 1. Install the Python CLI from GitHub Releases
pip install pixelsmith-<version>-py3-none-any.whl && pixelsmith --version

# 2. Extract the skill pack (pixelsmith + 7 /ps-* sibling skills)
unzip -o pixelsmith-skill-v<version>.zip -d ~/.claude/skills   # Claude Code
unzip -o pixelsmith-skill-v<version>.zip -d ~/.agents/skills   # Antigravity / generic
# PowerShell: Expand-Archive -Path pixelsmith-skill-v<version>.zip -DestinationPath "$HOME\.agents\skills" -Force

# Or install from source:
git clone https://github.com/lightvu25/pixelsmith.git && cd pixelsmith
pip install -e ".[dev]" && mkdir -p ~/.claude/skills && cp -r skills/* ~/.claude/skills/
```

---

## Slash Commands

| Command | Stage | Purpose |
|---|---|---|
| `/ps-prepare` | Plan | Compile work order, brief & visual plan (2 hard stops; no sprites) |
| `/ps-draft` | Pass 1 | Draft master sprite & Pass-1 motion preview for approval |
| `/ps-build` | Complete | Finish in-betweens, Pass-2 VFX, retiming, gate & showcase |
| `/ps-vfx` | VFX | Add/refine 2D VFX & `rim_flare` without mutating locked body |
| `/ps-comment` | Revise | Apply scoped feedback edits with snapshot diff & fresh QA |
| `/ps-review` | Audit | 100% read-only QA audit (ground, body lock, normal/VFX parity) |
| `/ps-export` | Ship | Build native `1x` exports, showcases, 3-form packages & report |

> Uses the portable sibling `skills/<name>/SKILL.md` layout (live IDE `/` menu UX and multi-turn stop-gate compliance remain `PENDING_HUMAN_REVIEW`).

<details>
<summary><strong>CLI Commands Reference &amp; Core Flow</strong></summary>

```bash
pixelsmith spec compile "64x64 swordsman: idle, run, attack" -o work_order.json
pixelsmith backend detect --json
pixelsmith rig draft hero_rig.json --action attack --out anims/attack --backend auto --normal-maps
pixelsmith anim lock-body anims/attack/spec.json
pixelsmith anim beat-strip anims/attack/spec.json -o out/beat_strip.png --scale 3
pixelsmith anim build anims/attack/spec.json --normal-maps --aseprite --split-vfx --combat-events
pixelsmith gate anims/attack/spec.json --profile deliver --report VALIDATION_REPORT.md
pixelsmith scene build examples/clockwork_console_demo/scene.json -o out/clockwork --qa
pixelsmith package verify out/clockwork
```

| Command Group | Purpose |
|---|---|
| `init`, `spec`, `brief`, `plan`, `palette`, `ref`, `backend` | Project config, prompt routing, briefs, visual plans, palettes, Blender probe |
| `clean`, `to-grid`, `from-grid`, `patch`, `show`, `lint`, `diff` | Convert, clean, inspect, lint, and coordinate-patch `.pgrid` sprites |
| `anim`, `motion`, `choreo`, `rig`, `render3d`, `normal-map`, `showcase` | Dual-mode `12+`f animations, 2.5D/Blender rigs, normals, hero showcases |
| `anatomy`, `layers`, `scene`, `package`, `import-aseprite` | Multi-part underpainting, Form A/B/C scenes, `.aseprite` handoff |
| `qa`, `gate`, `trace`, `repair`, `tile`, `bg`, `ui`, `vfx` | 4-tier QA, read-only DoD gating, provenance tracing, domain validators |

Unity import settings: [`skills/pixelsmith/references/unity-export.md`](skills/pixelsmith/references/unity-export.md).

</details>

---

## Notes & License

- **Release History:** See [`CHANGELOG.md`](CHANGELOG.md) for full `v1.6.0` and earlier changes.
- **Verification Boundaries:** Automated QA proves deterministic invariants (`ground_y`, SHA-256 body lock, compositing, normal/Aseprite parity), not live 60Hz feel—Tier-4 remains `PENDING_HUMAN_REVIEW` (inspect via `pixelsmith anim beat-strip` and [`evals/blind_pack.py`](evals/README.md)). Core runtime is pure Python (`Pillow` + `numpy`); headless Blender `>= 4.2` is optional (`pixelsmith rig draft --backend auto` falls back to `python_25d`, while `pixelsmith render3d ingest` requires Blender). Verified locally on Windows (Python `3.14`); Unity 2D URP in-editor shaders, interactive Aseprite GUI editing, and non-Windows CI remain external.
- **Contributing & License:** [CONTRIBUTING.md](CONTRIBUTING.md) • [`prompts/`](prompts/README.md) • MIT License.
