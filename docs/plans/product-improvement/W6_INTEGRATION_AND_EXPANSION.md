# WAVE 6 — INTEGRATION (ASEPRITE & UNITY), BENCHMARK EXPANSION & SPECIALIZED WORKFLOWS (PART 7 + PART 8)

**Document Role:** Wave 6 Subplan (6 of 6)  
**Parent Plan:** [PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md)  
**Hard Upstream Blocker:** **GATE Q MUST BE PASSED AND SIGNED BY THE OWNER BEFORE ANY WAVE 6 IMPLEMENTATION BEGINS** *(unless explicitly overridden in writing by the owner)*  
**Additional Dependencies:** **Gate W5** (for full 30-task benchmark & Reference-Assisted tasks)  
**Exit Gate:** **Gate W6** (Verified Aseprite/Unity Round-Trip + Full 30-Task Blind Benchmark + Optional Deferred Formal C2)

---

## 1. Objective

Only **after** Gate Q proves Pixelsmith produces high-quality, pixel-clean, anatomy-sound, owner-accepted static sprites and animations:
1. Deliver professional, round-trip-verified **Aseprite** (native `.aseprite` writer & reader) and **Unity** (layered C# importer) integrations under the `Export` profile.
2. Expand to specialized game-art workflows (Tilesets, UI, Backgrounds, VFX) grounded in the 9-domain model.
3. Execute the full **30-Task Master Benchmark (`B01`–`B30`)**, competitive evaluation (with blind human raters), and the separate, deferred **Formal C2** evaluation protocol.

## 2. Scope

- **In Scope:**
  - **Part 7A — Native Aseprite Integration (`src/pixelsmith/aseprite_io.py`):** Pure-Python (stdlib `struct` + `zlib`, zero new runtime dependencies) `.aseprite` binary writer AND reader supporting indexed palettes (`<=62` colors + transparent index), multi-layer z-order, frame durations, animation tags (`forward` / `pingpong`), layer visibility/opacity (`255`), and cel compression.
  - **Part 7B — Unity Layered Importer (`unity/Editor/PixelsmithLayeredImporter.cs` + upgraded `PixelsmithPostprocessor.cs`):** Reads `manifest.json` (`pixelsmith-layer-manifest/1`) and `layers/<layer_id>/frame_NNN.png` + `NAME.json` (`ppu`, `pivot_norm_unity`, `events`, `frameTags`), using modern Unity `ISpriteEditorDataProvider` APIs (replacing obsolete `TextureImporter.spritesheet`), verified locally via Unity batch mode.
  - **Part 8A–D — Specialized Game-Art Workflows:** Lightweight domain extensions for **Tilesets** (`tile check`: grid consistency, edge/corner adjacency, seamless wrap), **UI** (9-slice / button state consistency & contrast), **Backgrounds** (FG/MG/BG plane separation & horizontal wrap seam check), and **VFX** (loop=false, emissive brightness hierarchy, declared `VFX_SMEAR` layer validation).
  - **Part 8E — Full 30-Task Master Benchmark & Separate Formal C2:** Execute all 30 tasks (`B01`–`B30`) across all 9 non-collapsing scorecard axes with blind human evaluation (`>=3` raters for competitive claims), plus execute the separate Formal C2 protocol cleanly under its own rules.
- **Not In Scope:** Any weakening of Gate Q or core W1–W4 QA invariants; claiming "CI-verified Unity/Aseprite" for cloud runners that lack Aseprite/Unity binaries (must label local verification accurately by OS, date, and tool version!).

## 3. Current Dependencies

- **HARD BLOCKER — GATE Q PASSED:** All 6 Gate Q conditions verified and signed by owner ([PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md §5.2](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md#L209-L219)).
- **Gate W5** passed (Reference Intelligence & clean `< 500 KB` core skill).
- Existing Level-3 manifest contract `pixelsmith-layer-manifest/1` in [export_layers.py](file:///D:/pixelsmith/src/pixelsmith/export_layers.py) and existing experimental [unity/Editor/PixelsmithPostprocessor.cs](file:///D:/pixelsmith/unity/Editor/PixelsmithPostprocessor.cs).
- **Owner Decisions `OD-06` & `OD-07`:** Windows export staging policy + formal C2 scheduling & target Unity/Aseprite versions.

## 4. Proposed Architecture — Part 7 Integrations (Strictly Separated Engineering Dimensions)

### 4.1 Native Aseprite Integration (`src/pixelsmith/aseprite_io.py`)

| Engineering Dimension | Specification |
|---|---|
| **Requirements** | Export flat and M2 layered animations directly to editable `.aseprite` files with exact indexed palette, layers, frames, `duration_ms`, and tags; import existing `.aseprite` files into Pixelsmith `.pgrid` / `layers.json` / `spec.json` workflows. |
| **Architecture** | Pure-Python binary codec implementing the official Aseprite `.ase` / `.aseprite` file spec (128-byte header, frame headers, Old/New Palette Chunk `0x2019`, Color Profile Chunk `0x2007` sRGB, Layer Chunk `0x2004`, Compressed Image Cel Chunk `0x2005` via `zlib`, Tags Chunk `0x2018`). Runs inside `Export` profile's `open_isolated_export_session`. |
| **Format Compatibility** | Targets Aseprite 1.3.x binary spec (`color_depth = 8` Indexed, transparent index `0`, palette indices shifted `+1` for `0..61` opaque pixels; supports reading Indexed `8-bit` and RGBA `32-bit` inputs). |
| **Round-Trip Behavior** | **Write → Read round-trip:** Pixelsmith M2 bundle → `.aseprite` → `aseprite_io.read()` AND `aseprite -b file.aseprite --save-as out_{frame}.png` → exact `0px` / 0-channel RGBA identity against `frames/NAME_kk.png` AND per-layer PNGs (`layers/<id>/frame_NNN.png`), exact `duration_ms`, exact layer order & visibility, exact tag bounds/direction. |
| **Lossless / Lossy Boundaries** | **Lossless:** Canvas dimensions, indexed palette (`<=62` colors), per-layer opaque pixels, layer names/z-order/visibility, frame durations, tag direction (`forward`/`pingpong`). **Explicitly Lossy / Rejected on Import:** Blend modes != `Normal`, layer opacity != `255`, tilemap layers, group/linked cels beyond flattened cel expansion, `>62` distinct colors (import fails closed with actionable error advising `pixelsmith clean` or `--flatten-groups`). Semantic `.parts`, `anatomy.json`, and `underpaint_contracts` are NOT stored inside `.aseprite`—they remain authoritative in Pixelsmith sidecars. |
| **Error Reporting** | Typed `AsepriteFormatError(SpecError)` with canonical codes (`unsupported-color-depth`, `unsupported-blend-mode`, `unsupported-layer-opacity`, `palette-exceeds-62`, `corrupt-aseprite-chunk`, `truncated-file`) naming byte offset, chunk type, and layer/frame index. |
| **Test Strategy** | (1) Pure-Python binary fixture & round-trip tests in `tests/test_aseprite_io.py` (always run in CI on Windows/Linux/macOS); (2) Local Aseprite batch CLI integration test (`@pytest.mark.local_aseprite`, verifying `aseprite -b` export matches `frames/` and `layers/` by `0px` RGBA diff; explicitly labeled `"verified locally on <date>, Aseprite vX"` when run). |
| **Integration Acceptance** | `0px` RGBA composite & per-layer diff across `slime/idle` (flat), `tree_enemy/claw_strike_vslice` (5-layer M2), and `player_rigged/sword_slash` (M2) opened and batch-exported by real Aseprite, plus clean `.aseprite → .pgrid` import test. |

### 4.2 Unity Layered Importer (`unity/Editor/`)

| Engineering Dimension | Specification |
|---|---|
| **Requirements** | Automatically import both flat (`NAME.png` + `NAME.json`) and layered (`manifest.json` + `frames/` + `layers/`) Pixelsmith exports into Unity 2D with pixel-perfect texture settings, exact slicing, `ppu`, `pivot_norm_unity`, `AnimationClip` generation (frame durations + `AnimationEvent` callbacks for `events` like `hit`/`land`), and optional multi-layer prefab/sorting-order setup. |
| **Architecture** | Keep single-sheet `PixelsmithPostprocessor.cs` backward-compatible; add `PixelsmithLayeredImporter.cs` (Editor `AssetPostprocessor` + menu validator) reading `manifest.json` (`schema == "pixelsmith-layer-manifest/1"`), validating `layers` ascending `z` → Unity `SortingOrder`, configuring `SpriteImportMode`, `FilterMode.Point`, `TextureImporterCompression.Uncompressed`, `mipmapEnabled = false`, and slicing via `ISpriteEditorDataProvider` (`com.unity.2d.sprite`). |
| **Format Compatibility** | Targets Unity 2022.3 LTS and Unity 6 (6000.x) with `com.unity.2d.sprite`. Clearly declares dependency in [unity/package.json](file:///D:/pixelsmith/unity/package.json). |
| **Round-Trip Behavior** | One-way engine delivery (`Pixelsmith Export → Unity Assets`). Re-exporting from Pixelsmith preserves deterministic sprite names (`{name}_{frame}` / `{name}_{layer}_{frame}`) and GUID-stable sub-asset IDs (`nameFileIdTable`) so existing Unity Animator/Prefab references do not break on re-import! |
| **Lossless / Lossy Boundaries** | **Lossless:** Pixel RGBA (uncompressed Point), `ppu`, `pivot_norm_unity`, frame durations, `events` timestamps, `loop` flag, layer z-order/visibility. **Lossy / Engine-Mapped:** `pingpong` playback requires explicit pingpong keyframe expansion inside generated Unity `AnimationClip` (since Unity `AnimationClip` has no native pingpong wrap for sprite frames); semantic `.parts`/`provenance` stay outside Unity runtime assets. |
| **Error Reporting** | Fails loudly in Unity Console (`Debug.LogError("[Pixelsmith] ...")`) on schema version mismatch, missing `layer_pngs` file, dimension mismatch, or non-255 opacity—never silently mis-slicing or importing blurred/compressed textures. |
| **Test Strategy** | (1) Python-side schema/contract export tests verifying `manifest.json` + `pivot_norm_unity` + Unity JSON compatibility (`tests/test_unity_contract.py`); (2) Unity EditMode test suite (`unity/Tests/Editor/PixelsmithImporterTests.cs`) executed locally via Unity batch mode (`Unity.exe -batchmode -runTests -testPlatform EditMode -projectPath ...`) against a clean test project, capturing compile + test XML logs. Cloud CI keeps explicit `"unverified in cloud CI; verified locally on Unity vX on <date>"` labeling unless a Unity runner is configured. |
| **Integration Acceptance** | Zero C# compiler errors/warnings in Unity batch mode; automated EditMode tests assert exact `PPU`, `Point` filter, `Uncompressed`, `pivot_norm_unity`, sprite rect count, `AnimationClip` event timing, and sorting-order mapping on `tree_enemy/claw_strike_vslice` and `player_rigged/sword_slash`. |

## 5. Detailed Work Packages

### WP6.1 — Native Aseprite Writer & Reader (`src/pixelsmith/aseprite_io.py`)
- Implement pure-Python binary encoder/decoder, wire `--aseprite` export into `Export` profile (`pixelsmith anim build SPEC --profile export --aseprite`) and `pixelsmith import-aseprite FILE -o OUT_DIR`.
- Verify bit-exact round-trip via pure-Python unit tests + local Aseprite batch CLI check.

### WP6.2 — Unity Layered Importer & Batch-Mode EditMode Tests (`unity/`)
- Upgrade `PixelsmithPostprocessor.cs` to `ISpriteEditorDataProvider`, add `PixelsmithLayeredImporter.cs` + `PixelsmithClipBuilder.cs` + `unity/Tests/Editor/PixelsmithImporterTests.cs`.
- Update `unity/package.json` & `unity/README.md` with exact verified Unity versions and test results.

### WP6.3 — Specialized Game-Art Workflows (Tileset, UI, Background, VFX)
- Implement targeted domain validators without bloating core sprite workflows:
  - `pixelsmith tile check` (`tileset.py`): tile grid dimensions, seamless edge/corner adjacency checks (Wang/blob edge pixel continuity), repetition diagnostics (`B27`).
  - `pixelsmith ui check`: 9-slice border symmetry, button state dimensional & palette alignment, contrast ratio check (`B28`).
  - `pixelsmith bg check`: FG/MG/BG value-separation bands across layers, horizontal seamless wrap check for parallax loops (`B30`).
  - `pixelsmith vfx check`: brightness hierarchy, clean alpha fade-out, `VFX_SMEAR` layer compliance (`B29`).

### WP6.4 — Full 30-Task Master Benchmark, Blind Competitive Eval & Separate Formal C2
- Freeze remaining 18 tasks (`B02`, `B04`, `B06`, `B07`, `B09`–`B12`, `B15`, `B18`, `B22`, `B24`–`B30`) completing the 30-task Master Benchmark (`10 dev / 10 val / 10 held_out`, `freeze_manifest.json`).
- Run blind human evaluation (`>=3` independent raters, shuffled unlabeled outputs) across all 9 non-collapsing scorecard axes, reporting wins AND losses honestly (never claiming superiority without blind evidence).
- Execute the **separate, deferred Formal C2 protocol** (strictly under its own rules, distinct from exploratory Gate Q review packs) and archive results alongside preserved Token Efficiency & C1/C2 records.

## 6. Implementation Sequence

1. Verify **Gate Q** signed evidence exists and confirm `OD-06` & `OD-07`.
2. Build **WP6.1** (Aseprite pure-Python codec → unit tests → local Aseprite batch round-trip verification).
3. Build **WP6.2** (Unity layered importer → local Unity batch-mode EditMode verification).
4. Build **WP6.3** (Tileset, UI, Background, VFX workflow checks + `B27`–`B30` fixtures).
5. Execute **WP6.4** (full 30-task benchmark, blind human rating, separate Formal C2) and verify **Gate W6**.

## 7. Interfaces and Data Contracts

- **CLI additions:**
  - `pixelsmith anim build SPEC --profile export --aseprite` → emits `out/NAME.aseprite` inside `isolated_export_root` alongside `manifest.json` & `layers/`.
  - `pixelsmith import-aseprite FILE -o OUT_DIR [--flatten-groups]` → imports `.aseprite` into `.pgrid` (+ `layers.json` / `spec.json` if multi-layer/multi-frame).
  - `pixelsmith tile check`, `pixelsmith ui check`, `pixelsmith bg check`, `pixelsmith vfx check` → emit standard `pixelsmith-qa-report/1` 4-tier JSON.
- **Export Reproducibility Digest (`export_digest.json`):** Records deterministic SHA-256 of every exported artifact (`.png`, `.gif`, `.json`, `manifest.json`, `layers/*`, `.aseprite`) and input closure hashes.

## 8. Acceptance Criteria (Observable Outcomes & Required Evidence)

1. **Gate Q verified prior to start:** Signed Gate Q archive present before WP6.1 commits.
2. **Aseprite round-trip lossless proof:** `tests/test_aseprite_io.py` passes on all OSes; local Aseprite batch verification log confirms `0px` / 0-channel RGBA diff on both flattened frames and per-layer exports plus exact frame durations & tag metadata on `claw_strike_vslice` and `sword_slash`.
3. **Unity layered import proof:** Local Unity batch-mode EditMode test log confirms `0` compiler errors, `0` failed EditMode tests, exact PPU/Point/Uncompressed/pivot/slice/event/sorting-order fidelity on `manifest.json` bundles.
4. **Specialized workflow checks proven:** Positive & negative test suites pass for Tileset (`B27`), UI (`B28`), VFX (`B29`), and Background (`B30`) with zero regressions on core sprite/animation tests.
5. **30-Task Master Benchmark & Separate C2 archived:** Complete 9-axis non-collapsing scorecard published for all 30 tasks (with frozen held-out hashes verified), blind human rater logs archived, and separate Formal C2 report archived without conflating exploratory review packs.

## 9. Required Tests and Evidence

- `tests/test_aseprite_io.py`: binary chunk round-trip (indexed palette, multi-layer z-order, durations, `forward`/`pingpong` tags, zlib cels), negative error tests (`>62` colors, unsupported blend mode, corrupt/truncated file), plus `@pytest.mark.local_aseprite` batch-CLI verifier.
- `tests/test_unity_contract.py` + `unity/Tests/Editor/PixelsmithImporterTests.cs`: flat + layered manifest import, `pivot_norm_unity`, `AnimationClip` events & pingpong expansion, deterministic sub-asset ID preservation on re-import, negative malformed-manifest error tests.
- `tests/test_specialized_workflows.py`: positive & negative fixtures for `tile check`, `ui check`, `bg check`, `vfx check`.
- `evals/benchmark_v3/reports/w6_30task_scorecard.json` + blind human rating CSVs + separate `formal_c2_report.json`.

## 10. Risks and Mitigations

- **Risk (R-12):** Aseprite cel bounding-box cropping vs full-canvas cels causes offset drift on import/export. *Mitigation:* Write normalized full-frame or tightly cropped cels with explicit `(x, y)` offsets tested on non-zero-origin bounding boxes and verified via real `aseprite -b` PNG export diff (`0px`).
- **Risk (R-12b):** Unity `AssetPostprocessor` re-import breaks existing prefab sprite references if sub-asset naming shifts. *Mitigation:* Preserve exact deterministic `baseName + "_" + i` naming for flat sheets and `{baseName}_{layerId}_{i}` for layered sheets, verified by re-import EditMode test.
- **Risk:** Cloud CI lacks Aseprite/Unity binaries and accidentally hides untested code as "verified." *Mitigation:* Strict labeling rule (`AGENTS.md` / `context.md`): docs explicitly distinguish CI-verified pure-Python tests from locally verified Aseprite/Unity batch logs with exact version + date.

## 11. Rollback or Fallback Strategy

- `aseprite_io.py` and `PixelsmithLayeredImporter.cs` are strictly additive opt-in delivery adapters; existing PNG/GIF/sheet/`manifest.json`/`layers/` export paths remain untouched and serve as immediate fallback if any editor/engine version regression occurs.
- Specialized workflow modules (`tileset.py`, etc.) are independent CLI subcommands that can be reverted individually without touching core authoring, provenance, QA, or choreography.

## 12. Owner Decisions Required

- **`OD-06`:** Confirm Windows export staging hardening approach.
- **`OD-07`:** Confirm Gate Q sign-off unlocking W6, target local Aseprite & Unity versions for batch verification, and Formal C2 rater/evaluation logistics.

## 13. Explicit Out-of-Scope Items

- Starting Aseprite or Unity implementation prior to Gate Q sign-off (unless owner explicitly rescinds the Gate Q gate).
- Adding non-Python runtime dependencies (Node.js, WebGL2, browser headless runners) to core `pixelsmith`.
- Shipping uncalibrated or single-score marketing claims unsupported by blind 30-task benchmark evidence.
