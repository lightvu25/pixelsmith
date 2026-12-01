# Contributing

Thanks for helping. The most valuable contributions right now:

1. **Real failing inputs.** An AI-generated image that `clean` handles badly, with the command you ran. Put it in
   `fixtures/` only if its license allows redistribution.
2. **Evaluation runs.** Follow [`evals/README.md`](evals/README.md) and open a PR with your results.
3. **Animation templates and checks** that catch a failure you saw in the wild.

## Development

```bash
pip install -e ".[dev]"
pytest -q
```

Rules of thumb:

- Every new lint check needs a **negative test** (a bad animation it must flag) and a **positive test** (the good example
  must stay quiet). Look at `tests/test_animlint.py`.
- CLI output is read by LLMs: keep it short, put the actionable part first, and name coordinates, lines and frame ids.
- Never silently change a pixel. Operations either do what they say or fail with a message that says how to fix it.
- Keep dependencies at Pillow and numpy unless there is a strong reason.
- Add engine-specific code under an adapter, not in the core, so other engines can reuse it.

## Adding an animation template

Add an entry to `TEMPLATES` in `src/pixelsmith/templates.py` (per-frame intent, durations, suggested `checks`) and
a line to `references/animation-principles.md`. The test suite scaffolds every template automatically.
