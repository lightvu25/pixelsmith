# PLAN: competitive edge, quality first (v2)

Status: **DRAFT, Phase 1 (strategy and roadmap). No code was changed.** Under `AGENTS.md`, every track below needs its own
`PLAN-<topic>.md`, an independent assessment, and `APPROVED:` before anyone implements it.

**Inputs merged into this version**
1. The owner's status document `Current_Pixelsmith.md` (knowledge to add, capabilities, an integrate/reject table, the project's state, and the P0/P1/P2 open problems).
2. Live research on the competitors (xikhar/pixelcore, omer-metin/pixel-art-sprites, and the skills.sh landscape).
3. A measured baseline of this workspace (`D:\pixelsmith`, 2026-12-08).

**What changed from v1:** v1 put distribution first. The owner's document shows the real blocker is **art quality and checker
trust**: the automated gates pass, but the animations still fail visual review. v2 puts quality first and **gates any public
launch on the owner's visual acceptance**. Promoting animations that visibly contain stray pixels would hurt us more than
staying unknown.

---

## 1. Understanding

The core problem in one sentence: **pixelsmith can prove an animation is structurally valid, but not that it is clean or that it
reads well.** Stray pixels appear on unrelated body regions, and nobody can yet say where they come from. Sword Slash moves the
weapon while the body stays frozen. Claw Strike's 9 frames are nearly the same shape. Owner acceptance and formal C2 have not
happened. Until the checks catch what the owner's eye catches, more features, exports, or marketing mostly amplify a quality
gap.

Competitive position (details in §3): **no competitor ships verified, engine-ready sprites.** Pixelcore can't output alpha or
sprite sheets. pixel-art-sprites has no tools. The Aseprite niche is empty (33 installs or fewer). That lane is ours, **once the
output is actually good.**

Assumptions, and how each gets checked:
- A1. The stray pixels are deterministic and can be traced to a pipeline step (patch op, ownership transfer, compositing, or diff display). *Check:* Track A's provenance trace on the three failing animations.
- A2. The attack-motion failures come from missing pose-level choreography, not from the renderer. *Check:* Track B builds the same action from a joint-angle key-pose table and compares.
- A3. The owner can give acceptance in about 3 minutes per animation if the review is packaged well. *Check:* time the first Track C session.
- A4. The choreography work the owner describes (M0-B to M5, 301 tests) lives in a **different clone**. *Evidence:* `D:\pixelsmith` has no `choreo` command or module and no `PROV_*` codes (searched `src/`, `SKILL.md`, references). `D:\pixelsmith-evidence` holds only token-efficiency artifacts. **I need the clone's path** (§12 Q1).

## 2. Evidence

### 2.1 This workspace (measured)
| Fact | Value | Meaning |
|---|---|---|
| `pytest -q` | **3 failed, 288 passed, 2 skipped** (56 s) | The owner's 301/0 result comes from the other clone. Here the causes are 102 visual-reference files missing from `visual-index.md`, and `examples/tree_enemy/master_x4.png` breaking two freeze-manifest tests |
| `git status` | Clean except this plan file | The owner's note about "109 changes/untracked entries in the root repo" doesn't match today's state. **Confirm before Track G-L** |
| Skill folder | ~9.0 MB (102 images, 4.7 MB, **plus** `visual.zip`, 4.3 MB) | The same content is shipped twice. Heavy for `npx skills add` and may raise security-audit warnings |
| Biggest modules | `layers.py` 3,534 lines, `anatomy.py` 3,439 lines | Rig rigor is much bigger than the core loop |
| `animation-principles.md` | Already says "Checks remain blind to limb arcs, self-occlusion across the torso, rotation" | The docs already admit the gap behind P0-B and P0-C |
| Local tools available | `D:\Aseprite-v1.3.16.1`, `D:\Unity`, `D:\TestUnityKit` | The **Aseprite writer and Unity importer can be verified locally** in batch mode, not only "unverified in CI" |
| PyPI `pixelsmith` | 404 (name is free) | Reserve it early |

### 2.2 Owner-reported state (not independently verified here)
Implemented: Choreography V1 schema and validator; `choreo init/check/review-pack`; deterministic rendering; pin enforcement; ownership and editability checks; rigged animlint; multi-rig and multi-action; provenance and input closure; hardening. Not done: real animation quality, root cause of stray pixels, owner acceptance, formal C2, native `.aseprite`, Unity layered importer, GitHub remote and baseline.

