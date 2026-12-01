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

## Reading coordinates

```
pixelsmith show sprites/hero.pgrid --region 4,6,12,10
```

prints the palette legend and a window with column and row rulers. Read a small window,
not the whole sprite, when the sprite is large.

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
