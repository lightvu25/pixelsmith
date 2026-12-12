# Pixelsmith Rev 1.4.2 — Final Visual Acceptance & 3-Way Pixelcore Benchmark Report

**Date:** 2026-12-12  
**Authoritative Plan:** Pixelsmith Master Visual Quality & Motion Intelligence Plan, Rev 1.4.2  
**Related Report:** [`docs/plans/REPORT_CANOPY_FRAME16_REMEDIATION.md`](file:///d:/pixelsmith/docs/plans/REPORT_CANOPY_FRAME16_REMEDIATION.md)  
**Consolidated Owner Visual Acceptance Hub:** [`out/wave3_pixelcore_benchmark/owner_visual_acceptance/index.html`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/owner_visual_acceptance/index.html)  
**Owner Decision Document:** [`out/wave3_pixelcore_benchmark/owner_visual_acceptance/OWNER_DECISION.md`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/owner_visual_acceptance/OWNER_DECISION.md)

---

## 1. Master Status Summary (Exact Required Vocabulary)

| Workstream / Acceptance Gate | Status | Evidence & Notes |
|---|---|---|
| **Part D — Canopy Frame-16 Edge Exposure Remediation** | **`VISUALLY VERIFIED`** | Both root causes fixed at source; `0 px` exposure across all 24 frames (`f00..f23`), `0 px` outer silhouette expansion, `0 px` non-canopy diff, `0 px` ground-shadow diff, `9/9` OD-F + Aseprite `0 px` parity ([`out/morning_park_v2_final/`](file:///d:/pixelsmith/out/morning_park_v2_final/)). |
| **Part C1 — Genuine Pixelcore v0.2.0 Arm C Execution & 3-Way Benchmark** | **`VISUALLY VERIFIED`** | Executed unmodified `xikhar/pixelcore` v0.2.0 (`d6ed15e496217985402e6ef0f6c37bb6d35d7b42`) WebGL2 engine (`selftest`: `0` failed; `shot --strict`: `0` errors; `record --twice`: `16/16` byte-identical; `record --check`: `t=2.0 == t=0.0` byte-identical; all 8 C1.3 artifacts generated & visually inspected). |
| **Part C2 — Independent Blind Human Evaluation (`n >= 3`)** | **`PENDING HUMAN REVIEW`** | 5 randomized, anti-leak-audited offline HTML reviewer packets + isolated `SEALED_BLIND_KEY.json` + deterministic aggregator prepared ([`out/wave3_human_review/`](file:///d:/pixelsmith/out/wave3_human_review/)). **Zero synthetic or AI reviews generated (`0/3` external human responses received to date).** |
| **Part C3 — Final Owner Visual Acceptance** | **`PENDING OWNER`** | Consolidated offline owner HTML hub and explicit decision document (`ACCEPT` / `ACCEPT WITH CONDITIONS` / `REJECT / REQUEST REVISION`) ready; awaiting explicit owner sign-off. |
| **Post-Final-Edit Engineering Validations (Checks 1–7)** | **`VERIFIED`** | Focused canopy tests `4/4`, full `pytest -q` with real Aseprite CLI `534 passed / 2 skipped / 0 failed`, release packaging `exit=0`, OD-F `9/9` across all builds, frozen held-out corpora `19/19` & `51/51`, review packs `0` broken links / `0` external CDNs / `0` blind leaks. |

---

## 2. Part C1 — Genuine Pixelcore Arm C Benchmark (`lantern_pier`)

### 2.1 Pixelcore Repository Forensics (C1.1)

- **Reference Repository:** `https://github.com/xikhar/pixelcore`
- **Release & Commit Inspected & Mirrored Unmodified:** **`pixelcore 0.2.0`**, commit **`d6ed15e496217985402e6ef0f6c37bb6d35d7b42`** (`2026-12-05T20:56:28Z`, 190 unmodified engine/script/template files mirrored via GitHub MCP into [`out/wave3_pixelcore_benchmark/pixelcore_repo/`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/pixelcore_repo/)).
- **Architecture:** Zero-dependency plain ES-module WebGL2 deferred 2D lighting engine (`146` modules under `assets/engine/`), paired with headless Chrome + Node.js (`v24.13.0`) capture/verification scripts (`new-project.mjs`, `serve.mjs`, `shot.mjs`, `record.mjs`, `selftest.mjs`).
- **Supported Inputs & Fundamental Architectural Law:** Pixelcore explicitly forbids pre-drawn sprite sheets or imported raster textures (*"Law 2: No sprite sheets, no pre-drawn bitmaps... Every frame is composed from depth planes, surfaces with shape/form/material, computed 2D light operators, and motion operators, snapped to a deliberate palette."*).
- **Runtime Verification on This Machine (`VERIFIED`):**
  - `node .../scripts/selftest.mjs`: `PASS (0 failed, 3 warnings)` (Node `24.13.0`, Chrome `chrome.exe`, WebGL2 + `EXT_color_buffer_float`, deterministic `time(t)`).
  - Note on GPU backend: Intel UHD Direct3D11 ANGLE dropped context while linking Pixelcore's large `composite.glsl.js` shader; switching to Pixelcore's built-in `--gpu swiftshader` (Vulkan SwiftShader WebGL2) compiled cleanly with `0` errors and `100%` byte-identical determinism across independent sessions (`--twice`).

### 2.2 Fair Comparison Protocol & Direct vs Adapted Classification (C1.2)

- **Primary Held-Out Benchmark Scene:** `lantern_pier` (`192×128`, `16 frames`, `125 ms/frame = 8 fps`, `2.0 s` seamless loop).
- **Explicit Comparability Classification (No Fabricated Comparability):**
  - **Arm A vs Arm B (`DIRECT COMPARISON`):** Identical frozen `.pgrid` artwork assets, canvas, frame count, timing, and loop behavior — evaluating Pixelsmith Baseline (`arm_A_baseline_pkg`, untouched) directly against Pixelsmith Rev 1.4.2 (`arm_B_upgraded_pkg`, untouched).
  - **Arm C vs Arms A & B (`ADAPTED EQUIVALENT COMPARISON`):** Because Pixelcore v0.2.0 forbids pre-drawn `.pgrid`/bitmap sprite sheets, Arm C ([`arm_C_pixelcore_project/main.js`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/arm_C_pixelcore_project/main.js)) was authored cleanly using Pixelcore's **idiomatic native primitives** matching the exact `lantern_pier` brief, `192×128` internal resolution, `16 frames @ 125 ms` (`T = 2.0 s` loop), object placement/proportions, twilight + warm-lantern palette ramps, and scene elements:
    - `layerStack` (5 planes: `sky`, `hills`, `mist`, `water`, `surface`),
    - `paintSurface` (`formRound` cylinder + `courses` masonry + `OCC_CAST` on stone lantern pillar; `boards` timber pier & pilings; `bakeOcclusion`),
    - Real deferred WebGL2 warm amber point light (`addLight` at `(59, 31)`) + cool moonlit `keyLight`,
    - Flagship `createWaveCloth({ pin: 'top' })` for the hanging crimson banner (`cycle(t, 2.0, 1)`),
    - `createBlades({ preset: 'reeds' })` under shared `createWind({ loop: 2.0 })` and `createLife({ loop: 2.0 })`,
    - `createRowDrift` for 96 px-periodic layered harbor mist,
    - Live `createReflection` (`line: 88`, `field: createField('wave', hz: 8)`, plus animated lantern light streak) for harbor water reflections.
- **Arm C Official Pixelcore Verification (`VERIFIED`):**
  - `shot.mjs --strict`: `0 console errors, 0 exceptions, 0 failed requests, 0 GL errors` (`exit=0`).
  - `record.mjs --seconds 2 --fps 8 --twice --motion`: **`--twice OK: all 16 frames byte-identical`** (`exit=0`).
  - `record.mjs --seconds 2 --fps 8 --check`: **`SEAM OK - t = T is byte-identical to t = 0`** (`ratio = 0.966×`, `exit=0`).

### 2.3 Complete Comparison Artifacts & Preserved Hashes (C1.3)

All 8 required C1.3 artifacts live under [`out/wave3_pixelcore_benchmark/`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/):

1. **Native 1× Animated Side-by-Side Comparison:** [`native_1x_side_by_side_A_B_C.gif`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/comparison_plates/native_1x_side_by_side_A_B_C.gif), [`native_1x_side_by_side_A_B_C.apng`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/comparison_plates/native_1x_side_by_side_A_B_C.apng), [`native_1x_side_by_side_f04.png`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/comparison_plates/native_1x_side_by_side_f04.png)
2. **Native-Speed Live Synced HTML Playback:** [`comparison_viewer.html`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/comparison_viewer.html) (1× primary, 2×/3× toggles, loop-seam step)
3. **Side-by-Side Contact Sheets (`f00, f03, f06, f09, f12, f15`):** [`contact_sheet_A_B_C_1x.png`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/comparison_plates/contact_sheet_A_B_C_1x.png), [`contact_sheet_A_B_C_2x.png`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/comparison_plates/contact_sheet_A_B_C_2x.png)
4. **Enlarged 3× Focal Crops (Lantern/Pillar, Banner/Shadow, Reeds, Harbor Reflections):** [`focal_crops_3x.png`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/comparison_plates/focal_crops_3x.png)
5. **Loop-Boundary Comparison (`f15 → f00` + Delta Heatmap):** [`loop_boundary_f15_to_f00_2x.png`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/comparison_plates/loop_boundary_f15_to_f00_2x.png)
6. **Motion-Energy, Visible A-B-A & Silhouette Stability Maps:** [`motion_energy_and_aba_heatmaps_2x.png`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/comparison_plates/motion_energy_and_aba_heatmaps_2x.png)
7. **Pixelcore Debug Views (`albedo`, `normal`, `light`, `occluder`, `prelut`, `final`):** [`arm_C_pixelcore_pkg/debug_views/`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/arm_C_pixelcore_pkg/debug_views/)
8. **Technical Metadata & Preserved SHA-256 Hashes:** [`benchmark_3way_metrics.json`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/benchmark_3way_metrics.json), [`package_hashes.json`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/package_hashes.json)

| Preserved Package | GIF SHA-256 (first 16 hex) | APNG SHA-256 (first 16 hex) | Source / Aseprite SHA-256 |
|---|---|---|---|
| **Arm A (Frozen Baseline)** | `5e27e92ab884de89` | `636ee30ae064f924` | `.aseprite` `e0c959f508caf437` |
| **Arm B (Rev 1.4.2)** | `9ebc8b9a0edf4856` | `8ce6f272a1c93bfd` | `.aseprite` `d0cca636cfdbf155` |
| **Arm C (Pixelcore 0.2.0)** | `ef1e8f13b24ee189` | `b1bef01845546f43` | `main.js` `c9edbd3f733892a5` |

### 2.4 Quantitative Analysis & Metric Limitations (C1.4)

Computed identically across all 3 arms (`192×128`, 16 frames @ `125 ms`, including loop seam `f15 → f00`) using exact compositor `_mul_un8` visible premultiplied state:

| Metric | Arm A (Baseline) | Arm B (Rev 1.4.2) | Arm C (Pixelcore 0.2.0) |
|---|---:|---:|---:|
| **Visible Premultiplied A-B-A Events** | `4,486` | **`160`** | `11,615` |
| **Visible A-B-A Unique Coordinates** | `560` | **`128`** | `4,424` |
| **Mean Changed px / Internal Step** | `638.27` | `516.67` | `2,056.87` |
| **Step-to-Step Cadence CV (`std / mean`)** | `0.1279` | `0.4596` | **`0.0691`** |
| **Loop Seam `f15 → f00` Changed px (Ratio)** | `694` (`1.087×`) | **`479` (`0.927×`)** | `1,987` (`0.966×`) |
| **Loop Seam L1 Ratio (`f15→f00` / mean step)** | `1.032×` | **`0.880×`** | `1.013×` |
| **Active Motion Footprint (% of `24,576 px`)** | `9.90%` | `13.33%` | `24.12%` |
| **Unique RGB Colors (Full 16F Sequence)** | `348` | `329` | **`78`** |
| **Upper Sky Calm Violations (`y = 0..21`)** | `0 px` | `0 px` | `0 px` |
| **Static Stone Pillar Interior Changing px** | `0 px` | `0 px` | `32 px` (deferred bloom/snap edge chatter) |
| **Region A-B-A: Mist Band (`y = 64..87`)** | `4,486` (`51.6%` of changes) | **`29` (`0.6%`)** | `4,651` (`38.2%`) |
| **Region A-B-A: Banner & Pier Shadow** | `607` (`48.6%`) | **`3` (`0.2%`)** | `999` (`20.5%`) |
| **Region A-B-A: Shoreline Reeds** | `1,700` (`25.4%`) | **`8` (`0.2%`)** | `2,222` (`35.2%`) |
| **Region A-B-A: Harbor Water (`y = 88..127`)** | `0` (dead/static water) | **`131` (`6.6%`)** | `6,809` (`37.0%`, per-frame `hz=8` jitter re-roll) |

**Explicit Separation of Beneficial Motion vs Harmful Instability & Metric Limitations:**
- **Why low A-B-A alone does not imply good animation:** Arm A's harbor water has `0` A-B-A solely because Arm A's water is completely dead and unreflective (`1.56%` active px). Conversely, part of Arm C's higher pixel churn reflects **genuinely beneficial motion**—continuous traveling folds across the WaveCloth banner (`52.9%` active area vs `33.2%` in Arm B) and live shimmering water reflections (`39.8%` active area).
- **Where A-B-A genuinely exposes harmful instability:** In Arm A, `4,486` mist-band A-B-A events come from unanchored screen-space Bayer shimmer (`51.6%` of all mist pixel changes immediately revert next frame!). In Arm C, `4,651` mist A-B-A events (fast `12 px/frame` drift across 4×4 Bayer mist), `6,809` water A-B-A events (`createReflection` re-rolling row-break jitter every `125 ms`), and `32 px` changing inside the static stone pillar (`188` A-B-A events around the lantern cap from palette-snap boundary chatter) create visible high-frequency sparkle/boil at 3× zoom.
- **Automated QA Notes:** Arm B passes `Tier 1: PASS (0)` and `Tier 3: PASS (0)` with `0 px` lantern stone bleed and `9/9` OD-F parity; frozen Arm B's `banner_assembly` coverage contract was authored with `bulk_transform_mode: "none"` despite parent translation `±1.5 px`, producing a 33 px QA config finding (no interior sky tear in rendered frames). Pixelcore's own `record.mjs --motion` flagged Arm C's 1 px reeds as `hidden 50–75%` against the dark hills and banner legs at `0.09` color distance.

### 2.5 Honest 3-Way Benchmark Verdict (C1.5)

Visual evaluation of native 1× playback, 2× contact sheets, and 3× focal crops ([`focal_crops_3x.png`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/comparison_plates/focal_crops_3x.png)) yields a nuanced, non-partisan verdict—**neither Arm B nor Arm C dominates every axis**:

| C1.5 Evaluation Question | Leading Arm (Engineering Visual Inspection) | Evidence-Based Reasoning |
|---|---|---|
| **1. Most natural overall motion?** | **Split: Arm C (banner cloth) / Arm B (mist & reeds)** | Arm C's `createWaveCloth` banner folds look substantially more organic than Arm B's 2-piece rigid step; however, Arm B's plane-anchored mist and RK4-spring reeds move far more calmly and organically without Arm C's fast mist/water jitter. |
| **2. Best preservation of silhouette & object anatomy?** | **Arm B (Pixelsmith Rev 1.4.2)** | Arm B preserves crisp artist-authored pixel clusters, solid 2 px reed silhouettes, and `0 px` static stone-pillar jitter; Arm C's 1 px line reeds partially vanish into the hill backdrop and 32 px chatter appears near the lantern cap. |
| **3. Strongest secondary motion & lighting response?** | **Arm C (Pixelcore v0.2.0)** | Arm C's real WebGL2 deferred lighting illuminates the curved stone masonry, pier rim, and left edge of the folded crimson banner with live lantern streaks in the water; Arm B's planar reflection and cast shadow are clean and source-linked but lack computed 3D-normal bounce light. |
| **4. Least distracting temporal instability?** | **Arm B (Pixelsmith Rev 1.4.2)** | Arm B achieves `160` visible A-B-A events (`-96.4%` vs Arm A's `4,486`, `72×` lower than Arm C's `11,615`), with near-zero mist flicker (`29` vs `4,651`) and `0 px` stone-pillar chatter. |
| **5. Best loop transition handling?** | **Tie: Arm B & Arm C** | Both close seamlessly with zero pop: Arm B `f15→f00` ratio `0.927×` (L1 `0.880×`); Arm C `0.966×` (L1 `1.013×`, byte-identical `t=2.0 == t=0.0`). |
| **6. Most convincing animation at Native 1×?** | **Pending Blind Human Review (Close B vs C)** | At native 1×, Arm C's moody deferred lantern glow and 78-color palette look strikingly atmospheric while Arm B's clean silhouettes and rock-steady mist/reeds look crisper and less noisy. Arm A clearly trails both. |
| **7. Strongest overall visual quality & production workflow?** | **Context-dependent (Editability vs Lighting); Human verdict `PENDING HUMAN REVIEW`** | For artist-authored layered `.pgrid`/`.aseprite` pixel art requiring deterministic temporal stability and lossless round-trip editability, **Pixelsmith Arm B** is decisively superior (and massively upgraded over Arm A). For greenfield procedural deferred-2D-lit scenes without sprite sheets, **Pixelcore Arm C** sets a strong benchmark for computed surface lighting and wave-cloth folding. |

---

## 3. Part C2 — Independent Blind Human Evaluation Kit (`PENDING HUMAN REVIEW`)

- **Status:** **`PENDING HUMAN REVIEW`** (`0/3` independent external human evaluations received; **zero synthetic or AI reviews generated**).
- **Shareable Reviewer Packets (5 Randomized Slots):** [`out/wave3_human_review/share_with_reviewers/`](file:///d:/pixelsmith/out/wave3_human_review/share_with_reviewers/)
  - [`reviewer_01.html`](file:///d:/pixelsmith/out/wave3_human_review/share_with_reviewers/reviewer_01.html) through [`reviewer_05.html`](file:///d:/pixelsmith/out/wave3_human_review/share_with_reviewers/reviewer_05.html) + [`README_FOR_REVIEWERS.md`](file:///d:/pixelsmith/out/wave3_human_review/share_with_reviewers/README_FOR_REVIEWERS.md).
  - Each packet randomizes arm order under neutral identifiers (`Sample K`, `Sample M`, `Sample R`), opens in **Native 1× primary mode** (`125 ms/frame`), hides supplementary 2×/3× crops in a collapsed section, embeds all 7 criteria (`1–10`) + ranking + confidence + qualitative/mechanical-motion fields, and exports `response_reviewer_XX.json`.
  - **Anti-Leak Audit (`VERIFIED`):** `0` forbidden tokens (`pixelsmith`, `pixelcore`, `baseline`, `upgraded`, `arm_a/b/c`, `webgl`, `pgrid`, `bayer`, `rk4`, etc.) across all 5 HTML packets and guide; `0` external CDN requests.
- **Sealed Unblinding Key (Strictly Isolated):** [`out/wave3_human_review/SEALED_DO_NOT_SHARE/SEALED_BLIND_KEY.json`](file:///d:/pixelsmith/out/wave3_human_review/SEALED_DO_NOT_SHARE/SEALED_BLIND_KEY.json) (`0` key files inside `share_with_reviewers/`).
- **Aggregation Tool Ready (`VERIFIED`):**
  ```powershell
  python scripts/aggregate_human_reviews.py --responses-dir out/wave3_human_review/responses --sealed-key out/wave3_human_review/SEALED_DO_NOT_SHARE/SEALED_BLIND_KEY.json --out out/wave3_human_review/aggregate_report.json
  ```
  Currently verified to emit `status: "PENDING HUMAN REVIEW"` (`valid_reviews_count: 0`, [`aggregate_report.json`](file:///d:/pixelsmith/out/wave3_human_review/aggregate_report.json)) and enforces `>= 3` distinct responses before emitting `HUMAN REVIEW COMPLETE`.

---

## 4. Part C3 — Consolidated Owner Visual Acceptance (`PENDING OWNER`)

- **Consolidated Offline Visual Hub:** [`out/wave3_pixelcore_benchmark/owner_visual_acceptance/index.html`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/owner_visual_acceptance/index.html) (`11/11` relative links verified, `0` broken links, `0` external CDNs) — provides side-by-side live native 1× playback (125 ms) for both `lantern_pier` (Arms A/B/C) and `morning_park` canopy remediation (Baseline vs Prior v2 vs Final v2, with direct Frame-16 jump and loop-seam toggle).
- **Owner Decision Document:** [`out/wave3_pixelcore_benchmark/owner_visual_acceptance/OWNER_DECISION.md`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/owner_visual_acceptance/OWNER_DECISION.md) — presents explicit `ACCEPT` / `ACCEPT WITH CONDITIONS` / `REJECT / REQUEST REVISION` checkboxes for the owner.
- **Proposed Recommendation:** **`ACCEPT WITH CONDITIONS`** — accept Rev 1.4.2 and the Morning Park Frame-16 canopy remediation for technical/visual release, while conditioning any formal external comparative claim against Pixelcore on collecting and aggregating `>= 3` independent blind human reviews via [`out/wave3_human_review/share_with_reviewers/`](file:///d:/pixelsmith/out/wave3_human_review/share_with_reviewers/).

---

## 5. Final Post-Edit Validation Record (All Executed After Final Source Modifications)

All 7 required checks were executed **after** the final edits to [`src/pixelsmith/scene.py`](file:///d:/pixelsmith/src/pixelsmith/scene.py), [`src/pixelsmith/qa.py`](file:///d:/pixelsmith/src/pixelsmith/qa.py), [`scripts/build_morning_park_v2.py`](file:///d:/pixelsmith/scripts/build_morning_park_v2.py), and [`tests/test_canopy_frame16_regression.py`](file:///d:/pixelsmith/tests/test_canopy_frame16_regression.py). Raw machine-readable output archived at [`out/wave3_pixelcore_benchmark/final_validation_summary.json`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/final_validation_summary.json).

| # | Validation Check | Exact Command / Target | Result | Status |
|---|---|---|---|---|
| 1 | Focused canopy regression suite | `pytest tests/test_canopy_frame16_regression.py -q` | `4 passed in 3.12s` (`exit=0`) | **`VERIFIED`** |
| 2 | Full test suite (real Aseprite CLI enabled) | `$env:PIXELSMITH_ASEPRITE_CLI="D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe"; pytest -q` | **`534 passed, 2 skipped, 0 failed`** (`0:08:40`, `exit=0`) | **`VERIFIED`** |
| 3 | Release packaging verification | `python scripts/build_release.py --out out/wave3_release_check --verify --skip-venv` | `exit=0`; `pixelsmith-1.2.0-py3-none-any.whl` (`917e3965...`) + `pixelsmith-skill-v1.2.0.zip` (`68eb2839...`) | **`VERIFIED`** |
| 4 | OD-F package verification (real Aseprite CLI) | `verify_output_package(..., aseprite_exe=aseprite.exe)` on `morning_park_v2_final/package`, `lantern_pier/arm_A_baseline_pkg`, `lantern_pier/arm_B_upgraded_pkg` | **`9/9` passed** (`0` failed checks) on all 3 packages | **`VERIFIED`** |
| 5 | Frozen held-out corpus hash integrity | `canonical_sha256` on `pilot_held_out_freeze_manifest.json` & `anatomy_held_out/freeze_manifest.json` | **`19/19`** (`0` mismatches) & **`51/51`** (`0` mismatches) | **`VERIFIED`** |
| 6 | Pixelcore Arm C reproducibility & verification | `selftest.mjs`, `shot.mjs --strict`, `record.mjs --twice`, `record.mjs --check` | `selftest`: `0` failed; `shot --strict`: `0` errors; `--twice`: `16/16` byte-identical (`mismatched: []`); `--check`: `SEAM OK` (`t=2.0 == t=0.0`, ratio `0.966×`) | **`VERIFIED`** |
| 7 | Review-pack & blind-kit integrity | Automated check across all 8 HTML files + Owner Hub links + blind key isolation | `8/8` HTMLs valid (`0` external CDNs), Owner Hub `11/11` links valid (`0` broken), `0` blind-leak tokens, `SEALED_BLIND_KEY.json` isolated outside `share_with_reviewers/` | **`VERIFIED`** |

---

## 6. Outstanding Human & Owner Actions Required

1. **External Blind Human Review (`PENDING HUMAN REVIEW`):** Distribute [`reviewer_01.html`](file:///d:/pixelsmith/out/wave3_human_review/share_with_reviewers/reviewer_01.html)–[`reviewer_05.html`](file:///d:/pixelsmith/out/wave3_human_review/share_with_reviewers/reviewer_05.html) (without `SEALED_DO_NOT_SHARE/`) to `>= 3` independent human raters, place returned `response_reviewer_XX.json` files into `out/wave3_human_review/responses/`, and run `scripts/aggregate_human_reviews.py`.
2. **Final Owner Visual Acceptance (`PENDING OWNER`):** Open [`out/wave3_pixelcore_benchmark/owner_visual_acceptance/index.html`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/owner_visual_acceptance/index.html), inspect native 1× playback of both `lantern_pier` (Arms A/B/C) and Morning Park canopy remediation, and record your explicit decision in [`OWNER_DECISION.md`](file:///d:/pixelsmith/out/wave3_pixelcore_benchmark/owner_visual_acceptance/OWNER_DECISION.md).
