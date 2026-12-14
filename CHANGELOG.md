# Changelog

## 1.4.0

Diagnostic character kinematics, key-pose acceptance scope separation, motion QA parity fixes, and native-1x 9-axis blind human evaluation tooling.

- **Diagnostic Two-Bone Kinematics & Contact Analysis (`kinematics.py`)**: Added opt-in diagnostic-only analytical 2-bone solver (no silent clamping, explicit singular/unreachable/degenerate handling, requested vs. effective override residuals), source-bound landmark registration & staleness validation, three-space (`ground`/`root`/`canvas`) half-open `[start_frame, end_frame)` foot-plant checks, and temporal contact-interval checks; registered `pixelsmith.kinematics` in `scripts/build_release.py`.
- **Key-Pose Acceptance Gate & Separate Diagnostic Review Overlay (`review_pack.py`, `anim.py`, `cli.py`)**: Added `KEYS_ONLY_EVALUATION_SCOPE = "keys_only_gate"` with `expected_scope` enforcement in `verify_acceptance()` (`acceptance-scope-mismatch`, `is_complete_animation_acceptance`), `pixelsmith choreo review-pack --keys-only`, `pixelsmith choreo verify-acceptance --expected-scope`, and separate `*_kinematic_diag.png` review-pack overlays leaving production frame pixels unchanged.
- **Motion QA Parity Fix (`cli.py`)**: Wired `grip_contracts` from `choreo["motion_contract"]["grip_contacts"]` into `pixelsmith motion check`, achieving bit-exact Tier-2 JSON parity with `pixelsmith qa`.
- **Native-1x 9-Axis Blind Human Eval Tooling (`evals/blind_pack_9axis.py`, `evals/score_9axis.py`)**: Added standalone offline native-`1x` blind 9-axis HTML review pack generator (separate private key output, zero candidate leaks, zero external CDN dependencies) and non-collapsing 9-axis aggregator (minimum 3 independent non-author reviewers, `4.0` floor, `INDETERMINATE` on missing/`ABSTAIN`, calibration anchor excluded from candidate medians/denominators), preserving existing `evals/blind_pack.py` and `evals/score_ratings.py`.
- **Skill, Prompts & Repo Hygiene (`skills/pixelsmith/references/anatomy-and-layers.md`, `prompts/`, `.gitignore`)**: Documented `choreo review-pack --keys-only`, updated prompt context (`prompts/context.md`, `prompts/1-plan.md`, rebuilt `prompts/MEGA-PROMPT.md`), and updated `.gitignore` so local blind review packs, ratings, and internal planning artifacts stay untracked.
- **Compatibility & Preview Status**: Existing M1 (`pixelsmith-anatomy/1`), M2 (`pixelsmith-layers/1`), and Choreography V1 (`pixelsmith-choreography/1`) schemas and M1/M2 rendering remain unchanged; `kinematics.py` is diagnostic-only; Tier-4 blind human visual scoring and held-out generalization evaluations remain pending human review.

## 1.3.0

Spatial motion intelligence, depth-aware scene lighting/shadows/reflections, temporal scene QA & interactive scene review packs, and the upgraded natural-motion agent skill.

