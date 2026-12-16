# Animation principles for pixel sprites

For object-specific environmental motion rules (Articulated vegetation/leaves/branches, slow Environmental Drift clouds/mist, Mechanical spins, Fluid/steam, speed budgets, and mandatory quality gates), also load the single source of truth: `references/natural-motion-and-taxonomy.md`.

## Styles

| Style | Use for | Built as |
|---|---|---|
| `sketch` | Rough blocking to approve motion | Key poses only, slow timing, relaxed checks |
| `limited` | Retro or low-budget look | Few frames, holds, no in-betweens |
| `smooth` (default) | Polished game animation | Key poses + in-betweens, eased timing, overlapping action |
| `snappy` | Combat and game feel | Fast frames, anticipation, smear, long hit-stop on the impact |

`--keys-only` on `anim build` gives a sketch pass of any spec: just the key poses, with the in-betweens' time folded in.

## Why animations feel choppy, and what fixes it

A measured example: a 4-frame idle moved the body a constant ~0.5px per frame, reversed direction instantly at
the top and bottom, used the same 140ms for every frame, and repeated the neutral pose. That reads as a mechanical bounce.

1. **Slow into the extremes.** Where motion reverses, hold that frame longer (about 1.4-1.8x a typical frame) or move less
   on the frames around it. `pixelsmith anim retime SPEC --hold-extremes 1.6` does the timing.
2. **Fast through the middle.** In-betweens are short (about 0.5-0.6x of the keys).
3. **Overlap.** Do not move every part on the same frame. Let the face lead by one frame going up and the body follow; let
   tails, cloth, hair, and weapons lag. At 16-32px this is how you get "half-pixel" motion.
4. **Enough frames.** Smooth cycles usually need 6+; a pair of key poses with nothing between them looks like a toggle.
5. **Vary the timing.** Equal durations on every frame read as mechanical.
6. **No repeated poses back to back.** Hold with `duration_ms` instead.
7. **Close the loop.** The last frame must lead into the first as gently as every other step.
8. **Anticipation and follow-through** for actions: wind up opposite to the motion, overshoot, then settle.
9. **Squash and stretch** keeps the volume: when something gets taller it gets narrower, and vice versa.

Pixel animation is mostly *small, deliberate* moves. At 16-64px, one pixel is a big motion.

## Always

- **Frame 0 is the approved master.** Later frames are patches of earlier ones.
- **Change budget:** most frames change roughly 10-40% of the sprite. More means you redrew it.
- **Anchor:** the lowest opaque row (feet, base) stays put, except in jumps.
- **Secondary motion lags:** hair, cloth, tails, and weapons trail the body by one frame.
- **Holds use `duration_ms`**, not repeated frames. Identical neighbors are flagged.
- **Loops:** the last frame must lead to frame 0 about as smoothly as every other step.
- **Silhouette:** read the pose as a solid shape. If the silhouette doesn't say what the action is, the pose is weak.
- **Part & joint consistency:** when a weapon, tool, or limb rotates, inspect every pose visually to confirm its proportions and attachment point stay identical (e.g., a T-shaped hammer keeps symmetric head overhang on both sides of the shaft at every angle rather than morphing into a hatchet, and handle/limb length stays constant).
- **Spacing:** key poses first (contact, peak, passing), then in-betweens. In-betweens move 1px.

## Timing (starting points)

| Animation | Frames | Typical ms/frame | Notes |
|---|---|---|---|
| idle | 2-4 | 120-300 | Slow; 1px motion; longest hold on the neutral pose |
| walk | 6-8 | 100-130 | Feet planted; body dips 1px on the "down" frames |
| run | 6-8 | 70-90 | Flight frames lift both feet; allow `baseline_tolerance` 2 |
| attack | 4-6 | 50-120 | Slow anticipation, 1 very fast strike frame, slower recovery |
| hurt | 2-3 | 70-110 | Snap away from the hit, ease back |
| death | 5-8 | 90-120, last 400+ | Last frame is a long hold, not repeated frames |

12 fps is about 83 ms per frame.

## Per-animation tips

- **Idle:** inhale = chest/head up 1px, exhale = back down. Optional blink every few cycles.
- **Walk:** legs alternate; arms swing opposite to legs. "Contact" frames are widest, "passing" frames narrowest.
- **Run:** lean forward. Flight frames: legs spread, body 1-2px higher.
- **Attack:** pull back first (anticipation) so the strike reads. Mark the strike frame with `"events": ["hit"]`. A one-frame smear (stretched weapon trail) sells speed.
- **Hurt:** push the body opposite to the hit, close or widen the eyes, optionally flash with `replace`.
- **Death:** hit → stagger → fall → land (`"events": ["land"]`) → settle → rest. Large silhouette change is expected; the template relaxes those checks.
- **Custom prompts** (e.g. "slime that hops", "wizard casting"): break the motion into anticipation, action, follow-through, recovery; use `--template custom --frames N`; set `"anchor": "none"` for jumps.

## Core motion mechanics & schematics (`VR-001`..`VR-003`)

Inspect `references/visual-index.md` schematics (`VR-001`..`VR-003`) when blocking locomotion, jumps, or combat strikes:

