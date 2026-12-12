# Consolidated Final Implementation Report — Pixelsmith Visual Quality & Motion Intelligence Plan (Rev 1.4.2)

- **Authoritative Plan:** `docs/plans/PLAN-pixelsmith-visual-quality-motion-intelligence.md` (Rev 1.4.2 + factual Addendum `H.5.5`)
- **Forensic Baseline:** `FORENSIC_BASELINE.md`
- **Progress Log:** `docs/plans/PROGRESS-pixelsmith-visual-quality-motion-intelligence.md`
- **Repository Baseline:** `main` @ `d512e689a96622a1764c2e4edafa6a5760dad307`, `pixelsmith 1.2.0`, Python `3.14.2`, Aseprite CLI `v1.3.16.1` (`D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe`)
- **Git Policy:** Per owner directive (`2026-12-11`), no git branch, checkout, commit, or reset commands were executed; all edits remain cleanly in the working tree on `main`.

---

## 1. Original Plan Requirements & Final Disposition Matrix

| Wave / Requirement | Plan Ref | Status | Evidence / Notes |
|---|---|---|---|
| **Wave 0** — Repo audit, capability matrix, test classification, frozen Morning Park baseline | §5.1–§5.4 | `PASS` | `FORENSIC_BASELINE.md`, `out/morning_park_baseline/` (`9/9` OD-F + real Aseprite CLI 0px parity), baseline `504 passed, 3 skipped, 0 failed`. |
| **Wave 0** — Motion Coverage Integrity fixtures `(a)..(k)` | §5.5 | `PASS` | `scripts/wave0_coverage_fixtures.py` (`11/11` passed), encoded into `tests/test_scene_coverage_qa.py`. |
| **Wave 0** — Temporal Pixel Churn & A-B-A fixtures `T1..T9` | §5.6 | `PASS` | `scripts/wave0_temporal_fixtures.py` (`9/9` passed), encoded into `tests/test_scene_temporal_qa.py`. |
| **Wave 0** — Canopy A/B/C randomized blind experiment | §5.7, OD-27 | `OWNER REVIEW REQUIRED` *(Provisional Prototype Used)* | All 3 variants (`A`, `B`, `C`) built & preserved in `out/wave0_canopy_abc/` (`blind_review/index.html`, `blind_key.json`). Variant C (`Option X`) used strictly as `PROVISIONAL PROTOTYPE SELECTION` pending ≥3 independent raters + explicit owner blind rating. |
| **Wave 1** — Shared spatial `fields[]` (`motion_plan.py`, `motion_ops.py`, `scene.py`) | §6.1–§6.2 | `PASS` | Single authoritative field schema reused; spatial propagation (`direction_deg`, `origin_xy`, `wavelength_px`) + material-differentiated RK4 cyclic springs (`solve_scene_field_spring_series` reusing `solve_spring_cyclic_rk4`). |
| **Wave 1** — Dither anchoring (`object` / `plane` / `screen` + E-04) | §6.3 | `PASS` | `dither.py` + `scene.py` + `fog.period_x_px`; E-04 cut mist visible A-B-A by `99.4%–99.7%` (`174,528 -> 560..1,120`) with `1.08×` wrap seam. |
| **Wave 1** — Rotation comparison (E-05) | §6.4 | `PASS` | Visual + quantitative evidence rejected global RotSprite (`2.6%–6.3%` area error, blobbier leaf tips) & Paeth 3-shear (cracked 1px branch); kept `"nearest"` default + opt-in cyclic hysteresis `angle_step_deg` / `angle_hysteresis_deg` on `pivot_rotate` (`21%–43%` lower A-B-A). |
| **Wave 1** — Deterministic quantization & cyclic state closure | §6.5 | `PASS` | `_quantize_series_deterministic` + cyclic RK4 convergence (`q(T) == q(0)`), raising `SpecError(code="spring-non-convergent")` when unclosed. |
| **Wave 1** — Motion Coverage Integrity detector (`qa.py`) | §6.6 | `PASS` | `evaluate_scene_motion_coverage` enforces independent bulk oracles, explicit `backing_layers` (rejecting unrelated sky), `allow_holes` override, vacuous-reserve & unsupported-deform `INDETERMINATE`, and `SELF_REFERENTIAL` Tier-2 guard. |
| **Wave 1** — Temporal Pixel Churn & A-B-A diagnostics (`qa.py`) | §6.7 | `PASS` | `evaluate_scene_temporal_metrics` (report-only, exact compositor `_mul_un8` premultiplication, zero buffer mutation, `INDETERMINATE` when correspondence unavailable, no universal churn hard threshold). |
| **Wave 2** — Cycle-checked scene dependency DAG | §7.1 | `PASS` | `_resolve_scene_layer_dag` supports forward higher-`z` refs & multi-level derived chains, preserves declared visual `z`-order, and rejects cycles with `SpecError(code="scene-layer-cycle")` listing participating IDs. |
| **Wave 2** — Upstream occlusion, moving `cast_shadow`, source-linked `planar_reflection` | §7.2 | `PASS` | Zero changes to `compositor.py` blend math or `aseprite_io.py`; `0 px` sunlight bleed inside declared opaque occluders (`rim_preserve_px` supported), moving canopy shadow synced to wind, rippling puddle reflections clipped to basin. |
| **Wave 2** — Palette & OD-F Fidelity (E-08) | §7.3 | `PASS` | Empirically proved Option A (`indexed`, 43 RGB, 9/9 OD-F PASS), Option B (`baked_stage` post-snap -> **FAILED** 32 findings, rejected), Option C (`rgba` atmosphere over palette-locked artwork, 9/9 OD-F PASS; visually superior soft rays/shadows). |
| **Wave 2** — Morning Park v2 full rebuild & verification | §7.4 | `PASS` *(with 16px canopy edge note & owner sign-off pending)* | Rebuilt in `out/morning_park_v2/` (`640x360`, 24F @ `125 ms`, `loop=true`, frozen example untouched); `9/9` OD-F + real Aseprite CLI 0px parity; visual plates verified. |
| **Wave 3** — Scene Review Pack (`pixelsmith-scene/1`) & hash-bound acceptance | §8.1 | `PASS` | `review_pack.py` + CLI `pixelsmith scene review-pack` / `verify-acceptance`; real pack generated at `out/morning_park_v2/review_pack/index.html`. |
| **Wave 3** — Calibrated temporal QA, `motion_hierarchy`, `oversized-continuous-patch` | §8.2–§8.3 | `PASS` | `visual_plan.py` + `qa.py`; `100%` recall / `0%` FP on 4-fixture patch calibration; `dither-shimmer` aligned with intentional `anchor_space="plane"`. |
| **Wave 3** — Skills & references update | §8.4 | `PASS` | `SKILL.md` (`87 <= 110` lines), `references/{scene-animation,motion-operators,unity-export}.md`; `test_prompts.py` + `test_release_packaging.py` `62 passed`; Skill ZIP verified cleanly. |
| **Wave 3** — Fresh-agent compliance trial | §8.5 | `PASS` | Isolated `self` agent built `bamboo_shrine` reading ONLY `SKILL.md` + `references/`; passed `9/9` OD-F verify and `scene check --strict` (`T1=PASS(0) T2=PASS(0) T3=PASS(0)` after fixing the plane-dither shimmer friction it uncovered). |
| **Wave 3** — Held-out benchmark (Arm A vs Arm B) & frozen corpus integrity | §8.6 | `PASS` *(Arm A vs B)* / `NOT RUN` *(Arm C & ≥3 human raters)* | Frozen repo corpora `19/19` & `51/51` canonical SHA-256 intact. Separate held-out `lantern_pier` Arm A vs B visually & quantitatively verified. Arm C (Pixelcore external runtime) & blind ≥3-rater human scoring honestly marked `NOT RUN`. |
| **Gate Q / Tier-4 Human Acceptance** | §5.1, §12 | `OWNER REVIEW REQUIRED` | Automated T1–T3 verified; Tier-4 artistic sign-off and Gate Q human `acceptance.json` files are never self-approved. |