## 3. Competitive landscape (condensed from research)
| Project | Lane | Traction | Gap we exploit |
|---|---|---|---|
| xikhar/pixelcore | Lit procedural scenes, loops, HTML games (146-module WebGL2) | 1.0K installs in week 1, 1.6k stars | No alpha, no sprite sheets, no engine or Aseprite export; heavy (Node 22, Chrome, 45–90 min) |
| omer-metin/pixel-art-sprites | Persona plus prose references | 3.9K installs, ~200/wk | No tools; validations are regexes over game *code* |
| layerai/layer-pixel-art | Prompting guide for image generation | 6.6K | One platform, no checking |
| spritecook (7 skills) | Paid MCP generation | ~1.5K each | Paid credits; a skill family boosts its visibility |
| Aseprite skills | — | ≤ 33 | **Empty niche** |

Worth borrowing (adapted, never copied): pixelcore's **one-block NEXT verdict** after each look round, its **handover gate**,
**route-scoped reference loading**, **byte-exact loop seams**, and its "would I write this spec for any similar prompt?"
self-audit. Layer's **"every frame references frame one"** (our patch-from-master model; market it). Turning omer-metin's
prose `sharp_edges` into **real image checks**.

## 4. Options
| Option | Verdict |
|---|---|
| O1. Launch now (PyPI, skills.sh, README gallery) | **Reject as the first step.** It would showcase known-bad animations. Only cheap hygiene goes ahead (green tests, skill size, reserving the PyPI name) |
| O2. Add more heuristic lint thresholds | **Reject.** The M3 thresholds already pass bad art. More knobs, same blind spot |
| **O3. Quality first:** pixel provenance + motion-compensated diff + pose-level choreography + fault-injection proof + owner acceptance, then knowledge as capabilities, then exports, then reach | **Choose** |
| O4. Compete with pixelcore on scenes or lighting | **Reject**: their lane, blurs ours |

## 5. Gates and sequencing

```mermaid
flowchart TD
  G0["Gate 0: baseline secured<br/>(clone found, remote + baseline branch, tests green)"] --> A["Track A: pixel integrity<br/>(provenance + compensated diff)"]
  G0 --> D["Track D: checker trust<br/>(fault injection)"]
  A --> B["Track B: attack motion quality"]
  D --> B
  B --> C["Track C: owner visual acceptance"]
  C --> GQ{"Gate Q: 3 animations accepted"}
  GQ --> E["Track E: generalization, OS tests, threat model"]
  GQ --> F["Track F: knowledge to capabilities"]
  E --> G["Track G: formal C2, Aseprite, Unity"]
  F --> G
  G --> H["Track H: reach and launch"]
```

Hygiene items (H1–H3 in Track H) can run any time because they don't showcase art.

---

## 6. Track A (P0): pixel integrity, a "git blame" for every pixel

**Goal:** every opaque pixel in every frame has an explainable origin, and every stray pixel is traced to frame, coordinates,
part, layer, and the exact operation that produced it.

1. **Provenance raster.** While rendering, write a parallel per-pixel record: `kind ∈ {MASTER_RIGID, MASTER_DISPLACED, PATCH_PAINT, UNDERPAINT_REVEAL, SMEAR_VFX, UNKNOWN}`, `part_id`, `layer_id`, `op_ref` (`file:line` of the patch or choreo op), `src_xy` (the master coordinate it came from). It's emitted as compact `trace/NAME_kk.prov.json` only with `--trace`, so default outputs are unchanged.
2. **`pixelsmith trace SPEC --frame K --at X,Y`** *(proposed command)* prints one line for the pixel's full chain: `f3 (12,9) kind=PATCH_PAINT part=canopy layer=L2 op=claw_f3.patch:7 src=-`.
3. **Pixel conservation audit.** A pixel is **contaminated** if any rule fails:
   - (a) `PATCH_PAINT` lands outside the op's declared part mask or region;
   - (b) `MASTER_DISPLACED` comes from a different part than the one that owns that location in the intended pose (**ownership transfer**);
   - (c) its color's palette ramp doesn't belong to the owning part's material (bark colors inside canopy: **material mismatch**);
   - (d) the composite pixel isn't equal to the topmost visible layer pixel (**compositing error**);
   - (e) it's a new cluster smaller than N px that didn't exist at the same **part-local** position in the master (**new orphan in part space**).