- **Spatial Motion Fields & Deterministic Cyclic Kinematics (`scene.py`, `motion_ops.py`)**: Extended top-level `scene.fields[]` (`wind`, `water_current`, `gravity`, `impulse` with `direction_deg`, `origin_xy`, `wavelength_px`, `cycles_per_loop`, `strength`, `gust_amp`), per-object RK4 cyclic spring binding (`response_mode: "spring"`, `omega0`, `zeta_drag`, `hysteresis_px`), `pivot_rotate` deterministic angle hysteresis (`angle_step_deg`, `angle_hysteresis_deg`), and plane-anchored ordered Bayer dithering (`anchor_space: "object"|"plane"|"screen"`, `fog.period_x_px`) eliminating mist shimmer.
- **Scene Dependency DAG, Lighting, Shadows & Reflections (`scene.py`)**: Added cycle-checked topological layer evaluation independent of visual `z`-order (`scene-layer-cycle`), `occlude_by_layers` (+ `rim_preserve_px`), `cast_shadow`, and source-linked `planar_reflection` with ripple fields while preserving exact Form A/B/C OD-F parity.
- **Motion Coverage Integrity, Temporal Scene QA & Scene Review Packs (`qa.py`, `review_pack.py`, `cli.py`)**: Added contract-driven `coverage_contract` (`backing_layers`, `contour_reserve_px`, `reserve_kernel`, `motion-coverage-tear`, rest-pose coverage verification), unified visible-state temporal churn and A-B-A metrics (`_mul_un8` premultiplied), `visual_plan.motion.motion_hierarchy` (`quiet-layer-unexpected-motion`), calibrated Tier-3 `oversized-continuous-patch`, and `pixelsmith scene review-pack` / `scene verify-acceptance`.
- **Natural-Motion Skill Taxonomy & Quality Gates (`skills/pixelsmith/`)**: Added canonical `references/natural-motion-and-taxonomy.md` (4-category motion taxonomy, 6-tier hierarchical vegetation & leaf anatomy rules prohibiting horizontal pixel-row shifting and rigid canopy sliding, `0.5–1.5%` frame-width atmospheric cloud/mist drift budgets, cloud-vs-fog-vs-steam differentiation, and pre-delivery visual quality gates) linked across `SKILL.md` and all animation/scene/QA references.
- **Showcase Gallery (`assets/`, `README.md`)**: Added six new production showcases spanning `480×270` multi-layer scenes (`Botanical Research Biodome`) and `16×16`–`128×128` multi-animation character sheets (`Celestial Archmage`, `Moonblade Sentinel`, `Arcane Mechanist`, `Clockwork Beetle Knight`, `Shadow Rogue`).

## 1.2.0

Universal high-detail artistry & micro-animation standard (theme-agnostic sub-layer details, rigid transform inheritance, reusable motion operators, adaptive QA, and three-form Form A/B/C packaging).

- **Adaptive Multi-Scale Detail Hierarchy (`visual_plan.py`, `masks.py`)**: Extended `pixelsmith-visual-plan/1` with optional `detail_hierarchy[]` (`primary` → `secondary` → `tertiary` → `micro`, `motion_role`: `static|dynamic|conditional`, `motion_kind`: `any|geometric|appearance`, cycle & reference validation) and `pixel_grammar.minimal_style`; added `[x, y, w, h]` integer rectangle mask shorthand in `masks.py`.
- **Sub-Layer Detail Pipeline & Rigid Transform Engine (`scene.py`)**: Added optional `layers[].details[]` with same-layer parenting, global layer/detail ID uniqueness, deterministic disjoint pixel ownership sorted by `(z_sub, decl_idx)`, four deterministic backfill modes (`transparent`, cardinal-first 8-neighbor `neighbor` with 16-pass cap, `solid`, `underpaint`), canonical `_exact_cos_sin()` / `_Rigid2D` single-pass nearest-neighbor rasterizer with exact inverse transforms, and four general-purpose operators (`oscillate` with 4 periodic curves & optional `wrap`, `pivot_rotate` `oscillate`/`spin` with named/explicit pivots, `brightness_pulse`, and `pixel_pulse` `brightness`/`shift`/`ramp` with deterministic `phase_spread_rad`), plus bbox-normalized `wave_sway` defaults on sub-details.
- **Layer Promotion, Option-B Static Timing & Indexed Transparency (`scene.py`, `output_package.py`)**: Added `promote_to_layer: true` (default `false`) with full ancestor visibility/opacity/cel-opacity/mask inheritance, dense `z` reindexing, `sub_details`/`promoted_from_layer`/`detail_meta` Form B/C manifest metadata, deterministic promotion warnings (`promoted-z-order-change`, `promoted-blend-backdrop-change`, `promoted-translucent-overlap`), output-derived Option-B `_finalize_emitted_layer_timing` preserving package-level frame durations, and two-layer binary-alpha enforcement for `color_mode: "indexed"` (exact per-frame `opacity_pulse` sampling, pre-composite binary-alpha gate, transparent slot `0` isolation, and single-layer composite guard).
- **Rigged `.pgrid` `micro_motion` Enhancements (`motion_plan.py`, `motion_ops.py`)**: Added `pixel_pulse` mode, continuous periodic controls (`cycles_per_loop`, `phase_rad`, `phase_spread_rad`), targeted `coords`/`region` selectors (including 1–2px thin details), and trace-independent Pass-1-snapshot multi-hop Frame-0 `master_origin` tracking across M1/M2 Pass 1/2a/2b.
- **Adaptive Detail QA & CLI (`qa.py`, `cli.py`)**: Added Tier-2 `dynamic-detail-unanimated` and `static-detail-drift` (consuming post-rasterization `has_geom_local_motion` to catch sub-pixel deadbands, plus `INDETERMINATE` handling for undetermined `conditional` details), Tier-3 `uniform-detail-motion` and `detail-hierarchy-shallow`, rigged `.pgrid` `Affine2D`/`root_origin_xy` tracking and `micro`/`motion:pixel_pulse` orphan exemptions, pre-detail `dither-shimmer` recognizing `oscillate(wrap=True)`, `--visual-plan` on `pixelsmith scene check|build`, exit code `1` on `--qa` Tier-1/Tier-2 failure, and `canvas_size` CLI print fix.
- **Skill Docs & Cross-Theme Example**: Added `skills/pixelsmith/references/detail-and-micro-animation.md`, synchronized `SKILL.md` (84 lines) and companion references, and added `examples/clockwork_console_demo/` (80×64, 8-frame astronomical console).

