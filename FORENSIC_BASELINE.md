# PIXELSMITH — WAVE 0 FORENSIC BASELINE, EXECUTION MANIFEST & CAPABILITY AUDIT (REV 1.4.2)

**Document ID:** `PIXELSMITH-WAVE0-FORENSIC-BASELINE-REV142`  
**Authoritative Plan Path:** `docs/plans/PLAN-pixelsmith-visual-quality-motion-intelligence.md` (Revision `1.4.2`, synced from `c:\Users\VuQuang\Downloads\PIXELSMITH_MASTER_VISUAL_QUALITY_AND_MOTION_INTELLIGENCE_PLAN_REV1.4.2.md`, SHA-256 `1649b51f835ffabaff2b3e553b4d7050f138e9ea8025d162a44f2356b295c954`)  
**Execution Date:** `2026-12-11`  
**Scope Executed:** **Wave 0 only** — zero modifications to `src/pixelsmith/`, `tests/`, `examples/`, scene schemas, animation contracts, or the rendering pipeline (`git diff --stat` is empty).  
**Evidence Labels:** `[REPO-VERIFIED]`, `[TEST-VERIFIED]`, `[MEASURED-OUTPUT]`, `[OWNER-REPORTED]`, `[INFERENCE]`, `[PROPOSED]`, `[UNRECONCILED]`.

---

## 1. Repository State, Governance & Approval Status `[REPO-VERIFIED]`

### 1.1 Checkout & Environment Baseline

