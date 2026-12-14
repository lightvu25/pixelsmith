# Semantic Anatomy, Render Layers & Layered Export (M1 / M2 / M3-A)

For multi-part characters where limbs cross the torso or occlude body detail, pixelsmith adds three additive levels on top of legacy `.pgrid` animation specs:

1. **Level 1 — Semantic Anatomy (`anatomy.json` + `.parts`)**: Tracks explicit part ownership, parent-child joints, mirror pairs, topology, holes, area conservation, and attachment remnants across frames.
2. **Level 2 — Render Layers & Underpainting (`layers.json` + `.segments`)**: Separates z-ordered render layers and verified hidden underpainting so moving occluders reveal painted detail cleanly without `restore`/`expose` transparency gaps.
3. **Level 3 — Layered PNG & Native `.aseprite` Delivery (`M3-A` / Form C)**: Multi-layer `pixelsmith anim build` emits per-layer PNGs (`layers/<layer_id>/frame_NNN.png`), flattened frames (`frames/NAME_kk.png`), sheet/JSON/GIF/contact/diff, and a closed `manifest.json` (`pixelsmith-layer-manifest/1`) with `0px` RGBA composite verification. Pass `--aseprite` on `pixelsmith anim build` to also emit a native editable multi-layer/multi-frame `NAME.aseprite` file (via `aseprite_io.py`); for full engine-agnostic Form A/B/C packages verified by `pixelsmith package verify`, see `references/production-handoff.md`.

Pure legacy `spec.json` files (without `anatomy` or `layers`) keep running on the unchanged flat workflow.

## Parts vs. Segments

- **Anatomical Parts (`anatomy.json` + `master.parts`)**: Define semantic identity, hierarchy (`parent`), `joints`, `is_attachment_unit`, `connectivity` (`4` or `8`), `topology`, `forbidden_contacts`, `allowed_contacts`, and `overlaps`.
- **Render Segments (`layers.json` + `master.segments`)**: Route parts onto z-ordered layers (`N segments -> 1 layer`, `1 part -> 1..K segments`, at most 1 segment per `(part, layer)`). Splitting a part across segments does **not** create an anatomical joint.
- **`flip_reserve`**: Under `flip_x_policy: "in_place_same_layer"`, empty mirrored Frame-0 segments paired with occupied counterparts declare `"flip_reserve": true` and activate only when `flip x` mirrors the canvas.

## Underpainting & `layers preview`

When a foreground segment overlaps a lower layer at Frame 0, declare an entry in `underpaint_contracts`:
- Supply `underpaint_grid` (`.pgrid`), optional `underpaint_segments` (required when multiple contracts share one layer grid), `allowed_occluders` (visible higher-`z` segments), and `expected_coverage_mask` (`pixelsmith-mask v1`, strictly `'.'` and `'1'` characters).
- Inspect the 5-panel visual preview before locking:

```bash
pixelsmith anatomy check examples/tree_enemy/anatomy.json --strict
pixelsmith layers check examples/tree_enemy/layers.json --strict
pixelsmith layers preview examples/tree_enemy/layers.json
pixelsmith anatomy lock examples/tree_enemy/anatomy.json --layers examples/tree_enemy/layers.json
```

`anatomy.lock.json` (`pixelsmith-rig-lock/1`, `"mode": "m2"`) records canonical SHA-256 digests of static rig, segment, mask, and underpaint files (`anim lint/build --require-lock` fails closed with exit code `2` on drift).

## Patching Directives (M1 / M2)

In addition to flat patch commands (`references/patch-format.md`):
- **M1 & M2**: `own <part> [--reown] [--allow-reserve]`, `move_part <id> by DX,DY (--with-children | --self-only) [--over | --under]`.
- **M2 only**: `layer <layer_id>` (scoping `at`/`set`/`fill`/`move`/`copy`/`replace`), `move_segment <seg_id> by DX,DY [--over | --under]`.
- **M1 flat mode only**: `restore <part> from <source> [in X,Y,W,H]` and `expose X,Y,W,H` (rejected in M2 with `restore-in-multilayer-forbidden`).

