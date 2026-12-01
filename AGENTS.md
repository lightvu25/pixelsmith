# Instructions for AI agents

If a user asks you to create, clean, or animate pixel art or sprites, read and follow
[`skills/pixelsmith/SKILL.md`](skills/pixelsmith/SKILL.md). Use the `pixelsmith` CLI, not per-pixel drawing.

If you are working on this repository's code instead: run `pip install -e ".[dev]" && pytest -q` before and after changes,
keep the CLI output compact (it is read by LLMs), and add a test for every new check or command.
