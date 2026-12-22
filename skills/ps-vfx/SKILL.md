---
name: ps-vfx
description: Adds or refines 2D VFX and rim-flare overlays without modifying locked body layers. Invoke /ps-vfx for impact arcs, sparks, trails, shockwaves, or dust polish.
---

# /ps-vfx

Polish VFX and `detail_overlay` accents strictly on overlay layers while leaving body silhouettes and timing untouched.

## Context Resolution
Accept an optional `spec.json` path or VFX notes. When omitted, scan the workspace for `work_order.json`, `brief.json`, char_*/brief.json, anims/*/spec.json, or `scene.json`; ask only when multiple targets are ambiguous.

## Workflow
1. **Inspect spec & capture baseline:**
   ```bash
   pixelsmith anim beat-strip anims/ACTION/spec.json -o anims/ACTION/out/vfx_before.png --scale 3 --max-frames 12
   ```
   (Relative `-o out/*.png` resolves against shell cwd, not `--workspace-root`; keep outputs inside `workspace/out/*.png`, pass `--workspace-root DIR` when standalone, and set `--max-frames N` beyond default `8` for 12–14f clips.)
2. **Protect body layers before editing:**
   - **M2 specs:** inspect `spec.json["body_lock"]` **read-only** first.
     - If absent, enable lock:
       ```bash
       pixelsmith anim lock-body anims/ACTION/spec.json
       ```
     - If already present, verify integrity first:
       ```bash
       pixelsmith gate anims/ACTION/spec.json --profile review --json
       ```
       If `locked-body-layer-mutated` fires, **STOP and redirect to `/ps-comment`**.
   - **Flat Mode 1 specs (no `anatomy`/`layers`):** skip `anim lock-body`, capture a snapshot, and restrict edits strictly to VFX commands (`vfx_*` / `vfx_clear`):
     ```bash
     pixelsmith repair snapshot anims/ACTION/spec.json -o anims/ACTION/out/before.npz
     ```
3. **Edit overlay layers only:** Modify only `vfx_back`, `detail_overlay` (`rim_flare`, keeping `y <= ground_y` under `ground_policy: "fixed_floor"` for `0px` downward penetration), and `vfx_front`. Always emit `own -` before switching layers and follow the 4-beat recipe (`erode`, `hot_edge`, `white_pop`, `vfx_shockwave`, `vfx_sparks`, `vfx_clear`).
4. **Rebuild & compare:**
   ```bash
   pixelsmith anim build anims/ACTION/spec.json
   pixelsmith anim beat-strip anims/ACTION/spec.json -o anims/ACTION/out/vfx_after.png --scale 3 --max-frames 12
   pixelsmith gate anims/ACTION/spec.json --profile review --json
   ```

## Guardrails
- **STRICTLY FORBIDDEN:** Never run `anim lock-body --unlock` and never re-run `anim lock-body` on an already-locked spec.
- Route any body, pose, `joint_shading` (`"seamless"` default), or timing edit to `/ps-comment`.
- Aseprite MCP is handoff-only; Tier-4 stays `PENDING_HUMAN_REVIEW`.

## References
- Core rules: [pixelsmith](../pixelsmith/SKILL.md)
- VFX craft: [vfx-impact-craft.md](../pixelsmith/references/vfx-impact-craft.md)
- Patch format: [patch-format.md](../pixelsmith/references/patch-format.md)
- Visual index: [visual-index.md](../pixelsmith/references/visual-index.md)
