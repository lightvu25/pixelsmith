# Object-Specific Motion Taxonomy & Natural Pixel-Art Animation Rules

Authoritative reference for believable, physically grounded pixel-art motion across scenes, props, vegetation, atmosphere, machinery, and fluids. Animation quality is never measured by how many pixels move or how wide motion looks—it is measured by whether each object moves according to its physical structure, material stiffness, depth plane, and seamless loop contract.

---

## 1. Object-Specific Motion Taxonomy

Assign every animated subject to one primary motion category before selecting operators or authoring frames. Never apply one category's motion model to another.

| Category | Applicable Objects | Core Motion Mechanics | Preferred Pixelsmith Implementation | Explicitly Forbidden |
|---|---|---|---|---|
| **A. Articulated Motion** | Individual leaves, leaf clusters, branches, vines, flowers, grass, ferns, flexible plant stems | Stable attachment/pivot point; hierarchical angular sway; curved distal tip arc; progressive distal flexibility; varied neighbor phases | Multi-tier `details[]` with `parent_id` + `pivot_rotate` anchored at petiole/joint, OR discrete pixel-art articulated pose `sprite` sequences + `coverage_contract.backing_layers` | Horizontal pixel-row shifting (`wave_sway(axis="x")` as a substitute for leaf articulation), unanchored whole-leaf/canopy `oscillate` sliding, identical phase across leaves, random pixel jitter |
| **B. Environmental Drift** | Clouds, distant sky bands, atmospheric fog/mist, floating dust, lightweight airborne pollen/ash | Coherent group drift through space; very slow, restrained, distant feel; consistent direction; subtle unobtrusive displacement; stable silhouettes | Ultra-slow seamless group translation, staggered crossfaded unidirectional atmospheric banks, or low-amplitude continuous periodic drift (`0.5–1.5%` frame width / 6s loop) | Fast streaking (`wrap_drift` racing 10%+ width to match a wide tile), leaf-style pivoting/bending, per-pixel random cloud wobble, forced rotation/scaling, loop-seam snap-back |
| **C. Mechanical Motion** | Fans, gears, rotating machinery, gauge needles, conveyors, gantry/rail bots, ventilation, LED indicators | Stable rotation center or rigid rail track; predictable constant or cyclic speed; crisp rigid silhouettes; zero squash/organic flex | `pivot_rotate(mode="spin"|"oscillate")` with exact integer revolutions/cycles per loop; rigid `oscillate` along rails; `pixel_pulse(mode="ramp")` for LEDs | Organic wind sway on rigid housings, drifting pivot centers, fractional non-closing revolutions |
| **D. Fluid Motion** | Water streams, waterfalls, fountains, canal ripples, dripping water, condensation, rising steam | Continuous flow propagation; gravity acceleration (drips/falls); perspective-scaled horizontal bands (water surfaces); rising, diffusing, dissipating lifecycles (steam) | `planar_reflection` + `water_current` field, exact-period flow-cycle `sprite` sequences (staggered puff lifecycles for rising steam, gravity curves + splash rings for drips) | Arbitrary rigid translation of water blocks, reusing horizontal cloud parameters for rising steam, non-integer cycle wrap jumps |

---

## 2. Object-Specific Animation Principles

1. **Believability over pixel count:** A calm scene with subtle, structurally accurate 1–3 px articulated leaf motion beats a noisy scene with 10× more moving pixels.
2. **Depth-scaled restraint:** Background elements move slower and with smaller angular/linear amplitude than midground and foreground elements. Distant sky and atmospheric layers should be barely noticeable at first glance.
3. **Attachment before motion:** Identify the exact physical anchor (trunk junction, branch fork, petiole base, stem root, ceiling chain, motor shaft) *before* picking any transform. If the anchor slides or detaches by even 1 px, the motion model is broken.
4. **Separate physical causes:** Coordinate vegetation under a shared wind/airflow field (`scene.fields[]`) with distinct material responses, but keep distant clouds and mechanical systems decoupled from local wind gusts.
5. **Visual inspection beats CLI pass:** Rendering cleanly or passing QA contracts proves structural invariants, never natural motion. Always inspect full loops at native `1x` first and zoomed crops second.

