# Production Handoff & Three-Form Output Contract (`OD-F`)

Every multi-layer sprite, scene, or animated production asset exported by Pixelsmith's unified output pipeline (`output_package.py` / `pixelsmith scene build`) satisfies the **engine-agnostic three-form output contract**:

1. **Form A — Composite Output**
   - `<name>.png` (static composite or animated poster frame 0).
   - For animated assets: `composite_frames/000.png`..`NNN.png` (authoritative lossless per-frame RGBA), `<name>.gif` (preview only; honest `gif-alpha-lossy` / `gif-centisecond-rounding` warnings in `manifest.json`), optional lossless full-alpha `<name>.apng` (`--apng`), and optional `<name>_sheet.png` (`--sheet`).
2. **Form B — Independent Alpha Component PNGs + Portable Manifest**
   - `layers/<nn>_<layer_id>/layer.json` + `image.png` (static layer) or `frames/000.png`..`NNN.png` (animated layer), each with transparent background, z-order, opacity (`0..255`), Aseprite-compatible blend mode (`normal`, `multiply`, `screen`, `overlay`, `darken`, `lighten`, `addition`), offset, and `separability`.
   - `manifest.json` (`pixelsmith-asset-manifest/2`) written **last** via same-volume staged publication (`ED-02`), containing exact SHA-256 checksums, frame durations, layer mappings, pivot coordinates, and warnings.
3. **Form C — Editable Native `.aseprite` Project**
   - `<name>.aseprite` (native 32-bit RGBA or `<=256`-color indexed format via `aseprite_io.py`), preserving all z-ordered layers, blend modes, layer/cel opacities, frame timings, and loop tags — never flattened for multi-layer assets.
   - Multi-layer sprite builds also support native `.aseprite` output via `pixelsmith anim build SPEC --aseprite` (`references/anatomy-and-layers.md`).

## QA-7 Cross-Format Verification

Run all 9 contract checks (component completeness, exact recomposition equivalence, frame mapping, timeline agreement, non-flattened `.aseprite`, composite reconstruction, alpha preservation, manifest SHA-256 integrity, and static-vs-animated rules — static packages pass cleanly without requiring animation frames):

```bash
pixelsmith package verify OUT_DIR
pixelsmith package verify OUT_DIR --aseprite-cli /path/to/aseprite --json
```

Pixelsmith outputs are engine-agnostic (`Godot`, `Unity`, `Unreal`, `GameMaker`, `Aseprite`, custom engines) and require no engine-specific importer scripts. Always pair `package verify` with visual inspection of Form A composites, Form B layer PNGs, and Form C `.aseprite` editability (`references/pixel-art-failure-modes.md`).
