# Project context: pixelsmith

Read this whole block before doing anything else. It is the shared background for every phase.

## What the project is

`pixelsmith` is an open-source Python CLI plus an agent skill (`skills/pixelsmith/SKILL.md`) that lets AI agents make clean,
palette-limited, consistent, animated pixel art for Aseprite and Unity 2D. The idea: LLM agents are bad at placing pixels by
coordinate and good at deciding what should change, so deterministic tools do the mechanical work and the agent edits a small text grid.

The owner is a Unity + Aseprite developer. Their feedback on v0.1: *"the art is good, but the animation is a bit not smooth and a bit
bad"*. They also want (a) a settings file like an AI sprite tool's "Create Image" dialog that the agent fills in or **asks the user
for**, and (b) several animation *types/styles* (for example "sketch").

## What exists today (v1.6.0; run `pytest -q` for the current test count)

| Module | Purpose |
|---|---|
| `anatomy.py` | M1 semantic part/joint specs (`pixelsmith-anatomy/1`), rig locks, containment & SHA-256 helpers |
| `anchors.py` | `pixelsmith-anchors/1` trajectory contract, `@anchor`/`@ground_y` token resolver & Mode-1 extractor |
| `anim.py` | spec loading, frame resolution (key / in-between frames built by patching), sheet/GIF/contact/diff/JSON exports, `keys_only`, `STYLES`, `STYLE_CHECKS`, `--export-scale`, `--split-vfx`, `--combat-events`, `beat-strip` |
| `animlint.py` | animation checks, `reversal_frames`, `ground-plane-penetration`, `lint_png_frames` for loose PNG frames |
| `aseprite_io.py` | binary `.aseprite` writer & importer (`import-aseprite`, `--aseprite`) |
| `blender_bridge.py` | optional Blender `>= 4.2` auto-detector (`backend detect`), 3-pass orthographic ingest (`render3d ingest --joint-shading seamless\|articulated`), pre-outline angle/Lab-gated seamless normal continuity pass, normal/outline quantizer & 4-layer M2 packager (paired with packaged `blender_scripts/render_pixel_rig.py`) |
| `body_lock.py` | 2-Stage Body Lock (`anim lock-body`), SHA-256 Pass-1 body digest guard (`locked-body-layer-mutated`) & collision-free Pass-2 overlay isolation |
| `brief.py` | `brief.json` settings: set/ask/check/show/prompt/fill (`pipeline_mode`, `motion_backend`, `ground_policy`) |
| `choreo.py` | Choreography V1 (`pixelsmith-choreography/1`), action-specific QA & key-pose silhouette strips |
| `clean.py` | noisy image to clean grid: palette snap, `background_mask` (border-connected), `detect_scale`, `downscale_vote` |
| `cli.py` | all CLI subcommands |
| `compositor.py` | declarative scene layer rendering, masking, lighting & particle compositing |
| `dither.py` | Bayer matrix and material-aware ordered dithering helpers |
| `export_layers.py` | M3-A layered export (`manifest.json` `pixelsmith-layer-manifest/1`), atomic `--split-vfx` 3-sheet export & 0px RGBA parity checks |
| `game_workflows.py` | specialized checks for tilesets (`tile`), UI 9-slice (`ui`), parallax backgrounds (`bg`), and VFX (`vfx`) |
| `gate.py` | unified read-only Definition-of-Done gate (`pixelsmith-gate-report/1`, `deliver`/`review` profiles, 12+ frame floor, suite ground parity & body-lock enforcement) |
| `grid.py` | `.pgrid` indexed text format (one char per pixel, `.` transparent), `Grid`, `load_grid`, `region_text` rulers |
| `ground.py` | hard asymmetric `ground_y` floor-plane validator (`ground-plane-penetration`), suite parity (`suite-ground-plane-mismatch`), floor clamp & Unity ground-pivot math |
| `inbetween.py` | eased key-to-key in-between drafter (`pixelsmith anim draft`) with parabolic arc lift & secondary lag |
| `kinematics.py` | diagnostic-only 2-bone kinematics, 3-space foot-plant & half-open `[start, end)` contact helpers |
| `layers.py` | M2 render layers, segments (`pixelsmith-layers/1`), underpainting contracts, isolated replay |
| `lint.py` | static checks on one sprite (orphan pixels, fragments, near-duplicate colors) |
| `masks.py` | `pixelsmith-mask` helpers and morphological masks |
| `motion_ops.py` | Motion Operator System: springs, shear, squash/stretch, ripple, micro-motion & one-way patch bake |
| `motion_plan.py` | `pixelsmith-motion-plan/1` schema loading & validation |
| `normal_map.py` | pure-Python tangent-space normal map synthesis (bounded exact EDT `O(H*W)`, OpenGL/DirectX, `pixelsmith normal-map`), Pass-1/Pass-2 `body_sha256` reconciliation, packing & 0px alpha parity check |
| `output_package.py` | OD-F 3-form output package builder & 9-check `pixelsmith package verify` |
| `palette.py` | presets (`sweetie16`, `pico8`, `gameboy`, `1bit`), Lab nearest-color, palette extraction (heuristic) |
| `patch.py` | patch engine: `at move copy shift set fill replace flip x`, `own` / `own -`, `move_part`, `rotate_part`, `@anchor`/`@ground_y`, `vfx_*`, `deform_clear`, `layer`, `move_segment` |
| `profiles.py` | workflow routing (`pixelsmith plan route`) and complexity/escalation profiles |
| `provenance.py` | per-pixel lineage tracking (`BuildOpTable`, MC-diff sheets, trace queries) |
| `qa.py` | four-tier epistemic QA (`pixelsmith-qa-report/1`: Tier 1..4 + `INDETERMINATE` + overrides, ground/body-lock, anti-stiffness & depth QA) |
| `qa_evidence.py` | annotated visual QA crop and overview generator (`--evidence-dir`) |
| `ref_intel.py` | reference intelligence (`ref analyze`, `ref convert`, `ref pick`) |
| `repair.py` | Level-1 layer scope locks & Level-2 `FrameSpec.base` DAG regression verification (`pixelsmith-repair-scope/1`) |
| `retime.py` | rewrite `duration_ms` only: `--hold-extremes`, `--curve`, `--fps` |
| `review_pack.py` | self-contained HTML look-round & scene review packs + hash-bound `acceptance.json` |
| `rig25d.py` | 2.5D/3D rig schema (`pixelsmith-rig25d/1`), 4 archetype presets, `attachments`/`style_3d` (default `joint_shading: "seamless"` with C¹ 2D-SDF limb fusion, `"articulated"` opt-out), non-clamping IK, `--backend auto|blender|python_25d` M2 emitter (`pixelsmith rig init|check|draft`) |
| `rotate.py` | deterministic palette-locked pixel-art pivot rotation (`method rotsprite`) and joint seam welding (`rotate_part` / `rotate_segment`) |
| `safety.py` | workspace trust-root boundary & isolated export session guards |
| `scene.py` | declarative multi-layer scenes (`pixelsmith-scene/1`) and unified scene QA/build |
| `showcase.py` | built-in verified hero-Frame-0 multi-clip showcase reel builder (`pixelsmith showcase`, `--name`, `--normal-side-by-side`, `--verify`) |
| `spec_compiler.py` | non-blocking EN/VI prompt compiler with Stage-0 Dual-Mode router (`pixelsmith-work-order/1`, `pixelsmith spec compile|resolve`) |
| `templates.py` | animation templates (`idle walk run jump attack attack_hero attack_enemy hurt death power_up custom`), `scaffold()`, 12+ frame defaults |
| `vfx_ops.py` | deterministic anchor-tracked 4-beat VFX primitives (`vfx_smear_arc`, `vfx_smear_fan` with `erode`/`hot_edge`, `vfx_trail`, `vfx_impact_flash`, `vfx_shockwave`, `vfx_sparks`, `vfx_swoosh`, `vfx_impact`, `vfx_dust`, `vfx_clear`) |
| `visual_plan.py` | 9-domain visual coherence plans (`pixelsmith-visual-plan/1`) and master acceptance gate |