---

## 2. Implemented Behavior Summary

1. **Single Authoritative Spatial Field Engine (`motion_plan.py`, `motion_ops.py`, `scene.py`):**
   - Promoted `validate_field_definition` / `validate_fields_list` with `direction_deg`, `origin_xy`, `wavelength_px > 0`.
   - Implemented `sample_field_at`, `sample_field_vector_at`, and `solve_scene_field_spring_series` (delegating directly to `solve_spring_cyclic_rk4` / `solve_spring_oneshot_rk4` — zero duplicated ODE code) and fixed `solve_spring_pingpong_rk4(n<3)` field forwarding.
   - Bound top-level `scene.fields[]` into `oscillate`, `pivot_rotate`, and `wave_sway` (`response_mode: "direct" | "spring"`, `sampling_mode: "entity_centroid" | "local_scanline"`, `hysteresis_px`, `max_disp_px`, opt-in `pivot_rotate(angle_step_deg, angle_hysteresis_deg)`), computing Frame-0 scene anchors with zero `detail.offset` double-counting and guaranteeing cyclic closure `q(T) == q(0)`.
2. **Dither Anchoring & Fog Period Closure (`dither.py`, `scene.py`):**
   - Added explicit `anchor_space` (`"object" | "plane" | "screen"`) and `plane_offset` with full backward compatibility for `anchor_uv` and strict contradiction rejection.
   - Added optional `fog.period_x_px` enabling mathematically seamless horizontal wrap loops.
