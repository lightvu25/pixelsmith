---
name: ps-comment
description: Applies scoped revisions from user feedback with snapshot diffing and fresh validation. Invoke /ps-comment to fix a pose, joint, timing, floor drift, or VFX note.
---

# /ps-comment

Address targeted feedback cleanly without disturbing unrelated frames, layers, or locked approvals.

## Context Resolution
Accept optional feedback text and/or a target path. When omitted, scan the workspace for `work_order.json`, `brief.json`, char_*/brief.json, anims/*/spec.json, or `scene.json`; ask only when multiple targets are ambiguous.

## Workflow
1. **Snapshot before editing:**
   ```bash
   pixelsmith repair snapshot anims/ACTION/spec.json -o anims/ACTION/out/before.npz
   pixelsmith anim beat-strip anims/ACTION/spec.json -o anims/ACTION/out/comment_before.png --scale 3 --max-frames 12
   ```
2. **Triage feedback to the smallest valid edit path:**
   - **(a) Body / pose / `joint_shading`:** For locked M2 specs, unlock intentionally, edit Pass-1 (`max_y <= ground_y`; default `joint_shading` is `"seamless"`, `"articulated"` only for mechanical joints), then re-lock:
     ```bash
     pixelsmith anim lock-body anims/ACTION/spec.json --unlock
     # edit Pass-1 body/poses here (keep max_y <= ground_y)
     pixelsmith anim lock-body anims/ACTION/spec.json
     ```
   - **(b) VFX / detail:** Keep `body_lock` intact; edit overlays using `own -` before layer switches.
   - **(c) Timing / hit-stop:** Adjust pacing cleanly:
     ```bash
     pixelsmith anim retime anims/ACTION/spec.json --hold-extremes 1.6
     ```
   - **(d) Floor drift:** Align the shared `ground_y` across the clip suite (`ground_policy: "fixed_floor"`, `0px` downward penetration).
3. **Rebuild, check scope & re-verify:**
   ```bash
   pixelsmith anim build anims/ACTION/spec.json
   pixelsmith anim beat-strip anims/ACTION/spec.json -o anims/ACTION/out/comment_after.png --scale 3 --max-frames 12
   pixelsmith gate anims/ACTION/spec.json --profile review --json
   ```
   When a `repair_scope.json` exists (`schema`: `pixelsmith-repair-scope/1`, `reason`, optional `target_frames`, `target_layers`, `target_regions`; no `repair init` command exists), verify containment:
   ```bash
   pixelsmith repair check anims/ACTION/spec.json --scope repair_scope.json --before anims/ACTION/out/before.npz
   ```

## Guardrails
- **No stale PASS reuse:** Any 1px or timing edit invalidates prior PASS results—always rebuild and re-gate.
- Keep edits strictly scoped to the user's comment. Relative `-o out/*.png` resolves against shell cwd, not `--workspace-root`; write outputs inside `workspace/out/*.png`, pass `--workspace-root DIR` when standalone, and set `--max-frames N` (default `8`) for 12–14f clips.
- Aseprite MCP is handoff-only; Tier-4 stays `PENDING_HUMAN_REVIEW`.

## References
- Core rules: [pixelsmith](../pixelsmith/SKILL.md)
- Failure modes: [pixel-art-failure-modes.md](../pixelsmith/references/pixel-art-failure-modes.md)
- Patch format: [patch-format.md](../pixelsmith/references/patch-format.md)
- Animation principles: [animation-principles.md](../pixelsmith/references/animation-principles.md)
