# Animation principles for pixel sprites

Pixel animation is mostly *small, deliberate* moves. At 16-64px, one pixel is a big motion.

## Always

- **Frame 0 is the approved master.** Later frames are patches of earlier ones.
- **Change budget:** most frames change roughly 10-40% of the sprite. More means you redrew it.
- **Anchor:** the lowest opaque row (feet, base) stays put, except in jumps.
- **Secondary motion lags:** hair, cloth, tails, and weapons trail the body by one frame.
- **Holds use `duration_ms`**, not repeated frames. Identical neighbors are flagged.
- **Loops:** the last frame must lead to frame 0 about as smoothly as every other step.
- **Silhouette:** read the pose as a solid shape. If the silhouette doesn't say what the action is, the pose is weak.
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

Thresholds are heuristics. Raise them in the spec's `checks` block when the motion is intentional
(for example a death animation). A clean report means *consistent*, not *good*; look at the preview.
