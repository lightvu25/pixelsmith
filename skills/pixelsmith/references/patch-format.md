# Patch format

A patch derives one frame from its base frame. One command per line; `#` starts a comment.
Errors name the line number, so fix exactly that line and rebuild.

| Command | Effect |
|---|---|
| `at X,Y` + pixel rows | Paste a block with its top-left at X,Y. The block ends at the first blank line. |
| `move X,Y,W,H by DX,DY` | Move a rectangle. The vacated area becomes transparent. |
| `copy X,Y,W,H to X2,Y2` | Copy a rectangle to a new top-left corner. The source stays. |
| `shift DX,DY` | Move the whole frame. Error if any opaque pixel would leave the canvas. |
| `set X,Y C` | Set one pixel to palette character C (`.` = transparent). |
| `fill X,Y,W,H C` | Fill a rectangle with C. |
| `replace A B` | Recolor every pixel of palette character A to B. |
| `flip x` | Mirror the frame horizontally. |

Coordinates start at 0,0 in the top-left. X grows right, Y grows down.

## Pasted blocks

```
at 0,13
02~~~~~~~~~~~~10
01~~~~~~~~~~~~10

at 1,15
00000000000000
```

- Every row in one block must have the same length.
- `~` keeps whatever is already there. Use it to touch only the pixels you mean to.
- `.` writes nothing. A pasted `.` never erases. To erase, use `set`, `fill`, or `move`.
- Any palette character (`0-9a-zA-Z`) writes that color.
- Put a **blank line after each block** (a following line containing spaces or commas also ends it).

## Reading coordinates (text-grid inspection vs. PNG review)

```
pixelsmith show sprites/hero.pgrid --region 4,6,12,10
```

prints the palette legend and a bounded **text-grid/coordinate** window with column and row rulers.
Prefer a small `--region` window over dumping the whole `.pgrid` when the sprite is large.
`show --region` is text-grid coordinate output only—it is **not** a cropped PNG preview and never replaces
full-resolution rendered PNG review (`from-grid` / `clean --preview`, `*_contact.png`, `*_diff.png`,
individual `frames/*.png`, or 5-panel `layers preview`).

## Worked example: raise the head one pixel and refill the gap

Rows 5-11 hold the head and eyes. Move them up, then copy a plain body row into the gap.

```
move 0,5,16,7 by 0,-1
copy 0,12,16,1 to 0,11
```

(`move` clears rows 5-11 and pastes them at rows 4-10, so row 11 is empty; the `copy` fills it.)

## Common recipes

- **Bob / breathe:** `move` the upper body by `0,-1`, then `copy` one body row into the gap.
- **Squash:** `move` the top down by `0,1`, then widen the base with an `at` block using `~`.
- **Limb swing:** `move` the limb rectangle by a pixel or two, then `set`/`at` to repair the joint.
- **Blink:** one `at` block over the eye pixels with the closed-eye shape.
- **Hurt flash:** `replace` the body color with the white palette color.
- **Facing the other way:** `flip x` (only if the sprite and its light direction are symmetric).

## Frequent mistakes

- Moving only part of a feature (an eye split across the move rectangle). Include the whole feature.
- Forgetting to refill the row a `move` vacated.
- Using a palette character that doesn't exist. The error lists the valid ones.
- Redrawing with one giant `at` block. That's a redraw; keep patches small.

## Part Rotation (`method rotsprite`) & High-Impact Combat VFX

On M1 (`anatomy.json`) and M2 (`layers.json`) rigs, prefer contour-preserving `method rotsprite` (AdvMAME3x Scale3x pre-upscale + inverse rotation) over `supersample` whenever rotating sharp blades, thin 1px outlines, or diagonal armor plates:

```
rotate_part arm by -35 around 32,28 method rotsprite --with-children --over
rotate_segment seg_sword by 40 pivot j_wrist method rotsprite --over
```

Ephemeral combat VFX directives write `LINEAGE_VFX_SMEAR` pixels (always target a declared `ephemeral_vfx: true` layer/part on rigged specs; pass `--over` to overwrite existing pixels, and clear before recovery with `vfx_clear`):

