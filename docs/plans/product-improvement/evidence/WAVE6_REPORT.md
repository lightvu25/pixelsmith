# Wave 6 Evidence Report — Native Aseprite Codec, Unity Layered Importer, Specialized Workflows & 30-Task Master Benchmark

> **Historical Erratum (R0.5 / REV2.1.1):** This archived Wave 6 record is preserved for historical traceability. Subsequently, **OD-B** permanently removed the Unity C# importer (`unity/` files cited below are no longer present in the repository; Pixelsmith is engine-agnostic), Gate Q still holds `0/3` human-signed `acceptance.json` records until Owner Look-Round completion, and `evals/benchmark_v3/runner.py` is superseded as a historical internal harness.

**Date:** 2026-12-08  
**Gate Verdict:** **PASS WITH CONDITIONS** (All Wave 6 technical deliverables, pure-Python tests, local real-tool verification with **Aseprite 1.3.16.1-dev** and **Unity 6000.3.28f1**, specialized game-art validators, and automated 30-task benchmark execution pass with zero defects; Tier-4 human visual sign-off, Gate Q owner `acceptance.json` signatures, blind `>=3`-rater human competitive benchmark, and separate Formal C2 remain explicitly `PENDING_HUMAN_REVIEW` / `DEFERRED_PENDING_HUMAN_EVALUATION`).

---

## 1. Deliverables Implemented

