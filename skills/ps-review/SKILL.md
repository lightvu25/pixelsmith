---
name: ps-review
description: Runs a 100% read-only QA audit covering ground lock, suite parity, body lock, normal/VFX parity, and Tier-4 status. Invoke /ps-review to inspect without modifying inputs.
---

# /ps-review

Perform a read-only quality audit and return an actionable checklist without altering any project input or built asset.

## Context Resolution
Accept an optional target path (`spec.json`, workspace dir, or `scene.json`). When omitted, scan the workspace for `work_order.json`, `brief.json`, char_*/brief.json, anims/*/spec.json, or `scene.json`; ask only when multiple targets are ambiguous.

## Workflow
1. **Run read-only delivery gate (NO `--build`):**
   ```bash
   pixelsmith gate TARGET --profile deliver --json
   ```
   (`gate` already runs `verify_showcase_gif` read-only; pass `--workspace-root DIR` for standalone dirs without `.git`/`pyproject.toml`.)
2. **Emit a single diagnostic beat-strip inside `out/`:**
   ```bash
   pixelsmith anim beat-strip anims/ACTION/spec.json -o anims/ACTION/out/review_beat_strip.png --scale 3 --max-frames 12
   ```
   Relative `-o out/*.png` resolves against shell cwd, not `--workspace-root`; keep it inside `workspace/out/*.png` and raise `--max-frames` (default `8`) for 12–14f clips.
3. **Check M1/M2 contracts when present:**
   ```bash
   pixelsmith anatomy check anatomy.json --strict
   pixelsmith layers check layers.json --strict
   ```
4. **Report Tier 1–3 findings + Tier-4 honestly:**
   - `ground_policy: "fixed_floor"` (`0px` downward penetration) and shared `ground_y` suite parity.
   - `body_lock` SHA-256 digest integrity, normal/split-VFX parity, anti-stiffness, and `joint_shading` (`"seamless"` default).
   - State `Tier-4 = PENDING_HUMAN_REVIEW` explicitly.
   - Return an actionable checklist routing overlay/VFX polish to `/ps-vfx` and body, pose, timing, or floor fixes to `/ps-comment`.

## Guardrails
- **100% read-only on project inputs:** NEVER edit `.pgrid`, `.patch`, `spec.json`, `rig.json`, `brief.json`, or `scene.json`.
- **Forbidden commands:** NEVER run `gate --build` and NEVER run `showcase --verify` (which overwrites `showcase.gif` and `showcase_contact.png`).
- Aseprite MCP is handoff-only; never fake Tier-4 approval (`PENDING_HUMAN_REVIEW`).

## References
- Core rules: [pixelsmith](../pixelsmith/SKILL.md)
- Failure modes: [pixel-art-failure-modes.md](../pixelsmith/references/pixel-art-failure-modes.md)
- Visual discipline: [visual-discipline.md](../pixelsmith/references/visual-discipline.md)