| Property | Measured Value |
|---|---|
| Repository Root | `d:\pixelsmith` |
| Git Branch | `main` (no feature branch created yet so pre-existing untracked work is undisturbed; feature branch `feat/vqmi-wave1` will be branched after owner authorization) |
| Git Commit SHA | `d512e689a96622a1764c2e4edafa6a5760dad307` (`d512e68` — `"added how it works"`) |
| Package Version | `pixelsmith 1.2.0` (`pyproject.toml:7`, `src/pixelsmith/__init__.py`, editable install) |
| Runtime Environment | Windows, Python `3.14.2`, Pillow `13.0.0`, NumPy `2.4.4`, pytest `9.2.0` |
| Local Aseprite CLI | `D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe` (verified 0px parity across all 7 blend modes and 16L/24F scenes) |
| Pre-Existing Untracked Work | `examples/morning_park_sunrise/` (owner's flagship development scene; preserved completely untouched) |
| Wave 0 Hygiene Action | Archived 102/102 SHA-256 inventory and removed redundant untracked `skills/pixelsmith/references/visual.zip` (4,271,117 B); `references/visual_raw/` (102 files) preserved intact. Skill ZIP shrunk from `4,301,512 B` to `53,412 B`. |
| Tracked Files Modified (`git diff --stat`) | **0 files** |

### 1.2 Governance & Authorization Check (Blocking Gate Before Wave 1)

| Governance Requirement | Status | Factual Evidence |
|---|---|---|
| Read `AGENTS.md`, `prompts/README.md`, `prompts/{context,1-plan,2-assess-plan,3-implement}.md`, `skills/pixelsmith/SKILL.md` | **PASS** | Read in full prior to any work. |
| Canonical plan present at `docs/plans/PLAN-pixelsmith-visual-quality-motion-intelligence.md` | **PASS** | Synced verbatim from Rev 1.4.2 + factual H.5.5 revalidation record. |
| Independent focused revalidation (`Pasted text(20261211-131508).txt` → `APPROVE (49/50)`) | **`OWNER-REPORTED` / FILE ABSENT** | Referenced `.txt` file was not found in `d:\pixelsmith\` or `c:\Users\VuQuang\Downloads\`. Recorded honestly in H.5.5 as `[OWNER-REPORTED]` (not a test result or source authorization). Note: `prompts/3-implement.md:6` also checks for `docs/plans/ASSESSMENT-<topic>.md`. |
| Literal owner approval token required by `AGENTS.md:9-10` & `prompts/3-implement.md:7` | **`OWNER REVIEW REQUIRED` (BLOCKING WAVE 1)** | `AGENTS.md` requires the literal human reply `APPROVED: docs/plans/PLAN-pixelsmith-visual-quality-motion-intelligence.md`. The directive instructed us to verify whether the literal authorization token is present rather than inferring it, and to stop before source changes if absent. |
| Wave 0 Canopy A/B/C Owner Gate (`OD-27`, §5.8, §12) | **`OWNER REVIEW REQUIRED` (BLOCKING WAVE 1)** | Randomized blind native-1× review pack (`Option X`, `Option Y`, `Option Z`) is ready at `out/wave0_canopy_abc/blind_review/index.html`; requires owner review and `PROVISIONAL OWNER SELECTION` (or 3+ independent raters) before Wave 1 starts. |

---

## 2. Classified Baseline Test Report `[TEST-VERIFIED]`

### 2.1 Focused & Full Test Suites

| Suite | Command | Result | Duration |
|---|---|---|---:|
| Motion Plan & Ops | `pytest tests/test_motion_plan.py tests/test_motion_ops.py tests/test_motion_wave2.py -q` | **23 passed, 0 failed** | 5.49 s |
| Choreography & Gate Q | `pytest tests/test_choreo.py tests/test_gate_q_animations.py -q` | **12 passed, 0 failed** | 11.11 s |
| Scene, Dither & Visual QA | `pytest tests/test_scene.py tests/test_dither.py tests/test_visual_qa_upgrade.py -q` | **26 passed, 0 failed** | 12.32 s |
| Review Pack, Package & Aseprite | `pytest tests/test_review_pack.py tests/test_output_package.py tests/test_aseprite_io.py -q` | **15 passed, 0 failed** | 36.28 s |
| Prompts & Release (post-Wave 0 files) | `pytest tests/test_prompts.py tests/test_release_packaging.py -q` | **62 passed, 0 failed** | 8.10 s |
| Optional Aseprite Sublayer (`PIXELSMITH_ASEPRITE_CLI` set) | `pytest tests/test_sublayer_details.py::test_optional_aseprite_cli_promoted_split_layers -q` | **1 passed, 0 failed** | 2.55 s |
| **Full Repository Suite** | `pytest -q` | **`504 passed, 3 skipped, 0 failed`** | **233.13 s** |

### 2.2 Classification of the 3 Skipped Tests (0 Failures, 0 Regressions)
1. `tests/test_export_m3.py:190` — `environment/tooling`: Windows non-elevated symlink privilege check.
2. `tests/test_export_m3.py:1019` — `environment/tooling`: POSIX-only `dir_fd`/`O_NOFOLLOW` kernel guard (`os.name != "posix"`).
3. `tests/test_sublayer_details.py:1402` — `environment/tooling`: optional Aseprite CLI env var guard; verified **PASS** (`2.55 s`) with `PIXELSMITH_ASEPRITE_CLI="D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe"`.

---

## 3. Complete Source Capability & Gap Matrix (Rev 1.4.2 §5.1) `[REPO-VERIFIED]`

Taxonomy: `IMPLEMENTED` | `IMPLEMENTED BUT INSUFFICIENT` | `MISSING` | `NOT VERIFIED`.

| Surface (LOC / Count) | Capability | Status | Line-Verified Findings & Gaps |
|---|---|---|---|
| `motion_plan.py` (751) | Closed `pixelsmith-motion-plan/1` schema & `MotionEvalContext` | `IMPLEMENTED` | Closed keys (`L72–212, L409–711`). `FIELD_KINDS` (`L49`): `wind`, `gravity`, `impulse`, `water_current`. `_FIELD_OPT` (`L83–98`) accepts `wavelength_px`, `speed_hz`, `cycles_per_loop`, `axis`, `strength`, `gust_amp`, `gust_freq_hz`, `phase_rad`. |
| `motion_plan.py` (751) | Shared scene/anim field validator + `direction_deg`, `origin_xy` | `MISSING` | `_validate_field` (`L369–406`) is private; `direction_deg` & `origin_xy` rejected by closed keys. |
| `motion_ops.py` (2,858) | RK4 cyclic/oneshot/pingpong spring solver & `quantize_hyst` | `IMPLEMENTED` | `solve_spring_cyclic_rk4` (`L236–318`) performs bounded convergence (`p_max=20`, `eps_conv=1e-3`, seam check, `spring-non-convergent`). `quantize_hyst` (`L63–67`) pure with explicit `q_prev`. **Latent bug (`L344–348`)**: `solve_spring_pingpong_rk4` drops `fields` & `frame_events` when `n < 3`. |
| `motion_ops.py` (2,858) | Spatial `(x, y)` field sampler | `MISSING` | `sample_continuous_field_accel` (`L70–104`) is scalar/time-only, ignores `wavelength_px`, `axis`, `period_idx`, and `kind=="impulse"` is a `pass` stub (`L101–103`). |
| `motion_ops.py` (2,858) | Runtime plan fields & provenance bake fidelity | `IMPLEMENTED BUT INSUFFICIENT` | `motion_layers`, `part_compliance`, `execution_profile`, `reference_guidance`, `squash_stretch.max_scale_delta` unused at runtime; `parent_op_ids` never populated; `bake_motion_to_patches` (`L2666–2858`) never emits `move_part`/`move_segment` and omits Frame-0 mutations when `rf.spec.grid` set. |
| `anim.py` (1,069) | Authoritative `resolve_frames()` / `resolve_frames_with_motion_context()` | `IMPLEMENTED` | Routes motion specs to `evaluate_motion_pipeline()` (`L375–415`). Minor gap (`L341–360`): flat mode leaves `spec.sprite_root=None`. |
| `animlint.py` (570) | Flat/M1/M2 animation linter | `IMPLEMENTED BUT INSUFFICIENT` | `_flicker_pixels` (`L207–222`) only flags 8-neighbor-isolated 1px interior (`1..n-2`) binary flips; `load_png_frames` (`L508`) binarizes alpha `>=128`; `AnimSpec` only (no `pixelsmith-scene/1`). |
| `choreo.py` (677) | Native Choreography V1 (`pixelsmith-choreography/1`) | `IMPLEMENTED` | Exact **13** `V1_PHASES` (`L38–54`): 5 action + 8 cyclic. Recursively forbids `impact` (`L154–167`). 7 QA checks (`L397–613`). `vfx_layers` (`L90`) unused; `choreo_beat_id` absent from `OperationRecord`. |
| `anatomy.py` (3,683) | M1 semantic anatomy, locks, geometry & cavity checks | `IMPLEMENTED` | Closed `pixelsmith-anatomy/1` + `pixelsmith-rig-lock/1`, 62-part cap, rigid-transform `new-part-hole` (`L3342`). Uses module `DEFAULT_HOLE_*` constants instead of `anatomy_params_frozen.json`. |
| `layers.py` (3,707) | M2 multi-layer ownership, underpaint contracts, isolated replay | `IMPLEMENTED` | Closed `pixelsmith-layers/1`, strict `.mask`/`.segments`, `verify_isolated_layer_replay` (`L3420–3508`), 5-panel preview. Normal-only opacity 255 (`L436–437`). |
| `scene.py` (3,602) | Declarative `pixelsmith-scene/1`, sub-layer `details[]`, 11 operators | `IMPLEMENTED BUT INSUFFICIENT` | Zero coupling to `motion_plan.py`/`motion_ops.py`/`visual_plan.py`/`provenance.py`/`repair.py`. Pure NumPy inverse nearest-neighbor rotation (`_rasterize_rigid_2d`, `L386–442`). Rounding divergence in `wave_sway` (`L1729/1748` vs `L1765/1778`). **Confirmed watchout (`L1878–1893, L2726`)**: `nd.raw_rest_frames[0]` already bakes standalone `detail.offset`! Operator/dither/shaft/mask dicts are not closed-key checked. |
| `scene.py` (3,602) | Scene spatial fields, cycle-checked DAG, occlusion, dynamic shadows, reflections, coverage contracts | `MISSING` | `render_scene_layers()` (`L2579`) strictly iterates ascending `z`. No `fields`/`field_id`, no `source_layers`/`occlude_by_layers`, no shadow projection, no reflections, no `wave_ripple`/`micro_motion`, no coverage-contract schema. |
| `dither.py` (239) | Layer-anchored Bayer dithering & ambient ops | `IMPLEMENTED BUT INSUFFICIENT` | Only boolean `anchor_uv` (`True` object rest-pose / `False` screen); no `anchor_space` (`object|plane|screen`) and no aliasing/seam guard when `wrap_drift` stride aliases Bayer period. |
| `compositor.py` (231) | Shared Aseprite 1.3.x 8-bit integer blend engine (7 modes) | `IMPLEMENTED` | Exact 0px parity vs real Aseprite CLI across all 7 blend modes; `_mul_un8` (`L62–65`) verified 256×256 exact. Keep generic. |
| `masks.py` (450) | 9 deterministic uint8 mask primitives | `IMPLEMENTED` | `rect`, `ellipse`, `polygon`, `linear_gradient`, `radial_gradient`, `shaft`, `png`, `pgrid`, `composite`. Layer-local only; no cross-layer source/occlusion mask. |
| `visual_plan.py` (1,404) | 9-domain closed `pixelsmith-visual-plan/1` + lighting & `detail_hierarchy` | `IMPLEMENTED BUT INSUFFICIENT` | No `motion_hierarchy` contract (`intent.focal_hierarchy` is an unchecked string list unused by `qa.py`). `scene_coherence`, `cast_shadows`, `contact_shadows`, `atmospheric_perspective`, `ambient` ignored by `scene.py`/`qa.py`. |
| `qa.py` (6,068) & `qa_evidence.py` (608) | 4-tier QA (QA-1..QA-7) & visual evidence crop exporter | `IMPLEMENTED BUT INSUFFICIENT` | `evaluate_scene_qa()` (`L5601–6037`) lacks Motion Coverage Integrity, Temporal Pixel Churn, visible-state A-B-A flicker, step-velocity spikes, composite palette-drift check, `oversized-continuous-patch`, and scene `acceptance.json`. **Bugs**: `dither-shimmer` (`L5735`) skips `N-1->0` seam; `loop-seam` (`L5658`) ignores `pingpong`; omits `INDETERMINATE` when `visual_plan=None`; `qa_evidence.py:215–220` has identical `on_checker` branches. |
| `review_pack.py` (527) | Interactive HTML Look-Round Review Pack & `acceptance.json` | `IMPLEMENTED BUT INSUFFICIENT` | `AnimSpec` only (via `choreo review-pack`); missing `pixelsmith-scene/1`, A-B-A heatmaps, coverage overlays, churn summaries, and scene acceptance. |
| `output_package.py` (964) | OD-F Form A/B/C packager & 9-point verifier | `IMPLEMENTED BUT INSUFFICIENT` | 9/9 checks pass + real Aseprite CLI 0px parity. **Confirmed (`L274, L548, L830–955`)**: `separability: "baked_stage"` is 100% metadata-only. Check 2 skips if Check 1 fails (`L844`); Check 4 ignores GIF/APNG durations; Check 7 never checks APNG; GIF banker's rounds `125ms -> 120ms` (-4% drift) & `FASTOCTREE` alters `12.62%` px/frame (`max_diff=15`). |
| `aseprite_io.py` (1,393) | Native indexed256 & 32-bit RGBA `.aseprite` IO | `IMPLEMENTED` | Verified 0px parity vs real Aseprite CLI. Minor caveats: `LAYER_FLAG_BACKGROUND` (`L766`), cel `z_index` (`L672`), `0x0011` old palette chunk. |
| `provenance.py` (982) & `repair.py` (591) | `LINEAGE_LOCAL_DEFORM` & temporal DAG scope lock | `IMPLEMENTED BUT INSUFFICIENT` | Works for `AnimSpec`; **zero integration with `scene.py`**. Bug (`cli.py:580–582`): `cmd_anim_build --repair-scope` omits `op_table`. |
| `brief.py` (381), `retime.py` (111), `templates.py` (505) | Brief dialog, retiming, scaffolding | `IMPLEMENTED BUT INSUFFICIENT` | `brief.py:96,170` rejects `inbetweens=0` contradicting `brief.md:24`; `retime.py` & `templates.py` are `AnimSpec`-only; `init_motion_plan_for_spec` never scaffolds `motion_field`/`wave_ripple`/`micro_motion`. |
| `evals/` (1,218 files) | `benchmark_v3`, `corpus`, `mds_benchmarks`, `mutants_v3`, `blind_pack.py` | `IMPLEMENTED BUT INSUFFICIENT` | `pilot_12` (19 files) and `anatomy_held_out` (51 files) are SHA-256 frozen; `evals/README.md` has 0 human results; `blind_pack.py` is `AnimSpec`-only (no `scene.json` support). |
| `skills/pixelsmith/references/` (15 files, 912L) | Agent workflow docs | `IMPLEMENTED BUT INSUFFICIENT` | `scene-animation.md:15` overclaims `"moving layers never shimmer"`; `motion-operators.md:20` omits scalar-only `motion_field` limit; `unity-export.md` omits `OD-F` & native `.aseprite`; `visual-index.md` is empty (`IMAGE_CURATION_PENDING`, valid). |

---

## 4. Frozen Morning Park Baseline, OD-F Verification & Gate Q Status `[MEASURED-OUTPUT]`

### 4.1 Frozen Baseline Hashes & Determinism (`out/morning_park_baseline/`)
Rebuilt via `pixelsmith scene build examples/morning_park_sunrise/scene.json -o out/morning_park_baseline --visual-plan examples/morning_park_sunrise/visual_plan.json --apng --sheet --qa --aseprite-cli "D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe"`:
- **`pixelsmith plan check --strict`:** `OK` (`EXIT=0`)
- **`pixelsmith scene check`:** `T1=PASS(0) T2=PASS(0) T3=WARNING(219) T4=PENDING_HUMAN_REVIEW` (`EXIT=0`) — **219/219** warnings are `QA-6 composite-boundary-artifact`; **0** warnings fired for flicker, palette explosion, mist seam jump, occlusion, static shadows, or 4.41 MB patch bloat!
- **`pixelsmith package verify --aseprite-cli`:** **`PASS (9/9 checks, animated, rgba, 16L/24F)`** on BOTH `out/morning_park_baseline` AND archived `examples/morning_park_sunrise/out`!
- **Byte-Exact Determinism:** All 24/24 `composite_frames/*.png`, `morning_park_sunrise.png` (`83c32e7d...`), `.gif` (`4fdc32f8...`), `.apng` (`d6d6b804...`), `.aseprite` (`dfc50513...`), and `manifest.json` (`0f17c667...`) are **100% SHA-256 identical** to archived `examples/morning_park_sunrise/out/`.
- **Container Fidelity:** Authoritative `composite_frames/`, `.apng`, and `.aseprite` preserve exact `125 ms` × 24F (`3,000 ms`, `8.000 FPS`, `0px` diff). Both 1× and 2× `.gif` files suffer banker's centisecond rounding (`120 ms` × 24F = `2,880 ms`, `8.333 FPS`, `-4.0%` speedup) and `FASTOCTREE` quantization (`max_diff=15`, `29,067` px/frame = `12.62%` canvas altered).

### 4.2 Gate Q Acceptance Status `[TEST-VERIFIED]`

| Case (Verified Path) | `choreo check` | Live `pixelsmith qa` | `verify-acceptance` |
|---|---|---|---|
| `examples/tree_enemy_remediated/anims/claw_strike_vslice` | `T2=PASS T3=PASS` (`iou=0.9017`, `body=1.0`) | `T1=PASS T2=INDETERMINATE(0) T3=WARNING(6)` | `PENDING_HUMAN_REVIEW` (`0/1`) |
| `examples/player_rigged/anims/sword_slash` | `T2=PASS T3=PASS` (`iou=0.6979`, `body=1.0`) | `T1=PASS T2=PASS T3=WARNING(11)` (+2 `pixel-conservation-anomaly` vs 9 archived) | `PENDING_HUMAN_REVIEW` (`0/1`) |
| `examples/player_rigged/anims/idle_breathe` | `T2=PASS T3=PASS` (`iou=0.9297`, `body=1.0`) | `T1=PASS T2=PASS T3=WARNING(6)` | `PENDING_HUMAN_REVIEW` (`0/1`) |

**Gate Q Verdict:** All 3 build & pass `test_gate_q_animations.py` (`12/12`), but signed human acceptance is **`0/3`**.

---

## 5. Rev 1.4.2 Metric Discrepancy Reconciliation Report (§1.6, §5.4, H.4, H.5) `[MEASURED-OUTPUT]`

Reproduced deterministically via `scripts/reconcile_wave0_metrics.py` (`wave0-reconcile/1.4.2`) → archived in [rev142_metric_reconciliation.json](file:///d:/pixelsmith/docs/plans/wave0/rev142_metric_reconciliation.json) and [morning_park_baseline_forensics.json](file:///d:/pixelsmith/docs/plans/wave0/morning_park_baseline_forensics.json). Exact `_mul_un8` 256×256 parity with `compositor.py:62–65`: **`True`**.

### 5.1 Reconciled & Unreconciled Discrepancies

| Metric | Prior Reported Value(s) | Our Independent Reproduction | Exact Scope / Formula / Artifact | Status |
|---|---|---|---|---|
| Scene operators | `44` vs `46` | **`44` detail-level + `2` layer-level = `46` total** (`44` carry `phase_rad`, **`39` distinct**) | Direct parse of `examples/morning_park_sunrise/scene.json` (`69bedbf7...`) | **RECONCILED (EXACT)** |
| First-frame RGB colors | `254` vs `272` vs `163` | **Composite PNG f0 = `272`** (per-frame `262..292`, 24F union = **`1,510`**); **1× GIF f0 = `163`**; **2× preview GIF f0 = `254`** | Distinct artifacts/encoding stages (lossless PNG vs quantized GIFs) | **RECONCILED (EXACT)** |
| Legacy raw RGBA churn ratio (24 cyclic steps / ever-opaque union) | Clouds `19.0%`, canopy `7.9%`, rays `10.5%`, puddles `25.2%`, building `1.4%` | Clouds **`18.96%`** (`22.58%` vis pair-union), canopy **`7.87%`** (`8.32%`), rays **`10.53%`** (`15.58%`), puddles **`25.16%`** (`62.59%`), building **`1.36%`** (`1.37%`) | Named legacy raw RGBA denominator vs canonical visible premultiplied pair-union denominator | **RECONCILED (EXACT) + DENOMINATOR CONTRAST PROVED** |
| Alpha-zero non-zero RGB samples (RC-02) | `5,420,647` pixel-frame samples | **`5,420,647`** on `03_morning_city_mist` + **`1,972`** on `15_sunlit_dew_motes` = **`5,422,619`** total across 16L×24F | `(alpha == 0) & (max(R,G,B) > 0)` summed over `(24, 360, 640)` without mutating buffers | **RECONCILED (EXACT) + 1,972 ADDITIONAL SAMPLES FOUND** |
| `15_sunlit_dew_motes` raw vs visible A-B-A (RC-02) | `1,998` raw vs `876` visible event occurrences | **`1,998`** raw RGBA occurrences vs **`876`** visible premultiplied occurrences (**`684`** unique spatial coords) | Proves **56.2%** (`1,122/1,998`) of raw dew-mote A-B-A events were invisible hidden RGB under `alpha==0` | **RECONCILED (EXACT)** |
| `03_morning_city_mist` A-B-A & seam | `39,783` toggles; `qa.py` `dither_shimmer: 0.0` | **`39,783`** raw / **`39,759`** visible occurrences (**`4,277`** unique coords); **`1,477`-px interior loop-seam jump** on `23->0` | Nyquist aliasing of `4×4` Bayer at `+2 px/frame` (`dx=48/24`); `48` does not close 640px fog harmonics (`qa.py:5735` misses `23->0`) | **RECONCILED + NEW ROOT CAUSE** |
| Cloud step-change ratio | `4.9×` (quoted as `max/median` in §10.4) | **`4.90×` is `max / min` (`7330 / 1497`)**; **`max / median` is `1.30×` (`7330 / 5659`)** | Cyclic RGBA step series on `01_sun_and_clouds` (`2.71 MB` / `179,646` patch lines) | **DISCREPANCY CORRECTED** |
| Composite & leaf A-B-A + canopy/shadow + focal ratio | `22,709` comp; `6,149` leaves; `24,263` canopy / `0` shadow | Comp **`22,709`** (`14,292` uniq, `1,570` ≥3); leaves **`6,149`** (`3,392` uniq); canopy **`24,263`** / ground **`0`**; non-cat:cat **`893.09×`** (layers) / **`322.81×`** (comp) | Exact cyclic visible-state & layer-energy measurements | **RECONCILED (EXACT)** |
| Canopy fixed-coord eroded coverage candidates (f1..23) | `5×5 Cheb r=2`: `3/72.8/154`; `Eucl r≤2`: `4/96.0/207`; `3×3 Cheb r=1`: `6/175.9/340` | `5×5 Cheb r=2`: **`[3, 72.8, 154]`**; `Eucl r≤2`: **`[4, 96.0, 207]`**; `3×3 Cheb r=1`: **`[6, 175.9, 340]`** | Fixed Frame-0 screen-space mask — **descriptive candidate only, NOT motion-aware tearing proof** | **RECONCILED (EXACT)** |
| Canopy sealed 1–8px pinholes | `159–220 (mean 192.8)` px; `47–61 (53.1)` clusters | `qa._find_sealed_alpha_holes_8conn`: **`[153, 175.7, 207]` px** (`[44, 49.7, 59]` clusters); 4-conn cavities: **`[241, 296.8, 330]` px** | Topology detector distinct from coverage oracle; exact `qa.py` helper gives `175.7` mean | **DIFFERENT CONNECTIVITY / RECORDED** |
| Legacy `72 / 107 / 169` & `122–282` canopy hole counts | Prior unscripted summaries | Not matched by any named erosion kernel or pinhole detector | No source script/mask supplied | **`[UNRECONCILED]`** |

---

## 6. Motion Coverage Integrity & Temporal Churn/A-B-A Fixture Packs `[TEST-VERIFIED]`

### 6.1 Motion Coverage Integrity Fixtures `(a)..(k)` — **`11/11 PASSED`**
Script: [wave0_coverage_fixtures.py](file:///d:/pixelsmith/scripts/wave0_coverage_fixtures.py) → [wave0_coverage_fixtures.json](file:///d:/pixelsmith/docs/plans/wave0/wave0_coverage_fixtures.json) + visual overlays `out/wave0_forensics/coverage_fixtures/fixture_{h,i}_*_4x.png`.

| Fixture | Verified Behavior | Key Measured Output | Status |
|---|---|---|:---:|
| `(a)` Rigid translation `(+6, +2)` | Fixed-coord Frame-0 mask falsely reports tearing (`156 px`); validated bulk-transported expected mask reports `0` | `fixed_coord_fp=156`, `unintended_exposure=0` | **PASS** |
| `(b)` Injected `3×3` hole after independent oracle | Caught with exact coordinates and Tier 2 failure | `unintended_exposure=9`, `TIER2_FAIL` | **PASS** |
| `(c)` Intentional `6×6` negative space | Excluded from canonical protected mask → zero false positives | `unintended_exposure=0`, `PASS` | **PASS** |
| `(d)` Explicitly linked underpainting (`canopy_underpaint`) | Layer loss remains visible (`9 px`); composite classified backed (`0` unintended exposure) | `layer_missing=9`, `backed=9`, `PASS_BACKED` | **PASS** |
| `(e)` Unrelated opaque `sky_gradient` backdrop | Rejected as valid backing even though final composite alpha = 255 everywhere | `unintended_exposure=9`, `unrelated_backdrop_overlap=9`, `TIER2_FAIL` | **PASS** |
| `(f)` Protected subregion inside `allow_holes: true` layer | Protected subregion fails (`4 px`, `TIER2_FAIL`); undeclared gap outside subregion passes | `protected=TIER2_FAIL(4)`, `unprotected=PASS_UNPROTECTED_ALLOWED(4)` | **PASS** |
| `(g)` Unsupported/ambiguous deformation mapping | Returns `INDETERMINATE`, never false pass or Tier 2 fail | `status=INDETERMINATE` | **PASS** |
| `(h)` Multi-part assembly (bulk `+2`, child diff `-3/+3` tear) | Naive child-warped oracle misses tear (`0 px`); united-assembly bulk oracle catches real vertical seam! | `naive_child_missing=0`, `bulk_oracle=TIER2_FAIL(>0)` | **PASS** |
| `(i)` Single-part non-rigid `round(5·sin(2πy/4))` (RC-01) | Pointwise renderer-identical warp returns `0` (`SELF_REFERENTIAL`, forbidden for Tier 2); independent bulk oracle catches lost continuity (`max_adj=5`, `span=10`) | `self_ref_missing=0` (tagged `SELF_REFERENTIAL`), `bulk_missing>0` | **PASS** |
| `(j)` Morphological-closing negative controls (RC-01) | `j1` erases intentional 2px slit; `j2` falsely bridges 2 separate objects (`2->1` cc); `j3` misses wide 6px tear (`<72 px`) | Proves closing is **experimental/diagnostic only** | **PASS** |
| `(k)` Contour-reserve vacuous mask (RC-01) | 4px stem (`retained=0`) & 5px strip (`ratio=0.167 < 0.25`) return `INDETERMINATE`, never silently pass | `status=INDETERMINATE` for both | **PASS** |

### 6.2 Temporal Pixel Churn & Unified Visible-State A-B-A Fixtures `(T1)..(T9)` — **`9/9 PASSED`**
Script: [wave0_temporal_fixtures.py](file:///d:/pixelsmith/scripts/wave0_temporal_fixtures.py) → [wave0_temporal_fixtures.json](file:///d:/pixelsmith/docs/plans/wave0/wave0_temporal_fixtures.json).
All 9 required controls pass with verified zero source-buffer mutation and exact `_mul_un8` premultiplied visible-state parity: `T1` alpha-0 hidden RGB (`0` visible churn/A-B-A vs `64 px` / `384` raw), `T2` partial alpha premultiplied tracking, `T3` cel opacity separation (`0` pixel churn, `6` cel-op steps, `64 px` composite churn), `T4` static zero control, `T5` exact rigid translation (`0.0` MC residual & `0` object-space A-B-A), `T6` visible recolor & occurrences (`24`) vs unique coords (`4`), `T7` patch without transform (`MC=INDETERMINATE`), `T8` intentional sparkle (`report_only=True`), `T9` explicit loop-seam inclusion contrast.

---

## 7. Wave 0 No-Source-Change Canopy A/B/C Experiment Pack (Blind Review Ready) `[MEASURED-OUTPUT]`

Script: [wave0_canopy_abc_experiment.py](file:///d:/pixelsmith/scripts/wave0_canopy_abc_experiment.py) (`engine_code_modified=False`; constants held identical: `640×360`, 24F @ `125 ms` = `3,000 ms`, `8.0 FPS`, `loop=true`, 48-color palette, identical non-canopy layers). All 3 packages pass **`pixelsmith package verify --aseprite-cli` (`9/9` + 0px Aseprite parity)**.

- **Blind Native-1× Interactive HTML Review Pack:** [index.html](file:///d:/pixelsmith/out/wave0_canopy_abc/blind_review/index.html) (`Option X`, `Option Y`, `Option Z` randomized with seed `20261211`; live frame-synced switching at Native 1×, 2× full, and 3× canopy crop)
- **Visual Plates (inspected directly):** `out/wave0_canopy_abc/plates/blind_canopy_{1x_f06,3x_seam_f06,motion_heatmap}.png`
- **Sealed Unblinding Key (do not open before blind rating):** [blind_key.json](file:///d:/pixelsmith/out/wave0_canopy_abc/blind_key.json)
- **Quantitative Comparison Archive:** [canopy_abc_metrics.json](file:///d:/pixelsmith/docs/plans/wave0/canopy_abc_metrics.json)

### Blind Structural Findings (Preserving Blinding of `Option X / Y / Z`)

- **Native-1× & 3× Seam-Zone Direct Visual Observations:**
  - **`Option Y`:** Exhibits a **pronounced jagged blue/pink sky crack ripping directly through the solid upper-right green canopy interior** on Frame 6 (classic inter-clump structural tearing into bright backdrop!), along with high-frequency multi-clump shearing and magenta A-B-A hotspots.
  - **`Option X`:** Eliminates the sky crack completely (`0` unintended interior exposure) while preserving soft, cohesive low-frequency canopy bough motion across the crown; interior micro-gaps resolve cleanly into deep rain-soaked pine shade with no bright underpaint halo/ghosting observed on Frame 6.
  - **`Option Z`:** Eliminates the sky crack completely (`0` unintended interior exposure) with a completely stationary inner canopy core and animated outer/overhanging sprigs; zero core motion or core ghosting, though inner crown reads rigidly static compared to moving sprigs.
- **Unblinded Architecture Summary (exact metrics in `canopy_abc_metrics.json`):**
  - Baseline independent clumps (`A`): bulk `r=3` exposure **`[63, 95.1, 158]` px**, canopy pinholes `[153, 175.7, 207]`, canopy-crop composite A-B-A **`9,497`**.
  - Stable core + moving sprigs (`B`): bulk `r=3` exposure **`[0, 0, 0]` px**, pinholes `[149, 149, 149]`, canopy-crop composite A-B-A **`4,765`** (`-49.8%`).
  - Topology-aware long-wavelength branches + shadowed underpaint (`C`): bulk `r=3` exposure **`[0, 0, 0]` px**, pinholes `[120, 139.6, 152]`, canopy-crop composite A-B-A **`4,802`** (`-49.4%`), canopy A-B-A reduced **`-77.7%`** (`1,819 -> 405`).
- **Governance Rule (OD-27 / RC-03):** All 3 variants remain preserved on disk. Owner native-1× review of `out/wave0_canopy_abc/blind_review/index.html` may establish a **`PROVISIONAL OWNER SELECTION`** strictly to guide a bounded Wave 1 prototype (final default / benchmark claims still require ≥3 independent raters + owner review after Wave 1 shared-field integration).

---

## 8. Execution Manifest, File Ownership & Risk Register (Waves 1–3)

### 8.1 Single-Writer File Ownership Manifest (§3.1 & §4)

| Logical Workstream | Exclusive File Ownership (No Concurrent Dual-Writers) | Wave Active |
|---|---|---|
| **Lead Agent (Integrator)** | `FORENSIC_BASELINE.md`, `docs/plans/PLAN-pixelsmith-visual-quality-motion-intelligence.md`, `docs/plans/PROGRESS-*.md`, `docs/plans/REPORT-*.md`, `src/pixelsmith/cli.py` integration, cross-module conflict resolution & wave gate sign-off | Waves 0–3 |
| **Agent A (Forensics & Baseline)** | `scripts/forensic_scene_audit.py`, `scripts/reconcile_wave0_metrics.py`, `scripts/wave0_*.py`, `docs/plans/wave0/*.json`, `out/wave0_*` | Wave 0 (Complete) |
| **Agent B (Motion & Spatial Fields)** | `src/pixelsmith/motion_plan.py`, `src/pixelsmith/motion_ops.py`, spatial-field adapter & quantization sections of `src/pixelsmith/scene.py`, `src/pixelsmith/dither.py`, `tests/test_motion_*.py`, `tests/test_dither.py`, `tests/test_scene_spatial_fields.py` | Wave 1 |
| **Agent C (Coverage & Temporal QA)** | `src/pixelsmith/qa.py`, `src/pixelsmith/qa_evidence.py`, `tests/test_scene_coverage_qa.py`, `tests/test_scene_temporal_qa.py`, `tests/test_visual_qa_upgrade.py` | Waves 1 & 3 |
| **Agent D (Scene Lighting, DAG & OD-F Palette)** | Dependency DAG + occlusion/shadow/reflection buffers in `src/pixelsmith/scene.py` (sequential AFTER Agent B finishes Wave 1!), `src/pixelsmith/masks.py`, `src/pixelsmith/output_package.py` (only if OD-F palette contract needs additive tests/validation), `tests/test_scene_lighting_dag.py`, `tests/test_output_package.py` | Wave 2 |
| **Agent E (Review Pack, Skills & Benchmark)** | `src/pixelsmith/review_pack.py`, `src/pixelsmith/visual_plan.py` (`motion_hierarchy`), `skills/pixelsmith/SKILL.md`, `skills/pixelsmith/references/{scene-animation,motion-operators,pixel-art-failure-modes}.md`, `tests/test_review_pack.py`, `tests/test_prompts.py`, held-out benchmark runs | Wave 3 |

### 8.2 Active Risk Register

| Risk ID | Risk | Severity | Wave Mitigation |
|---|---|---|---|
| **RISK-01** | `scene.py` merge/ownership conflict across Wave 1 (Agent B) and Wave 2 (Agent D) | High | Strictly sequential Wave 1 → Wave 2 gating; only one agent edits `scene.py` at a time. |
| **RISK-02** | Double-applying standalone `detail.offset` when computing Frame-0 centroids (`scene.py:1878,2726`) | High | Dedicated positive test with nonzero `layer.offset` + nonzero `detail.offset` comparing against exact canvas centroid. |
| **RISK-03** | False tearing alerts or monotone-warp tautologies in Motion Coverage Integrity (`RC-01`) | High | Enforce Wave 0's 11-fixture oracle rules (`SELF_REFERENTIAL` forbidden for Tier 2; `INDETERMINATE` on vacuous/unsupported masks; bulk assembly oracle only). |
| **RISK-04** | OD-F Form A/B/C parity breakage from palette snap or unbacked `baked_stage` (`C-03`) | High | Test Option A (opaque Bayer/ramp cels) vs Option C (RGBA) with `pixelsmith package verify --aseprite-cli` on every experiment; never snap Form A alone. |
| **RISK-05** | `morning_park_sunrise` overfitting / benchmark leakage (`OD-10`) | High | Keep `morning_park_sunrise` strictly as dev/validation; evaluate Wave 3 on untouched frozen held-out tasks (`evals/benchmark_v3`, separate scenes). |
| **RISK-06** | Missing independent human raters for Canopy A/B/C & Wave 3 competitive claims (`OD-27`) | Medium | Label owner-only selection `PROVISIONAL OWNER SELECTION` strictly for Wave 1 prototype; prohibit external/default claims until ≥3 independent raters complete blind scoring. |

---

## 9. Concrete Wave 1 Implementation Task Breakdown (Pending Owner Gate) `[PROPOSED]`

**Preconditions before Task W1-1 begins:**
1. Owner replies with literal `APPROVED: docs/plans/PLAN-pixelsmith-visual-quality-motion-intelligence.md` (per `AGENTS.md`).
2. Owner reviews `out/wave0_canopy_abc/blind_review/index.html` and records blind native-1× selection (`Option X`, `Option Y`, `Option Z`, or redesign) as `PROVISIONAL OWNER SELECTION` (OD-27).
3. Create feature branch `feat/vqmi-wave1` and `docs/plans/PROGRESS-pixelsmith-visual-quality-motion-intelligence.md`.

| Task | Owner | Exact Files & Functions | Key Positive/Negative Tests & Exit Check |
|---|---|---|---|
| **W1-1** | Agent B | `motion_plan.py`: promote `_validate_field` (`L369`) to public `validate_field_definition` / `validate_fields_list`; add optional `direction_deg`, `origin_xy` to `_FIELD_OPT` (`L83–98`). | Existing plans load unchanged; duplicate IDs, bad `origin_xy`, `wavelength_px<=0`, unknown keys fail closed (`test_motion_plan.py`). |
| **W1-2** | Agent B | `motion_ops.py`: add `sample_field_at(fields, t, *, x, y, t_loop=None, axis=None)` with travelling-wave phase $\phi(x,y,t)$; preserve legacy `sample_continuous_field_accel` (`L70–104`) bit-exact; fix `solve_spring_pingpong_rk4` (`L344–348`) `n<3` drop. | 3 spatially separated points peak at exact $\Delta x / \lambda$ phase offsets; `t=t_loop` closes to `1e-12`; all existing `mds_benchmarks` 0px diff (`test_motion_ops.py`). |
| **W1-3** | Agent B | `scene.py`: add top-level `fields[]` (using `motion_plan.validate_fields_list`); wire `field_id`, `field_gain`, `response_mode` (`direct|spring`), `sampling_mode` (`entity_centroid|local_scanline`) on `wave_sway`, `oscillate`, `pivot_rotate`; Frame-0 scene anchor (NEVER double-add `detail.offset`!); reuse `motion_ops.solve_spring_cyclic_rk4()` (`L236–318`) for cyclic spring closure `q(T)==q(0)` & independent-frame equivalence. | 3 foliage clusters peak in wind direction; 3 compliance profiles give distinct correlated motion; nonzero `layer.offset` + `detail.offset` exact; `q(T)==q(0)` & single-frame parity; **frozen Morning Park legacy build SHA-256 unchanged** (`test_scene_spatial_fields.py`). |
| **W1-4** | Agent B | `dither.py` + `scene.py`: add explicit `anchor_space` (`object|plane|screen`) alongside backward-compatible `anchor_uv`; resolve `morning_city_mist` Nyquist `+2 px/frame` aliasing and `dx=48` vs 640px fog loop-seam jump (Experiment E-04). | Legacy scenes bit-exact; conflicting `anchor_uv`/`anchor_space` rejected; loop-closed fog `wrap_drift` yields 0 interior seam jump on `N-1->0` (`test_dither.py`, `test_scene.py`). |
| **W1-5** | Agent B | Controlled Experiment E-05 (`scripts/exp_w1_rotation_compare.py`): benchmark inverse nearest-neighbor vs 3-shear vs RotSprite-style EPX/Scale2x-3× + angle hysteresis on thin branch & Morning Park leaf sprigs. Opt-in `rotation_filter` only if native-1× wins. | Exact `0/90/180/270°` cardinal identity; 0 off-palette colors; native-1× & 6× blind plates recorded before changing any default. |
| **W1-6** | Agent C | `qa.py` + `scene.py`: implement opt-in **Motion Coverage Integrity** (OD-17, OD-21, OD-22, OD-25) enforcing all 11 Wave 0 fixture rules (`(a)..(k)`); fix `dither-shimmer` (`qa.py:5735`) to check `N-1->0` wrap seam. | All 11 fixtures `(a)..(k)` encoded as automated pytest tests (`test_scene_coverage_qa.py`); legacy scenes without coverage contract unchanged. |
| **W1-7** | Agent C | `qa.py`: implement unified **Temporal Pixel Churn & Visible-State A-B-A** reporting (OD-18, OD-23, OD-26) reusing `compositor._mul_un8` (no buffer mutation, report-only until Wave 3 calibration, `INDETERMINATE` when correspondence unavailable). | All 9 temporal controls `(T1)..(T9)` encoded as automated pytest tests (`test_scene_temporal_qa.py`); exact parity with Wave 0 reconciliation JSON. |
| **W1-8** | Lead + B/C | Build Wave 1 vertical slice (3-cluster oak wind experiment E-01/E-02/E-03 + Morning Park canopy/leaves/mist slice using owner's provisionally selected canopy structure); verify 9/9 OD-F + real Aseprite CLI 0px parity; inspect native-1× & 6× playback vs frozen baseline; gate Wave 2 on owner review. | Full `pytest -q` green + 0px legacy regression + native-1× visual improvement over frozen baseline + Wave 1 gate report. |