3. **Cycle-Checked Scene Dependency DAG & Derived Lighting/Shadow/Reflection Buffers (`scene.py`):**
   - Added `_resolve_scene_layer_dag` (Kahn topological order + DFS cycle path reporting `scene-layer-cycle`), decoupling evaluation order from declared visual `z`-order.
   - Added upstream `occlude_by_layers` (+ `rim_preserve_px`), `kind: "cast_shadow"` (`source_layers`, `shadow_offset`, `shadow_scale_y`, `shadow_anchor_y`, `shadow_skew_x`, `receiver_mask`), and `kind: "planar_reflection"` (`source_layers`, `mirror_y`, `ripple_field_id`, `ripple_amp_px`, `tint_color`, `tint_strength`).
4. **Coverage Integrity, Temporal QA & Patch Diagnostics (`qa.py`, `qa_evidence.py`, `visual_plan.py`):**
   - Added `evaluate_coverage_contract_frame` & `evaluate_scene_motion_coverage` (Tier-2 `motion-coverage-tear` + `INDETERMINATE` guards).
   - Added report-only `evaluate_temporal_metrics_sequence` & `evaluate_scene_temporal_metrics` (`_mul_un8` visible premultiplication, zero buffer mutation, `INDETERMINATE` MC when correspondence unavailable).
   - Added `visual_plan.motion.motion_hierarchy` (`quiet-layer-unexpected-motion`) and calibrated Tier-3 `oversized-continuous-patch` (`allow_manual_continuous_patches` exemption).
   - Fixed 4 audited defects: `dither-shimmer` loop wrap seam + intentional `anchor_space="plane"` respect, `loop-seam-continuity` `pingpong` handling, and `qa_evidence.py` `on_checker=False` solid dark backdrop.
5. **Interactive Scene Review Pack & CLI (`review_pack.py`, `cli.py`):**
   - Added `SCENE_ACCEPTANCE_SCHEMA = "pixelsmith-scene-acceptance/1"`, `compute_scene_build_input_hashes` (supporting both canonical text and binary PNG assets), `generate_scene_review_pack` (native 1× + zoomed playback, deduplicated layer stack toggling, visible-state A-B-A heatmap, coverage/temporal/DAG tables, hash-bound acceptance download), `write_scene_acceptance`, `verify_scene_acceptance`, and CLI subcommands `pixelsmith scene review-pack` & `pixelsmith scene verify-acceptance`.

---

## 3. Relevant Modified & Created Source Files

- **Modified runtime modules (9):**
  - `src/pixelsmith/motion_plan.py`
  - `src/pixelsmith/motion_ops.py`
  - `src/pixelsmith/dither.py`
  - `src/pixelsmith/scene.py`
  - `src/pixelsmith/qa.py`
  - `src/pixelsmith/qa_evidence.py`
  - `src/pixelsmith/visual_plan.py`
  - `src/pixelsmith/review_pack.py`
  - `src/pixelsmith/cli.py`
- **Modified skill & reference docs (4):**
  - `skills/pixelsmith/SKILL.md` (`87` lines, under `110`-line cap)
  - `skills/pixelsmith/references/scene-animation.md`
  - `skills/pixelsmith/references/motion-operators.md`
  - `skills/pixelsmith/references/unity-export.md`