| Work Package | Files Added / Modified | Capability Delivered |
| --- | --- | --- |
| **WP6.1 Native Aseprite Codec** | [`src/pixelsmith/aseprite_io.py`](file:///d:/pixelsmith/src/pixelsmith/aseprite_io.py), [`src/pixelsmith/anim.py`](file:///d:/pixelsmith/src/pixelsmith/anim.py), [`src/pixelsmith/cli.py`](file:///d:/pixelsmith/src/pixelsmith/cli.py), [`tests/test_aseprite_io.py`](file:///d:/pixelsmith/tests/test_aseprite_io.py) | Pure-Python (`struct` + `zlib`, zero new deps) Aseprite 1.3.x binary writer & reader (128-byte header `0xA5E0`, frames `0xF1FA`, sRGB Color Profile `0x2007`, Palette `0x2019` + Old Palette `0x0004`, Layer `0x2004`, tightly cropped compressed Cel `0x2005` + Raw/Linked reader support, Tags `0x2018` for `forward`/`pingpong`, `--flatten-groups`). Typed `AsepriteFormatError` with canonical error codes. Wired `--aseprite` into `pixelsmith anim build` (including atomic `open_isolated_export_session`) and added `pixelsmith import-aseprite FILE -o OUT_DIR`. |
| **WP6.2 Unity Layered Importer** | [`unity/package.json`](file:///d:/pixelsmith/unity/package.json), [`unity/Editor/Pixelsmith.Editor.asmdef`](file:///d:/pixelsmith/unity/Editor/Pixelsmith.Editor.asmdef), [`unity/Editor/PixelsmithPostprocessor.cs`](file:///d:/pixelsmith/unity/Editor/PixelsmithPostprocessor.cs), [`unity/Editor/PixelsmithLayeredImporter.cs`](file:///d:/pixelsmith/unity/Editor/PixelsmithLayeredImporter.cs), [`unity/Editor/PixelsmithClipBuilder.cs`](file:///d:/pixelsmith/unity/Editor/PixelsmithClipBuilder.cs), [`unity/Tests/Editor/PixelsmithImporterTests.cs`](file:///d:/pixelsmith/unity/Tests/Editor/PixelsmithImporterTests.cs), [`unity/README.md`](file:///d:/pixelsmith/unity/README.md), [`tests/test_unity_contract.py`](file:///d:/pixelsmith/tests/test_unity_contract.py) | Upgraded flat-sheet importer to modern `ISpriteEditorDataProvider` + GUID-stable `ISpriteNameFileIdDataProvider` (removed obsolete `TextureImporter.spritesheet`). Added `PixelsmithLayeredImporter` with zero-dependency recursive-descent JSON parser reading `pixelsmith-layer-manifest/1`, validating schema, ascending `z`, `opacity==255`, and PNG dimensions with loud `Debug.LogError("[Pixelsmith] ...")`. Added `PixelsmithClipBuilder` generating flattened + layered `AnimationClip`s (exact ms timing, `pingpong` expansion, `AnimationEvent` callbacks) and layered prefabs (`z` → `SortingOrder`). |
| **WP6.3 Specialized Game-Art Workflows** | [`src/pixelsmith/game_workflows.py`](file:///d:/pixelsmith/src/pixelsmith/game_workflows.py), [`src/pixelsmith/cli.py`](file:///d:/pixelsmith/src/pixelsmith/cli.py), [`tests/test_specialized_workflows.py`](file:///d:/pixelsmith/tests/test_specialized_workflows.py) | Added `pixelsmith tile check` (`B27`), `pixelsmith ui check` (`B28`), `pixelsmith bg check` (`B30`), and `pixelsmith vfx check` (`B29`) emitting standard 4-tier `pixelsmith-qa-report/1` JSON. |
| **WP6.4 30-Task Master Benchmark** | [`evals/benchmark_v3/runner.py`](file:///d:/pixelsmith/evals/benchmark_v3/runner.py), [`evals/benchmark_v3/reports/w6_30task_scorecard.json`](file:///d:/pixelsmith/evals/benchmark_v3/reports/w6_30task_scorecard.json) | Added `evaluate_master_30()` evaluating all 30 tasks (`B01`–`B30`; 10 dev / 10 val / 10 held-out) across all 9 non-collapsing scorecard axes while verifying frozen held-out pilot digests (`19/19` files intact) and preserving strict epistemic separation from human/Formal C2 evaluation. |

---

## 2. Verification Evidence (Automated + Local Real-Tool Logs)

### 2.1 Pure-Python CI-Safe Suites
| Test Suite | Result | Coverage |
| --- | --- | --- |
| `pytest -v -p no:cacheprovider tests/test_aseprite_io.py` | **7 passed** (`13.41s`) | Pure-Python round-trip on flat `slime/idle`, 5-layer `claw_strike_vslice`, 3-layer `sword_slash`; `pingpong` + `import-aseprite`; 32-bit RGBA + linked cel + `--flatten-groups`; all 8 negative `AsepriteFormatError` cases; **plus real local Aseprite batch verification**. |
| `pytest -q -p no:cacheprovider tests/test_unity_contract.py` | **2 passed** (`3.66s`) | Package & C# API contract (`ISpriteEditorDataProvider`, zero obsolete `spritesheet` calls), `manifest.json` + `NAME.json` parity across `sword_slash` & `claw_strike_vslice`. |
| `pytest -v -p no:cacheprovider tests/test_specialized_workflows.py` | **4 passed** (`1.00s`) | Positive + negative CLI & Python checks for Tilesets (`B27`), UI 9-slice (`B28`), Parallax Backgrounds (`B30`), and VFX (`B29`). |

### 2.2 Real Local External-Tool Verification (Explicitly Distinct from Cloud CI)
- **Aseprite (`verified locally on Windows 11, 2026-12-08, Aseprite 1.3.16.1-dev`):**
  - Binary: `D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe` (`Aseprite 1.3.16.1-dev`)
  - Verified `aseprite -b <file>.aseprite --list-tags --list-layers --data meta.json --save-as f_{frame00}.png` AND `--split-layers --save-as {layer}__{frame000}.png`:
    - `slime/idle` (flat): **`0px` / 0-channel RGBA diff** across all frames, exact `duration_ms` & tag bounds/direction.
    - `tree_enemy_remediated/claw_strike_vslice` (5-layer M2): **`0px` / 0-channel RGBA diff** on every composite frame AND all 5 split layers across all frames, exact layer order & durations.
    - `player_rigged/sword_slash` (3-layer M2): **`0px` / 0-channel RGBA diff** on every composite frame AND all 3 split layers across all frames, exact layer order & durations.
  - *Cloud CI labeling:* Pure-Python binary codec tests run in cloud CI; `test_local_aseprite_cli_zero_diff` skips cleanly when `aseprite` is absent.
- **Unity (`verified locally on Windows 11, 2026-12-08, Unity 6000.3.28f1`; `unverified in cloud CI`):**
  - Binary: `D:\Unity\6000.3.28f1\Editor\Unity.exe` (`-batchmode -nographics -runTests -testPlatform EditMode`) against an isolated scratch Unity project (leaving `D:\TestUnityKit` untouched) containing `com.pixelsmith.unity`, `com.unity.2d.sprite 1.0.0`, `com.unity.test-framework 1.6.0`, and exported `sword_slash` + `claw_strike_vslice` bundles.
  - Result: **`UNITY_EXIT=0`**, **`0` C# compiler errors**, **`0` C# compiler warnings** in `Pixelsmith.*`, **`4/4` EditMode tests passed (`0.76s`)**:
    1. `Test_FlatSheetImport_ISpriteEditorDataProvider_AndGuidStability` — **PASSED** (exact PPU=32, Point, Uncompressed, 6 rects `64x64`, `pivot=(0.5,0)`, 100% GUID preservation on forced re-import).
    2. `Test_LayeredManifestImport_SwordSlash_And_ClawStrike` — **PASSED** (layer TextureImporter settings, flattened + layered `AnimationClip` generation, `swing`/`hit` `AnimationEvent` timestamps at `0.31s`, `SortingOrder` mapping `10, 20, 30` on `sword_slash` and 5 ascending layers on `claw_strike_vslice`).
    3. `Test_MalformedManifest_FailsLoudly` — **PASSED** (rejects bad schema, `opacity=128 != 255`, missing PNG, and emits `[Pixelsmith] Manifest validation failed` `Debug.LogError`).
    4. `Test_PingPongPlaybackExpansion` — **PASSED** (`[f0,f1,f2,f3]` → `[f0,f1,f2,f3,f2,f1]`).

### 2.3 30-Task Master Benchmark Summary (`w6_30task_scorecard.json`)
- **Registry & Freeze:** 30/30 tasks (`10 dev / 10 val / 10 held_out`), 12 pilot tasks, **19/19 frozen held-out pilot files verified intact**.
- **Fault Injection:** `200` synthetic mutants (`100` dev + `100` held-out) → **`100%` recall**, **`0.0%` clean FP**.
- **9 Non-Collapsing Axes:**
  - `reproducibility`: **30 PASS**
  - `regression_fault_rates`: **30 PASS**
  - `editability_provenance`: **25 PASS**, `5 INDETERMINATE`
  - `pixel_cleanliness`: **12 PASS**, `18 INDETERMINATE`
  - `silhouette_recognizability`: **11 PASS**, `19 INDETERMINATE`
  - `repair_safety`: **9 PASS**, `21 INDETERMINATE`
  - `anatomy_attachment`: **6 PASS**, `24 INDETERMINATE`
  - `animation_readability`: **7 PENDING_HUMAN_REVIEW**, `23 INDETERMINATE`
  - `visual_quality`: **30 PENDING_HUMAN_REVIEW**
- **Explicit Pending Human Evaluations (Never Fabricated):**
  - Gate Q owner live review & signed `acceptance.json` for `claw_strike_vslice`, `sword_slash`, `idle_breathe`.
  - Blind human competitive evaluation (`>=3` independent raters).
  - Separate deferred Formal C2 evaluation protocol.
