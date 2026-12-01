# Slime example

A 16x16 slime (`master.pgrid`, 5 colors) with two animations:

- `anims/idle`: a clean 4-frame idle built entirely from two short patches. Lints with no warnings.
- `anims/idle_broken`: the same character with deliberate mistakes, to show what the linter catches.

```bash
pixelsmith anim build examples/slime/anims/idle/spec.json            # writes anims/idle/out/
pixelsmith anim lint  examples/slime/anims/idle_broken/spec.json     # prints 5 warnings
```

`make_dirty.py` simulates AI-image damage (blur, noise, stray blotches) for the `clean` demo and tests.
It is a synthetic stand-in, not real model output.