## 1.1.0

- **Motion Operator System (`motion_plan.py`, `motion_ops.py`)**: Added opt-in hybrid `pixelsmith-motion-plan/1` procedural motion pipeline inside `anim.py::resolve_frames()`, displacement-space RK4 spring solver with fixed-lattice hysteresis, `anchored_shear`/`squash_stretch`/`wave_ripple`/`micro_motion`/`motion_field` operators, `LINEAGE_LOCAL_DEFORM = 10` provenance tracking, preset motion layer profiles, and `pixelsmith motion init|check|bake`.

Semantic anatomy, render layers with underpainting, layered PNG export (`M3-A`), and motion analysis (verified on Windows + Python 3.14; live `.aseprite` export remains deferred; visual motion quality remains pending human review where noted).

- **Semantic Anatomy (`M1`, `anatomy.py`)**: Added closed `pixelsmith-anatomy/1` schema, verbatim `pixelsmith-parts v1` `.parts` format, two-namespace affine state `(T_u, sigma_u, rigid)` with `flip x` alignment, 12-op atomic M1 patch engine (`own`, `move_part`, `restore`, `expose`), joint/socket/hole/contact/remnant/separation validators, Policy B `anatomy.lock.json` (`--require-lock`), `pixelsmith anatomy check|preview|lock`, fail-closed `trusted_workspace_root`, frozen Tier-3 calibration parameters (`evals/corpus/anatomy_params_frozen.json`), and one-shot `8/8` M1.4 held-out evaluation (`0` clean FPs, `4/4` recall).
- **Render Layers & Underpainting (`M2`, `layers.py`)**: Added closed `pixelsmith-layers/1` schema, verbatim `pixelsmith-segments v1` `.segments` & `'1'`/`'.'` `pixelsmith-mask v1` `.mask` formats, Frame-0 4-part `flip_reserve` checks, multi-contract underpainting validation/merge, depth-unshielded graph connectivity `G_k` and two-endpoint `pair_contact_unshielded`, 5-condition `rigid_F[V]` with `move_segment`/`layer`, `pixelsmith layers propose|check|preview` (5-panel review), and `--hide-layer` all-frame isolated replay checks (`hidden-layer-body-mismatch`).
- **Layered PNG Export & Isolated Export-Root Verification (`M3-A`, `export_layers.py`)**: Multi-layer `pixelsmith anim build` now emits `manifest.json` (`pixelsmith-layer-manifest/1`) and `layers/<layer_id>/frame_NNN.png` alongside canonical flattened `frames/NAME_kk.png` and sheet/GIF/contact/diff outputs, enforcing `0px` / 0-channel RGBA composite equivalence on every frame, isolated export-root validation (POSIX pinned `dir_fd` + `os.rename`, Windows static symlink/NTFS-junction validation via `os.replace` with documented stdlib TOCTOU boundary), and standalone `pixelsmith layers check-manifest` fail-closed outside repositories without `--workspace-root`.
- **Multi-channel reversal detection** (`animlint`, `retime --hold-extremes`): union across amplitude-filtered (`>= 0.75px`) 1D motion axes (`cx`, `cy`, `span_x`, `span_y`, `lr_dy`, and area-conserved minority detail colors) so symmetric squash/stretch, counter-swinging walk legs, and internal eye/detail movements register reversals.
- **Pingpong endpoints and GIF preview**: **compatibility note** — styled `pingpong` specs (`smooth`) now check turnaround endpoints (`0` and `N-1`) for `no-ease` and hold them under `retime --hold-extremes`; `anim build` expands `pingpong` specs (`N >= 3`) to `2N - 2` frames inside `NAME.gif` while keeping `N` unique frames in `NAME.png` and `NAME.json`.
- **Shift-aligned `redraw-suspected`**: when `anchor: "none"` or `root_motion: true`, rigid integer translation is aligned before measuring pixel change ratio so `shift`-based jumps and lunges are not flagged as redraws unless also reshaped or recolored.
- **Opt-in part checks**: `detached-part` (`detached_check=1` in `smooth` and `limited`, `0` on unstyled/`sketch`/`snappy`; `detached_tolerance=2` on `death`) catches unfilled gaps after `move`; explicit opt-in `part-pop` (`checks.pop_check=1`) checks single-step part jumps with size-scaled `max_step_px`.
- **Styles, sketch pass, and `lint-frames`**: `anim build --keys-only` lints under the `sketch` profile; rhythmic non-uniform template timings for `walk`, `run`, and eventless `snappy` scaffolds; `limited` `min_frames=2`; `hurt --style smooth` sets `min_frames=5`; `anim lint-frames` and `evals/collect.py` support `--style`, `--timings`, sidecar sheet JSON durations, and `.gif` files.
- **Brief settings wired**: `animation.fps` sets constant durations and disables `uniform-timing` and `no-ease` checks (with a printed note); `guidance.camera_view=top-down` defaults `anchor` to `none`; `clean` reads optional `init_image.path` and `general.advanced.colors` from `--brief` and adds `--no-remove-bg`; `anim new` adds `--style-file`; `brief show` prints `advanced` entries.
- **Evaluation corpus and blind rating pack**: synthetic/hand-crafted `evals/corpus/` (`calibration`, frozen `held_out`, `blind_extra`, and measured `baseline_v0_2_0.json`: `4/12` -> `12/12` on `held_out`) plus `evals/blind_pack.py` and `evals/score_ratings.py`.
- **Fixes**: cross-drive `os.path.relpath` fallback on Windows (with stderr note) in `anim new`; 1-frame `anim build` no longer reports a nonexistent diff file.

