# Pixelsmith Rev 1.4.2 — Morning Park Canopy Frame-16 Edge-Exposure Remediation Report

**Target Defect:** `right_trees_canopy`, Frame 16, `16 px` edge exposure under `contour_reserve_px = 3` (`reserve_kernel = "box8"`, `max_disp_px = 2.0`, `bulk_transform_mode = "none"`)  
**Remediation Status:** `VISUALLY VERIFIED` (`0 px` unintended exposure across all 24 frames; `Tier 1: PASS (0)`, `Tier 2: PASS (0)`)  
**Owner Visual Acceptance Status:** `PENDING OWNER`  
**Final Artifact Output:** [`out/morning_park_v2_final/`](file:///d:/pixelsmith/out/morning_park_v2_final/)

---

## 1. Executive Summary

Deterministic pixel-level forensics on [`out/morning_park_v2_src/scene.json`](file:///d:/pixelsmith/out/morning_park_v2_src/scene.json) and [`out/morning_park_v2/`](file:///d:/pixelsmith/out/morning_park_v2/) reproduced the exact **16 exposed pixels on Frame 16** (`f04..f23` affected; peaking at `16 px` on `f16`) and proved the defect resulted from **two interacting root causes**—one **actual visual artwork/underpainting defect** and one **engine coverage-contract defect**:

1. **Primary Visual Root Cause (Underpainting Erosion Around Cut-Seam Pinholes):**  
   In [`scripts/build_morning_park_v2.py`](file:///d:/pixelsmith/scripts/build_morning_park_v2.py), `_build_canopy_full_underpaint()` constructed the united rest-pose canopy silhouette (`43,603 px`) and indiscriminately applied a 1 px box erosion (`_erode_box(union_mask, 1)`) to keep the outer 1 px serrated leaf perimeter airy. However, the original Morning Park canopy split contains **26 microscopic enclosed 1–3 px internal cut-seam pinholes**, including a **3 px pinhole at `(534, 49), (534, 50), (535, 50)`** between `right_oak_canopy_c07` and `right_oak_canopy_c10`, and a **1 px pinhole at `(505, 139)`** between `mid_birch_canopy_b03` and `right_oak_canopy_c05`. Eroding `union_mask` by 1 px enlarged those 1–3 px pinholes outward into **15 px (`4×4` minus corner) and 9 px (`3×3`) rectangular cutouts punched directly through the solid interior of `canopy_underpaint_v2.pgrid`**. When `c07` (`tx_f16 = +2`) and `c10` (`tx_f16 = -2`) swung apart by 4 px on frames 14–18, a visually distracting **`4×4` slate-blue patch of `sky_gradient` (`RGB 47, 69, 112`)** flashed open inside the dark shadowed oak seam.
2. **Secondary Engine/Contract Root Cause (Displaced Frame-0 Canonical Silhouette):**  
   In [`src/pixelsmith/qa.py`](file:///d:/pixelsmith/src/pixelsmith/qa.py) (`evaluate_scene_motion_coverage()`), when `coverage_contract.protected_mask` was omitted, `canon_mask` was derived from **rendered Frame 0 (`layer_frames[lid][0]`)** rather than the **united canonical rest-pose silhouette**. Under cyclic spatial wind (`morning_breeze`) with RK4 spring physics (`solve_spring_cyclic_rk4`), Frame 0 is *not* at rest pose (`c07` has `tx_f0 = -2`, `c05` has `tx_f0 = -2`; `f0_mask` deviated from `rest_union` by `1,496 px` outside + `1,930 px` inside). Because `c07` shifted `-2 px` on Frame 0, it temporarily closed the 3 px rest-pose pinhole at `(534, 49..50), (535, 50)` on Frame 0, causing `erode(f0_mask, box8, 3)` to classify `[533..536, 48..51]` as protected interior while `canopy_underpaint_v2.pgrid` had been eroded around that pinhole. Using rendered Frame 0 also risked double-warping `m_list[0]` for `common_ancestor` moving assemblies.

Both causes were resolved at their exact sources without suppressing QA, without increasing `contour_reserve_px`, without shrinking canopy wind motion, and without blanket hole healing.

---

## 2. D1 — Deterministic Reproduction & Coordinate Localization

Reproduced deterministically via [`scripts/repro_canopy_frame16.py`](file:///d:/pixelsmith/scripts/repro_canopy_frame16.py), archived in [`out/morning_park_v2_final/diagnostics_d1_repro/frame16_repro_report.json`](file:///d:/pixelsmith/out/morning_park_v2_final/diagnostics_d1_repro/frame16_repro_report.json).

### 2.1 Exact 16 Exposed Coordinates & Connected Components (Frame 16)

| Component | Pixels | Bounding Box (`x0, y0, x1, y1`) | Exact `(x, y)` Coordinates | Layer Visible Behind | Position Relative to Canopy Silhouette | Driving Clumps (`f0` vs `f16` integer shift) |
|---|---:|---|---|---|---|---|
| **Comp #0** | **15** | `[533, 48, 536, 51]` | `(533,48..51), (534,48..51), (535,48..51), (536,49..51)` | `sky_gradient` (`RGB 47,69,112`) | Deep interior oak seam surrounding 3 px rest pinhole `(534,49), (534,50), (535,50)` | `right_oak_canopy_c07` (`tx0=-2 → tx16=+2`), `right_oak_canopy_c10` (`tx0=0 → tx16=-2`) |
| **Comp #1** | **1** | `[504, 139, 504, 139]` | `(504, 139)` | `right_trees_trunks` (`RGB 36,27,32`) | Lower canopy interior 1 px left of 1 px rest pinhole `(505, 139)` | `mid_birch_canopy_b03` (`tx0=0 → tx16=-1`), `right_oak_canopy_c05` (`tx0=-2 → tx16=0`) |

### 2.2 Frame Progression & Loop Boundary Analysis

Per-frame exposure counts across all 24 frames (`f00..f23`) in the prior defective build (`out/morning_park_v2/`):

| Frame(s) | `f00` | `f01` | `f02` | `f03` | `f04` | `f05` | `f06` | `f07` | `f08` | `f09` | `f10` | `f11` | `f12` | `f13` | `f14` | `f15` | **`f16`** | `f17` | `f18` | `f19` | `f20` | `f21` | `f22` | `f23` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Prior v2 Exposed px | 0 | 0 | 0 | 0 | 2 | 2 | 4 | 4 | 5 | 6 | 6 | 10 | 13 | 15 | 15 | 15 | **16** | 13 | 13 | 9 | 8 | 3 | 3 | 1 |
| **Final v2 Exposed px** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** |

- **Neighboring frames:** Comp #0 opens progressively across `f04..f23`, remaining wide open (`13–15 px`) across `f12..f18` and peaking at `16 px` (`15 + 1`) on `f16`.
- **Loop seam (`f23 → f00`):** On `f23`, `1 px` remains exposed and snaps closed on `f00`; after remediation, `0 px` are exposed on `f23`, `f00`, and every intervening frame.

### 2.3 D1 Diagnostic Artifacts

- Native 1× crop: [`native_1x_crop_f16.png`](file:///d:/pixelsmith/out/morning_park_v2_final/diagnostics_d1_repro/native_1x_crop_f16.png)
- 4× & 8× annotated mask overlays: [`annotated_4x_f16.png`](file:///d:/pixelsmith/out/morning_park_v2_final/diagnostics_d1_repro/annotated_4x_f16.png), [`annotated_8x_f16.png`](file:///d:/pixelsmith/out/morning_park_v2_final/diagnostics_d1_repro/annotated_8x_f16.png)
- Component 8× zoom plates: [`comp_0_8x_f16.png`](file:///d:/pixelsmith/out/morning_park_v2_final/diagnostics_d1_repro/comp_0_8x_f16.png), [`comp_1_8x_f16.png`](file:///d:/pixelsmith/out/morning_park_v2_final/diagnostics_d1_repro/comp_1_8x_f16.png)
- Sequence strip (`f14..f18` + `f23, f00`): [`sequence_strip_f14_f18_seam_3x.png`](file:///d:/pixelsmith/out/morning_park_v2_final/diagnostics_d1_repro/sequence_strip_f14_f18_seam_3x.png)

---

## 3. D2 — Hypothesis Testing & Root-Cause Attribution

| D2 Hypothesis | Verdict | Direct Evidence |
|---|---|---|
| 1. Insufficient semantic underpainting | **CONFIRMED (Primary Visual Defect)** | `_erode_box(union_mask, 1)` eroded outward from 1–3 px internal cut-seam pinholes, punching a `4×4` rectangular cutout into `canopy_underpaint_v2.pgrid` at `[533..536, 48..51]` (`RGB 47,69,112` sky visible in [`comp_0_8x_f16.png`](file:///d:/pixelsmith/out/morning_park_v2_final/diagnostics_d1_repro/comp_0_8x_f16.png)). |
| 2. Incorrect protected footprint | **CONFIRMED (Secondary Engine Defect)** | `qa.py::evaluate_scene_motion_coverage()` built `canon_mask` from rendered displaced `layer_frames[lid][0]` (`43,169 px`, `1,496 px` shifted outside `rest_union`) instead of canonical un-displaced rest-pose silhouette (`43,603 px`). |
| 3. Motion envelope exceeding reserve | **PARTIAL AT SEAM (NOT GLOBAL)** | Every individual clump satisfies `max_disp_px = 2.0 < contour_reserve_px = 3`; opposing adjacent clumps (`+2` vs `-2`) create a 4 px relative seam opening that semantic underpainting is specifically designed to back. |
| 4. Incorrect mask alignment | **CONFIRMED VIA (2)** | Frame-0 spring displacement (`tx_f0 = -2`) misaligned `f0_mask` relative to rest-pose underpaint (`36 px` of `erode(f0, 3)` fell outside `erode(rest, 1)`). |
| 5. Discrete rasterization / quantization edge case | **RULED OUT** | All 14 canopy details use exact integer translation (`oscillate` with `hysteresis_px = 0.24`), zero rotation or subpixel warp. |
| 6. Incorrect transform / motion-field behavior | **RULED OUT** | `morning_breeze` spatial wave + `solve_spring_cyclic_rk4` is deterministic and cyclically closed (`q(24) == q(0)`). |
| 7. False-positive QA finding | **REJECTED** | Direct 8× visual inspection ([`comp_0_8x_f16.png`](file:///d:/pixelsmith/out/morning_park_v2_final/diagnostics_d1_repro/comp_0_8x_f16.png)) confirmed a genuinely distracting `4×4` flashing sky square inside the oak seam. Suppressing QA alone would have left a visible defect in the animation. |

---

## 4. D3 — Minimal Root-Cause Implementation

Only the smallest targeted root fixes were applied:

1. **Engine Rest-Pose Telemetry ([`src/pixelsmith/scene.py`](file:///d:/pixelsmith/src/pixelsmith/scene.py)):**  
   Exported `layer_rest_mask0_canvas` from `render_scene_layers()`, computing the exact un-displaced united rest-pose opaque silhouette (`parent_post_extract[0]` unioned with all visible inline `m_rel_info` rest details, clipped by any layer mask, expanded to canvas coordinates) prior to Frame-0 motion displacement.
2. **Coverage Contract Canonical Mask ([`src/pixelsmith/qa.py`](file:///d:/pixelsmith/src/pixelsmith/qa.py)):**  
   Updated `evaluate_scene_motion_coverage()` to build `canon_mask` from `detail_telemetry["layer_rest_mask0_canvas"]` (unioned across owner + promoted children) whenever `protected_mask` is omitted, falling back to `layer_frames[lid][0]` only when rest telemetry is absent (preserving full compatibility with synthetic unit tests). This eliminates Frame-0 phase bias and prevents double-warping `m_list[0]` under `bulk_transform_mode = "common_ancestor"`.
3. **Pinhole-Safe Canopy Underpainting ([`scripts/build_morning_park_v2.py`](file:///d:/pixelsmith/scripts/build_morning_park_v2.py)):**  
   Added `_fill_enclosed_pinholes(mask, max_hole_px=3)` before `_erode_box(..., 1)` inside `_build_canopy_full_underpaint()`. This closes strictly enclosed 4-connected internal pinholes `<= 3 px` (26 pinholes = `41 px` raw, adding `225 px` = `+0.60%` to underpaint interior) while keeping:
   - **Outer canopy silhouette expansion:** `0 px` (border-connected exterior is never touched and outer perimeter remains eroded by 1 px).
   - **Intentional sky & branch openings preserved:** all 56 larger canopy openings (`4 px` through `415 px`, including the `415 px` upper sky window and `34–64 px` branch windows) remain `100%` un-overpainted (`0 px` touched).
   - **Canopy motion & QA contracts:** `morning_breeze`, spring `omega0`/`zeta_drag`/`amp_x`/`max_disp_px = 2.0`, and `contour_reserve_px = 3` are **100% unchanged**.

---

## 5. D4 — Regression & Negative-Control Test Suite

Implemented in [`tests/test_canopy_frame16_regression.py`](file:///d:/pixelsmith/tests/test_canopy_frame16_regression.py) (`4` comprehensive tests):

1. `test_reproduces_original_frame16_seam_exposure_and_passes_after_fix`: Reproduces the exact 3 px seam pinhole + opposing `±2 px` spatial-wind clump swing across 24 frames; verifies the defective state exposes a rectangular sky cutout and **FAILS** Tier-2 `motion-coverage-tear`, and verifies the remediated state produces `0 px` sky exposure and `0 px` coverage tear across all 24 frames + loop seam `f23 → f00` while preserving an intentional `30 px` sky window untouched.
2. `test_motion_coverage_uses_rest_pose_not_displaced_frame0`: Proves `evaluate_scene_motion_coverage()` uses un-displaced `layer_rest_mask0_canvas` (passing with `0 px` under non-zero Frame-0 phase displacement while old displaced-f0 logic falsely fails), and proves `common_ancestor` rigid motion has zero double-warping.
3. `test_negative_controls_real_tear_still_fails_and_no_overpainting`: Proves (a) removing `backing_layers` STILL fails Tier-2 `motion-coverage-tear` despite an opaque sky backdrop, (b) injecting a real interior underpaint hole STILL fails Tier-2 `motion-coverage-tear`, and (c) `_fill_enclosed_pinholes(..., max_hole_px=3)` never expands exterior contours or fills `>= 4 px` openings.
4. `test_morning_park_canopy_underpaint_remediation_invariants`: Verifies on the actual `examples/morning_park_sunrise/` canopy assets that all 16 Frame-16 pixels transition from unbacked → backed, outer exterior expansion is `0 px`, the `415 px` upper sky window has `0 px` overlap, and total added underpaint is strictly surgical (`225 px <= 300 px`).

**Post-Final-Edit Test Verification:** `VERIFIED` — `pytest tests/test_canopy_frame16_regression.py -q` (`4 passed`, exit `0`); full `pytest -q` with real Aseprite CLI (`534 passed, 2 skipped, 0 failed`, exit `0`).

---

## 6. D5 — Morning Park v2 Final Rebuild & Visual Verification

Rebuilt cleanly into [`out/morning_park_v2_final/`](file:///d:/pixelsmith/out/morning_park_v2_final/) without modifying either frozen [`examples/morning_park_sunrise/`](file:///d:/pixelsmith/examples/morning_park_sunrise/) or prior [`out/morning_park_v2/`](file:///d:/pixelsmith/out/morning_park_v2/):

| Check / Metric (`640×360`, 24F @ `125 ms`, `loop=True`) | Frozen Baseline | Prior v2 (Defective) | **Final v2 (`morning_park_v2_final`)** | Status |
|---|---:|---:|---:|---|
| OD-F Package Verify + Real Aseprite CLI Parity | 9/9 (`0 px`) | 9/9 (`0 px`) | **9/9 (`0 px`)** | `VERIFIED` |
| Scene QA Tier 1 / Tier 2 (`indeterminate`) | Legacy baseline | T1 PASS (0) / T2 FAIL (1) | **T1 PASS (0) / T2 PASS (0) (`0 ind`)** | `VERIFIED` |
| `right_trees_canopy` Worst Exposure (24 frames) | Tearing (unbacked) | 16 px (`f16`; 20/24 frames > 0) | **`0 px` (`PASS_BACKED`, 24/24 frames)** | `VISUALLY VERIFIED` |
| Comp #0 `[533..536, 48..51]` & Comp #1 `(504, 139)` | Sky slit | `RGB(47,69,112)` 15 px + 1 px | **15/15 + 1/1 seamlessly backed (`RGB 18,34,36` / `29,56,51`)** | `VISUALLY VERIFIED` |
| Left-Half Non-Canopy Diff (`x < 340`, 24 frames) | — | Reference | **`0 px`** | `VERIFIED` |
| Puddle Reflection Basin Diff (24 frames) | — | Reference | **`0 px`** | `VERIFIED` |
| Dynamic Canopy Ground Shadow Diff (24 frames) | — | Reference | **`0 px`** (sync preserved verbatim) | `VISUALLY VERIFIED` |
| Composite Visible Premultiplied A-B-A Events | `22,709` | `8,177` | **`8,180`** (`-64.0%` vs baseline; `+3` events strictly from dark checkered foliage underpaint inside repaired seam) | `VERIFIED` |
| Mist Visible A-B-A Events (`seam ratio`) | `39,759` | `128` (`1.20×`) | **`128` (`1.20×`, `-99.68%`)** | `VERIFIED` |
| Sunlight Interior Bleed (Cat / Bldg / Trunks / Canopy) | `2,348 px` | `0 / 0 / 0 / 0` | **`0 / 0 / 0 / 0`** | `VISUALLY VERIFIED` |

### Visual Evidence Plates Inspected Directly (`VISUALLY VERIFIED`)

- 8× Before/After on Comp #0 & Comp #1: [`d5_canopy_f16_before_after_8x.png`](file:///d:/pixelsmith/out/morning_park_v2_final/plates/d5_canopy_f16_before_after_8x.png)
- 4× Frame Sequence `f14..f18` + Loop Seam `f23, f00`: [`d5_canopy_sequence_f14_f18_seam_4x.png`](file:///d:/pixelsmith/out/morning_park_v2_final/plates/d5_canopy_sequence_f14_f18_seam_4x.png)
- Native 1× Full-Scene Comparison: [`d5_full_native_1x_comparison.png`](file:///d:/pixelsmith/out/morning_park_v2_final/plates/d5_full_native_1x_comparison.png)
- Canopy & Ground Shadow Sync (`f00, f08, f16`): [`d5_canopy_shadow_sync_1x.png`](file:///d:/pixelsmith/out/morning_park_v2_final/plates/d5_canopy_shadow_sync_1x.png)
- Native 1× Animated 3-Way Canopy Crop: [`d5_canopy_crop_3way_1x.gif`](file:///d:/pixelsmith/out/morning_park_v2_final/plates/d5_canopy_crop_3way_1x.gif) / [`d5_canopy_crop_3way_1x.apng`](file:///d:/pixelsmith/out/morning_park_v2_final/plates/d5_canopy_crop_3way_1x.apng)
- Full Scene Review Pack: [`out/morning_park_v2_final/package/review_pack/index.html`](file:///d:/pixelsmith/out/morning_park_v2_final/package/review_pack/index.html)
- Forensics & Verification JSON: [`forensics.json`](file:///d:/pixelsmith/out/morning_park_v2_final/forensics.json), [`d5_before_after_verification.json`](file:///d:/pixelsmith/out/morning_park_v2_final/d5_before_after_verification.json)
