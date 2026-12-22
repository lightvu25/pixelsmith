---
name: ps-draft
description: Drafts a master sprite and Pass-1 animation motion preview for user approval. Invoke /ps-draft after /ps-prepare locks the brief and visual plan.
---

# /ps-draft

Author the master silhouette and Pass-1 motion draft, then pause for user sign-off before locking or adding VFX.

## Context Resolution
Accept an optional target path or action name. When omitted, scan the workspace for `work_order.json`, `brief.json`, char_*/brief.json, anims/*/spec.json, or `scene.json`; ask only when multiple targets are ambiguous.

## Workflow
1. **Pick minimal references:**
   ```bash
   pixelsmith ref pick --task ACTION --max 3
   ```
2. **Mode 1 (`pure_2d`):**
   - Prepare master `.pgrid` (`clean` or draw), inspect `1x` & `8x` PNGs via `from-grid`, and run `pixelsmith lint`.
   - Scaffold clip (always pass `--template`; default is `idle`):
     ```bash
     pixelsmith anim new NAME --template ACTION --brief brief.json --master sprites/name.pgrid --out anims/ACTION --pipeline-mode pure_2d --ground-policy fixed_floor --with-contracts
     ```
   - Author key poses keeping `max_y <= ground_y` (`0px` downward penetration), then build keys:
     ```bash
     pixelsmith anim build anims/ACTION/spec.json --keys-only
     ```
   - Run `pixelsmith choreo review-pack anims/ACTION/spec.json -o review_pack --keys-only` **only when `spec.json` includes `anatomy.json`** (M1/M2); flat Mode 1 uses `anim build --keys-only` plus `anim beat-strip`.
3. **Mode 2 (`hybrid_3d_2d`):**
   - Run `pixelsmith backend detect --json`, then draft Pass 1 via `rig init` / `rig check` and:
     ```bash
     pixelsmith rig draft rig.json --action ACTION --out anims/ACTION --backend auto --normal-maps
     ```
     (Add `--skin-master` for an existing 2D master.) Or ingest a 3D asset:
     ```bash
     pixelsmith render3d ingest MODEL.glb -o anims/ACTION --size 64x64 --frames 12 --normal-maps --joint-shading seamless
     ```
   - Keep `joint_shading` as `"seamless"` by default; use `"articulated"` only for mechanical joints.
4. **Emit Pass-1 beat-strip (both modes):**
   ```bash
   pixelsmith anim beat-strip anims/ACTION/spec.json -o anims/ACTION/out/pass1_beat_strip.png --scale 3 --max-frames 12
   ```
   Relative `-o out/*.png` resolves against shell cwd, not `--workspace-root`; keep outputs inside `workspace/out/*.png`, pass `--workspace-root DIR` when standalone (no `.git`/`pyproject.toml`), and raise `--max-frames` (default `8`) for full 12–14f clips.

## Guardrails
- **HARD STOP:** Await user approval of `1x`/`8x` silhouette, shared `ground_y` (`0px` downward penetration), and Pass-1 motion before proceeding to `/ps-build`.
- **Forbidden before approval:** Do NOT call `anim lock-body` and do NOT add Pass-2 VFX.
- Aseprite MCP is handoff-only; Tier-4 status stays `PENDING_HUMAN_REVIEW`.

## References
- Core rules: [pixelsmith](../pixelsmith/SKILL.md)
- Mode 1: [mode-pure-2d.md](../pixelsmith/references/mode-pure-2d.md)
- Mode 2: [mode-hybrid-3d-2d.md](../pixelsmith/references/mode-hybrid-3d-2d.md)
- Visual index: [visual-index.md](../pixelsmith/references/visual-index.md)
