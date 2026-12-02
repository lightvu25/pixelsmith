# Changelog

## Unreleased

Motion analysis, brief wiring, and evaluation tooling (verified on Windows + Python 3.12; visual motion quality remains pending blind human rating).

- **Multi-channel reversal detection** (`animlint`, `retime --hold-extremes`): union across amplitude-filtered (`>= 0.75px`) 1D motion axes (`cx`, `cy`, `span_x`, `span_y`, `lr_dy`, and area-conserved minority detail colors) so symmetric squash/stretch, counter-swinging walk legs, and internal eye/detail movements register reversals.
- **Pingpong endpoints and GIF preview**: **compatibility note** — styled `pingpong` specs (`smooth`) now check turnaround endpoints (`0` and `N-1`) for `no-ease` and hold them under `retime --hold-extremes`; `anim build` expands `pingpong` specs (`N >= 3`) to `2N - 2` frames inside `NAME.gif` while keeping `N` unique frames in `NAME.png` and `NAME.json`.
- **Shift-aligned `redraw-suspected`**: when `anchor: "none"` or `root_motion: true`, rigid integer translation is aligned before measuring pixel change ratio so `shift`-based jumps and lunges are not flagged as redraws unless also reshaped or recolored.
- **Opt-in part checks**: `detached-part` (`detached_check=1` in `smooth` and `limited`, `0` on unstyled/`sketch`/`snappy`; `detached_tolerance=2` on `death`) catches unfilled gaps after `move`; explicit opt-in `part-pop` (`checks.pop_check=1`) checks single-step part jumps with size-scaled `max_step_px`.
- **Styles, sketch pass, and `lint-frames`**: `anim build --keys-only` lints under the `sketch` profile; rhythmic non-uniform template timings for `walk`, `run`, and eventless `snappy` scaffolds; `limited` `min_frames=2`; `hurt --style smooth` sets `min_frames=5`; `anim lint-frames` and `evals/collect.py` support `--style`, `--timings`, sidecar sheet JSON durations, and `.gif` files.
- **Brief settings wired**: `animation.fps` sets constant durations and disables `uniform-timing` and `no-ease` checks (with a printed note); `guidance.camera_view=top-down` defaults `anchor` to `none`; `clean` reads optional `init_image.path` and `general.advanced.colors` from `--brief` and adds `--no-remove-bg`; `anim new` adds `--style-file`; `brief show` prints `advanced` entries.
- **Evaluation corpus and blind rating pack**: synthetic/hand-crafted `evals/corpus/` (`calibration`, frozen `held_out`, `blind_extra`, and measured `baseline_v0_2_0.json`: `4/12` -> `12/12` on `held_out`) plus `evals/blind_pack.py` and `evals/score_ratings.py`.
- **Fixes**: cross-drive `os.path.relpath` fallback on Windows (with stderr note) in `anim new`; 1-frame `anim build` no longer reports a nonexistent diff file.

## 0.2.0

Smoother animation and a settings file.

- **Brief** (`brief.json`, `pixelsmith brief init/ask/set/show/check/prompt/fill`): a settings file modeled on AI sprite tools'
  "Create Image" dialog (description, camera view, direction, outline, detail, init image, output method, remove background,
  size, palette) plus animation settings. Unset fields become questions the agent puts to the user. `brief prompt` composes an
  image-generation prompt. `clean --brief` and `anim new --brief` read it.
- **Animation styles**: `sketch`, `limited`, `smooth`, `snappy`. `smooth` scaffolds in-between frames and eased timing;
  `snappy` adds hit-stop; `sketch` is key poses only with relaxed checks. Playback: loop, once, pingpong.
- **Sketch pass**: `anim build --keys-only` builds just the key poses (in-between time is folded into the keys).
- **Smoothness checks** in the animation linter: `no-ease` (motion reverses with no slow-in/slow-out), `too-few-frames`,
  `uniform-timing`. Off unless a style asks for them, so existing specs behave as before.
- **`anim retime`**: hold the extremes, ease a segment along a curve, or set a frame rate, without touching pixels.
- New example: a smooth 6-frame slime idle; the old 4-frame version is kept as `idle_choppy`.
- `prompts/`: plan -> assess -> implement workflow for AI agents, with a combined `MEGA-PROMPT.md` and a plan-first prompt for a separate
  style-consistency repo. Tests check the prompts against the real CLI and files.
- Fix: the CLI no longer prints a traceback when its output pipe is closed (`... | head`).
- Fix: retime validated frame ids after indexing them. Fix: the ease reference time is a typical non-extreme frame.

## 0.1.0

First release.

- `clean`: palette snapping (Lab), border-connected background removal, pixel-grid detection,
  core-weighted block voting so 1px details survive blur
- `.pgrid` indexed text format, `show` with coordinate rulers, `lint`, `diff`
- Patch engine (`at`, `move`, `copy`, `shift`, `set`, `fill`, `replace`, `flip x`) with line-numbered errors
- Animation specs, templates (idle, walk, run, attack, hurt, death, custom), `anim build`
  (frames, sprite sheet, Aseprite-style JSON, GIF, contact sheet, diff sheet)
- Animation linter and `lint-frames` for loose PNG frames
- Agent skill (`skills/pixelsmith`) with progressive-disclosure references
- Experimental Unity importer (not compiled in CI)
