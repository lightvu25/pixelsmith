# Project context: pixelsmith

Read this whole block before doing anything else. It is the shared background for every phase.

## What the project is

`pixelsmith` is an open-source Python CLI plus an agent skill (`skills/pixelsmith/SKILL.md`) that lets AI agents make clean,
palette-limited, consistent, animated pixel art for Aseprite and Unity 2D. The idea: LLM agents are bad at placing pixels by
coordinate and good at deciding what should change, so deterministic tools do the mechanical work and the agent edits a small text grid.

The owner is a Unity + Aseprite developer. Their feedback on v0.1: *"the art is good, but the animation is a bit not smooth and a bit
bad"*. They also want (a) a settings file like an AI sprite tool's "Create Image" dialog that the agent fills in or **asks the user
for**, and (b) several animation *types/styles* (for example "sketch").

## What exists today (v0.2.0; run `pytest -q` for the current test count)

| Module | Purpose |
|---|---|
| `palette.py` | presets (sweetie16, pico8, gameboy, 1bit), Lab nearest-color, palette extraction (heuristic) |
| `grid.py` | `.pgrid` indexed text format (one char per pixel, `.` transparent), `Grid`, `load_grid`, `region_text` rulers |
| `clean.py` | noisy image to clean grid: palette snap, `background_mask` (border-connected), `detect_scale`, `downscale_vote` (core-weighted) |
| `lint.py` | static checks on one sprite (orphan pixels, fragments, near-duplicate colors) |
| `patch.py` | patch engine: `at move copy shift set fill replace flip x`; errors carry line numbers |
| `anim.py` | spec loading, frame resolution (key / in-between frames built by patching a base), exports (frames, sheet, GIF, contact sheet, diff sheet, Aseprite-style JSON), `keys_only`, `STYLES`, `STYLE_CHECKS` |
| `animlint.py` | animation checks (below), `reversal_frames`, `lint_png_frames` for loose PNG frames |
| `retime.py` | rewrite `duration_ms` only: `--hold-extremes`, `--curve`, `--fps` |
| `templates.py` | animation templates (idle walk run attack hurt death custom) and `scaffold()` with styles |
| `brief.py` | `brief.json` settings: set/ask/check/show/prompt/fill |
| `cli.py` | all commands |

Other pieces: `skills/pixelsmith/` (SKILL.md is about 70 lines on purpose, plus `references/`), `unity/` (an **untested** C# importer),
`examples/slime/` (master sprite, a smooth 6-frame idle, the old 4-frame `idle_choppy` kept as a counter-example, a deliberately
`idle_broken` one, and `make_dirty.py` which simulates AI-image damage), `evals/` (protocol and `collect.py`; **no results yet**),
`tests/`, `.github/workflows/ci.yml` (has not run yet).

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

- No evaluation of whether agents draw better with this than without it (`evals/` is protocol only).
- The agent still writes the in-between pixels by hand; pixelsmith scaffolds, times, and checks them but does not generate them.
- Smoothness analysis uses one signal (the whole sprite's center of mass) plus durations. It cannot see per-part motion, arcs, or a limb popping.
- Thresholds (`max_changed_ratio` 0.45, `silhouette_tolerance` 0.25, `ease_hold_factor` 1.4, `seam_factor` 1.5 ...) are uncalibrated heuristics.
- Brief fields `init_image.*`, `general.output`, `general.advanced.*` and `animation.fps` are stored but not consumed by any command; `guidance.*` is used only by `brief prompt`.
- `--despeckle` is blunt; palette extraction is heuristic; the Unity importer is uncompiled; Aseprite import steps are unverified; there is no native `.aseprite` writer.
- The CI workflow (Windows/macOS/Python 3.12 matrix) has never run.

## Repo hygiene

Work on a branch, commit in small steps, keep `out/` and caches untracked, rebuild examples instead of committing outputs.
