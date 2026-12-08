# WAVE 4 & GATE Q REPORT — CHOREOGRAPHY V1, HTML REVIEW PACK & REMEDIATION

**Date:** 2026-12-08  
**Wave:** Wave 4 (`W4_ANIMATION_AND_REPAIR.md`)  
**Automated & Visual-Inspection Status:** **PASS** (14/14 tests green, all 3 target animations + 2 remediated rigs verified)  
**Gate Q Tier-4 Human Playback Status:** **`PENDING_HUMAN_REVIEW`** (Owner live inspection & signed `acceptance.json` via the 3 archived HTML Look-Round Review Packs required — AI never self-certifies Tier 4)

---

## A. Implementation Completed

1. **Native Choreography V1 Engine (`src/pixelsmith/choreo.py`):**
   - Implemented closed schema `pixelsmith-choreography/1`, strict V1 phase vocabulary (`neutral`, `anticipation`, `strike`, `follow_through`, `recovery`, plus cyclic V1 phases), and explicit negative guard rejecting `"impact"` / `"Impact"` as any phase value or JSON key (`forbidden-impact-phase`).
   - Enforced `motion_mode: "hybrid_discrete"` (explicitly rejecting default auto-rotation/warping/motion-blur).
   - Implemented action-specific `motion_contract` QA (`choreo-phase-mismatch`, `choreo-pin-violation`, `choreo-off-action-budget`, `grip-contact-insufficient`, `pose-distinctness`, `body-participation`, `arc-continuity` applied only to `trajectory_kind: "arc"`), plus 1× + zoomed key-pose silhouette strip renderer (`write_silhouette_strip`).
2. **Self-Contained HTML Look-Round Review Pack (`src/pixelsmith/review_pack.py`):**
   - Zero-dependency `file://`-openable HTML generator (`index.html`) with 1×/3×/6× crisp nearest-neighbor `<canvas>` playback, `0.5x` slow-mo toggle, `<`/`>` frame stepping, live M2 layer toggles, embedded Contact / Diff / Provenance MC-Diff / Silhouette sheets, Four-Tier Verdict Banner, NEXT Look-Round diagnosis block, and owner review form exporting SHA-256 bound `acceptance.json` (`pixelsmith-acceptance/1`, strictly separated from Formal C2 via `evaluation_scope: "exploratory_gate_q_not_formal_c2"`).
3. **CLI Integration (`src/pixelsmith/cli.py`, `src/pixelsmith/anim.py`):**
   - Added `pixelsmith choreo init|check|silhouettes|review-pack|verify-acceptance` and optional `"choreography"` link in `spec.json` with workspace containment checks.
4. **Remediated Rigs & All 3 Target Gate Q Animations (preserving original `examples/tree_enemy/` intact):**
   - [examples/tree_enemy_remediated/](file:///D:/pixelsmith/examples/tree_enemy_remediated/master.pgrid): cleaned all 15 cool blue/teal bark pixels, all 6 accidental yellow trunk specks (preserving all 4 `head_face` eye glints), and repaired `underpaint/body.pgrid` at `(44, 70..71)`; `0` `anatomy`/`layers` f0 warnings, `0` material/orphan defects, Policy B locked (`anatomy.lock.json`).
   - [examples/tree_enemy_remediated/anims/claw_strike_vslice/](file:///D:/pixelsmith/examples/tree_enemy_remediated/anims/claw_strike_vslice/spec.json): 7-frame Choreography V1 claw swipe (`min_active_iou=0.9017`, `body_participation=1.0`, `arc_travel=16.85px`, `0` underpaint-boundary orphans, `0px` RGBA composite diff, `--hide-layer front_arms` clean).
     - Review Pack: [claw_strike_vslice/review_pack/index.html](file:///D:/pixelsmith/docs/plans/product-improvement/evidence/gate-q/claw_strike_vslice/review_pack/index.html)
   - [examples/player_rigged/](file:///D:/pixelsmith/examples/player_rigged/master.pgrid): 8-part semantic M1 + 3-layer M2 rig (`bg_scarf_arm`, `body` with complete torso underpaint, `fg_weapon_arm`) built from `examples/player/master.pgrid`; `0` f0 warnings, `0px` 5-panel composite diff, Policy B locked.
   - [examples/player_rigged/anims/sword_slash/](file:///D:/pixelsmith/examples/player_rigged/anims/sword_slash/spec.json): 6-frame Choreography V1 hybrid discrete slash (coil anticipation -> pointed horizontal glowing cyan slash `f3` -> low diagonal follow-through `f4` -> recovery; `min_active_iou=0.6962`, `body_participation=1.0`, `arc_travel=15.83px`, `>=3` 4-connected grip edges every frame, `--hide-layer fg_weapon_arm` clean).
     - Review Pack: [sword_slash/review_pack/index.html](file:///D:/pixelsmith/docs/plans/product-improvement/evidence/gate-q/sword_slash/review_pack/index.html)
   - [examples/player_rigged/anims/idle_breathe/](file:///D:/pixelsmith/examples/player_rigged/anims/idle_breathe/spec.json): 6-frame layered breathing loop with `[17, 17, 17, 17, 17, 17]` exact `#73eff7` cyan sword glow conservation, `0` joint gaps, `--hide-layer fg_weapon_arm` clean.
     - Review Pack: [idle_breathe/review_pack/index.html](file:///D:/pixelsmith/docs/plans/product-improvement/evidence/gate-q/idle_breathe/review_pack/index.html)

## B. Verification Evidence & Visual Inspection Notes

- **Test Suite:** `pytest -q -p no:cacheprovider tests/test_choreo.py tests/test_review_pack.py tests/test_gate_q_animations.py` → **`14 passed in 9.02s`** (`0 failed`).
- **Cross-Rig Generalization Verified:** Linear thrust (`B22`), stoic spell-cast (`B24`), and held-out quadruped (`B23`) verified without hardcoding to `tree_enemy` or `player_rigged`.
- **Direct Visual Inspection Completed (via `read_file`):**
  - Inspected `examples/player_rigged/out/layers_preview/layers_preview_5panel.png` (`0px` diff, clean dark navy torso underpaint in Panel 4).
  - Inspected contact sheets, 1× + zoomed silhouette strips, and provenance MC-diffs for `claw_strike_vslice`, `sword_slash`, and `idle_breathe`.
  - Visual inspection caught and fixed two real visual defects across Look-Rounds: (1) a 1px left armpit slit on `idle_breathe` `f3` (`back_arm` offset aligned with torso), and (2) a blunt blade tip on `sword_slash` `f3` (sharpened to a tapered diamond point matching `f0`).
  - Honest visual note on `claw_strike_vslice`: because `trunk` and grounded `roots` share the `body` layer in the original M2 tree rig, `claw_strike_vslice` keeps `trunk` rooted to avoid root gaps/holes, reading as a clean articulated two-arm + vine swipe rather than a full trunk lunge; owner review via the HTML Review Pack will confirm whether `canopy`/`trunk` layer separation is desired for future boss swings.

## C. Gate Q Status

- **Automated Invariants, Contracts, Provenance (`0% UNKNOWN`), Layered Equivalence (`0px`), & Visual-Pack Readiness:** **PASS**.
- **Owner Live Playback Acceptance (`acceptance.json`):** **`PENDING_HUMAN_REVIEW`** — open the three HTML Review Packs linked above in any browser (`file://`) to review 1×/3×/6× live playback and export signed `acceptance.json`. Proceeding with Wave 5 and Wave 6 per the owner's full end-to-end master implementation directive while keeping Tier-4 sign-off clearly surfaced.