Other pieces: `src/pixelsmith/blender_scripts/render_pixel_rig.py` (packaged zero-compositor Blender `4.2+`/`5.x` 3-pass worker with welded smooth limb tubes, non-swimming clamped anisotropic cel shaders, and `< 55°` `.glb` ingest smoothing), `skills/pixelsmith/` (`SKILL.md` <= 110 lines plus `references/` and `VR-001..VR-008`) and sibling slash-command skills `skills/ps-*/` (`ps-prepare` .. `ps-export`), `unity/` (gitignored local C# importer files),
`examples/` (`slime/`, `player/`, `player_rigged/`, `tree_enemy/`, `tree_enemy_remediated/`, `cyberpunk_neon_background/`, `golden_hour_valley/`, `greenhouse_demo/`, `clockwork_console_demo/`, `golden_pure_2d_slash/`, `golden_hybrid_combat/`),
`evals/` (synthetic corpora `corpus/` including `held_out/`, `held_out_v15/`, `held_out_v16/`, `short_prompt_cases.json`, `short_prompt_bench.py`, `blind_pack.py`, `blind_pack_9axis.py`, `score_9axis.py`, `collect.py`, `score_ratings.py`, `benchmark_v3/`),
`tests/`, `.github/workflows/ci.yml` and `release.yml`.

Animation lint codes: `redraw-suspected baseline-moved sliding silhouette-drift flicker duplicate-frame loop-duplicate loop-seam
new-orphans unfilled-patch no-op-patch palette-drift` and the smoothness checks `no-ease too-few-frames uniform-timing`
(the last three apply only when the spec's `style` enables them: `smooth` and `snappy`).

Useful commands (run these to see current behavior):

```
pip install -e ".[dev]" && pytest -q
pixelsmith anim lint examples/slime/anims/idle/spec.json          # clean
pixelsmith anim lint examples/slime/anims/idle_choppy/spec.json   # too-few-frames, no-ease x2
pixelsmith anim lint examples/slime/anims/idle_broken/spec.json   # 5 warnings
pixelsmith anim build examples/slime/anims/idle/spec.json -o /tmp/out --strict
pixelsmith brief ask        # (in a folder with a brief.json made by `brief init`)
```

## What the smoothness diagnosis found (measured, not guessed)

The v0.1 example idle had 4 frames; the sprite's center of mass moved about 0.5px per frame at constant speed, reversed direction
instantly at the top and bottom, every frame lasted 140ms, and the neutral pose was repeated. v0.2 added checks for exactly those
symptoms and rebuilt the example. **That is a risk as well as a fix:** the new example was designed to pass the new checks, which
proves little about whether it looks better (Goodhart's law). Nobody has yet watched the motion.

## Hard constraints

- Dependencies stay Pillow + numpy (plus pytest for dev). Python 3.12+ syntax.
- CLI output is read by LLMs: short, actionable first, names coordinates / line numbers / frame ids.
- Every new check or command needs a **negative test** (a bad input it must flag) and a **positive test** (the good example stays quiet).
- Specs written for older versions must keep working. New checks are opt-in (via `style` or explicit `checks`).
- `SKILL.md` stays lean (aim for 110 lines or fewer). Detail goes in `references/`.
- Never state something in README, CHANGELOG or SKILL that has not been verified. Label what cannot be verified here:
  you usually cannot watch an animation (only stills and numbers), cannot compile C#, cannot run Aseprite or Unity.
- Synthetic demo data must be labelled synthetic.

## Lessons from building this (do not repeat these mistakes)

1. **A regression test must fail without the fix.** The first pupil-survives-blur test passed even with the fix disabled (the noise was too mild). It was only meaningful after the test also asserted that the old behavior fails.
2. **A reference statistic must not include the thing being measured.** The ease check compared an extreme frame's duration to the median of *all* frames; in a short cycle half the frames are extremes, so the check could never be satisfied. The reference became the median of non-extreme frames.
3. **Validate input before using it.** `ids.index(x)` raised a raw `ValueError` before the friendly "not a frame id" message could fire.
4. **Decide whether a failing test is a test bug or a code bug before changing either**, and say which in writing. Several failures were wrong tests (a sequence that ended on the master frame so the loop duplicated it); one was a real weakness (loop-seam threshold too lax).
5. **Search before claiming uniqueness.** An early claim that nothing combined these ideas was too strong; `spritebox` and `game-art-mcp` overlap. Claims about novelty need evidence and hedges.
6. **"Helpful" flags can be destructive.** `--despeckle` erased intentional 1px pupils. Test heuristics on legitimate small details.
7. **Palette extraction and block voting are heuristics** and failed in specific, reproducible ways (median-cut splitting flat areas; blur turning 1px details into mid-tones). Find failures by constructing adversarial inputs, not by running the happy path.
8. **A script that crashes halfway can leave files half-updated.** Check which writes happened before re-running.

## Known gaps and open problems

- No published blind human 9-axis visual evaluation of live agent runs yet (`evals/corpus/` including `held_out_v15/` and `held_out_v16/` holds synthetic calibration/held-out fixtures, `evals/short_prompt_bench.py` is offline deterministic, live 60Hz feel stays `PENDING_HUMAN_REVIEW`, and `evals/benchmark_v3/` holds partially unmaterialized stubs).
- Procedural motion operators (`motion_ops.py`), Choreo V1 (`choreo.py`), derived offline kinematic/contact diagnostics (`kinematics.py`), optional Blender `>= 4.2` bridge (`blender_bridge.py`), and 2.5D Z-buffered rig presets (`rig25d.py`) exist, while automatic whole-body IK solving across arbitrary custom rigs and interval-scoped contacts remain outside closed V1 schemas.
- `--despeckle` is blunt; palette extraction is heuristic; Unity 2D URP C# / shader wiring is not compiled in Unity Editor in Python-only CI; interactive Aseprite GUI editing and live `--aseprite-cli` round-trip verification require an external Aseprite installation; non-Windows CI (`ubuntu-latest`/`macos-latest`) is external to local Windows verification.
- Thresholds (`max_changed_ratio`, `silhouette_tolerance`, `ease_hold_factor`, etc.) should be tested with positive and negative fixtures before hardening into gates.
- Brief fields `init_image.*`, `general.output`, `general.advanced.*` and `animation.fps` are advisory/metadata unless explicitly consumed by the command invoked.

## Repo hygiene

Work on a branch, commit in small steps, keep `out/` and caches untracked, rebuild examples instead of committing outputs.