4. **Motion-compensated diff.** Warp frame k-1 by each part's transform, then diff. The leftover pixels are the truly new or removed ones. Emit `*_mcdiff.png` beside today's `*_diff.png`. This settles "real garbage or just how the diff sheet looks": the plain diff shows every moved pixel, while the compensated diff shows only real change.
5. **Root-cause report** for idle_breathe, sword_slash, and claw_strike: a table of `frame | xy | part | layer | op | class (a–e or display-only) | verdict | fix`. Committed under `docs/plans/evidence/`.

*Accept:* every stray pixel the owner flagged appears in the report with a class. Zero `UNKNOWN` provenance on the three animations. Renders without `--trace` are byte-identical to before (backward compatibility).

## 7. Track D (P1, run alongside A): prove the checks catch real garbage

The owner asks whether the M3 adjustments (`flicker`, `new-orphans`, `PROV_DISPLACED`) hide real junk. **Answer it by fault
injection** rather than by argument.

1. **Mutant corpus.** Take accepted or clean frames and inject known faults, 20 or more per class: 1–3 px stray in another part; 1 px texture displacement inside a part; a cluster's ownership swapped to the neighbor part; layer order swapped; in-place recolor; stationary erase; weapon detached by 1–2 px; torso frozen while the arm moves; **a newly painted pixel placed exactly where a displaced pixel could plausibly come from** (the targeted test for `PROV_DISPLACED` hiding `PROV_NEWLY_PAINTED`).
2. **A recall and false-positive table** per check and per fault class, plus the false-positive rate on the clean set. Each mutant is **seeded and deterministic**, and the corpus is frozen before thresholds are touched.
3. **Four separate verdict tiers** in all output: `STRUCTURE`, `PIXEL-INTEGRITY`, `MOTION`, `ART (human only)`. The tool never prints a single global PASS that implies art quality. This makes the owner's "structural validity / pixel integrity / motion quality / artistic quality" distinction concrete.
4. **Joint/contact "numbers right, picture wrong" cases:** fixtures where a pin is satisfied by 1 px of contact but the hand visibly doesn't grip. Add a minimum overlap or contact-length rule, with negative and positive tests.

*Accept:* recall ≥ 95% on classes stray, ownership, compositing, and detached (target, set formally in the track plan). Any class below target gets either a fix or a documented blind spot in `SKILL.md`'s "Be honest about limits".

## 8. Track B (P0): attack motion that reads (Sword Slash, Claw Strike)

**Root-cause hypothesis:** the agent writes per-part patches without a pose plan, so the weapon rotates while torso, shoulder,
and hips don't take part, and Claw Strike's extremes are too close in silhouette.