---

## 3. Mandatory Vegetation Animation Rules

### 3.1 Individual Leaf Anatomy
Never treat a leaf as a flat horizontal strip of pixels. Every articulated leaf comprises five functional zones:
1. **Attachment point** — junction to branch, stem, or rosette (must stay anchored).
2. **Petiole / connecting stem** — narrow neck transmitting branch motion to the blade.
3. **Leaf blade** — main silhouette body pivoting around the attachment/petiole hinge.
4. **Leaf tip** — apex tracing a small curved arc (both `dx` and slight `dy` droop/lift).
5. **Distal flexible region** — outer 30–40% of the blade exhibiting slightly greater angular deflection and phase lag than the proximal base.

### 3.2 Six Mandatory Leaf Movement Rules
1. **Stable attachment point:** The petiole/stem base remains locked to its parent branch or stem (`0 px` unintended detachment across all frames).
2. **Pivot rotation:** The blade rotates cleanly around its petiole/stem pivot rather than sliding sideways as a detached block.
3. **Curved leaf-tip trajectory:** As the blade pivots and flexes, the leaf tip follows a subtle curved arc (`dx` paired with slight vertical `dy` arc), not a flat horizontal rail.
4. **Greater distal flexibility:** Outer blade/tip pixels deflect slightly further and lag slightly behind the proximal stem/blade base.
5. **Subtle, controlled silhouette change:** Allow controlled 1–2 px crisp silhouette bending/curl at the distal tip without losing leaf identity, thickness, or readability.
6. **Neighbor variation:** Individual leaves and adjacent clusters must use distinct phase offsets, natural frequencies, and small amplitude variations so foliage ripples organically instead of moving in lockstep.

### 3.3 Six-Tier Hierarchical Vegetation Model
Never animate a whole tree as one rigid object or slide a canopy left and right as detached slabs. Structure trees and multi-stem plants hierarchically from stiff root to compliant tip:

| Tier | Botanical Part | Motion Behavior | Typical Response (6s Loop) |
|---|---|---|---|
| **1. Trunk** | Grounded trunk & root flare | Nearly stationary structural anchor | `0 px` (`static`) |
| **2. Primary branches** | Major boughs attached to trunk fork | Slow, subtle angular sway around trunk junction | `±0.5°–1.5°` (or `0.5–1 px` subtle bend at outer end), high stiffness, slow phase |
| **3. Secondary branches** | Sub-boughs / outer limbs parented to primary branches | Slightly stronger wind response + slight phase lag | `±1.5°–3.0°` local (`parent_id` inherits primary bough), medium stiffness |
| **4. Leaf clusters** | Canopy bough clumps / rosette groups | Coordinated pivot sway around branch attachment with staggered phase delays + explicit shadowed underpainting behind gaps | `±2.0°–4.5°` around inner branch-side pivot, staggered `omega0` / `phase_rad`, backed by `coverage_contract.backing_layers` |
| **5. Individual leaves** | Hero foreground/perimeter blades, fronds, hanging vine leaves | Independent petiole-pivoted articulation with distinct phases & amplitudes | `±2.5°–7.0°` around exact petiole `[px, py]` OR discrete articulated pixel-art pose frames |
| **6. Leaf tips** | Distal blade tips, frond apices, dangling vine ends | Subtle delayed flex/droop along a curved arc | `1–2 px` curved tip bend/droop lagging blade pivot by `~15°–45°` phase |