- **8/6/4 run drop-out formula (`VR-001`):** Build an **8-frame** smooth cycle around four half-cycle beats (`contact -> recoil -> passing -> high/flight` mirrored left/right). Trim to **6 frames** for punchier action by tightening recoil/flight overlap, or **4 frames** for snappy retro runs by dropping the `passing` frames so silhouettes alternate sharply between wide `contact/flight` strides and compressed `recoil` beats.
- **Torso-bounce-first rule:** Drive vertical bounce from the torso/pelvis core first (`recoil` drops `-1` to `-2px`, `high/flight` lifts `+1` to `+2px`) and let head/hair/cloth react 1 frame later—never bounce only the legs under a frozen torso.
- **3D (`X, Y, Z`) torso-yaw landmark shifting & limb depth:** Even in side/three-quarter views, shift torso landmarks (sternum, belt buckle, tunic seam) laterally across the torso cylinder as shoulders and hips counter-rotate, and darken receding far limbs ~25–35% in value relative to near limbs so crossing arms/legs never tangle.
- **5-phase jump (`VR-002`):** Stage jumps through `takeoff` (anticipation crouch + launch dust), `rise` (upward directional stretch), `apex_invert` (compact hang where trailing cloth/limbs flip polarity), `fall` (downward directional stretch reaching for landing), and `contact_squash` (impact compression + `brake` settle + side dust).
- **Directional squash, stretch, and brake:** Stretch along the active travel vector (`W * H ≈ const`) and compress perpendicular to impact, then add a 1–2 frame `brake` recovery back to neutral volume.
- **Hero (`1f`) vs. enemy (`3–4f`) anticipation & smear/VFX staging (`VR-003`):** Keep player hero attacks at **1 frame** of tight anticipation for responsive input feel, paired with a wide crescent slash smear (bright leading edge, tapering trail). Give enemy attacks a **3–4 frame** coiled telegraph with radial VFX charge staging so players get a clear dodge/parry window.

## `FrameSpec.role` & the Mold -> Inspect -> Pass-3 2D Polish Loop

For dynamic `>=48px`, `>=10f` M2 animations, tag key/breakdown frames in `spec.json` with `FrameSpec.role` (`neutral`, `anticipation`, `breakdown_smear`, `impact_squash`, `overshoot`, `follow_through`, `recovery`; keep deform roles `breakdown_smear`/`impact_squash`/`overshoot` at `<=40%` of frames and `0` in `idle` clips) and follow the 3-step craft loop in `references/mold-and-2d-polish.md`:
1. **Mold (`pixelsmith mold init SPEC --attach`, `pixelsmith mold check SPEC --strict`):** Author 3-segment Bézier spine flexion, child-propagated squash, and 3D prop yaw/Z-crossing (`base` stays `"master"` or `f0` for zero cumulative melt).
2. **Inspect (`pixelsmith mold inspect SPEC -o guide/`):** Read `*_mold_guide.png` and `mold_landmarks.json`, then verify the mold-only sheet before polishing.
3. **Pass-3 2D Polish (`FrameSpec.override_patch`):** Sculpt the 4–6 high-energy frames with `@landmark`-anchored Polish DSL verbs (`references/patch-format.md`) and verify with `pixelsmith gate SPEC --profile deliver`.

## Reading lint warnings

| Code | Usually means | Fix |
|---|---|---|
| `redraw-suspected` | Patch rebuilt the character | Patch only the moving part |
| `baseline-moved` | Feet float or sink | Re-anchor, or `"anchor": "none"` for a jump |
| `sliding` | Body drifts sideways | Shift back, or `"root_motion": true` if intended |
| `silhouette-drift` | Character grows or shrinks | Compare against frame 0 with `pixelsmith diff` |
| `flicker` | A pixel toggles on and off | Make the change persist or remove it |
| `duplicate-frame` | Two identical frames in a row | Merge them and lengthen the duration |
| `loop-seam` / `loop-duplicate` | Visible snap or pause at the loop point | Add a transition frame / drop the duplicate |
| `unfilled-patch` | Stub patch has no commands yet | Fill it in |
| `detached-part` | Frame splits into more `>=3px` parts than frame 0 (`smooth`/`limited`) | Refill the row vacated by `move`, or raise `detached_tolerance` |
| `part-pop` | Explicit opt-in (`checks.pop_check: 1`): part jumps past `max_step_px` | Add an in-between or reduce step distance |
| `no-ease` | Motion reverses at constant timing (`smooth`, including `pingpong` endpoints) | `anim retime --hold-extremes`, or add a smaller in-between |
| `too-few-frames` | Fewer frames than the style needs | Add in-betweens, or pick `limited` on purpose |
| `uniform-timing` | Every frame lasts the same time (smooth/snappy) | Hold extremes, speed through the middle |
| `palette-drift` | Later frames use colors frame 0 doesn't (loose PNGs) | Recolor to the palette |

Thresholds are heuristics. Raise them in the spec's `checks` block when the motion is intentional
(for example a death animation). Note that `anim build` expands `direction: "pingpong"` specs into a full back-and-forth cycle inside `NAME.gif` while keeping `N` unique frames in `NAME.png` + `NAME.json`. Checks remain blind to limb arcs, self-occlusion across the torso, rotation, and palette cycling — look at the preview.