- **Modified & new test files (8):**
  - Modified: `tests/test_motion_plan.py`, `tests/test_motion_ops.py`, `tests/test_dither.py`
  - New: `tests/test_scene_spatial_fields.py`, `tests/test_scene_coverage_qa.py`, `tests/test_scene_temporal_qa.py`, `tests/test_scene_lighting_dag.py`, `tests/test_wave3_scene_review_and_qa.py`
- **Reproducible audit/experiment scripts & JSON reports:**
  - `scripts/{forensic_scene_audit,reconcile_wave0_metrics,wave0_coverage_fixtures,wave0_temporal_fixtures,wave0_canopy_abc_experiment,exp_w1_rotation_compare,wave1_vertical_slice,exp_w2_palette_odf,build_morning_park_v2,verify_morning_park_v2,wave3_heldout_benchmark}.py`
  - `docs/plans/wave0/*.json`

---

## 4. Tests & Verification Results

- **Full test suite (with real Aseprite CLI enabled via `PIXELSMITH_ASEPRITE_CLI`):** **`530 passed, 2 skipped, 0 failed`** (up from baseline `504 passed, 3 skipped, 0 failed` -> **+26 new tests**, zero regressions).
- **Skill / prompt & release packaging suite (`test_prompts.py` + `test_release_packaging.py`):** **`62 passed, 0 failed`**.
- **Release build (`python scripts/build_release.py --out out/wave3_release_check --verify --skip-venv`):** **`PASS`** (`pixelsmith-1.2.0-py3-none-any.whl` + `pixelsmith-skill-v1.2.0.zip`).
- **Frozen held-out corpus SHA-256 verification:**
  - `evals/benchmark_v3/pilot_held_out_freeze_manifest.json`: **`19/19`** canonical SHA-256 match (`0` mismatches).
  - `evals/corpus/anatomy_held_out/freeze_manifest.json`: **`51/51`** canonical SHA-256 match (`0` mismatches).

---

## 5. Visual Evidence Inventory (All Rendered & Inspected)

- **Wave 0 Baseline & Canopy A/B/C:**
  - `out/wave0_forensics/review_pack/index.html` + 9 forensic plates
  - `out/wave0_canopy_abc/blind_review/index.html` + `blind_key.json` + variants `A/B/C` (all 9/9 OD-F + real Aseprite CLI verified)
- **Wave 1 Experiments & Vertical Slice:**
  - `out/wave1_experiments/e05_rotation/e05_{leaf_oak_sprig_sm,leaf_maple_sprig_sm,leaf_dew_tip_sm,thin_branch_1px_vein}_6x.png`
  - `out/wave1_slice/e04_mist/e04_mist_dither_compare_3x.png`
  - `out/wave1_slice/spatial_wind/{wave1_slice_native_1x.png,wave1_canopy_compare_2x.png}`
- **Wave 2 E-08 & Morning Park v2:**
  - `out/wave2_experiments/e08_palette_odf/e08_palette_odf_compare.png`
  - `out/morning_park_v2/` (complete Form A/B/C package, `9/9` OD-F + real Aseprite CLI 0px parity)
  - `out/morning_park_v2_plates/{baseline_vs_v2_native_1x.png,baseline_vs_v2_focal_2x.png}`
  - `out/morning_park_v2/review_pack/{index.html,aba_heatmap.png,contact_sheet.png}`
- **Wave 3 Held-Out Benchmark & Fresh-Agent Trial:**
  - `out/wave3_heldout_benchmark/lantern_pier/{lantern_pier_armA_vs_armB_native_1x.png,lantern_pier_armA_vs_armB_3x.png}` + `arm_B_upgraded_pkg/review_pack/index.html`
  - `out/wave3_fresh_agent_trial/bamboo_shrine/out/{bamboo_shrine.png,review_pack/contact_sheet.png,review_pack/index.html}`

---

## 6. Quantitative Before / After Comparisons

### A. Development & Validation Target — Morning Park (`640×360`, 24F @ `125 ms`, `loop=true`)