### 3.4 Pixel-Art-Safe Implementation Techniques
Do **not** mandate naive real-time rotation if it breaks pixel readability on tiny blades. Choose the cleanest pixel-preserving technique for the object's pixel scale:
- **Segmented sprite articulation (`details[]` + `parent_id` + `pivot_rotate`):** Best for medium/large hero leaves (`>= 12 px` span), canopy branch/cluster hierarchies, hanging vines, and radiating fern fronds. Each part is a child of its parent (`M_world = M_parent ∘ M_local`, single-pass nearest-neighbor rasterization) with an explicit `[px, py]` petiole/branch pivot.
- **Pre-rendered discrete articulated pose sequences (`kind: "sprite"` / `.pgrid` frames):** Best when individual leaves, frond tips, and canopy twigs need **both** petiole-locked rotation **and** genuine distal bend/curved tip silhouette deformation at crisp 1× pixel fidelity with zero rotation stair-stepping or pixel breakup!
- **Carefully designed pixel-art pose variations & controlled silhouette deformation:** Hand-crafted or deterministic pivot+flex skeletal pose synthesis with nearest-neighbor sampling, outline/cluster cleanup, and exact palette preservation.
- **Explicit underpainting (`coverage_contract.backing_layers`):** Behind multi-cluster canopies and dense foreground beds, paint shadowed interior foliage underpainting so articulated clusters never tear open background sky/architecture.

### 3.5 Explicitly Prohibited Vegetation Shortcuts
The following shortcuts are **UNACCEPTABLE** as substitutes for genuine vegetation articulation:
- Translating horizontal rows of pixels across multi-leaf foliage (`wave_sway(axis="x")` applied to an entire plant, bush, or hanging vine garland).
- Moving rectangular horizontal strips of leaf regions.
- Sliding an entire leaf or canopy clump horizontally/vertically via `oscillate` without a stable attachment pivot.
- Rotating an entire multi-leaf bush as a single rigid slab when individual hero leaves/fronds are clearly distinguishable.
- Applying identical movement parameters or identical phase to every leaf or across an entire canopy.
- Applying random per-pixel displacement or unanchored pixel jitter.
- Increasing the total count of moving pixels without improving the underlying articulated motion model.

---

## 4. Mandatory Cloud, Fog & Atmospheric Drift Rules

Clouds and atmospheric haze belong to **Category B (Environmental Drift)**—never apply vegetation articulation or fast loop-tiling speeds to them.

### 4.1 Desired Visual Behavior
Clouds (and distant atmospheric mist/fog bands) must:
- Drift slowly across the sky or background depth plane as coherent forms.
- Preserve their original artwork, crisp silhouettes, and internal value planes.
- Move in a consistent general direction with natural spacing between distinct formations.
- Exhibit very subtle displacement over short observation intervals (barely noticeable at first glance when the scene is calm).
- Avoid distracting the viewer from midground/foreground focal subjects.
- Never rotate, scale, stretch, or wobble individual cloud pixels just to look "animated."

### 4.2 Conservative Speed Constraints (6-Second Loop Guideline)
- **Starting budget (6-second loop):** Target approximately **`0.5%–1.5%` of the canvas frame width** as the total visible displacement across the complete 6-second loop:
  - At `320 px` width → `~1.6–4.8 px` total visible drift across 6 s (`~0.3–0.8 px/s`).
  - At `480 px` width → `~2.4–7.2 px` total visible drift across 6 s (`~0.4–1.2 px/s`).
  - At `640 px` width → `~3.2–9.6 px` total visible drift across 6 s (`~0.5–1.6 px/s`).
- Scale down for more distant cloud decks or tighter compositions; scale cautiously only when a scene explicitly depicts storm/wind drama.
- Avoid large positional jumps within a single second (typical calm step cadence: `1 px` every `~8–24 frames` at 12 FPS).
- Never allow clouds to cross a substantial fraction of the screen during a short 4–8 second loop.
- Always treat these values as starting guidelines—visually inspect the rendered loop at native `1x` playback speed.

