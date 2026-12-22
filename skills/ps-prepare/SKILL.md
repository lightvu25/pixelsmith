---
name: ps-prepare
description: Prepares a Pixelsmith work order, brief, and visual plan with one batched question set. Invoke /ps-prepare before drafting sprites or animations.
---

# /ps-prepare

Plan and lock project decisions before any sprite or animation authoring starts.

## Context Resolution
Accept an optional prompt, path, or notes. When omitted, scan the workspace for `work_order.json`, `brief.json`, char_*/brief.json, anims/*/spec.json, or `scene.json`; ask only if multiple targets are ambiguous.

## Workflow
1. **Compile intent & detect backend:**
   ```bash
   pixelsmith spec compile "PROMPT" -o work_order.json --json
   pixelsmith backend detect --json
   ```
   (`aseprite_policy` defaults to `local_only` unless the user mentions Aseprite; Aseprite MCP is handoff-only.) For direct brief setup, use `pixelsmith brief init` and `pixelsmith brief ask`.
2. **ONE batched question set** covering:
   - Pipeline mode: Mode 1 (`pure_2d`) vs Mode 2 (`hybrid_3d_2d`) for animated characters.
   - Canvas size, palette, camera view, and required animation clips.
   - Floor lock: `ground_policy: "fixed_floor"` (`0px` downward penetration) and shared `ground_y`.
   - Pass-1 `joint_shading`: default `"seamless"` (`"articulated"` only for mechanical joints).
3. **HARD STOP 1:** Wait for the user's answers before resolving or writing final specs.
4. **Lock plan artifacts:**
   ```bash
   pixelsmith spec resolve work_order.json --json
   ```
   This emits char_<slug>/brief.json and char_<slug>/visual_plan.json. Direct brief path: run `pixelsmith brief set`, `pixelsmith brief check`, and:
   ```bash
   pixelsmith plan init -o visual_plan.json --brief brief.json
   ```
   Pass `--force` only on an intentional re-init of an existing `visual_plan.json`.
5. **HARD STOP 2:** Present locked `work_order.json`, `brief.json`, and `visual_plan.json` for confirmation before suggesting `/ps-draft`.

## Guardrails
- **Two hard stops** are mandatory (after batched questions, and after locking plan artifacts).
- **Do NOT draw, clean, scaffold, or generate sprites** in `/ps-prepare`.
- Relative `-o out/...` paths resolve against shell cwd, not `--workspace-root`; keep outputs inside `workspace/out/` and pass `--workspace-root DIR` on `gate`, `anim beat-strip`, or `anim lock-body` for standalone dirs without `.git`/`pyproject.toml`.
- Never fake Tier-4 human sign-off; leave acceptance as `PENDING_HUMAN_REVIEW`.

## References
- Core rules: [pixelsmith](../pixelsmith/SKILL.md)
- Brief schema: [brief.md](../pixelsmith/references/brief.md)
- Visual plan: [visual-planning.md](../pixelsmith/references/visual-planning.md)
