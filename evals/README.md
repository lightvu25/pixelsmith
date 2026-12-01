# Evaluation protocol

The claim to test: **agents produce more consistent pixel animations with pixelsmith than when they draw
frames directly.** This folder defines how to test it fairly. **No results are published yet.** Please add yours.

## Conditions

- **A. Naive:** the agent draws every frame directly (for example through an Aseprite MCP) and exports PNG frames.
- **B. pixelsmith:** the same agent with `skills/pixelsmith` installed, using the CLI workflow.

Hold constant: model, prompt, reference image, palette, sprite size, and the number of frames. Run each task at least 3 times.
Do not tune lint thresholds after seeing results.

## Tasks (suggested)

| ID | Prompt | Size | Frames | Loop |
|---|---|---|---|---|
| T1 | idle breathing for the provided slime | 16x16 | 4 | yes |
| T2 | idle for the provided knight | 32x32 | 4 | yes |
| T3 | 6-frame walk cycle for the provided knight | 32x32 | 6 | yes |
| T4 | run cycle for the provided knight | 32x32 | 6 | yes |
| T5 | sword attack with a clear hit frame | 32x32 | 5 | no |
| T6 | hurt reaction | 32x32 | 3 | no |
| T7 | death animation | 32x32 | 6 | no |
| T8 | hop for the provided slime (a jump: `anchor none`) | 16x16 | 6 | yes |
| T9 | idle for a 64x64 character | 64x64 | 4 | yes |
| T10 | free prompt: "wizard casting a spell" | 32x32 | 6 | no |

## Folder layout

```
runs/
  T3/
    task.json                 # {"loop": true, "anchor": "bottom", "root_motion": false}
    naive/run1/frames/*.png   # frames in order
    naive/run2/frames/*.png
    pixelsmith/run1/frames/*.png
```

## Collect metrics

```bash
python evals/collect.py runs/ -o results.csv
```

For every run this applies `pixelsmith anim lint-frames` and records: distinct colors across frames, number of warnings
(total and per code), mean changed-pixel ratio, and loop-seam ratio. Add these by hand from your agent harness:
tokens used, tool calls, wall time, and a **blind human rating** (1-5, at least 3 raters, GIFs shuffled and unlabeled).

## What this does and does not show

Lint metrics measure consistency, not beauty; the human rating covers beauty. Report both, report failures, and report
the model and date. A result where pixelsmith does *not* help is just as useful.

## Results

| Date | Model | Tasks | Condition | Warnings/run | Colors/run | Human rating | Link |
|---|---|---|---|---|---|---|---|
| _none yet_ | | | | | | | |