### 4.3 Seamless Cloud & Mist Loop Strategies
Cloud/mist motion must close seamlessly across the loop boundary (`last frame → frame 0`) with **zero visible snap-back** and **zero obvious mechanical back-and-forth reversal**:
1. **Staggered unidirectional crossfading atmospheric banks (preferred for soft mist/clouds in indexed Bayer or translucent scenes):** Two or more softly staggered formations drift strictly in one direction at `~0.5–1.5%` width per loop while gently fading/dissolving in ordered Bayer density (or smooth alpha) over overlapping half-cycles—giving **100% unidirectional drift, zero direction reversal, and exact `1.0×` seam continuity**.
2. **Seamless tiled cloud/mist strip (only when slow):** Valid only when the tile repeat period and loop travel stay within the `0.5–1.5%` speed budget (e.g., long loop durations or subtle fine-grain atmospheric layers). **TRAP TO AVOID:** Never set `wrap_drift.dx_per_loop = period_x_px = 60 px` on a 6-second loop just to close a 60 px tile—that forces `12.5%` width travel (`10 px/s`), which is `8×–25×` too fast!
3. **Carefully phase-matched multi-group wraparound / conveyor:** Multiple distinct cloud silhouettes spaced along a veiled horizon or dome window pane entering/exiting smoothly behind architectural framing with independent phase offsets.
4. **Ultra-low-amplitude periodic drift (fallback for standalone fixed-sky cloud plates):** When a scene has distinct non-tiling cloud sprites that cannot crossfade or exit frame, keep displacement ultra-subtle (`~0.5–1.0%` width total span, independent phase offsets per cloud group, smooth easing) and visually verify at 1× that it reads as calm atmospheric float rather than obvious ping-ponging.

### 4.4 Clouds vs. Fog/Mist vs. Steam (Never Conflate!)
- **Clouds:** Distant sky formations; slow horizontal coherent drift (`0.5–1.5%` width / 6s); preserve solid/shaded silhouettes; no vertical dissipation.
- **Fog / Atmospheric Mist:** Low-contrast atmospheric veil; slow horizontal drift (`0.5–1.5%` width / 6s) with plane-anchored ordered Bayer dithering (`0.0` shimmer); never race across midground silhouettes.
- **Steam (Category D — Fluid):** Local thermal emission from vents, pipes, kettles, or springs; rises vertically with subtle curl, expands, diffuses, and dissipates via staggered multi-puff lifecycles (`2–4 s` per puff). **Never reuse horizontal cloud parameters for steam, and never apply rising/dissipating puff loops to distant sky clouds.**

---

## 5. Motion Speed & Amplitude Budgets (Conservative Starting Defaults)

Scale linear displacements roughly proportionally to object span and canvas resolution (`480×270` baseline below; reduce for `<= 256 px` canvases, keep subtle on `>= 640 px`).

| Object / Layer Class | Category | Cycles / 6s Loop | Linear Span / 6s | Angular Sway | Phase / Lag | Accel / Curve |
|---|---|---|---|---|---|---|
| **Distant clouds / high sky veil** | B (Drift) | Continuous / 1 | `0.5–1.0%` width (`2–5 px` @ 480w) | `0°` | Distinct per cloud deck | Constant unidirectional or ultra-gentle ease |
| **Midground fog / humidity mist** | B (Drift) | Continuous / 1 | `0.8–1.5%` width (`4–7 px` @ 480w) | `0°` | Staggered overlapping banks | Constant slow drift, zero seam snap |
| **Floating dust / pollen motes** | B (Drift) | 1 slow closed orbit | `1–2.5%` width (`4–12 px` span) | `0°` | Unique per mote (`0..2π`) | Smooth sine/elliptical drift |
| **Tree trunk** | A (Articulated) | `0` (static) | `0 px` | `0°` | — | Static structural anchor |
| **Primary tree branches** | A (Articulated) | 1 (wind field) | `0.5–1 px` tip arc | `±0.5°–1.5°` | Base wind phase | Spring (`omega0 ~ 7–9`, `zeta ~ 0.45–0.55`) |
| **Canopy clusters (parented)** | A (Articulated) | 1 (wind field) | `1–2.5 px` arc | `±2.0°–4.5°` | Staggered by x-pos + `0.3–1.2 rad` | Spring (`omega0 ~ 5–7`, `zeta ~ 0.35–0.45`) |
| **Individual hero leaves / fronds** | A (Articulated) | 1–2 (wind + gust) | `1.5–3.5 px` curved tip arc | `±3.0°–7.0°` | Unique per blade + distal tip lag | Pivot + distal flex, smooth ease at reversals |
| **Hanging vines (top-anchored)** | A (Articulated) | 1–2 | `1.5–3.5 px` curved bottom arc | `±3.0°–6.5°` | Upper-to-lower progressive lag | Pendulum pivot + distal curve (top `0 px`) |
| **Flowers / delicate stems** | A (Articulated) | 1–2 | `1–2 px` curved head arc | `±2.0°–5.0°` | Distinct per stem | High-damping spring, stem base locked |
| **Fans / rotating machinery** | C (Mechanical) | 2–6 full revs | `0 px` center drift | `360° × N` | Fixed | Constant angular velocity (`mode: "spin"`) |
| **Steam plumes (local vent)** | D (Fluid) | 2–3 staggered lifecycles | `16–30 px` vertical rise | Subtle curl | 4 staggered puffs (`0, ¼, ½, ¾`) | Slow rise + expansion + fade out |
| **Water surface ripples** | D (Fluid) | 2–3 exact periods | `12–36 px` calm flow | `0°` | Perspective row staggering | Continuous period-matched flow |