## Layered Build, Output Structure & `--hide-layer`

```bash
pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o out_m3 --strict --require-lock
```

Output layout inside `out_m3/`:
- `manifest.json` — closed `pixelsmith-layer-manifest/1` metadata
- `frames/NAME_kk.png` & `frames/NAME_kk.pgrid` — canonical flattened frames (`0..N-1`)
- `layers/<layer_id>/frame_NNN.png` — per-layer RGBA PNGs for every declared layer (including `visible: false` reference layers)
- `NAME.png`, `NAME.json`, `NAME.gif`, `NAME_contact.png`, `NAME_diff.png`

Passing `--hide-layer <layer_id>` (repeatable) to `anim lint` or `anim build` replays the animation without those layers and verifies every frame against the full-layer state (`hidden-layer-body-mismatch` if hidden layers altered remaining layers); `anim build` also writes `<out>/hidden_<slug>/` flattened outputs for visual inspection. For key-pose HTML review before full acceptance, `pixelsmith choreo review-pack SPEC --keys-only` filters post-resolution to key frames under `evaluation_scope="keys_only_gate"` (verified separately via `choreo verify-acceptance ... --expected-scope`, without bypassing full build-input hash invalidation).

## `manifest.json` (`pixelsmith-layer-manifest/1`) & Exact Composite Equivalence

Required fields (closed schema — unknown keys and `bool`-as-int values are rejected; `"approved"` / `"approval*"` keys are forbidden):
- `schema` (`"pixelsmith-layer-manifest/1"`), `app` (`"pixelsmith"`), `version`, `name`
- `size` (`{"w", "h"}`), `ppu`, `loop`, `pivot` (`"bottom"` | `"center"`), `direction` (`"forward"` | `"pingpong"`), `palette` (`["#rrggbb", ...]`)
- `layers`: ordered strictly ascending by unique integer `z` (`id`, `name`, `z`, `visible`, `opacity: 255`)
- `frames`: ordered `0..N-1` (`index`, `id`, `kind`, `duration_ms`, `events`, `flattened_png`, `layer_pngs`)
- Optional `pivot_norm_unity`: `[0.5, 0.0]` (`"bottom"`) or `[0.5, 0.5]` (`"center"`)

All paths in `manifest.json` are zero-`..` POSIX relative paths. For every frame, M3 composites visible `layer_pngs` in ascending `z` order (`Image.alpha_composite`) and enforces **exact `0px` / 0-channel RGBA equivalence** (including alpha and transparent RGB) against `flattened_png`. Validate an exported folder explicitly with:

```bash
pixelsmith layers check-manifest out_m3/manifest.json --workspace-root out_m3
```

## Security & Trust Boundaries

- **`trusted_workspace_root` (Input & Standalone CLI Trust)**: Anatomy specs, layer configs, locks, and standalone `layers check-manifest` fail closed with `untrusted-workspace-root` outside a `.git`/`pyproject.toml` repository unless `--workspace-root <dir>` is passed explicitly. All referenced files reject `..` traversal and symlinks/junctions outside the trusted root (`path-escapes-trusted-root`).
- **`isolated_export_root` (Build Output Trust)**: `anim build -o <out_dir>` verifies the output root independently so external temporary build directories work without relaxing input trust. Filesystem roots (`/` or `C:\`) and pre-existing symlinks/junctions are rejected before writing.
- **Platform Export Guarantees**: On POSIX (`os.name == "posix"`), export requires `{os.open, os.mkdir, os.stat, os.unlink, os.rename} <= os.supports_dir_fd` with `O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC` and commits temp files through pinned directory FDs using `os.rename(..., src_dir_fd=..., dst_dir_fd=...)`. On Windows, Python stdlib lacks `dir_fd`/`O_NOFOLLOW`, so static ancestor/target symlinks and NTFS junctions are rejected and files swap via `os.replace`, leaving a concurrent local TOCTOU race inside shared temp directories as a documented platform limitation (target a private user-ACL directory for high-assurance builds).
