# Slime example

A 16x16 slime (`master.pgrid`, 5 colors) with two animations:

- `anims/idle`: a smooth 6-frame idle (3 key poses + 3 in-betweens) built from four short patches, with held extremes and a face that leads the body. Lints with no warnings.
- `anims/idle_choppy`: the original 4-frame idle, kept as a counter-example. It is clean but mechanical; the smooth style's checks flag it.
- `anims/idle_broken`: the same character with deliberate mistakes, to show what the linter catches.

```bash
pixelsmith anim build examples/slime/anims/idle/spec.json            # writes anims/idle/out/
pixelsmith anim lint  examples/slime/anims/idle_choppy/spec.json     # too-few-frames, no-ease x2
pixelsmith anim lint  examples/slime/anims/idle_broken/spec.json     # prints 5 warnings
```

`make_dirty.py` simulates AI-image damage (blur, noise, stray blotches) for the `clean` demo and tests.
It is a synthetic stand-in, not real model output.
