---
name: ps-build
description: Completes in-betweens, Pass-2 VFX, retiming, review gating, and showcase preview from an approved Pass-1 draft. Invoke /ps-build after /ps-draft approval.
---

# /ps-build

Turn an approved Pass-1 draft into a finished, review-gated animation clip with punchy VFX and verified showcase output.

## Context Resolution
Accept an optional `spec.json` path or action name. When omitted, scan the workspace for `work_order.json`, `brief.json`, char_*/brief.json, anims/*/spec.json, or `scene.json`; ask only when multiple targets are ambiguous.

## Workflow
1. **Mode 1 (`pure_2d`):**
   - Populate in-betweens:
     ```bash
     pixelsmith anim draft anims/ACTION/spec.json --curve ease-in-out --arc-lift 2
     ```
   - Layer 4-beat VFX (`vfx_smear_fan`, `vfx_impact_flash`, `vfx_shockwave`, `vfx_sparks`, `vfx_dust`) keeping `ground_policy: "fixed_floor"` at `0px` downward penetration (`max_y <= ground_y`).
   - Run `choreo check` and `motion check` when contract files exist.
2. **Mode 2 (`hybrid_3d_2d`, M2 specs):**
   - Inspect `spec.json["body_lock"]` **read-only** first.
   - Call `pixelsmith anim lock-body anims/ACTION/spec.json` **only when `body_lock` is absent** (pass `--workspace-root DIR` if standalone).
   - If `body_lock` is already present and `gate` reports `locked-body-layer-mutated`, **STOP and redirect to `/ps-comment`**—never re-run `anim lock-body` to overwrite hashes.
   - Author Pass-2 on `vfx_back`, `detail_overlay` (`rim_flare`), and `vfx_front` (`@weapon_tip` `vfx_trail`, `white_pop`, `@ground_y` `vfx_shockwave`, `vfx_sparks`). Always emit `own -` before switching layers.
3. **Build, inspect, gate & showcase (both modes):**
   ```bash
   pixelsmith anim retime anims/ACTION/spec.json --hold-extremes 1.6
   pixelsmith anim build anims/ACTION/spec.json
   pixelsmith anim beat-strip anims/ACTION/spec.json -o anims/ACTION/out/build_beat_strip.png --scale 3 --max-frames 12
   pixelsmith gate anims/ACTION/spec.json --profile review --json
   pixelsmith showcase anims/ACTION/spec.json -o out/showcase --scale 3 --verify
   ```
   Repair lint issues up to 3 rounds (only run `anim retime` if pacing needs extreme holds). Keep `joint_shading` as `"seamless"` unless mechanical `"articulated"` was requested.

## Guardrails
- **Never mutate locked Pass-1 body layers** (`locked-body-layer-mutated`) and **never silently re-lock dirty body edits**.
- Relative `-o out/*.png` resolves against shell cwd, not `--workspace-root`; write beat-strips inside `workspace/out/*.png`, pass `--workspace-root DIR` on `anim beat-strip`, `anim lock-body`, and `gate` for standalone dirs, and pass `--max-frames N` (default `8`) for full 12–14f clips.
- Aseprite MCP is handoff-only. Keep Tier-4 as `PENDING_HUMAN_REVIEW`; never fake human approval.

## References
- Core rules: [pixelsmith](../pixelsmith/SKILL.md)
- VFX craft: [vfx-impact-craft.md](../pixelsmith/references/vfx-impact-craft.md)
- Mode 2: [mode-hybrid-3d-2d.md](../pixelsmith/references/mode-hybrid-3d-2d.md)
- Animation principles: [animation-principles.md](../pixelsmith/references/animation-principles.md)