| Command | Effect |
|---|---|
| `vfx_smear_fan CX,CY r_in RIN r_out ROUT from A0 to A1 colors C0,C1[,C2] [style solid\|serrated\|streaked] [serration N] [taper P] [erode E] [hot_edge] [seed K] [layer L] [--over]` | Giant filled sweeping slash wedge/crescent; `erode 0.0..1.0` adds Bayer chipped edge decay, `hot_edge` boosts white-hot leading rim. |
| `vfx_smear_arc CX,CY r R from A0 to A1 [thickness T] [inner_radius IR] [style smooth\|serrated\|tapered] colors C0,C1... [layer L] [--over]` | Tapered or serrated decaying slash crescent. |
| `vfx_trail @anchor [frames K] [width W] colors C0,C1[,C2] [erode E] [hot_edge\|no_hot_edge] [seed K] [layer L] [--over]` | Swept velocity-aligned ribbon across the last `K` sequential frames of `@anchor` (or explicit `X0,Y0 X1,Y1 ...` coordinates). |
| `vfx_impact_flash CENTER r R [style star_burst\|white_pop\|rim_flare] [dir DEG] colors C0,C1... [layer L] [--over]` | High-contrast hit burst: 8-point `star_burst`, hit-stop `white_pop` core+ring, or silhouette-hugging `rim_flare` (place `rim_flare` on `detail_overlay`). |
| `vfx_shockwave CENTER rx RX ry RY [debris N] [seed K] [--allow-below-ground] colors C0,C1... [layer L] [--over]` | Flattened perspective ground shockwave ring + upward debris chips; automatically clamped to `y <= ground_y` on fixed-floor specs unless `--allow-below-ground` is set. |
| `vfx_sparks ORIGIN dir DEG spread DEG count N [size 1\|2] [len L] [seed K] colors C0,C1... [layer L] [--over]` | Velocity-aligned `2x2` or `1x1` spark streaks radiating along `dir ± spread/2`. |
| `vfx_speed_lines X0,Y0 to X1,Y1 [count N] [spread S] [seed K] colors C0[,C1] [layer L] [--over]` | Directional crisp motion/dash speed streaks. |
| `vfx_impact CX,CY r R [rays N] [style rays\|splash\|slash_hit] [angle DEG] [seed K] colors C0,C1... [layer L] [--over]` | Radial starburst, directional comic splash droplets, or diagonal slash-hit glint. |
| `vfx_dust CX,CY r R [dir left\|right\|up\|radial] [style clump\|wisp\|pushoff] [seed K] [--allow-below-ground] colors C0,C1... [layer L] [--over]` | Clump puff, trailing dash wisp, or ground-hugging foot push-off burst (clamped to `y <= ground_y` on fixed-floor specs unless `--allow-below-ground` is passed). |
| `vfx_clear [layer L]` | Clears all ephemeral VFX pixels before recovery. |

## Anchor Tokens (`@anchor` & `@ground_y`)

Any VFX coordinate argument (`CENTER`, `ORIGIN`, `p0`, `p1`, or `vfx_trail` points) accepts anchor expressions resolved against `anchors.json` (`pixelsmith-anchors/1`) and the clip's resolved `ground_y`:

- `@weapon_tip` — exact `(x, y)` of anchor `weapon_tip` on the current frame.
- `@weapon_tip+2,-1` or `@foot_r-3,+1` or `@weapon_tip,+2` — anchor plus signed `(dx, dy)` pixel offset (`@anchor[+dx,+dy]` shorthand).
- `32,@ground_y` or `32,@ground_y-2` — explicit X paired with fixed floor row `@ground_y[+dy]`.
- `@foot_r,@ground_y` or `@torso_center+2,@ground_y-1` — anchor X paired with `@ground_y[+dy]`.

## Pass-2 Overlay Protocol (`own -` before switching layers)

In M2 projects (including `rig draft` and `render3d ingest` Pass-1 patches), the patch ends with `active_own` bound to the last body part. Switching directly to `detail_overlay`, `vfx_front`, or `vfx_back` without clearing ownership raises **`part-not-on-layer`**. Always emit `own -` before switching to any Pass-2 overlay layer:

```
own -
layer detail_overlay
own detail_overlay
vfx_impact_flash @weapon_tip r 14 style rim_flare colors 12,11 layer detail_overlay

own -
layer vfx_front
own vfx_front
vfx_trail @weapon_tip frames 3 width 5 colors 12,11,10 erode 0.35 hot_edge layer vfx_front
```