1. **Pose-first choreography.** Key poses are written as a **joint-angle table on the rig's chain** (`hips → torso → shoulder → elbow → wrist → weapon socket`) plus a root offset, per phase: `anticipation, strike, impact, follow-through, recovery`. Forward kinematics places parts, so **the weapon is attached to the hand by construction**. This reuses the existing anatomy joints, sockets, and pins; it doesn't add a new rig system.
2. **Pixel-safe rotation of rigid parts** (sword, claw, forearm) with RotSprite-style rotation: upscale ×8, rotate, majority downsample, palette-preserving. This removes the "morphs into a hatchet" failure without hand-repainting each angle.
3. **Phase templates** for slash (horizontal and overhead), thrust, and claw swipe: normalized joint-angle curves and timings per phase, written in our own words from animation principles and the bundled references (`Anti.jpg`, `WEAPON ATTACK 01/02.png`, `AnimationPlanning.webp`). They're retargeted to the rig, and they're **examples, not mandatory frame counts** (honoring the owner's table).
4. **New motion checks** (deterministic, each with negative and positive fixtures):
   - `body-participation`: in anticipation and strike, at least X% of motion energy is in non-weapon parts (torso lean, shoulder turn, hip shift). Catches "body stands still while the sword turns".
   - `pose-distinctness`: silhouette IoU between consecutive key phases ≤ T. Catches Claw Strike's "frames too similar".
   - `arc-path`: the weapon or claw tip follows a smooth arc. Direction reversals happen only at declared phase boundaries, and spacing peaks at the strike.
   - `phase-timing`: declared phases exist, anticipation lasts at least as long as the strike, the impact has a hold (hit-stop), and recovery returns to the idle pose within tolerance.
   - `off-action-quiet`: parts not in the action (canopy) change by no more than a budget, unless they're declared secondary motion that lags 1–2 frames.
   - `grip-contact`: weapon-to-hand contact length ≥ L on every frame (from Track D.4).
5. **Silhouette strip:** key poses rendered as solid black shapes side by side, the classic animator readability test. It goes into the review pack.

*Accept:* the rebuilt Sword Slash and Claw Strike pass all new checks, and **the owner accepts both in Track C**. All 9 Claw
Strike frames are reviewed individually.

## 9. Track C (P0): owner visual acceptance that takes minutes

1. **Acceptance pack** (extends `choreo review-pack`): one self-contained HTML page per animation with the GIF at 1×, 3×, and 6× at true timing; a 0.5× slow loop; a frame strip; the silhouette strip; the compensated diff; and the four verdict tiers. Next to it: checkboxes (stray pixels / body frozen / weapon detached / phase unclear / frames too similar / other), a 1–5 rating, and notes. It saves to `acceptance.json`, which is committed.
2. **Rule:** review-pack results stay *exploratory*. They never stand in for formal C2 (honoring the owner's rule I).
3. **Gate Q:** idle_breathe, sword_slash, and claw_strike are each rated 4 or higher with zero "stray pixels" ticks.

*Accept:* `acceptance.json` exists for all three, signed by the owner with a date. Owner time per animation ≤ 3 min (measured).

## 10. Track E (P1): generalization, OS coverage, threat model

1. **Hardcode audit:** search `src/` for fixture names, sprite sizes, part counts, and magic numbers tied to tree_enemy, player_rigged, or slime. Each hit is either justified or parameterized.
2. **Blind held-out rigs**, written by a separate agent that never sees the tuning: a 16×16 slime, a 48×48 humanoid with shield, a 64×64 quadruped, and a flying creature. Run the full pipeline with frozen thresholds and report the failures as they are.
3. **POSIX tests:** the two Windows-skipped tests (`test_m3_real_os_symlink_blocking`, `test_m3_real_posix_kernel_dir_fd_and_symlink_blocking`) already have Ubuntu and macOS CI jobs. Add a CI step that **fails if they are skipped on POSIX** (`pytest -rA` plus a grep), so "skipped" can never pass as "passed".
4. **Windows race limitation, recommended decision: accept and document.** The threat model is a single-user dev machine. An attacker with concurrent write access to your own export folder already controls your account. Mitigate cheaply by defaulting exports to a fresh private `tempfile.mkdtemp` staging directory, then moving. State the limit in the docs. *(Owner decides, §12 Q3.)*

## 11. Track F (P1): turn knowledge into capabilities, not just Markdown

### 11.1 Classification (the owner's table plus research additions; nothing copied verbatim)
| Source idea | Handling |
|---|---|
| Silhouette and readability | **Integrate**, as a check (`silhouette-1x`, `pose-distinctness`) plus a reference section |
| Hue shifting and color ramps | **Integrate**, **inside the palette lock** (`palette ramp` only suggests; it never adds colors silently) |
| Pillow shading and anti-patterns | **Integrate**, as checks (`pillow-shading`, `aa-halo`) plus a failure-mode catalog |
| Tileset and autotiling | **Integrate**, plus an adjacency-check study (`tile check`: edge match, Wang or blob rules) |
| Anticipation and recovery | **Integrate** into `animation-principles.md` and choreography phase templates (Track B) |
| Fixed head/body ratios | **Example only** |
| Fixed frame counts | **Never a mandatory rule** (stays a "starting point" table) |
| Ordered dithering | **Depends on style and palette** (opt-in brief field) |
| Sub-pixel animation | **Allowed only through held whole-pixel steps**; never breaks the grid |
| Phaser code, regex code validation | **Not imported into the Python CLI** (an optional `engine check` that reads real engine config files is in Track G, not regexes) |
| pixelcore: lone px < 1%, marks ≥ 2 px, 70/30 calm/detail | **Adapt** as calibrated cluster checks, never as fixed laws |
| Layer: "every frame references frame one" | **Already our model**; state it explicitly in the skill |

**Invariants kept:** `.pgrid` and `.patch` stay the primary editing path. Project palette and config have the highest priority.
The visual discipline rules for 1 px, 2×2, and larger clusters stay. Anatomy, Layers, Manifest, and existing validations are not
weakened. **The M2 context-optimization rules don't change** (load-once routing, bounded `show --region`).

### 11.2 Docs: extend first, create only what's missing
| File | Action | Content |
|---|---|---|
| `visual-discipline.md` | **Extend** | Sprite design fundamentals: proportions, negative space, shape language, cluster flow, density |
| `animation-principles.md` | **Extend** | Attack phases, follow-through, body participation, arcs, silhouette strip, the new check codes |
| `palette-and-shading.md` | **New** | Value hierarchy, ramps and hue shift under the lock, saturation, subject/background contrast, light direction, highlights, cast shadows, plane separation |
| `pixel-art-failure-modes.md` | **New** | One row per failure: symptom → check code → likely cause → repair. **This is also the diagnosis catalog** |
| `tileset-design.md` | **New** | Modular tiles, inner and outer corners, edges, autotiling, adjacency rules, avoiding visible repetition |
| `sprite-design-principles.md` | **Don't create** | Goes into `visual-discipline.md` to avoid duplication |
| `SKILL.md` routing table | **Update** | One row per new file. Load-once rule unchanged |

### 11.3 The five capabilities
| Capability | Mechanism |
|---|---|
| **Visual Planning** | A `visual_plan` block in brief and spec: silhouette notes, proportions, palette ramps per material, `light_dir`, materials, cluster scale, animation intent with phases. **The plan fields become the test oracle:** `light_dir` drives `shading-direction`, phases drive `phase-timing`, materials drive the material-mismatch rule (Track A.3c) |
| **Visual Diagnosis** | Every check emits one record shape: `code, tier, frame, xy/bbox, part, layer, op_ref, symptom, likely_cause, fix_hint` (with provenance from Track A) |
| **Visual QA** | Palette compliance (exists) · stray pixels and noise (exists, plus provenance) · cluster consistency (new: cluster-size histogram vs master per material) · silhouette readability (new) · shading direction (new, against `light_dir`) · frame consistency (exists, plus compensated diff) · tile adjacency (new) |
| **Reference Retrieval** | `pixelsmith ref pick --task attack\|ui\|background\|tilemap\|vfx --max 3` returns paths plus one-line lessons from `visual-index.md`, so the agent doesn't read the whole index. Also fixes the 102 unindexed files |
| **Evidence-based Repair** | **Repair scope lock:** a repair declares its target (`frame, part, region`), and the rebuild verifies every pixel outside that scope is **byte-identical** to the previous build. This enforces "don't change what works" |

## 12. Track G (P2): formal C2, Aseprite, Unity, GitHub
1. **GitHub baseline first (Gate 0):** find the choreography clone, restore `origin`, push a `baseline/m0b-m5` branch and tag **before** any fix. Don't touch the root repo's working entries. This enables comparison and rollback.
2. **Formal C2:** run it only after Gate Q, under its own protocol. Review-pack results are never a substitute.
3. **Native `.aseprite` writer** (pure Python, documented format, zlib cels, **no new dependency**): layers (including layered rigs), frame durations, tags, indexed palette. Plus a **reader**, so users can start from their existing `.aseprite` art. **Verify locally** with `D:\Aseprite-v1.3.16.1` in batch mode (`aseprite -b file.aseprite --save-as out_{frame}.png`), comparing pixel-identical against `frames/`.
4. **Unity layered importer:** a C# importer for `manifest.json` plus `layers/`. **Verify locally** with Unity batch mode against `D:\TestUnityKit`, not just "experimental".
5. **Engine exports and `engine check`** (Godot 4 `SpriteFrames`, Phaser atlas JSON; checks filter/compression/PPU in real project files). Lower priority than Aseprite and Unity, per the owner's list.

## 13. Track H: reach and launch (after Gate Q, except H1–H3)
- H1. **Green tests in this workspace** (index or remove the 102 files, handle `master_x4.png`). *Any time.*
- H2. **Slim the skill** below about 500 KB; move visual references to an optional pack; drop the duplicate `visual.zip`; add a size-budget test. *Any time.*
- H3. **Reserve the PyPI name** (publish the current CLI). *Any time.*
- H4. One-line install (`uvx pixelsmith` / `pip install pixelsmith`, with `npx skills add lightvu25/pixelsmith` verified on Claude Code, Antigravity, and Cursor).
- H5. README rewrite: accepted GIFs first, internal jargon moved to `docs/advanced.md`.
- H6. Skill-trigger evals (about 30 prompts that should trigger, about 15 that shouldn't); then the description rewrite.
- H7. The public A/B eval (agent draws frames directly vs pixelsmith, from `evals/README.md`) with tokens, tool calls, and blind ratings; publish wins **and** losses plus a gallery.
- H8. 0.3.0 release and skills.sh listing with 3 PASS audits. Later: a skill family (`-aseprite`, `-tiles`, `-clean`), a thin MCP wrapper, and an HTML playground.
- H9. Process hygiene: archive superseded `R*` plans; add a light plan track for small changes.

## 14. Measurement (independent of our own linter)
| Signal | Baseline | Target (estimates, finalized in each track plan) |
|---|---|---|
| Owner acceptance (3 animations) | 0/3 | 3/3, each ≥ 4/5, zero stray-pixel ticks |
| Stray pixels with a traced root cause | 0% | 100% (zero `UNKNOWN`) |
| Fault-injection recall (stray / ownership / compositing / detached) | not measured | ≥ 95%, false positives ≤ 5% on the clean set |
| Blind held-out rigs passing with frozen thresholds | not measured | report as-is; failures documented |
| `pytest -q` here | 3 failed | 0 failed on 3 OSes; POSIX-only tests proven to run |
| Formal C2 | not run | run after Gate Q |
| skills.sh installs (after H8) | not listed | 1K within 8 weeks |

## 15. Pre-mortem
1. **Provenance adds overhead and nobody uses it.** *Mitigation:* opt-in `--trace`; the review pack shows it automatically.
2. **The compensated diff is wrong for rotating parts.** *Mitigation:* use the same RotSprite transform as rendering; fixtures with rotation.
3. **Fault injection is tuned to its own mutants.** *Mitigation:* freeze the corpus before touching thresholds; add a second mutant set written by a different agent.
4. **New motion checks punish legitimate styles** (a stoic monk who doesn't lean). *Mitigation:* per-spec opt-outs with a required reason; the ART tier stays human.
5. **The joint-angle choreography looks robotic.** *Mitigation:* templates are drafts; key and extreme holds plus owner review stay mandatory.
6. **The owner never finds time to review.** *Mitigation:* a pack that takes 3 minutes or less; batch all three animations in one sitting.
7. **Scope creep:** Track F becomes a textbook. *Mitigation:* every new doc section must link to a check code or a plan field; otherwise it's cut.
8. **The baseline is lost:** fixes start before the clone is pushed. *Mitigation:* Gate 0 is a hard prerequisite.
9. **Launching before quality.** *Mitigation:* Gate Q blocks H4–H8.
10. **Context cost grows** (new references). *Mitigation:* a token budget test on SKILL.md plus routed references; load-once rules unchanged.

## 16. Unverifiable here
Watching motion quality (owner only); formal C2 (its own protocol); real POSIX kernel behavior (CI only); skills.sh ranking.
Aseprite and Unity **can** be checked locally in batch mode and are labelled "verified locally on <date>, version X".

## 17. Open questions for the owner (reply "default" to accept)
1. **Where is the choreography clone** (M0-B to M5, 301 tests)? It isn't in `D:\pixelsmith` or `D:\pixelsmith-evidence`. *Default:* you give me the path; Gate 0 runs there.
2. **Order inside P0:** run Track A (stray-pixel root cause) before rebuilding the attacks in Track B? *Default:* yes. A rebuilt attack on a pipeline that still leaks pixels would fail review again.
3. **Windows export race:** accept and document, or harden? *Default:* accept, document, and stage exports in a private temp folder.

## 18. Definition of done (roadmap level)
- [ ] Gate 0: clone found, `origin` restored, baseline branch and tag pushed, tests green in both trees.
- [ ] Track A: root-cause report with zero `UNKNOWN` provenance on the 3 animations; byte-identical default builds.
- [ ] Track D: a recall and false-positive table per check and fault class; blind spots written into `SKILL.md`.
- [ ] Track B and C: Sword Slash and Claw Strike rebuilt; `acceptance.json` for all 3 animations at ≥ 4/5 (Gate Q).
- [ ] Track E: hardcode audit done; held-out rig report; CI fails if POSIX tests are skipped; threat-model decision recorded.
- [ ] Track F: 3 new and 2 extended references, each section tied to a check or plan field; `ref pick` and the repair scope lock tested.
- [ ] Track G: formal C2 report; `.aseprite` round trip verified in local Aseprite; Unity importer verified in local batch mode.
- [ ] Track H: skill < 500 KB, one-line install, A/B results published, 0.3.0 listed.
- [ ] Every new check has negative and positive tests (AGENTS.md).
