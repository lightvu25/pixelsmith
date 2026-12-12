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
