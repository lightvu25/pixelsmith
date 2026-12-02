# Changelog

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