| Metric | Frozen Baseline (`examples/morning_park_sunrise`) | Morning Park v2 (`out/morning_park_v2`) | Delta |
|---|---:|---:|---:|
| Composite Visible A-B-A Events | `22,709` | `8,177` | **`-64.0%`** |
| Composite Visible A-B-A Unique Coords | `14,292` | `5,130` | **`-64.1%`** |
| Mist Layer Visible A-B-A Events | `39,759` | `128` | **`-99.68%`** |
| Mist Wrap Seam Jump Ratio (`23->0 / interior`) | `1,477 px` unclosed jump | `1.20×` seamless | Seamless wrap |
| Sunlight Interior Bleed (`cat/bldg/trunks/canopy`) | `303 / 221 / 520 / 1,304` (`2,348 px`) | **`0 / 0 / 0 / 0`** (`0 px`) | **`-100%`** |
| Dynamic Canopy Ground Shadow | `0 px` (static ground) | `11,187 px` (`2,396` moving) | Synced to wind |
| Source-Linked Puddle Planar Reflection | Hand-patched sprite | `12,954 px` basin-clipped live reflection | Source-linked |
| Brute-Force `.patch` Dump Bytes | `4,407,736 B` (`4.41 MB`) | `76,470 B` (`76.5 KB`) | **`-98.3%`** |
| OD-F Package Verify + Real Aseprite CLI 0px Parity | `PASS (9/9)` | `PASS (9/9)` | Preserved |

### B. Separate Held-Out Environmental Benchmark — `lantern_pier` (`192×128`, 16F @ `125 ms`, `loop=true`)

| Metric | Arm A (Baseline Pixelsmith) | Arm B (Upgraded Wave 1–3) | Arm C (Pixelcore) |
|---|---:|---:|---|
| Composite Visible A-B-A Events | `4,486` | **`160`** (`-96.4%`) | `NOT RUN` |
| Mist Layer Visible A-B-A Events | `7,916` | **`48`** (`-99.4%`) | `NOT RUN` |
| Lantern Beam Interior Bleed in Stone Pillar | `529 px` | **`0 px`** (`-100%`) | `NOT RUN` |
| Dynamic Banner Cast Shadow | No | **Yes** | `NOT RUN` |
| Source-Linked Rippling Harbor Reflection | No | **Yes** | `NOT RUN` |
| OD-F Package Verify + Real Aseprite CLI | `PASS (9/9)` | `PASS (9/9)` | `NOT RUN` |

### C. Fresh-Agent Workflow Compliance Trial — `bamboo_shrine` (`128×96`, 12F @ `125 ms`, `loop=true`)
- **Agent isolation:** Read ONLY `skills/pixelsmith/SKILL.md` and `skills/pixelsmith/references/` (zero `src/pixelsmith/` reads).
- **Autonomous adoption:** Used `visual_plan.motion.motion_hierarchy` (`0` quiet violations), shared `fields[]` (`night_breeze`, `pond_ripple`), staggered `response_mode: "spring"`, `coverage_contract` (`0 px` tear), `occlude_by_layers`, `planar_reflection`, `anchor_space: "plane"` (`5.3×` lower mist A-B-A), `scene build --qa`, `scene review-pack`, and `package verify` (`9/9 PASS`).
- **Real friction discovered & resolved:** Exposed a false-positive `T3:dither-shimmer` warning on intentional `anchor_space: "plane"` mist and undocumented `motion_hierarchy` subkeys / `local_scanline` direct-only constraint — all fixed in `qa.py` and `references/scene-animation.md`, bringing `bamboo_shrine` to **`T1=PASS(0) T2=PASS(0) T3=PASS(0)`** under `--strict`.
- **Manifest SHA-256:** `6ea30ea90fe5b9394e5c384ea26fd09cac70d4f3197cd469cd7e38d4d1b02926`.

---

## 7. Backward-Compatibility Results

- **Frozen `examples/morning_park_sunrise/`:** Untouched on disk; rendered **`24/24` composite frames bit-identical** against frozen Wave 0 `out/morning_park_baseline/` SHA-256 hashes.
- **Legacy M1/M2, Choreography V1, Motion Plans, Review Packs, Dither, Masks, Aseprite IO, Output Package:** All 504 pre-existing tests continue to pass (`530 passed, 2 skipped, 0 failed`).
- **Generic Compositor & Aseprite Writer:** Zero changes to `compositor.py` blend math or `aseprite_io.py` binary format.

---

## 8. Performance & Resource Observations

