---
name: ps-export
description: Builds canonical native 1x engine/handoff exports, showcase GIFs, 3-form scene packages, and delivery reports. Invoke /ps-export when ready to ship verified assets.
---

# /ps-export

Produce verified canonical exports, handoff packages, and a delivery validation report from approved clips or scenes.

## Context Resolution
Accept an optional target path and/or export targets. When omitted, scan the workspace for `work_order.json`, `brief.json`, char_*/brief.json, anims/*/spec.json, or `scene.json`; ask only when multiple targets are ambiguous.

## Workflow
1. **Confirm export targets** if unspecified:
   - **Unity 2D URP + Aseprite handoff (canonical native `1x`):**
     ```bash
     pixelsmith anim build anims/ACTION/spec.json --normal-maps --split-vfx --combat-events --aseprite
     ```
     Add `--export-scale K` alongside `--scale` only to emit nearest-neighbor `export_{K}x/` sidecars—never replace canonical `1x` sheets.
   - **Showcase GIF:**
     ```bash
     pixelsmith showcase TARGET -o out/showcase --scale 3 --verify
     ```
   - **Scene 3-Form package:**
     ```bash
     pixelsmith scene build scene.json -o out/scene --qa
     pixelsmith package verify out/scene
     ```
2. **Gate delivery & emit report:**
   ```bash
   pixelsmith gate TARGET --profile deliver --report VALIDATION_REPORT.md
   ```
   Pass `--workspace-root DIR` on `gate`, `anim beat-strip`, or `anim lock-body` for standalone dirs without `.git`/`pyproject.toml`. Keep any diagnostic `-o out/*.png` inside `workspace/out/` (cwd-relative, not `--workspace-root`) and use `--max-frames N` (default `8`) for 12–14f clips.
3. **Report deliverables:** List exact output file paths, SHA-256 / manifest verification status, `ground_policy: "fixed_floor"` (`0px` downward penetration) and `joint_shading` (`"seamless"` default) status, and `Tier-4 = PENDING_HUMAN_REVIEW`.

## Guardrails
- **Aseprite MCP is handoff-only:** Emit `.aseprite` files via `--aseprite` or `scene build`; never draw pixels through Aseprite MCP.
- **Canonical sheets stay native `1x`.**
- Never fake Tier-4 human sign-off; leave acceptance as `PENDING_HUMAN_REVIEW`.

## References
- Core rules: [pixelsmith](../pixelsmith/SKILL.md)
- Unity export: [unity-export.md](../pixelsmith/references/unity-export.md)
- Production handoff: [production-handoff.md](../pixelsmith/references/production-handoff.md)