---

## 6. Shared Environmental Motion System

- Declare **one** shared environmental wind/airflow field (`scene.fields[]`, e.g., `kind: "wind"` with explicit `origin_xy`, `direction_deg`, `wavelength_px`, `cycles_per_loop`, `strength`, `gust_amp`), optionally paired with a secondary higher-frequency local gust field for light outer tips/small stems.
- Drive **all** wind-reactive vegetation (branches, leaf clusters, individual leaves, hanging vines, flowers, grass, and hanging planters) from that shared field using **object-specific physical response profiles**:
  - Stiff primary branches: higher natural frequency/damping, small angular deflection.
  - Medium canopy clusters: moderate compliance, staggered spatial phase from `origin_xy`.
  - Compliant individual leaves, fronds, and vine tips: larger angular/distal flex with delayed phase lag.
- **Strictly decouple** distant clouds/atmospheric drift and mechanical systems (fans, pumps, bots) from local vegetation wind fields—clouds never inherit vegetation gusts, spring bounce, or canopy oscillation timing.
- Keep every parameter deterministic and loop-closed (`cycles_per_loop` integer; RK4 spring closure `q(T) == q(0)`).

---

## 7. Pixel-Art Preservation & Loop Continuity Requirements

- **Pixel integrity:** Use nearest-neighbor sampling or pre-rendered discrete pixel-art frames only. Maintain strict palette compliance (`0` off-palette pixels), crisp edges (`0` unintended partial alpha in indexed mode), stable leaf/branch silhouettes, and explicit underpainting (`coverage_contract.backing_layers`) so zero background gaps tear open.
- **Loop continuity:** Maintain both **position continuity** and **velocity continuity** across `frame[N-1] → frame[0]`. Seam L1 delta should match typical interior frame steps (`~0.7×–1.5×` interior average), with zero visual snaps, pauses, or sudden reversals on any layer.

---

## 8. Negative vs. Positive Examples

### Example A — Vegetation (Tree Canopy & Broad-Leaf Plants)

**WRONG (Prohibited — Rigid Horizontal Translation & Scanline Shifting):**
```json
{
  "id": "tree_clump_ul",
  "operators": [
    { "kind": "oscillate", "field_id": "wind", "amp_x": 2.0, "amp_y": 0.4 }
  ]
}
```
```json
{
  "id": "fg_elephant_left",
  "operators": [
    { "kind": "wave_sway", "axis": "x", "anchor_edge": "bottom", "amplitude_px": 2.0 }
  ]
}
```
*Why unacceptable:* `tree_clump_ul` slides sideways as a detached slab with no branch parent or pivot; `fg_elephant_left` translates horizontal pixel rows across 7 radiating blades simultaneously, shearing leaf outlines instead of pivoting each blade at its petiole.