- Full 640×360×24F×19L Morning Park v2 build + APNG + real Aseprite CLI round-trip verification completes cleanly (~2–3 min), and full multi-frame Scene QA + review pack completes in ~3 min.
- Deduplicating embedded layer frame PNGs by SHA-256 inside `generate_scene_review_pack` reduced Morning Park v2's 19-layer × 24-frame review pack to `327` unique embedded assets (instead of `480`), keeping `file://` playback responsive.
- Removing redundant untracked `skills/pixelsmith/references/visual.zip` during Wave 0 reduced the Skill release ZIP from `4.30 MB` to `~54 KB`.

---

## 9. Unresolved Defects & Limitations

1. **Morning Park v2 `right_trees_canopy` minor edge exposure (`16 px` on frame 16):** Under `contour_reserve_px=3`, 16 outer seam pixels briefly show sky at peak spring swing; documented honestly rather than hidden or loosened. Tightening `max_disp_px` to `1.5` or expanding `canopy_underpaint_v2.pgrid` by 1px along the inner seam would bring it to `0 px`.
2. **`lantern_pier` Arm B `banner_assembly` `bulk_transform_mode`:** Set to `"none"` while parent `banner_assembly` oscillated `±1.5 px`, causing QA to report `33 px` bulk offset on frames 5–12; setting `bulk_transform_mode: "common_ancestor"` tracks the parent transform cleanly.
3. **PNG alpha-mask authoring trap (`masks.py`):** `load_mask_png` defaults to `channel="alpha"`, meaning grayscale `"L"` PNGs evaluate to `255` everywhere unless saved as RGBA alpha or given `"channel": "luma"`. Caught visually during Wave 2 Morning Park v2 inspection and fixed in v2 masks.
4. **External reviewer file absent:** `Pasted text(20261211-131508).txt` (owner-reported `APPROVE 49/50`) was not present in workspace or Downloads and is logged transparently as `[OWNER-REPORTED / FILE ABSENT]`.

---

## 10. Requirements Not Completed & Why

1. **Arm C (Pixelcore) Competitive Comparison:** `NOT RUN` — Pixelcore is an external system not installed in this workspace.
2. **Independent Blind Human Raters (≥3 raters) & Formal Owner Tier-4 / Gate Q Acceptance:** `OWNER REVIEW REQUIRED` / `NOT RUN` — per Rev 1.4.2 epistemic rules, human artistic judgment and independent blind ratings cannot be simulated or self-approved by an AI agent. Both `out/wave0_canopy_abc/blind_review/index.html` and `out/morning_park_v2/review_pack/index.html` are ready for live human review and `scene_acceptance.json` sign-off.

---

## 11. Final Git Diff Summary (Read-Only)

- **16 tracked files modified:** `+3,495 / -185` lines across 9 runtime modules (`cli.py`, `dither.py`, `motion_ops.py`, `motion_plan.py`, `qa.py`, `qa_evidence.py`, `review_pack.py`, `scene.py`, `visual_plan.py`), 4 skill/reference docs, and 3 existing test modules.
- **5 new test modules:** `tests/test_scene_spatial_fields.py`, `tests/test_scene_coverage_qa.py`, `tests/test_scene_temporal_qa.py`, `tests/test_scene_lighting_dag.py`, `tests/test_wave3_scene_review_and_qa.py`.
- **No git mutations performed** (per owner instruction).

---

## 12. Recommended Next Steps for Owner

1. Open `out/wave0_canopy_abc/blind_review/index.html` in a browser to record your blind Canopy A/B/C preference (and optionally collect ≥3 independent ratings to promote Variant C from `PROVISIONAL PROTOTYPE SELECTION` to default).
2. Open `out/morning_park_v2/review_pack/index.html` (native `1x` playback first, then `2x`, layer toggles, and A-B-A heatmap) to review Morning Park v2 and export a hash-bound `scene_acceptance.json` verified via `pixelsmith scene verify-acceptance`.
3. Optionally inspect `out/wave3_heldout_benchmark/lantern_pier/arm_B_upgraded_pkg/review_pack/index.html` and `out/wave3_fresh_agent_trial/bamboo_shrine/out/review_pack/index.html`, then commit desired source/test/doc changes to Git at your discretion (keeping scratch `out/` artifacts untracked/gitignored as preferred).
