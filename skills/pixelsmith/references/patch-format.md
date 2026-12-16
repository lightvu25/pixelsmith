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
| `vfx_smear_fan CX,CY r_in RIN r_out ROUT from A0 to A1 colors C0,C1[,C2] [style solid\|serrated\|streaked] [serration N] [layer L] [--over]` | Giant filled sweeping slash wedge/crescent (Dead Cells / Slynyrd impact smear). |
| `vfx_smear_arc CX,CY r R from A0 to A1 [thickness T] [inner_radius IR] [style smooth\|serrated\|tapered] colors C0,C1... [layer L] [--over]` | Tapered or serrated decaying slash crescent. |
| `vfx_speed_lines X0,Y0 to X1,Y1 [count N] [spread S] [seed K] colors C0[,C1] [layer L] [--over]` | Directional crisp motion/dash speed streaks. |
| `vfx_impact CX,CY r R [rays N] [style rays\|splash\|slash_hit] [angle DEG] [seed K] colors C0,C1... [layer L] [--over]` | Radial starburst, directional comic splash droplets, or diagonal slash-hit glint. |
| `vfx_dust CX,CY r R [dir left\|right\|up\|radial] [style clump\|wisp\|pushoff] [seed K] colors C0,C1... [layer L] [--over]` | Clump puff, trailing dash wisp, or ground-hugging foot push-off burst. |
| `vfx_clear [layer L]` | Clears all ephemeral VFX pixels before recovery. |

## Pass-3 2D Creative Polish DSL (`FrameSpec.override_patch`)

Pass-3 Polish DSL directives run natively inside `FrameSpec.override_patch` alongside standard patch and `vfx_*` commands across M2, M1, and flat `Grid` states (there is no separate `polish_patch` field). In Mode M (`mold.json`), `@landmark` tokens (e.g. `@spine:chest`, `@arm_r:tip`, or custom `rig.landmarks`) resolve directly against `mold_landmarks.json` / `MoldFrameBlueprint`:

| Command | Effect |
|---|---|
| `ground_squash PART factor S anchor_y Y [children] [--over]` | Vertical impact squash toward ground row `Y` with inverse X conservation (`children` propagates to child parts). |
| `exaggerate_part PART toward @LANDMARK\|DX,DY stretch S [--over]` | Directional stretch/lunge along `@LANDMARK` or `(DX,DY)` vector. |
| `limb_smear PART style serrated\|streaked\|solid [edge C] [colors C0,...] [--over]` | Swept motion-hull smear along `mold.json` trajectory (requires `mold.json`). |
| `sculpt_ribbon X0,Y0\|@L0 ctrl CX,CY\|@LC to X1,Y1\|@L1 width W0,W1 colors C0[,C1] [layer L] [part P] [--over]` | Tapered quadratic Bézier energy/cloth ribbon (`layer L` required in M2 when not scoped via active `layer`). |
| `sculpt_contour PART push DX,DY radius R [at @LANDMARK\|X,Y] [--over]` | Local radial contour bulge/push anchored at `@LANDMARK` or `(X,Y)`. |
| `relight_clusters PART strength R [light_dir top-left\|top-right\|top\|front] [ramp C0,C1,...]` | Directional cluster relighting (`light_dir`: `top-left`, `top-right`, `top`, `front`) within palette ramp. |
| `pixel_craft_clean [PART\|all] [jaggies] [orphans]` | Targeted jaggie/orphan cleanup (honors `visual_plan.pixel_grammar.intentional_1px`). |
