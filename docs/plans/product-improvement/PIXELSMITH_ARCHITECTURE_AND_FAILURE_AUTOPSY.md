# PIXELSMITH — ARCHITECTURE ASSESSMENT, FAILURE AUTOPSY & DATA MODEL (PART 0 + SECTION 6)

**Document Role:** Core Architecture Audit, Forensic Autopsy & Editability Data Model (2 of 4 Core Documents)  
**Parent Plan:** [PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md)  
**Source of Truth:** Direct read-only inspection and test execution on `D:\pixelsmith` (zero Git history/clone dependencies).

---

## 1. Part 0 — Empirical Repository Baseline

### 1.1 Measured Test Suite Baseline

Executed read-only via `$env:PYTHONDONTWRITEBYTECODE='1'; pytest -q -p no:cacheprovider -rA` on `D:\pixelsmith`:

- **Result:** **`288 passed, 3 failed, 2 skipped`** (293 tests collected, `68.72s`, exit code `1`).
- **Exact Failures (3):**
  1. `tests/test_evals.py::test_m1a_anatomy_corpora_freeze_manifest_and_baseline` ([test_evals.py:1071](file:///D:/pixelsmith/tests/test_evals.py#L1071)) — fails inside `_assert_master_x4_untracked()` because `examples/tree_enemy/master_x4.png` is present and reported by the test's internal check.
  2. `tests/test_evals.py::test_m1c_held_out_one_shot_and_tree_enemy_rig` ([test_evals.py:1324](file:///D:/pixelsmith/tests/test_evals.py#L1324)) — **all** M1c held-out hash verifications (`8/8` exact matches, `0` clean FPs, `4/4` defect recall), Tree Enemy Frame-0 anatomy check (`18` parts, `17` joints, `0` warnings), stray-claw negative check, and `claw_reach` lock/lint pass; fails solely on the final `_assert_master_x4_untracked()` assertion.
  3. `tests/test_prompts.py::test_visual_reference_and_discipline_integrity` ([test_prompts.py:291](file:///D:/pixelsmith/tests/test_prompts.py#L291)) — fails because `validate_visual_reference_library(skill_dir)` finds `102` unindexed files in `skills/pixelsmith/references/visual/` (4.69 MB) plus duplicate `skills/pixelsmith/references/visual.zip` (4.27 MB), while [visual-index.md](file:///D:/pixelsmith/skills/pixelsmith/references/visual-index.md#L79-L84) still has an empty Catalog (`IMAGE_CURATION_PENDING`).
- **Exact Skips (2):**
  1. `tests/test_export_m3.py:190` (`test_m3_real_os_symlink_blocking`): Windows symlink creation unavailable without elevated privilege (`WinError 1314`).
  2. `tests/test_export_m3.py:1019` (`test_m3_real_posix_kernel_dir_fd_and_symlink_blocking`): POSIX-only kernel test skipped on Windows.

### 1.2 Source Code Inventory & Responsibilities

| Module | LOC | Bytes | Actual Verified Responsibilities | Key Symbols / Formats |
|---|---:|---:|---|---|
| [brief.py](file:///D:/pixelsmith/src/pixelsmith/brief.py) | 381 | 16,869 | CRUD/validation for `brief.json`, `apply_style`, `effective`, `missing`, `render_ask`, deterministic `image_prompt`, `fill_interactive`. | `new_brief`, `set_value`, `load_brief`, `image_prompt`, `OPTIONS`, `REQUIRED` |
| [palette.py](file:///D:/pixelsmith/src/pixelsmith/palette.py) | 200 | 8,132 | 4 presets (`pico8`, `sweetie16`, `gameboy`, `1bit`), `.hex`/`.gpl` parsing, CIE Lab `srgb_to_lab`, `nearest_indices`, `delta_e`, flat-mask heuristic `extract_palette`. | `CHARSET` (62 chars), `MAX_COLORS=62`, `load_palette`, `extract_palette` |
| [grid.py](file:///D:/pixelsmith/src/pixelsmith/grid.py) | 227 | 8,846 | Indexed 2D pixel grid (`int16`, `-1` transparent), `pixelsmith-grid v1` (`.pgrid`) text serializer/parser, RGBA PNG conversion, `bbox`, coordinate-ruler `region_text`. | `Grid`, `load_grid`, `TRANSPARENT=-1`, `HEADER="pixelsmith-grid v1"` |
| [clean.py](file:///D:/pixelsmith/src/pixelsmith/clean.py) | 243 | 10,001 | Border-connected flood-fill `background_mask` (256px proxy), Lab `quantize_to_indices`, integer-grid `detect_scale`, integral-image core-weighted `downscale_vote`, blunt `remove_orphans`. | `clean_image`, `downscale_vote`, `detect_scale`, `background_mask` |
| [lint.py](file:///D:/pixelsmith/src/pixelsmith/lint.py) | 149 | 5,588 | Mechanical single-sprite lint: `empty`, `orphan-pixels` (8-neighbor same-color), `stray-fragments` (`<=2px` disconnected components), `near-duplicate-colors` (`delta_e < 6.0`), `unused-palette`. | `lint_grid`, `orphan_pixels`, `components`, `format_report` |
| [patch.py](file:///D:/pixelsmith/src/pixelsmith/patch.py) | 220 | 8,582 | Legacy flat 8-command patch engine (`at`, `move`, `copy`, `shift`, `set`, `fill`, `replace`, `flip x`) with line-numbered `PatchError`; rejects anatomy/layer directives (`layer`, `own`, `move_part`, `move_segment`, `restore`, `expose`). | `apply_patch`, `PatchResult` |
| [templates.py](file:///D:/pixelsmith/src/pixelsmith/templates.py) | 282 | 12,032 | 6 preset templates (`idle`, `walk`, `run`, `attack`, `hurt`, `death`) + `custom`; style timing scaling (`sketch`, `limited`, `smooth`, `snappy`); `spec.json` + `.patch` stub scaffolding. | `TEMPLATES`, `STYLE_HELP`, `scaffold` |
| [retime.py](file:///D:/pixelsmith/src/pixelsmith/retime.py) | 111 | 4,175 | Rewrites `duration_ms` in `spec.json` only: `--fps`, `--curve` (`linear`, `ease-in`, `ease-out`, `ease-in-out`), `--hold-extremes` using `reversal_frames`. | `retime`, `eased_durations`, `MIN_MS=30` |
| [anim.py](file:///D:/pixelsmith/src/pixelsmith/anim.py) | 819 | 35,543 | `spec.json` loader (`load_spec`), 3-mode frame resolution (`resolve_frames` → legacy flat / `_resolve_frames_m1` / `_resolve_frames_m2`), `keys_only`, exports (GIF with pingpong expansion, sheet PNG, Aseprite-like JSON, contact sheet, magenta/cyan diff sheet, M3 layered dispatch). | `AnimSpec`, `FrameSpec`, `ResolvedFrame`, `DEFAULT_CHECKS`, `STYLE_CHECKS`, `build` |
| [animlint.py](file:///D:/pixelsmith/src/pixelsmith/animlint.py) | 569 | 24,067 | Multi-frame mechanical consistency checks (16 codes: `unfilled-patch`, `no-op-patch`, `duplicate-frame`, `redraw-suspected`, `silhouette-drift`, `baseline-moved`, `sliding`, `flicker`, `new-orphans`, `detached-part`, `part-pop`, `too-few-frames`, `uniform-timing`, `no-ease`, `loop-duplicate`, `loop-seam`, plus `palette-drift` in `lint_png_frames`). Delegates M1/M2 checks to `lint_anatomy_frames`. | `lint_animation`, `reversal_frames`, `_motion_channels`, `lint_png_frames` |
| [anatomy.py](file:///D:/pixelsmith/src/pixelsmith/anatomy.py) | 3,439 | 158,532 | Closed `pixelsmith-anatomy/1` schema, verbatim `pixelsmith-parts v1` `.parts`, `trusted_workspace_root` containment, Policy B SHA-256 `anatomy.lock.json`, `Affine2D`, `M1FrameState`, 12-op atomic M1 patch engine (`own`, `move_part`, `restore`, `expose` + 8 legacy ops), 20 M1 warning codes (joints, sockets, holes, remnants, contacts, topology, area drift, vacated ledger), preview & failure crops. | `AnatomySpec`, `M1FrameState`, `Affine2D`, `apply_m1_patch`, `lint_anatomy_frames`, `PROV_*` (`0..3`) |
| [layers.py](file:///D:/pixelsmith/src/pixelsmith/layers.py) | 3,534 | 159,449 | Closed `pixelsmith-layers/1` schema, verbatim `pixelsmith-segments v1` & `pixelsmith-mask v1`, multi-contract underpainting validation, `CompositeStack`, depth-unshielded graph `G_k` & `pair_contact_unshielded`, 5-condition `rigid_F[V]`, `M2FrameState`, atomic 12-op M2 patch engine (`layer`, `move_segment`, etc.), 20 M2 warning codes, 5-panel preview, `--hide-layer` isolated replay. | `LayersSpec`, `M2FrameState`, `CompositeStack`, `apply_m2_patch`, `lint_m2_frames`, `verify_isolated_layer_replay` |
| [export_layers.py](file:///D:/pixelsmith/src/pixelsmith/export_layers.py) | 1,089 | 46,777 | Closed `pixelsmith-layer-manifest/1` builder/validator, exact `0px`/0-channel RGBA composite equivalence verifier, `isolated_export_root` sessions (`_PosixPinnedExportSession` using `dir_fd`/`O_NOFOLLOW`/`os.rename`; `_WindowsValidatedExportSession` static symlink/junction check + `os.replace`), standalone `layers check-manifest`. | `MANIFEST_SCHEMA`, `build_manifest_dict`, `verify_frame_rgba_equivalence`, `open_isolated_export_session`, `verify_standalone_manifest` |
| [cli.py](file:///D:/pixelsmith/src/pixelsmith/cli.py) | 826 | 38,017 | Argparse entry point routing 13 top-level command groups (`init`, `brief`, `palette`, `clean`, `to-grid`, `from-grid`, `show`, `lint`, `diff`, `patch`, `anim`, `anatomy`, `layers`). Exit codes: `0` ok, `1` strict lint warnings, `2` errors. | `build_parser`, `main`, `_NON_IGNORABLE_CODES={"lock-invalidated"}` |
| [PixelsmithPostprocessor.cs](file:///D:/pixelsmith/unity/Editor/PixelsmithPostprocessor.cs) | 74 | 3,771 | Experimental single-sheet Unity `AssetPostprocessor` reading flat `NAME.json` (`meta.app == "pixelsmith"`). **No `manifest.json` or `layers/` support; uncompiled in CI.** | `PixelsmithPostprocessor.OnPreprocessTexture` |

### 1.3 Representative End-to-End Data Flows (Traced)

1. **Reference-Clean → Static Master Flow:**  
   `cli.py:cmd_clean` → loads `style.json` + `brief.json` (`effective()`) → `clean.py:clean_image` (`background_mask` on 256px proxy → `extract_palette` or locked palette → CIE Lab `quantize_to_indices` → `detect_scale` or target size → integral-image core-50% `downscale_vote` → optional blunt `remove_orphans`) → `Grid.save(".pgrid")` + optional `--preview` PNG → `cli.py:cmd_lint` (`lint.py:lint_grid`).  
   *Gap:* No material-ramp check, no silhouette/proportion check, no visual contract verification, and `clean` never records which source image/crop/parameters generated the `.pgrid`.
2. **Legacy Flat Animation Build Flow (`examples/player/anims/idle`):**  
   `cli.py:cmd_anim_build` → `anim.py:build` → `load_spec` → `resolve_frames` (reads `master.pgrid`, iterates `FrameSpec.base` DAG applying `patch.py:apply_patch`) → writes `frames/*.{png,pgrid}`, `NAME.png`, `NAME.json`, `NAME.gif`, `*_contact.png`, `*_diff.png` → **returns to `cli.py:362-366` which re-calls `load_spec` + `resolve_frames` a SECOND time** → `animlint.py:lint_animation`.  
   *Gap:* Zero part ownership, zero provenance, spec can silently disable `ease_check` or inflate `max_changed_ratio` to `0.72`–`0.85` with no audit signal.
3. **M1 Semantic Anatomy Build Flow (`examples/tree_enemy/anims/claw_reach`):**  
   `verify_anatomy_lock` (when `--require-lock`) → `load_spec` (`establish_trusted_workspace_root` → `load_anatomy`) → `_resolve_frames_m1` (`init_m1_frame0` → per-frame `apply_m1_patch` updating `M1FrameState`) → exports flat files + `render_failure_crops` → `cli.py` re-resolves & runs `lint_animation` → `lint_anatomy_frames`.  
   *Gap:* `inherit_m1_state` ([anatomy.py:1423-1449](file:///D:/pixelsmith/src/pixelsmith/anatomy.py#L1423-L1449)) resets `prov` to `PROV_BASE_STATIONARY` and `origin_coord` to `(x, y)` of the immediate base frame, losing multi-hop lineage and operation identity; `out/anatomy/*.png` crops from prior failed runs are never pruned.
4. **M2/M3 Layered Animation Build Flow (`examples/tree_enemy/anims/claw_reach_layered`):**  
   `verify_anatomy_lock` → `load_spec` (`load_anatomy` + `load_layers` validating underpaint masks & Frame-0 composite) → `_resolve_frames_m2` (`init_m2_frame0` → `apply_m2_patch` mutating `layer_colors/parts/segments/prov/origin` + `recompute_composite`) → `open_isolated_export_session` → `write_layered_bundle_in_session` (writes `frames/`, `layers/<id>/frame_NNN.png`, `manifest.json`, sheet/GIF/contact/diff) → optional `verify_isolated_layer_replay` (`--hide-layer`) → `lint_animation` + `write_failure_crops_in_session` → `session.verify_isolated_export` (`0px` RGBA check) → `cli.py` re-loads and re-resolves frames again for `--lint` printing!
5. **Standalone Manifest Verification Flow:**  
   `cli.py:cmd_layers_check_manifest` → `export_layers.py:verify_standalone_manifest` → `establish_trusted_workspace_root` (fails closed outside repo unless `--workspace-root`) → `validate_manifest_dict` → `verify_frame_rgba_equivalence` across every frame.

### 1.4 Capability Classification Matrix

Using the mandatory six-state classification taxonomy:

| Capability | Classification | Evidence (Files, Symbols, Tests, Behavior) |
|---|---|---|
| Indexed `.pgrid` representation & palette lock | **Implemented and verified** | [grid.py](file:///D:/pixelsmith/src/pixelsmith/grid.py), [palette.py](file:///D:/pixelsmith/src/pixelsmith/palette.py); `test_grid.py` (12 pass), `test_palette.py` (10 pass). |
| Brief configuration & prompt generation | **Implemented but insufficient** | [brief.py](file:///D:/pixelsmith/src/pixelsmith/brief.py); `test_brief.py` (26 pass). Captures basic dialog fields but lacks Visual Contract domains (planes, anatomy, shape, form, material ramps, light direction, motion contracts, acceptance criteria). |
| Reference image cleaning & downscale voting | **Implemented but insufficient** | [clean.py](file:///D:/pixelsmith/src/pixelsmith/clean.py); `test_clean.py` (13 pass). Works on flat-BG clean-grid inputs; no semantic decomposition, no material-aware snapping, `--despeckle` destroys 1px details, proxy flood-fill can miss fine gaps. |
| Static sprite lint (mechanical) | **Implemented but insufficient** | [lint.py](file:///D:/pixelsmith/src/pixelsmith/lint.py); checks orphans/fragments/near-dupes only. Blind to silhouette, clusters, materials, lighting direction, pillow shading, and anatomy. |
| Patch engine (flat + M1 + M2 ops) | **Implemented and verified** | [patch.py](file:///D:/pixelsmith/src/pixelsmith/patch.py), `apply_m1_patch` ([anatomy.py](file:///D:/pixelsmith/src/pixelsmith/anatomy.py)), `apply_m2_patch` ([layers.py](file:///D:/pixelsmith/src/pixelsmith/layers.py)); `test_patch.py`, `test_anatomy_m1.py`, `test_layers_m2.py` pass. (Lacks `operation_id` trace emission & scope-lock enforcement.) |
| Semantic Anatomy (M1) & Policy B Lock | **Implemented and verified** | [anatomy.py](file:///D:/pixelsmith/src/pixelsmith/anatomy.py); `test_anatomy_m1.py` (12 comprehensive tests pass), M1c held-out `8/8`. Note: 2 tests in `test_evals.py` fail only on `_assert_master_x4_untracked()`. |
| Render Layers, Underpainting & `--hide-layer` (M2) | **Implemented and verified** | [layers.py](file:///D:/pixelsmith/src/pixelsmith/layers.py); `test_layers_m2.py` (9 comprehensive tests pass), `layers check` + `layers preview` verified on `tree_enemy`. (Does not check visual seam continuity or orphan creation at underpaint boundaries.) |
| Layered PNG Export, Closed Manifest & Export Isolation (M3-A) | **Implemented and verified** | [export_layers.py](file:///D:/pixelsmith/src/pixelsmith/export_layers.py); `test_export_m3.py` (7 pass, 2 Windows-skipped POSIX/privilege tests). Verified `0px` RGBA equivalence. |
| Animation consistency & smoothness lint | **Implemented but insufficient** | [animlint.py](file:///D:/pixelsmith/src/pixelsmith/animlint.py), [retime.py](file:///D:/pixelsmith/src/pixelsmith/retime.py); `test_animlint.py` (46 pass), `held_out/` `12/12`. Blind to pose distinctness, body participation, limb arcs, material leaks, and part-local orphan births; `+2` orphan slack hides real defects; spec overrides silence warnings invisibly. |
| Pixel-level Provenance & Coordinate Trace | **Partially implemented** | `M1FrameState.prov/origin_coord` ([anatomy.py:1357-1358](file:///D:/pixelsmith/src/pixelsmith/anatomy.py#L1357-L1358)) and `M2FrameState.layer_prov/layer_origin` ([layers.py:1196-1197](file:///D:/pixelsmith/src/pixelsmith/layers.py#L1196-L1197)) track single-hop provenance in memory only; reset on frame inheritance; zero `operation_id`, zero persisted `.ptrace`, zero `pixelsmith trace` CLI. |
| Repair Scope Control & Downstream Base DAG Guard | **Missing** | No `RepairScope` declaration, no out-of-scope pixel invariance verifier, no automatic downstream dependent-frame invariance report. |
| Visual Planning / Nine-Domain Visual Contract | **Missing** | No `visual_plan.json` schema, CLI, or QA oracle binding. |
| Unified Execution Profiles (`Quick`/`Standard`/`Advanced`/`Export`) | **Missing** | Only animation timing/lint `STYLES` (`sketch`/`limited`/`smooth`/`snappy`) exist in `anim.py:77-86`. |
| Epistemic Four-Tier QA & `INDETERMINATE` Verdicts | **Missing** | `lint.py` and `animlint.py` emit flat `warn`/`info` lists and print a single `OK: no consistency warnings` string regardless of missing contracts. |
| Choreography V1 (`pixelsmith-choreography/1`) & `choreo` CLI | **Documented but not implemented** | Referenced in [MASTER PRODUCT IMPROVEMENT & QUALITY TRANSFORMATION PLAN.md](file:///D:/pixelsmith/docs/plans/MASTER%20PRODUCT%20IMPROVEMENT%20%26%20QUALITY%20TRANSFORMATION%20PLAN.md#L208-L233) and [PLAN-competitive-edge.md](file:///D:/pixelsmith/docs/plans/PLAN-competitive-edge.md#L34); **0 files, 0 commands, 0 tests in `D:\pixelsmith`**. |
| HTML Look-Round Review Pack & Owner Acceptance Records | **Partially implemented** | Basic anonymous GIF rater exists in [evals/blind_pack.py](file:///D:/pixelsmith/evals/blind_pack.py) and `out/blind_pack/index.html`, but lacks per-animation frame-stepping, 1×/3×/6× zoom, silhouette strip, motion-compensated diff, layer toggles, defect overlays, provenance inspector, and signed `acceptance.json`. |
| Visual Reference Library & Reference Intelligence | **Partially implemented** | Routing rules and legal policy written in [visual-index.md](file:///D:/pixelsmith/skills/pixelsmith/references/visual-index.md), but Catalog is empty (`IMAGE_CURATION_PENDING`) while 102 unindexed files + `visual.zip` sit on disk causing `test_prompts.py` failure. Zero automated `ref pick` or Reference-Assisted decomposition. |
| Native `.aseprite` Writer / Reader | **Missing** | Explicitly deferred in [README.md:181](file:///D:/pixelsmith/README.md#L181) and [anatomy-and-layers.md:7](file:///D:/pixelsmith/skills/pixelsmith/references/anatomy-and-layers.md#L7). |
| Unity Importer (Single-Sheet Experimental vs Layered) | **Unverified due to insufficient evidence** | Single-sheet [PixelsmithPostprocessor.cs](file:///D:/pixelsmith/unity/Editor/PixelsmithPostprocessor.cs) exists but is uncompiled and untested in CI; layered `manifest.json` + `layers/` Unity importer is **Missing**. |
| POSIX Kernel `dir_fd` Export Verification | **Unverified due to insufficient evidence** | Implemented in [export_layers.py:521-749](file:///D:/pixelsmith/src/pixelsmith/export_layers.py#L521-L749) and simulated on Windows (`test_m3_posix_dir_fd_capabilities_atomic_rename_macos_and_races` passed), but real kernel test `test_m3_real_posix_kernel_dir_fd_and_symlink_blocking` is skipped on Windows and CI has not been verified here. |
| Live Multi-Agent A/B, C1/C2, & Token Efficiency Evidence | **Unverified due to insufficient evidence** | [evals/README.md:69-71](file:///D:/pixelsmith/evals/README.md#L69-L71) has `_none yet_`; no C1/C2 run logs or Token Efficiency records exist inside `D:\pixelsmith`. |

---

## 2. Section 4.1 — Forensic Autopsy of Rejected Animations & Present Repository Artifacts

### 2.1 Critical Availability Disclosure (Three Prioritized Rejected Cases)

Direct recursive search across `D:\pixelsmith` confirms the exact availability status of the three prioritized rejected animation cases:

| Target Case | Status in `D:\pixelsmith` | Available Related Artifacts Inspected Instead | Forensic Consequence |
|---|---|---|---|
| `tree_enemy/anims/claw_strike_vslice` | **UNAVAILABLE** (folder, spec, patches, frames, and outputs absent) | [examples/tree_enemy/master.pgrid](file:///D:/pixelsmith/examples/tree_enemy/master.pgrid), [master.parts](file:///D:/pixelsmith/examples/tree_enemy/master.parts), [master.segments](file:///D:/pixelsmith/examples/tree_enemy/master.segments), [anatomy.json](file:///D:/pixelsmith/examples/tree_enemy/anatomy.json), [layers.json](file:///D:/pixelsmith/examples/tree_enemy/layers.json), [underpaint/body.pgrid](file:///D:/pixelsmith/examples/tree_enemy/underpaint/body.pgrid), [anims/claw_reach_layered/](file:///D:/pixelsmith/examples/tree_enemy/anims/claw_reach_layered/spec.json), [anims/claw_reach/](file:///D:/pixelsmith/examples/tree_enemy/anims/claw_reach/spec.json), [anims/idle/](file:///D:/pixelsmith/examples/tree_enemy/anims/idle/spec.json). | **Shared master/rig/underpaint root causes are CONFIRMED directly on `examples/tree_enemy/`.** Specific 9-frame choreography/patch defects unique to `claw_strike_vslice` cannot be observed here and are recorded strictly as **Unknown / Hypothesis** until artifacts are supplied or rebuilt in W4. |
| `player_rigged/anims/sword_slash` | **UNAVAILABLE** (`player_rigged` rig and `sword_slash` absent) | Closest present assets: [examples/player/master.pgrid](file:///D:/pixelsmith/examples/player/master.pgrid), [out/chill_rpg_test/player_64/sprites/player.pgrid](file:///D:/pixelsmith/out/chill_rpg_test/player_64/sprites/player.pgrid), [out/chill_rpg_test/player_64/anims/attack/spec.json](file:///D:/pixelsmith/out/chill_rpg_test/player_64/anims/attack/spec.json) (5-frame sword attack). | Per-frame pixel defects of `player_rigged/anims/sword_slash` are **UNVERIFIABLE** in this repo; systemic validator blind spots (e.g., frozen-torso blindness, detached fragments under `snappy`) are **CONFIRMED** in source code and `player_64/anims/attack`. |
| `player_rigged/anims/idle_breathe` | **UNAVAILABLE** (`player_rigged` rig and `idle_breathe` absent) | Closest present assets: [examples/player/anims/idle/spec.json](file:///D:/pixelsmith/examples/player/anims/idle/spec.json) (8-frame idle) and [examples/tree_enemy/anims/idle/spec.json](file:///D:/pixelsmith/examples/tree_enemy/anims/idle/spec.json). | Live playback quality and per-frame provenance of `player_rigged/anims/idle_breathe` are **UNVERIFIABLE** in this repo; real defects on `examples/player/anims/idle` (cyan glow erasure, disabled `ease_check`, 48–65% redraws) are **CONFIRMED**. |

### 2.2 Visual Inspection Performed (Native 1× and Nearest-Neighbor Enlarged)

Every available artifact was inspected programmatically AND visually via `read_file`:
- Native 1× frames: `examples/tree_enemy/anims/claw_reach_layered/out/frames/claw_reach_layered_00.png` & `03.png`.
- Enlarged views: `examples/tree_enemy/master_x4.png`, `examples/tree_enemy/out/layers_preview/layers_preview_5panel.png`, `examples/tree_enemy/anims/claw_reach_layered/out/claw_reach_layered_contact.png` & `_diff.png`, stale `out/anatomy/f3_new-part-hole.png` & `f3_topology-change.png`, `examples/player/master_x6.png`, `examples/player/anims/idle/out/idle_contact.png` & `_diff.png`, `examples/tree_enemy/anims/idle/out/idle_contact.png`, `out/chill_rpg_test/player_64/anims/attack/out/attack_contact.png` & `_diff.png`.
- Scratch 6× nearest-neighbor side-by-side crops (stored outside the repo in scratch space) comparing `tree_enemy` master torso/armpit, `claw_reach_layered` `f0` vs `f3` shoulder seam, and `player/anims/idle` `f0` vs `f1` sword glow.

### 2.3 Comprehensive Forensic Autopsy Table

> **Epistemic Discipline:** Rows marked **Confirmed** are proven by exact pixel coordinates, source lines, and visual inspection inside `D:\pixelsmith`. Rows for the three unavailable Choreography-branch animations are explicitly labeled **Unknown (Artifact Unavailable)** or **Probable (Inherited from Confirmed Shared Rig/Codebase)**—never fabricated.

| Animation | Frame | Coordinates | Observed defect | Source and destination | Part/layer | Operation | Provenance | Root cause | Confidence | Remediation | Regression risk |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `tree_enemy/anims/claw_strike_vslice` *(shared master)* | `f0` (master) | `(46,77)`, `(46,78)` (color `8` `#29366f`); `(60,42),(61,42),(61,43)` (color `7` `#257179`); `(49..50,51..52),(44,101..102)` (color `f` `#333c57`); `(33,85),(32,86)` (`f`); `(31,107),(30,108)` (`f`) | 15 cool blue/teal canopy pixels contaminate warm bark/wood parts, including two bright blue pixels dangling under right armpit. | Static at `f0` in `examples/tree_enemy/master.pgrid`. | `trunk` (11px), `right_forearm` (2px), `root_right` (2px) on `body` / `front_arms`. | Master `clean` quantization to `sweetie16` without material constraints. | `PROV_BASE_STATIONARY` (`1`), `orig=(x,y)`; master creation op unrecorded. | **Confirmed:** Master sprite color contamination & missing material-ramp QA during master acceptance. | **High** (verified in `master.pgrid`, `master.parts`, and 6× crop). | Re-author/repair those 15px into warm bark ramp (`0`/`1`/`2`) or remove dangling `(46,77..78)`, update `master.parts`, re-lock. | Recomputes `anatomy.lock.json` SHA-256; requires updating any specs anchored on `tree_enemy/master.pgrid` (note: held-out `anatomy_held_out/` does NOT depend on `tree_enemy`). |
| `tree_enemy/anims/claw_strike_vslice` *(shared master)* | `f0` (master) | `(52,66)`, `(61,81)`, `(64,85)`, `(66,87)`, `(76,94)`, `(74,97)` (color `4` `#ffcd75`); `(70,61),(80,61),(81,61),(80,62)` (`head_face`) | 10 isolated 1px orphan pixels pre-exist in master (`lint.py` warns, but `anatomy check` & `anim lint` pass). Inflates `base_orphans=10` so downstream `+2` slack silently swallows new orphans. | Static at `f0` in `master.pgrid`. | `trunk` (6px), `head_face` (4px) on `body`. | Master creation / quantization without Pixel Grammar review. | `PROV_BASE_STATIONARY` (`1`), `orig=(x,y)`. | **Confirmed:** Master sprite noise (6 trunk specks) + global scalar `new-orphans` formula (`o > base_orphans + 2` in [animlint.py:313](file:///D:/pixelsmith/src/pixelsmith/animlint.py#L313)). | **High** (direct pixel + code verification). | Clean accidental trunk specks in master (keep intentional eye glints in `head_face`); replace global orphan count with part-local provenance-aware orphan birth check in W3. | Changing `new-orphans` in `animlint.py` must be tested against `evals/corpus/held_out/` (12/12) and `anatomy_held_out/` (8/8) to keep clean FP = 0. |
| `examples/tree_enemy/anims/claw_reach_layered` *(also probable on `claw_strike_vslice`)* | `f1`–`f5` (frames 1–5) | `(45,71)` (color `1` `#5d275d`), revealed neighbor `(44,70)` & `(44,71)` (color `0` `#1a1c2c`) | **Brand-new isolated 1px purple orphan dot** appears in dark shoulder cavity whenever `right_forearm` shifts left; `anim lint --strict` prints `OK`. | `(45,71)` stationary on `body`; `(44,70..71)` on `front_arms` moved left by `-1/-2/-3,0`, uncovering `underpaint/body.pgrid` (`0`). | `trunk` / `body` (`seg_trunk`), revealed by `right_forearm` / `front_arms`. | `move_part right_forearm by -1/-2/-3,0 --with-children` (`f1..f5.patch:2`). | `layer_prov=1` (`BASE_STAT`), `layer_orig=(45,71)` on `body`; underpaint origin unrecorded in `M2FrameState`. | **Confirmed:** Underpaint color discontinuity at `(44,70..71)` (`#1a1c2c` instead of `#5d275d`) breaks `f0` cluster continuity of `(45,71)`, AND `animlint.py:313` `+2` slack hides `11 <= 10+2`. | **High** (verified via exact 3×3 matrix + 6× zoom crop). | Paint coherent bark shade `1` (`#5d275d`) into `underpaint/body.pgrid` shoulder transition + add W3 boundary-reveal orphan & seam-continuity check. | Re-painting `underpaint/body.pgrid` changes `anatomy.lock.json` hash and requires re-verifying `layers check` + `layers preview` (must keep `0px` Frame-0 composite diff). |
| `examples/tree_enemy/anims/claw_reach_layered` *(shared pattern with `claw_strike_vslice`)* | `f1`–`f5` (peak `f3`) | Arm region `x=20..49, y=62..109`; whole body `x=45..112, y=10..124` | Near-static animation (`IoU(f0,f3)=0.9573`, only 4.3% silhouette change at peak; 1× native `f0` vs `f3` barely distinguishable). Entire trunk, head, canopy, vines, left arm, and roots are 100% frozen. | `right_forearm` + children shifted `(-1,0), (-2,0), (-3,0), (-2,0), (-1,0)`; `right_claw_outer` `-1,0` on `f3..f4`. | `right_arm` group on `front_arms`; all other 13 parts untouched. | `move_part right_forearm ... --with-children` (single-axis rigid slide). | `M2FrameState.layer_prov=2` (`DISPLACED`) on `front_arms`; `1` everywhere else. | **Confirmed:** Inadequate motion planning + complete absence of pose-distinctness and action-readability QA in `animlint.py` / `layers.py`. | **High** (measured IoU, 1× & 6× visual review, patch text). | Replace rigid 3px slide with W4 Choreography V1 pose-first key poses (anticipation recoil, trunk/shoulder participation, extended swipe pose, secondary vine/canopy follow-through) + calibrated `pose-distinctness` Tier-3 warning. | Must keep action-specific motion contracts so subtle idles are not penalized by attack distinctness thresholds. |
| `examples/tree_enemy/anims/claw_reach_layered` | `out/anatomy/` (build artifacts) | `out/anatomy/f3_new-part-hole.png`, `out/anatomy/f3_topology-change.png` | Stale failure-crop PNGs remain inside `out/anatomy/` even though current `anim lint --strict --require-lock` passes with 0 warnings. | Written by an earlier failing build; never deleted on clean rebuild. | N/A (export directory hygiene). | `write_failure_crops_in_session` ([export_layers.py:1005-1045](file:///D:/pixelsmith/src/pixelsmith/export_layers.py#L1005-L1045)). | No build manifest or cleanup ledger tracks crop lifecycle. | **Confirmed:** `anim build` / `export_layers.py` writes new crops additively without pruning stale `out/anatomy/*.png` files. | **High** (verified in code and `examples/tree_enemy/.../out/anatomy/`). | Clear/reconcile `out/anatomy/` on every full `anim build` (within isolated export session). | Check `test_export_m3.py` and `test_anatomy_m1.py` so clean builds produce zero stale files without breaking `--keys-only` isolation. |
| `examples/tree_enemy/anims/claw_reach` (M1 flat) | `f1`–`f4` | `(40,105)` (`root_right`, `2`); `(39,86)` (`right_forearm`, `2`); `(69,61),(79,61),(79,62)` (`head_face`) | Two brand-new stationary 1px orphan pixels (`(40,105)` on `f1..f5`, `(39,86)` on `f2..f4`) born when `move_part` + `expose` vacates adjacent same-color neighbors; 3 `head_face` orphans shift left by 1px. `anim lint` says `OK`. | `right_hand` + children shifted `-1,0`/`-2,0`; `expose` leaves transparent hole next to `(40,105)` & `(39,86)`. | `root_right`, `right_forearm`, `head_face` (M1 flat). | `move_part ... --over` + `expose` (`f1..f5.patch`). | `M1FrameState.prov=1` (`BASE_STAT`) at `(40,105)` & `(39,86)`; `prov=2` (`DISPLACED`) on `head_face`. | **Confirmed:** Flat-mode `expose` breaks color-cluster adjacency at seam edges + `animlint.py:313` `+2` slack (`12 <= 10+2`) suppresses warning. | **High** (verified via `M1FrameState` + pixel audit). | Prefer M2 layered underpainting over M1 `expose` for overlapping limbs; add W3 part-local orphan birth detector. | Must not cause false positives on `evals/corpus/anatomy_held_out/`. |
| `tree_enemy/anims/claw_strike_vslice` *(9-frame target case)* | Frames `0..8` *(unavailable)* | **Unavailable in `D:\pixelsmith`** | Owner-reported: unclear attack read, nearly identical silhouette across 9 frames, noisy stray pixels on unrelated body regions. | **Unavailable** (no `claw_strike_vslice` spec, patches, or frames in repo). | Assumed `tree_enemy` 18-part / 5-layer rig (if derived from `examples/tree_enemy/`). | **Unavailable** (Choreography V1 implementation absent from `D:\pixelsmith`). | **Unavailable** (no trace or patch files exist in repo). | **Probable (partial) / Unknown (specifics):** Master contamination (`15px` blue + `10` orphans) and underpaint orphan at `(45,71)` are **confirmed** in shared `tree_enemy`; additional per-frame stray pixels & 9-frame pose similarity are **hypotheses** (inadequate motion planning + possible patch/ownership bleed + single-hop provenance blindness). | **Low** for frame-specific claims; **High** for shared `tree_enemy` master/underpaint defects. | W1: capture artifacts if owner supplies them, OR W4: rebuild `claw_strike_vslice` from scratch on cleaned `tree_enemy` master using W2 Visual Plan + W3 Provenance/QA + W4 Choreography V1; pass Gate Q. | Rebuilding without first cleaning `tree_enemy` master & fixing underpaint `(44,70..71)` would immediately reproduce confirmed master/seam defects. |
| `player_rigged/anims/sword_slash` *(target case)* | All frames *(unavailable)* | **Unavailable in `D:\pixelsmith`** | Owner-reported: sword rotates/moves while torso, shoulder, and hips stay frozen; lacks convincing slash action; stray pixels reported on unrelated regions. | **Unavailable** (`player_rigged` rig & `sword_slash` absent from repo). | **Unavailable** (`player_rigged` not in repo). | **Unavailable** (Choreography V1 absent). | **Unavailable.** | **Unknown (Artifact Unavailable) / Hypothesis:** Code audit confirms `animlint.py` has zero checks for body participation, weapon-to-hand grip contact length, or arc progression; `anatomy.py` checks only `min_contact_edges` (can pass with minimal 1–2px touch while looking ungripped). | **Low** for exact frames (unavailable); **High** for confirmed validator blind spots in `animlint.py`/`anatomy.py`. | W4: author `player_rigged` (`anatomy.json` + `layers.json` + underpaint) from accepted master, build `sword_slash` under slash Motion Contract (body participation + grip-contact + pose distinctness + provenance trace), verify in HTML review pack, pass Gate Q. | Over-constraining `body-participation` globally would break stoic/minimalist characters—must be contract-driven per action. |
| `player_rigged/anims/idle_breathe` *(target case)* | All frames *(unavailable)* | **Unavailable in `D:\pixelsmith`** | Owner-reported: unverified live playback quality and suspected stray pixel contamination on unrelated body regions. | **Unavailable** (`player_rigged` & `idle_breathe` absent from repo). | **Unavailable.** | **Unavailable.** | **Unavailable.** | **Unknown (Artifact Unavailable) / Hypothesis:** No interactive playback review pack exists in current repo (only static contact/diff sheets + `blind_pack.py`), and single-hop `M1`/`M2` provenance cannot trace stray pixels across multi-frame `base` chains. | **Low** for exact frames (unavailable); **High** for confirmed tooling/review gap. | W4: author `player_rigged/anims/idle_breathe` with W3 provenance + MC-diff + W4 HTML Review Pack (1×/3×/6×/0.5× live playback), obtain owner sign-off (`acceptance.json`). | Subtle 1px idle animations can trigger false positives if `pose-distinctness` thresholds from attacks leak into idle contracts. |
| `examples/player/anims/idle` *(present counterpart)* | `f1` (index 2) & `f0_1..f3_1` | Sword blade `x=37..55, y=18..36`; full body `48%–65%` changed/step | Cyan blade glow color `b` (`#73eff7`) drops from `17px` (`f0`) to **`0px`** on `f1` (replaced by white `c` `#f4f4f4`, `15px→33px`); massive `3–4KB` full-body redraw patches (`48–65%` changed/step); `spec.json` explicitly disables `"ease_check": 0` and raises `"max_changed_ratio": 0.72` to print `OK`. | Full-body `at` redraw blocks replacing base frame pixels (`f0_1..f3_1.patch`). | Unrigged flat `.pgrid` (no `anatomy.json` / `layers.json`). | Large `at X,Y` redraw blocks in `f1.patch` (3.5KB). | Legacy flat mode: **zero provenance**. | **Confirmed:** Unrigged redraw patching + silent spec threshold relaxation (`ease_check: 0`, `max_changed_ratio: 0.72`) + no per-material color-conservation check. | **High** (verified pixel counts, `spec.json`, 6× crop). | Preserve legacy backward compatibility, but surface explicit `OVERRIDDEN_CHECKS` audit flags in QA report (W3) and add material/palette-ramp continuity check when `visual_plan.json` is present. | Must NOT break existing `test_anim.py` / `test_evals.py` expectations on legacy specs without `visual_plan.json`. |
| `out/chill_rpg_test/player_64/anims/attack` *(present sword-attack counterpart)* | `f3` (index 3) & `f0..f4` | Disconnected 5px fragment at `(56,38),(57,39),(57,40),(58,41),(58,42)`; `56%–80%` changed/step | 5-pixel disconnected spark/smear fragment floats detached in front of sword on `f3` (`comps=2, sizes=[896,5]`); `spec.json` relaxes `max_changed_ratio=0.85`, `silhouette_tolerance=0.50`; `snappy` disables `detached_check`; `anim lint` prints `OK`. | Unrigged full-frame `at` patches (`f1..f4.patch`, `base: "master"`). | Unrigged flat 64×64 `.pgrid` (`master` has 8 orphans). | Full-frame `at` redraw patches. | Legacy flat mode: **zero provenance**. | **Confirmed:** `STYLE_CHECKS["snappy"]` omits `detached_check`, and `animlint` cannot distinguish intentional VFX smear fragments (`VFX` layer/class) from accidental detached debris. | **High** (verified in `anim.py:85` and pixel component analysis). | Classify VFX/smear layers explicitly via Domain 2 (`layers.json` / `visual_plan`) + provenance `PROV_VFX_SMEAR` (W3/W4) so real debris triggers warnings while declared VFX does not. | Naive global `detached_check` on `snappy` attacks would create false positives on legitimate spark/slash VFX unless VFX regions/layers are declared. |

---

## 3. Section 4.2 — Current Architecture Strengths, Gaps & Technical Debt

### 3.1 Strengths Worth Preserving

1. **Compact, palette-locked `.pgrid` + line-numbered `.patch` foundation:** Makes off-palette drift impossible by construction and keeps LLM edits deterministic and inspectable ([grid.py](file:///D:/pixelsmith/src/pixelsmith/grid.py), [patch.py](file:///D:/pixelsmith/src/pixelsmith/patch.py)).
2. **Rigorous M1/M2/M3 geometric & security contracts:** Closed schemas, Policy B canonical SHA-256 `anatomy.lock.json`, fail-closed `trusted_workspace_root` / `isolated_export_root`, depth-unshielded `G_k` connectivity, underpainting expected-coverage masks, `--hide-layer` replay, and exact `0px` RGBA composite equivalence ([anatomy.py](file:///D:/pixelsmith/src/pixelsmith/anatomy.py), [layers.py](file:///D:/pixelsmith/src/pixelsmith/layers.py), [export_layers.py](file:///D:/pixelsmith/src/pixelsmith/export_layers.py)).
3. **Disciplined held-out evaluation practice:** Frozen `evals/corpus/anatomy_held_out/` (`freeze_manifest.json`), `anatomy_params_frozen.json`, and `evals/corpus/held_out/` with explicit anti-leakage tests (`test_evals.py`).
4. **Lean, progressive-disclosure `SKILL.md`:** 76 lines (under the 110-line automated budget in [test_prompts.py:108](file:///D:/pixelsmith/tests/test_prompts.py#L108)) with task-scoped reference routing and honest limits.

### 3.2 Structural Gaps, Duplications, Failure Modes & Complexity Risks

1. **Massive Duplication Between `anatomy.py` (3,439 LOC) and `layers.py` (3,534 LOC):** Together they represent **6,973 lines (59% of the entire `src/pixelsmith/` codebase)** and duplicate large blocks of patch parsing, `new-part-hole` matching, `part-area-drift` occlusion credits, B1 `socket_moved` / B3 remnant evaluation, and post-flip overlap-vs-separation checking. Adding provenance and QA directly to both without extracting shared state/validator helpers risks divergence bugs.
2. **Duplicate Frame Resolution During `anim build`:** In [cli.py:339-366](file:///D:/pixelsmith/src/pixelsmith/cli.py#L339-L366), `anim.build()` loads the spec, resolves all frames, and runs `lint_animation` (for M1/M2 failure crops); then `cmd_anim_build` immediately calls `load_spec()` and `resolve_frames()` a **second time** to print the lint report! For 128×128 multi-layer rigs with provenance enabled in W3, this doubles compute and risks report/export divergence.
3. **Silent Check Suppression via `spec.json` Overrides & `--ignore`:** Specs like `examples/player/anims/idle/spec.json` and `examples/tree_enemy/anims/idle/spec.json` set `"ease_check": 0` and `"max_changed_ratio": 0.72` and print `OK: no consistency warnings` with zero visibility that checks were relaxed or disabled.
4. **Type & Serialization Minor Defects Observed:**
   - `M2FrameState.recompute_composite` ([layers.py:1223](file:///D:/pixelsmith/src/pixelsmith/layers.py#L1223)) casts `comp_color` to `np.int32` while `Grid` contract ([grid.py:39](file:///D:/pixelsmith/src/pixelsmith/grid.py#L39)) specifies `int16`.
   - `anatomy.py` formats NumPy scalars directly into warning strings (e.g., `(np.int64(7), np.int64(14))` observed in [m1c_held_out_eval_report.json:56](file:///D:/pixelsmith/evals/corpus/m1c_held_out_eval_report.json#L56)).
   - `write_failure_crops_in_session` ([export_layers.py:1005-1045](file:///D:/pixelsmith/src/pixelsmith/export_layers.py#L1005-L1045)) and `render_failure_crops` ([anatomy.py:3398-3439](file:///D:/pixelsmith/src/pixelsmith/anatomy.py#L3398-L3439)) never remove stale `out/anatomy/*.png` files on clean rebuilds.
5. **Skill Packaging Bloat & Broken Visual Library Contract:** `skills/pixelsmith/references/visual/` contains 102 unindexed raw files (4.69 MB) duplicated inside `skills/pixelsmith/references/visual.zip` (4.27 MB) = ~9.0 MB total, breaking `test_prompts.py::test_visual_reference_and_discipline_integrity`.
6. **Documentation Overstatements / Drift:**
   - [prompts/context.md:15-38](file:///D:/pixelsmith/prompts/context.md#L15-L38) still describes v0.2.0 gaps (claims `init_image.*`, `animation.fps`, and `evals/` are unwired/empty, whereas M1/M2/M3 and `evals/corpus/` already landed).
   - [MASTER PRODUCT IMPROVEMENT & QUALITY TRANSFORMATION PLAN.md](file:///D:/pixelsmith/docs/plans/MASTER%20PRODUCT%20IMPROVEMENT%20%26%20QUALITY%20TRANSFORMATION%20PLAN.md#L212-L223) and [PLAN-competitive-edge.md](file:///D:/pixelsmith/docs/plans/PLAN-competitive-edge.md#L50) list Choreography V1 (`choreo init/check/review-pack`) as implemented, which is **false for `D:\pixelsmith`**.
   - [README.md](file:///D:/pixelsmith/README.md) and [SKILL.md](file:///D:/pixelsmith/skills/pixelsmith/SKILL.md) accurately note native `.aseprite` deferral and uncompiled Unity status, which is good practice to retain.

---

## 4. Section 6 — Data Model & Editability Architecture (Extending `M1FrameState` & `M2FrameState`)

### 4.1 Verified Existing State Structures (Do Not Replace)

Direct inspection confirms the exact current fields:
- **`M1FrameState`** ([anatomy.py:1354-1383](file:///D:/pixelsmith/src/pixelsmith/anatomy.py#L1354-L1383)): `grid`, `part_grid (H,W) int16`, `prov (H,W) uint8` (`PROV_EMPTY=0`, `PROV_BASE_STATIONARY=1`, `PROV_DISPLACED=2`, `PROV_NEWLY_PAINTED=3`), `origin_coord (H,W,2) int32`, `history_under`, `vacated_coords`, `vacated_exposed`, `color_rev`, `transforms: Dict[str, Affine2D]`, `sigma`, `rigid`, `s_canvas`, `base_id`, `is_direct_grid`, `patch_warnings`.
- **`M2FrameState`** ([layers.py:1192-1223](file:///D:/pixelsmith/src/pixelsmith/layers.py#L1192-L1223)): `layer_colors`, `layer_parts`, `layer_segments`, `layer_prov` (`Dict[str, (H,W) uint8]`), `layer_origin` (`Dict[str, (H,W,2) int32]`), `transforms`, `sigma`, `rigid`, `s_canvas`, `grid`, `stack: CompositeStack` (`comp_color`, `comp_part`, `top_layer_idx`, `top_part_idx`, `next_below_layer_idx`, `next_below_part_idx`, `vis_masks_by_layer`), `base_id`, `patch_warnings`.

**Why current provenance is insufficient:**
1. `inherit_m1_state` ([anatomy.py:1427-1431](file:///D:/pixelsmith/src/pixelsmith/anatomy.py#L1427-L1431)) and `inherit_m2_state` ([layers.py:1393-1397](file:///D:/pixelsmith/src/pixelsmith/layers.py#L1393-L1397)) reset `prov` to `PROV_BASE_STATIONARY` and `origin_coord` to the *immediate base frame's* `(x, y)` on every hop—wiping out Frame-0 master lineage across multi-hop `base` chains (e.g., `f0 → f1 → f2 → f3`).
2. Neither state tracks **which operation (`operation_id`)** last wrote or moved each pixel, nor distinguishes `UNDERPAINT_REVEAL`, `MASTER_RIGID`, `PATCH_PAINT`, `RECOLOR`, or `VFX_SMEAR`.
3. Legacy flat frames (`ResolvedFrame` with `m1_state=None, m2_state=None`) have zero provenance tracking at all.

### 4.2 Additive Provenance Extension Design (Compact, Zero Parallel State Machine)

**Principle:** Keep existing single-hop `prov` / `origin_coord` / `layer_prov` / `layer_origin` semantics 100% intact so every existing M1/M2 validator (B1 `socket_moved`, B3 remnants) preserves byte-identical behavior. Add **additive multi-hop lineage fields** only when `trace_enabled=True` (default `False` in `Quick`/`Standard` so normal builds remain byte-identical and fast; enabled automatically in `Advanced`, `--trace`, or Repair workflow):

```python
# Additive fields attached to M1FrameState, M2FrameState, and optional FlatTraceState:
@dataclass
class OperationRecord:
    op_id: int                 # dense 1-based uint32 index into FrameOpTable (0 = frame0/master seed)
    stable_op_id: str          # deterministic hash: sha256(frame_id|file_rel|op_ordinal|canonical_cmd)[:12]
    frame_id: str              # frame in which this op executed
    base_frame_id: Optional[str]
    source_file: str           # POSIX relpath (e.g. "f3.patch", "underpaint/body.pgrid", "master.pgrid")
    line_no: int               # 1-based line in patch file (0 for static seed)
    op_kind: str               # "master_seed" | "underpaint_seed" | "at" | "set" | "fill" | "move" | "copy" | "shift" | "replace" | "flip_x" | "move_part" | "move_segment" | "restore" | "expose" | "direct_grid"
    target_part: Optional[str]
    target_layer: Optional[str]
    target_segment: Optional[str]
    dx: int = 0
    dy: int = 0
    bbox: Optional[Tuple[int, int, int, int]] = None  # affected (x, y, w, h)

# Extended provenance class enum (uint8, strictly superset-compatible):
# 0 = EMPTY
# 1 = MASTER_RIGID       (unchanged from master via identity or rigid part transform)
# 2 = MASTER_DISPLACED   (moved from master via move/shift/move_part/move_segment/flip_x)
# 3 = UNDERPAINT_REVEAL  (visible pixel from lower layer's underpaint_contract uncovered by upper layer motion)
# 4 = PATCH_PAINT        (newly painted color via at/set/fill)
# 5 = PATCH_RECOLOR      (in-place palette swap via replace)
# 6 = PATCH_COPY         (duplicated pixels via copy)
# 7 = RESTORE_FILL       (M1 flat restore from earlier frame/master)
# 8 = VFX_SMEAR          (explicitly tagged VFX/smear layer or region)
# 9 = UNKNOWN            (fallback only for un-traced direct full-grid frames; target = 0 on patched rigs)

@dataclass
class PixelLineageLayer:
    op_id_grid: np.ndarray       # (H, W) uint32 -> index into BuildOpTable
    lineage_class: np.ndarray    # (H, W) uint8  -> 0..9 above
    root_origin_xy: np.ndarray   # (H, W, 2) int16 -> canonical master (x0, y0) or (-1, -1) if newly painted
    root_origin_part: np.ndarray # (H, W) int16 -> master Frame-0 part index (or -1/-2)
    root_origin_layer: np.ndarray# (H, W) int16 -> master Frame-0 layer index (or -1)
    hop_count: np.ndarray        # (H, W) uint16 -> number of frame hops / ops since creation
```

**Distinguishing the Three Fundamental Provenance Concepts:**
1. **Pixel Ancestry (`root_origin_xy`, `root_origin_part`, `root_origin_layer`, `op_id_grid`):** Where did this pixel originally come from and what operation last mutated it?
2. **Semantic Ownership (`part_grid` / `layer_parts[L]`):** Which anatomical part currently owns this pixel?
3. **Render Visibility (`CompositeStack.top_layer_idx`, `next_below_layer_idx`):** Which layer is actually visible in the final flattened image, and what was hidden underneath?

*Example on confirmed `claw_reach_layered` bug `(45, 71)` at `f3`:*
- `ancestry`: `root_origin=(45,71)` (`master.pgrid`, `op_id=0`), `lineage_class=MASTER_RIGID`, neighbor `(44,71)` has `lineage_class=UNDERPAINT_REVEAL` (`source_file="underpaint/body.pgrid"`, `revealed_by_op=f3.patch:2 move_part right_forearm by -3,0`).
- `ownership`: `trunk` (`seg_trunk`).
- `visibility`: `top_layer=body` (`front_arms` moved away at `(44,71)`).
- **Result:** `pixelsmith trace` immediately diagnoses *why* `(45, 71)` became an orphan without guessing!

### 4.3 Compact Storage Formats (Avoiding Giant Per-Pixel JSON)

- **Compact Raster Sidecar (`trace/NAME_kk.ptrace.npz`):** Compressed NumPy archive (`np.savez_compressed`) storing the exact integer rasters (`op_id_grid`, `lineage_class`, `root_origin_xy`, `root_origin_part`, `root_origin_layer`, `top_layer_idx`, plus per-layer arrays in M2). For a 128×128 sprite with 5 layers, compressed `.ptrace.npz` is typically **< 25 KB** per frame (vs 15–30 MB for naive per-pixel JSON!).
- **Compact Operation Table (`trace/op_table.json`):** Closed schema `pixelsmith-trace-ops/1` storing the deduplicated list of `OperationRecord` objects, frame dependency DAG (`base` pointers), SHA-256 input hashes, and repair-history links (`parent_repair_id`).
- **Compact `.pgrid` Trace Support (`pixelsmith trace`):**
  - Coordinate query: `pixelsmith trace SPEC --frame f3 --at 45,71` → single compact LLM-friendly line (`f3 (45,71) c=1(#5d275d) vis=body owner=trunk class=MASTER_RIGID root=(45,71) op=master:0`).
  - Region query: `pixelsmith trace SPEC --frame f3 --region 42,68,6,6` → compact ASCII map of `op_id` / `lineage_class` with coordinate rulers (mirroring `Grid.region_text`!).
  - Optional `.pgrid` comment header metadata (`# trace-ref: trace/op_table.json#f3`) stays strictly comment-compatible with existing `Grid.from_text` ([grid.py:144](file:///D:/pixelsmith/src/pixelsmith/grid.py#L144) already ignores `#` comment lines in `.pgrid` headers!).

### 4.4 Section 6.1 — Two-Level Repair Scope & `FrameSpec.base` Dependency Protection

A bounded repair declares a `RepairScope` contract (`pixelsmith-repair-scope/1`):

```json
{
  "schema": "pixelsmith-repair-scope/1",
  "repair_id": "rep_20261208_001",
  "target_frames": ["f3"],
  "target_layers": ["body"],
  "target_parts": ["trunk"],
  "target_regions": [[42, 66, 6, 10]],
  "permitted_coupled_mask": null,
  "permitted_coupled_parts": [],
  "allow_underpaint_reveal": true,
  "reason": "Fix shoulder underpaint transition causing (45,71) orphan on f1..f5"
}
```

#### Level 1 Protection — Direct Edited `(frame, layer)` Invariants
For every edited `(frame F, layer L)` (or flat grid in non-M2 mode):
- Compute `AllowedMask(F, L) = TargetRegion(F, L) ∪ PermittedCoupledMask(F, L)`.
- **Hard Tier-2 FAIL (`repair-scope-violation`)** if **any** pixel `(x, y) ∉ AllowedMask(F, L)` on `(F, L)` changes in `layer_colors[L]`, `layer_parts[L]`, or `layer_segments[L]` relative to the pre-repair snapshot.
- **Underpaint-Reveal Semantics (Critical Rule):** If a valid edit moves or shrinks an upper layer `L_hi` inside `AllowedMask(F, L_hi)`, the **flattened composite** `grid.data[y, x]` at vacated pixels `(x, y)` MAY legitimately change to reveal pre-existing pixels from a lower layer `L_lo` (`layer_colors[L_lo]` itself remained **byte-identical**!). Therefore:
  - Scope invariance is enforced **per `(frame, layer)`**, NOT mechanically on flattened composite pixels when `allow_underpaint_reveal=true`.
  - Flattened composite differences outside `AllowedMask` are allowed **if and only if** `top_layer_idx` switched from an edited upper layer `L_hi` to an unchanged lower layer `L_lo` whose pixel matches its pre-repair `layer_colors[L_lo]` byte-for-byte (`lineage_class == UNDERPAINT_REVEAL`). Any other composite change outside `AllowedMask` is a hard `repair-scope-violation`!

#### Level 2 Protection — Downstream `FrameSpec.base` Dependency Chain Rebuild & Validation
Given `spec.json`'s actual `FrameSpec.base` DAG (which may be a chain `f0 → f1 → f2 → f3`, a partial tree, or a star `base: "f0"`—**never forcing all specs into a star graph**):
1. Build the directed dependency graph $G_{\text{base}}$ from `FrameSpec.base` (plus `master` root, and static `underpaint/*.pgrid` / `master.pgrid` edges).
2. Compute the transitive downstream closure `DependentFrames = Descendants(TargetFrames ∪ ModifiedStaticSources)`.
   - *Star-graph example (`base: "f0"`):* Editing `f3.patch` yields `DependentFrames = ∅`; only `f3` is rebuilt and verified.
   - *Chained example (`f0 → f1 → f2 → f3`):* Editing `f1.patch` automatically flags `DependentFrames = {f2, f3}`.
   - *Master/Underpaint edit (`underpaint/body.pgrid`):* `DependentFrames = all frames` (`f0..fN-1`).
3. **Mandatory Rebuild & Downstream Validation:**
   - Rebuild every frame in `TargetFrames ∪ DependentFrames`.
   - For each `F_dep ∈ DependentFrames`: verify (a) all non-coupled layers/parts outside the propagated `AllowedMask` (mapped through `F_dep`'s actual patch transforms) did not regress, (b) zero new Tier-1/Tier-2 defects or Tier-3 regressions were introduced on `F_dep`, and (c) emit a per-frame `dependency_impact_report` in `repair_report.json`.
   - If the repair was intended as isolated (`isolated_only: true`), warn/fail if `DependentFrames` is non-empty and recommend switching affected frames to `base: "f0"` only when semantically appropriate (never auto-rewriting `spec.json` silently).

---

## 5. Cross-References

- Quality standards, 4-tier validator table, and 30-task benchmark: [PIXELSMITH_QUALITY_STANDARDS_AND_BENCHMARK.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_QUALITY_STANDARDS_AND_BENCHMARK.md)
- Implementation sequencing for provenance, scope lock, and QA: [W3_PROVENANCE_AND_QA.md](file:///D:/pixelsmith/docs/plans/product-improvement/W3_PROVENANCE_AND_QA.md)
- Choreography integration & animation remediation: [W4_ANIMATION_AND_REPAIR.md](file:///D:/pixelsmith/docs/plans/product-improvement/W4_ANIMATION_AND_REPAIR.md)
- Risks & unresolved unavailability items: [PIXELSMITH_WAVE_RISK_REGISTER.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_WAVE_RISK_REGISTER.md)