## 0.2.0

Smoother animation and a settings file.

- **Brief** (`brief.json`, `pixelsmith brief init/ask/set/show/check/prompt/fill`): a settings file modeled on AI sprite tools'
  "Create Image" dialog (description, camera view, direction, outline, detail, init image, output method, remove background,
  size, palette) plus animation settings. Unset fields become questions the agent puts to the user. `brief prompt` composes an
  image-generation prompt. `clean --brief` and `anim new --brief` read it.
- **Animation styles**: `sketch`, `limited`, `smooth`, `snappy`. `smooth` scaffolds in-between frames and eased timing;
  `snappy` adds hit-stop; `sketch` is key poses only with relaxed checks. Playback: loop, once, pingpong.
- **Sketch pass**: `anim build --keys-only` builds just the key poses (in-between time is folded into the keys).
- **Smoothness checks** in the animation linter: `no-ease` (motion reverses with no slow-in/slow-out), `too-few-frames`,
  `uniform-timing`. Off unless a style asks for them, so existing specs behave as before.
- **`anim retime`**: hold the extremes, ease a segment along a curve, or set a frame rate, without touching pixels.
- New example: a smooth 6-frame slime idle; the old 4-frame version is kept as `idle_choppy`.
- `prompts/`: plan -> assess -> implement workflow for AI agents, with a combined `MEGA-PROMPT.md` and a plan-first prompt for a separate
  style-consistency repo. Tests check the prompts against the real CLI and files.
- Fix: the CLI no longer prints a traceback when its output pipe is closed (`... | head`).
- Fix: retime validated frame ids after indexing them. Fix: the ease reference time is a typical non-extreme frame.

## 0.1.0

First release.

- `clean`: palette snapping (Lab), border-connected background removal, pixel-grid detection,
  core-weighted block voting so 1px details survive blur
- `.pgrid` indexed text format, `show` with coordinate rulers, `lint`, `diff`
- Patch engine (`at`, `move`, `copy`, `shift`, `set`, `fill`, `replace`, `flip x`) with line-numbered errors
- Animation specs, templates (idle, walk, run, attack, hurt, death, custom), `anim build`
  (frames, sprite sheet, Aseprite-style JSON, GIF, contact sheet, diff sheet)
- Animation linter and `lint-frames` for loose PNG frames
- Agent skill (`skills/pixelsmith`) with progressive-disclosure references
- Experimental Unity importer (not compiled in CI)