**RIGHT (Hierarchical Articulated Branches, Pivoted Clusters & Petiole-Anchored Leaves):**
```json
{
  "id": "tree_bough_ul",
  "operators": [
    { "kind": "pivot_rotate", "pivot": [232, 136], "field_id": "wind", "response_mode": "spring",
      "angle_deg": 1.2, "omega0": 7.8, "zeta_drag": 0.48, "angle_step_deg": 0.6 }
  ]
}
```
```json
{
  "id": "tree_clump_ul",
  "parent_id": "tree_bough_ul",
  "operators": [
    { "kind": "pivot_rotate", "pivot": [216, 108], "field_id": "wind", "response_mode": "spring",
      "angle_deg": 2.8, "omega0": 5.8, "zeta_drag": 0.36, "angle_step_deg": 0.8 }
  ]
}
```
And for multi-blade hero plants (`monstera_broad`, `elephant_ear`, `fern_arching`, `orchid_bloom`, `hanging_vine`): decompose into **individual petiole/stem-anchored leaf sub-parts** (each with its own `[px, py]` attachment pivot, curved distal tip flex, and distinct phase/amplitude via articulated `sprite` sequences or parented `pivot_rotate` sub-details) over a grounded stem base!

### Example B — Clouds & Atmospheric Drift vs. Steam

**WRONG (Prohibited — Racing Tile Wrap & Cloud/Steam Conflation):**
```json
{
  "id": "bg_humidity_mist",
  "kind": "fog",
  "period_x_px": 60,
  "operators": [{ "kind": "wrap_drift", "dx_per_loop": 60, "dy_per_loop": 0 }]
}
```
*Why unacceptable:* Moves `60 px` in 6 seconds (`12.5%` of a 480 px canvas = `10 px/s`)—racing distraction `8×–25×` above the `0.5–1.5%` atmospheric drift budget!

**RIGHT (Slow, Distant, Seamless Unidirectional Drift at `~1.0%` Frame Width / 6s):**
- Render coherent cloud/mist banks drifting strictly in one direction by **`~4–6 px` across 72 frames (`0.83%–1.25%` of 480 px width, `~0.7–1.0 px/s`)** using staggered crossfaded Bayer-dithered banks (or slow phase-matched clouds behind dome/horizon framing), preserving silhouettes, `0` seam jump, and `0` direction reversal.
- Keep **vent steam** on its own Category D fluid emitter (rising vertically `16–28 px`, expanding and dissipating smoothly across staggered puffs), completely separate from horizontal cloud/mist drift.

---

## 9. Mandatory Animation Quality Gates (Pre-Delivery Checklist)

Never declare an animation complete solely because `scene build` or QA exited `0`. Inspect the **entire** rendered loop at native `1x` playback speed first, then zoomed crops (`4x–8x`) and loop-seam frames (`f[N-1] → f[0]`), and verify every gate:

### Vegetation Gate
- [ ] Every leaf/frond/vine attachment point (petiole, stem base, ceiling hook) stays visually locked (`0 px` unintended slide or detachment).
- [ ] Individual leaves and fronds articulate via pivot rotation and subtle curved distal tip arcs—**zero** whole-plant horizontal row shifting (`wave_sway` slab shear) or unanchored canopy sliding.
- [ ] Trees exhibit clear hierarchy: stationary trunk → subtle primary branches → phase-delayed clusters → independent outer leaves/tips.
- [ ] Neighboring leaves and clusters vary naturally in phase and amplitude while remaining coherent under the shared environmental wind field.

### Clouds & Atmosphere Gate
- [ ] Clouds / atmospheric mist drift slowly and unobtrusively (`~0.5–1.5%` frame width across a 6s loop unless scene drama explicitly demands faster wind).
- [ ] Movement direction is consistent, silhouettes remain coherent, and no unnecessary rotation, scaling, or per-pixel wobble occurs.
- [ ] Loop transition (`f[N-1] → f[0]`) shows **zero** visible snap-back, teleportation, or jarring mechanical reversal.
- [ ] Steam, fog, and sky clouds use distinct physical motion models suited to each phenomenon.

### General Animation Gate
- [ ] Position continuity and velocity continuity hold across interior frames **and** across the loop seam.
- [ ] Pixel integrity holds: strict palette, crisp pixel edges, zero blur/AA, zero tearing, zero exposed background holes (`0 px` unintended exposure under `coverage_contract`).
- [ ] Occlusion and depth z-order remain clean; no uncontrolled flickering, A-B-A chatter, or distracting background visual noise.
