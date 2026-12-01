# Changelog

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
