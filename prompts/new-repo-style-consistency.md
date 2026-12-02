# New repo (separate from pixelsmith): art-style consistency for AI agents

Use this **instead of** `1-plan.md` when starting the separate style-consistency repository. Phases 2 and 3 (`2-assess-plan.md`,
`3-implement.md`) apply unchanged afterwards, with `<topic>` = `style-guard`. For shared background, use only the **Hard constraints** and
**Lessons** sections of `prompts/context.md`; its module table describes pixelsmith, not this project.

**Do not write code. Do not put this inside the pixelsmith repo.** Create only `docs/plans/DECISION-style-guard.md` and, if the decision is GO,
`docs/plans/PLAN-style-guard.md`.

## The owner's goal

An AI agent that **stays consistent in art**: it always checks the project's current art style first, generates new art in the same style and
color palette, and checks again afterwards, instead of drifting. The owner makes 2D pixel art for Unity with Aseprite, but the repo should not be
tied to one engine.

## What an earlier search found (may be stale or wrong; re-verify in Step 1)

| Project | What it appears to do | Apparent limits |
|---|---|---|
| `Cuvara/game-art-mcp` | MCP server (about 117 tools); style system with a seven-dimension check (palette, outline, lighting, clusters, material, texture, detail), repair planning, and a bootstrap so a new session can rebuild the style without chat history | Heavy for an agent's tool list; pixel-art 2D RPG focus |
| `spritebox` (Rust) | Pixel art written as text; lint covers orphan pixels, jaggies, double outlines, and consistency across a set (size, outline, palette, pixel scale) | A library for authoring sprites, not an agent skill for existing projects |
| `pixelartlint` | CLI palette and rule enforcement; `init` derives config from an existing asset; git hook / CI | Not agent-oriented; narrow rule set |
| SpriteCook skills | Keeps style via reference assets | Needs the SpriteCook service / MCP |
| `gokayfem/reference-to-game` | Preserves style and colors from references when building games | Three.js 3D web games |
| `godot-asset-generator` skill | Style definition plus batch generation | Godot, Deno, and an external image provider |
| generic "game art" skills | Principles only | No measurement |

**Gap hypothesis (unverified):** a *small, local, engine-agnostic* skill plus CLI that (1) **measures** a style profile from the project's existing art
folder, (2) makes the agent read a compact `STYLE.md` first, and (3) checks new art against the profile and reports **which dimension drifted and by how much**.

**Honest limit:** only measurable dimensions can be checked (palette, outline, size, pixel scale, shading direction, and so on). Shape language,
proportions, and mood cannot. The product must say so.

## Step 1: re-verify the landscape (required)

Run at least eight varied web searches and read each candidate's README or tool list. Try hard to **falsify the gap hypothesis**: is there already a lightweight,
local tool that extracts a multi-dimension style profile from a folder of sprites and checks new art against it? Record a table: project, link, what it does,
license, last activity, how an agent uses it, and what it does not do. Do not rely on the earlier table.

## Step 2: go / no-go decision (`docs/plans/DECISION-style-guard.md`)

Choose exactly one:

- **GO:** build a new repo. Only if you can state a **one-sentence differentiator** that survives Step 1, that a user can verify within five minutes, and
  whose build cost is justified.
- **CONTRIBUTE:** the better path is a pull request or extension to an existing project (name it, and what to add).
- **THIN LAYER:** build a small wrapper around an existing project instead of a new engine.
- **DON'T BUILD:** the need is already met; say what to use.

CONTRIBUTE, THIN LAYER, and DON'T BUILD are good outcomes. Do not rationalize toward GO. If the answer is not GO, stop after the decision document.

## Step 3 (only if GO): the plan (`docs/plans/PLAN-style-guard.md`)

Use the required format of `prompts/1-plan.md` (understanding, evidence, options, scope, measurement design, tasks with acceptance checks, backward
compatibility, verification, pre-mortem, unverifiable items, open questions, definition of done), plus these specifics:

1. **Style profile dimensions.** For each, define a *deterministic* measurement and a validation method using synthetic sprites with known properties and
   negative cases. Candidates: palette set and usage frequency; color ramps (hue-shifted or not); sprite size and pixel scale; colors per sprite; outline
   (present or not, color, thickness, selective); dithering; anti-aliasing (should be absent); transparent margins and anchor; estimated light direction;
   saturation and value ranges. Say which you will *not* measure and why.
2. **Artifacts.** A machine-readable profile (schema) and a human-readable `STYLE.md` with a hard token budget (for example 400 tokens or less) that
   the agent reads first.
3. **CLI.** For example `extract` (folder to profile), `summary` (the token-budgeted text), `check` (new art versus profile, per-dimension pass or fail with the measured deviation), and `pick-references`
   (the few existing sprites closest to the profile, to show to an image-capable model).
4. **Skill protocol.** Check style first; if there is no profile, ask the user to point at reference art or choose a palette; generate; check; repair or ask.
   Keep the skill short; put detail in references.
5. **Interoperability.** Optional file-level interop with pixelsmith (`style.json`, `brief.json`) but **no hard dependency** in either direction.
6. **Measurement design.** A held-out set of sprites, in-style and out-of-style, to estimate the checker's agreement with human labels; blind human ratings;
   and the false-positive rate on legitimate variation (different characters in the same style).
7. **Naming and positioning.** Check GitHub and PyPI for name collisions; draft a README section titled "Related projects" that credits the projects above honestly.
8. **Honesty.** What the checker cannot see; synthetic versus real data; what is unverified.

## Finish

If GO, run the Self-check checklist from `prompts/1-plan.md`. End with exactly one of:

- `STYLE-GUARD DECISION: GO. Plan saved to docs/plans/PLAN-style-guard.md. Awaiting independent assessment (Phase 2).`
- `STYLE-GUARD DECISION: <CONTRIBUTE | THIN LAYER | DON'T BUILD>. See docs/plans/DECISION-style-guard.md. No plan written.`
