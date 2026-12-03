# Plan: Semantic Anatomy, Render Layers, Underpainting, and Editable Asset Delivery (`anatomy-attachments`)

> **Phase 1 Planning Document — Revision 4 (Validation-Correctness Hardening; Awaiting Fresh Independent Phase 2 Review)**
> - **Review Status**: **NOT YET INDEPENDENTLY APPROVED.** Revision 4 resolves the four validation-correctness issues (`R4.1`–`R4.4`) on top of Revision 3 without altering the 3-level architecture or `M1 -> M2 -> M3` milestone boundaries, and awaits a fresh independent adversarial Phase 2 review and explicit human `APPROVED: docs/plans/PLAN-anatomy-attachments.md` before any Phase 3 implementation begins.
> - **Repository Root (verified)**: `D:/pixelsmith` (`d:\pixelsmith`), branch `main` (`HEAD 6d8ff80`), clean tracked tree (`git diff` empty, `git diff --cached` empty); pre-existing untracked `examples/player/` and `examples/tree_enemy/` and Round 1 `ASSESSMENT-anatomy-attachments.md` preserved untouched; zero commits created.
> - **Measured Test Baseline**: `$env:PYTHONPATH="src"; python -m pytest -q` -> **`217 passed in 15.08s`** on Windows, Python `3.14.2`.
>
> **Summary of Revision 4 Validation-Correctness Hardening (`R4.1`–`R4.4`, detailed in Section 5C)**:
> 1. **`R4.1` Socket-Anchor Transform & Geodesic Distal-Remnant Detection (Replaces Centroid Parent Inference)**: Eliminated centroid-based parent motion inference (`||Δcentroid|| >= 1.0px`), replacing it with an explicit **Joint Attachment Socket** $K_B(J)$ (`socket_moved(J)` fires iff stationary `BASE_STATIONARY` socket pixels on `parent` no longer satisfy `min_contact_edges`, cleanly separating rigid socket translation from non-rigid parent squash/stretch), granular frame/region `pin_policy` (`none | whole_unit | tip_contact`), and geodesic socket-depth + $R_F(u)$-component analysis that catches `1–2px` distal remnants even when connected to a stationary proximal claw root touching `parent`.
> 2. **`R4.2` Deterministic Max-Cardinality Hole Matching, Coverage Gates & Dual `(8,4)/(4,8)` Connectivity**: Replaced greedy non-empty overlap matching with explicit foreground/background Jordan dual connectivity (`(c_fg=8, c_bg=4)` and `(c_fg=4, c_bg=8)`), bidirectional `>= 50%` coverage + resize gates (blocking 1px corner-kiss false matches), explicit split (`1 -> 2+`) and merge (`2+ -> 1` bridge-breach) failure rules, and deterministic **maximum-cardinality, maximum-weight bipartite matching**.
> 3. **`R4.3` Exact Closed-Cell-Boundary Distance Metric for `separations` (`min_gap_px` & `max_distance_px`)**: Defined mask distance $d_{\text{cell}}$ strictly between **closed unit pixel-cell boundaries** $[x, x+1] \times [y, y+1]$ (`0.0` when touching/overlapping; `1.0, 2.0, 3.0` across `1, 2, 3` empty pixels), enforcing **both** `d_cell >= min_gap_px` (`separation-gap-too-small`) and `d_cell <= max_distance_px` (`separation-distance-exceeded`), with unbounded upper range when `max_distance_px` is `null`.
> 4. **`R4.4` Trustworthy `expected_coverage_mask` Contract & Separate Human Review Panels**: Replaced rectangle-based `required_coverage` with a mandatory exact binary silhouette file `expected_coverage_mask` (`pixelsmith-mask v1`, `underpaint/<layer>_expected.mask`, hashed in `anatomy.lock.json`; rectangles demoted strictly to optional `candidate_regions` scaffolding hints), separate preview panels for **Expected Coverage** vs **Actual Underpaint**, exact set equality $M_{\text{up}} \equiv E_{\text{cov}}$ (`underpaint-incomplete` / `underpaint-exceeds-expected-coverage`), and an explicit epistemic distinction between automated runtime consistency (`C_{body,k} == C^{iso}_{body,k}`) and human-verified visual ground truth.

---

## 1. Understanding & Assumptions

### Problem Statement (8 lines)
`pixelsmith` represents every sprite frame as a single flat indexed `Grid` (`(H, W)` `int16` palette indices, `-1` transparent) derived by rectangular/pixel patches (`at`, `move`, `copy`, `shift`, `set`, `fill`, `replace`, `flip x`) and checked by whole-sprite heuristics (`animlint.py`). Because palette indices are shared across anatomy and rectangular `move` slices across irregular silhouettes while erasing its source box to `-1`, moving a limb can leave whole or partial claw remnants on the trunk, attach a claw to the wrong parent, open a 1-frame wrist gap while the sprite remains one global 8-connected component, erode a limb across chained frames, or punch/merge interior holes in a torso—all with **0 warnings** today. Furthermore, flat sprites lack hidden underpaint behind foreground limbs and export only flattened sheets/GIFs rather than editable layered packages or `.aseprite` files. Note that rigid part moves solve articulated limb/claw translation, whereas squash/stretch body deformations still require row/pixel edits (tested directly in Spike `M1.0`). We therefore design a staged, opt-in architecture separating **Level 1 Semantic Anatomy** (M1), **Level 2 Render Layers & Underpainting** (M2), and **Level 3 Editable Asset Delivery** (M3).

### Explicit Assumptions and Verification Methods

| # | Assumption | Status | How Verified / Will Be Verified |
|---|---|---|---|
| A1 | `pyproject.toml` lines 11–12 limit runtime dependencies to `Pillow>=10.0` and `numpy>=1.24` on Python `>=3.12` (`prompts/context.md:60`). | **VERIFIED** | Read `pyproject.toml:11-12`; all schemas, floodfills, bipartite matchers, SHA-256 locks, and `.aseprite` chunks use Python stdlib (`json`, `hashlib`, `struct`, `zlib`) + `numpy` + `Pillow`. |
| A2 | `anim.py:load_spec()` (`109-172`) ignores unknown top-level keys in `spec.json`, while `patch.py:apply_patch()` (`199-202`) raises `PatchError` on unknown patch directives. | **VERIFIED** | Read `src/pixelsmith/anim.py:109-172` and `src/pixelsmith/patch.py:199-202`. Legacy specs stay 100% unchanged; `v0.2.0` downgrade behavior is documented in Section 14. |
| A3 | Global `lint.components()` (`animlint.py:315-328` `detached-part`) is blind to local wrist severing, stranded claws on the body, wrong-parent claws, and interior torso holes whenever the sprite stays globally 8-connected. | **VERIFIED** | Reproduced in `E3` (real `tree_enemy`) and `S1`–`S4` (reproducible 24x24 3-claw fixture in Section 2.3): all 4 defects produced `findings == []` under `style="smooth"`, `detached_check=1`, `pop_check=1`. |
| A4 | Palette indices cannot infer anatomical ownership on real sprites. | **VERIFIED** | Measured exact coordinates in `examples/tree_enemy/master.pgrid`: index `0` (`#1a1c2c`) at canopy `(38,16)`, trunk `(54,55)`, right claw `(31,90)`, left claw `(91,88)`, root `(45,112)`; indices `1` (`#5d275d`) and `2` (`#b13e53`) at canopy `(93,25)/(56,23)`, trunk `(61,55)/(65,55)`, right claw `(35,90)/(33,90)`, left claw `(93,88)/(94,88)`, roots `(46,112)/(61,112)`; index `3` (`#ef7d57`) across trunk `(60,55)`, claws `(37,90)/(106,88)`, and roots `(79,112)`. |
| A5 | Rigid `move_part` reduces patch authoring size on articulated limb/claw motion while remaining compatible (zero false positives) with manual squash/stretch trunk edits. | **ESTIMATE (Spike-Gated)** | Tested first in **Task `M1.0`** on `examples/tree_enemy` (`claw_reach` + 1 squash/stretch key frame) before building `M1.3` validators. |
| A6 | Commercial/compiled `aseprite` CLI is not installed on this host (`Get-Command aseprite` empty; `Program Files` and Steam paths `False`). | **VERIFIED** | Checked via PowerShell; `layers/` + `manifest.json` ship standalone, and `.aseprite` ships opt-in behind `--aseprite-experimental` until a human confirms a live Aseprite reopen. |

---

## 2. Repository Evidence & Reproduced Failure Baseline

### 2.1 Files Read Directly from Disk
- **Governance, packaging & CI**: `AGENTS.md`, `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `.gitignore` (line 22 ignores `pixelsmith_logo/`), `pyproject.toml`, `.github/workflows/ci.yml`, `docs/plans/{README.md,PLAN-smoothness-and-brief.md,ASSESSMENT-smoothness-and-brief.md}`.
- **Workflow prompts**: `prompts/{README.md,context.md,1-plan.md,2-assess-plan.md,3-implement.md}`.
- **Skill, references & Unity**: `skills/pixelsmith/SKILL.md` (70 lines; `tests/test_prompts.py:106` enforces `<= 110` lines and `bad_commands == []`), `skills/pixelsmith/references/{patch-format.md,animation-principles.md,unity-export.md}`, `unity/Editor/PixelsmithPostprocessor.cs`.
- **Source (`src/pixelsmith/`)**: `grid.py`, `patch.py`, `anim.py`, `animlint.py`, `lint.py`, `clean.py`, `palette.py`, `templates.py`, `retime.py`, `brief.py`, `cli.py`.
- **Tests, evals & examples**: `tests/test_prompts.py`, `examples/slime/anims/{idle,idle_choppy,idle_broken}/spec.json`, `evals/corpus/{calibration,held_out,blind_extra}/*/spec.json` (26 tracked corpus specs), `examples/tree_enemy/{brief.json,master.pgrid,master_x4.png,anims/idle/spec.json,anims/idle/f1.patch}`.

### 2.2 Baseline Commands Run & Measured Outputs
1. **Repository & filesystem state**: `git rev-parse --show-toplevel` -> `D:/pixelsmith`; `git branch --show-current` -> `main`; `git status --short` -> `?? docs/plans/ASSESSMENT-anatomy-attachments.md`, `?? docs/plans/PLAN-anatomy-attachments.md`, `?? examples/player/`, `?? examples/tree_enemy/` (0 staged/unstaged tracked changes).
2. **Test baseline**: `$env:PYTHONPATH="src"; python -m pytest -q` -> **`217 passed in 15.08s`** (Python `3.14.2`, Windows).
3. **Animation lint baseline**:
   - `examples/slime/anims/idle/spec.json`: 6 frames, `codes=[]`.
   - `examples/slime/anims/idle_choppy/spec.json`: 4 frames, `codes=['too-few-frames', 'no-ease', 'no-ease']`.
   - `examples/slime/anims/idle_broken/spec.json`: 4 frames, `codes=['redraw-suspected', 'redraw-suspected', 'baseline-moved', 'flicker', 'loop-duplicate']`.
   - `examples/tree_enemy/anims/idle/spec.json` (`128x128`, 16 colors, `6655` opaque px, `1` global 8-connected component): 8 frames, `codes=[]`, using `"checks": {"max_changed_ratio": 0.72, "ease_check": 0}` and **2,511 patch commands** (`1973 set`, `531 fill`, `7 at`, **`0 move`**; note: this animation combines squash/stretch trunk deformation with limb heaves).

### 2.3 Exact Reproducible Failure Cases on Current `v0.2.0` Code

*Synthetic 24x24 3-claw fixture (`syn_3claw`, to be committed in `tests/fixtures/syn_3claw/` during M1.1)*: blank `24x24` grid (`palette` `0..3`), filled rectangles `(x,y,w,h,ch)`: trunk `(4,4,8,19,'0')` + `(5,5,6,17,'1')`, forearm `(12,8,4,3,'1')`, hand `(15,10,6,3,'2')`, `claw_inner` `(12,13,3,4,'3')` (touches both hand at `(14,13)-(15,12)` and trunk at `x=11`), `claw_middle` `(16,13,2,5,'3')`, `claw_outer` `(19,13,2,5,'3')` (`213` opaque px, `1` component). Tested in a 6-frame `style="smooth"`, `loop=True`, `checks={"detached_check": 1, "pop_check": 1}` spec (`f0..f5` durations `220,90,220,90,220,90`, `base="master"`, `f4`=`move 4,4,8,4 by 0,1` + `copy 4,8,8,1 to 4,7`, `f5`=`move 4,4,4,4 by 0,1` + `copy 4,8,4,1 to 4,7`):

| Case ID | Exact Patch / Spec Input | Expected Outcome | Measured `v0.2.0` Output | Why Current Architecture Fails |
|---|---|---|---|---|
| **E3 (Real Tree Enemy)** | Copy `examples/tree_enemy/anims/idle`, set `detached_check=1, pop_check=1`, append `fill 31,74,13,2 .` to `f2.patch` (severs 25 opaque px across viewer-left forearm on `f2`) | Flag severed forearm/wrist on `f2` (`joint-gap` / `topology-change`) | `f2_components>=3 = 1` (`6657` px), **`findings = []` (0 warnings)** | Lower middle claw (`x=35..41, y=103..106`) touches trunk/roots, keeping the whole sprite 1 global 8-connected component. |
| **E5 (Real Tree Enemy)** | 2-frame `style="limited"`, `loop=False`, `checks={"detached_check": 1}` spec on `tree_enemy/master.pgrid` with `f1.patch` = `move 38,20,52,18 by 0,-2` | Move upper canopy region without tearing jagged leaf border | **`WARN [new-orphans]`** (`frame 1 (f1) has 24 isolated pixels (frame 0 has 10)`) | Axis-aligned rectangular `move` cuts across irregular foliage silhouettes, stranding single-pixel leaf tips. |
| **S1 (`syn_3claw`)** | `f1`/`f3`: `move 12,8,9,5 by 0,-1` + `move 16,13,5,5 by 0,-1`; `f2`: same `by 0,-2` (`claw_inner` left behind on trunk) | Fail validation (`joint-gap` + `left-behind` on `claw_inner`) | `f2_parts>=3 = 1`, `reversals=[2, 4]`, **`findings = []` (0 warnings)** | `claw_inner` stays 8-connected to `trunk` (`x=11`), so global component count stays `1`. |
| **S2 (`syn_3claw`)** | `S1` + `move 12,13,3,4 by 0,1` (`f1`/`f3`) and `by 0,2` (`f2`) (`claw_inner` detaches from `hand` onto `trunk`) | Fail validation (`joint-gap` + `wrong-parent`) | `f2_parts>=3 = 1`, `reversals=[2, 4]`, **`findings = []` (0 warnings)** | Global connectivity has no parent-child joint or forbidden-contact model. |
| **S3 (`syn_3claw`)** | `f1`,`f3`: `move 12,8,9,10 by 0,-1`; `f2`: `move 12,8,9,10 by 0,-1` + `fill 12,7,3,3 .` (1-frame wrist sever) | Fail validation (`joint-gap` on `wrist` at `f2`) | `f2_parts>=3 = 1`, `reversals=[]`, **`findings = []` (0 warnings)** | `claw_inner` bridges `hand -> trunk`, keeping `1` global component while `3x3` erasure evades 1px `flicker`. |
| **S4 (`syn_3claw`)** | `f1`/`f3`: `move 6,10,4,4 by 0,-1`; `f2`: `move 6,10,4,4 by 0,-2` (punches `4x2 = 8px` enclosed hole inside `trunk`) | Fail validation (`new-part-hole`, plus `unrestored-vacated` when `overlaps` is declared) | `f2_parts>=3 = 1`, area drift `8/213 = 3.8% << 25%`, **`findings = []` (0 warnings)** | Surrounding `trunk` ring stays 1 connected component; `v0.2.0` has neither spatial hole matching nor vacated-overlap tracking. |

---

## 3. Architectural Principles & Three Distinct Levels

Pixelsmith enforces a strict three-level hierarchy where lower levels never depend on higher levels:

```mermaid
flowchart TD
    subgraph L1["LEVEL 1 — Semantic Anatomy (M1)"]
        A1["anatomy.json (pixelsmith-anatomy/1)<br/>Canonical Groups (members), Parts (parent),<br/>Joints (child, anchor_box, pin_policy), Separations"]
        A2["master.parts (pixelsmith-parts v1)<br/>Single source of part chars + (H, W) int16 PartGrid"]
        A3["Socket-Anchor & Provenance Validators<br/>Socket Transform, Geodesic Remnants, Max-Card Holes, Cell-Gap"]
        A1 --> A3
        A2 --> A3
    end

    subgraph L2["LEVEL 2 — Render Layers & Underpainting (M2)"]
        B1["layers.json (pixelsmith-layers/1, opacity=255)<br/>Layers (unique z, visible) + Segments (N->1 Layer, same-layer mirror_segment)"]
        B2["master.segments + underpaint/<layer>.pgrid<br/>+ expected_coverage_mask (pixelsmith-mask v1)"]
        B3["Per-Layer Stack: (ColorGrid, PartGrid, SegmentGrid)<br/>Separate Preview Panels + Isolated-Replay Consistency"]
        B1 --> B3
        B2 --> B3
    end

    subgraph L3["LEVEL 3 — Editable Asset Delivery (M3)"]
        C1["Flattened Outputs (Preserved)<br/>NAME.png, NAME.json, NAME.gif, contact, diff"]
        C2["M3-A: Layered PNG Package + manifest.json<br/>layers/<layer_id>/frame_NNN.png (Standalone)"]
        C3["M3-B: .aseprite Document (--aseprite-experimental)<br/>Gated on Cross-Session Spec Verifier + Human Reopen"]
    end

    A3 -->|"Flat Mode (no layers.json)"| C1
    A3 -->|"π(SegmentGrid) == PartGrid"| B3
    B3 -->|"Composite == Flattened"| C1
    B3 --> C2
    C2 --> C3
```

### 3.1 Four Explicitly Separated Structural Concepts

| Entity | Architectural Level | Canonical Schema Owner | Pixel / Graph Role | Multiplicity & Ownership Invariants |
|---|---|---|---|---|
| **1. Anatomical Group** (`group_id`) | Level 1 (`anatomy.json` `groups`) | `"groups": {"right_arm": {"members": [...]}}` (sole owner; `"group"` forbidden on `parts`) | Logical assembly of related parts (`right_forearm`, `right_hand`, `right_claw_*`). Owns **no** pixels directly; footprint is the union of member parts. | `1 group -> 1..M parts`; each `part_id` belongs to `<= 1` group. A single group MAY span multiple render layers and multiple render segments. |
| **2. Anatomical Part** (`part_id`) | Level 1 (`anatomy.json` `parts` + `.parts` legend) | `"parts": {"right_hand": {"parent": "right_forearm", ...}}` (sole owner of `parent`; chars live only in `.parts`) | Fundamental unit of **semantic identity, kinematic hierarchy (`parent`), dual `(8,4)/(4,8)` topology & hole conservation, and `PartGrid` ownership**. Includes individual **Attachment Units** (`is_attachment_unit: true`). | Every opaque pixel has `1 part_id` (`-1` = `NONE`, `-2` = `UNKNOWN`). Never inferred from palette colors. |
| **3. Anatomical Joint** (`joint_id`) | Level 1 (`anatomy.json` `joints`) | `"joints": {"j_right_wrist": {"child": "right_hand", ...}}` (`parent` derived from `parts[child].parent`; `"parent"` forbidden in `joints`) | Kinematic & socket contact contract between `child` and `parts[child].parent` (`connectivity: 4|8`, `min_contact_edges`, `anchor_box`, parent-translated `allowed_contact`, granular `pin_policy`). | `<= 1` parent joint per `child` part. **Splitting a part into render segments NEVER creates an anatomical joint.** |
| **4. Render Segment** (`segment_id`) | Level 2 (`layers.json` `segments` + `.segments` grid) | `"segments": {"seg_vine_back": {"part": "hanging_vines", "layer": "back_limbs"}}` + mandatory `master.segments` whenever any part has `>= 2` segments | Depth-routing unit assigning pixels of one `part_id` to **exactly one `layer_id`**. | **`N segments -> 1 layer`**, **`1 part -> 1..K segments`**, **`<= 1` segment of a given `part_id` per `layer_id`**, and $\pi(S_{L,k}[p]) == P_{L,k}[p]$ everywhere. |

- **Internal Render Layer vs Aseprite Document Layer**: An internal `RenderLayer` is an engine state `(ColorGrid, PartGrid, SegmentGrid, z, visible)` participating in patch inheritance and semantic validation; an Aseprite Layer (`Chunk 0x2004`) is a Level 3 binary export target holding pixel cels (`Chunk 0x2005`) with no `PartGrid`/`SegmentGrid` semantics.

### 3.2 Operating Modes Dispatch Table

| Condition in `spec.json` | Mode Name | Runtime State | Exports & Validation |
|---|---|---|---|
| `"anatomy"` absent, `"layers"` absent | **Legacy Mode (v0.2.0)** | Single `Grid` (`ColorGrid` only) | Exact existing behavior; zero `PartGrid` allocation; 217 baseline tests unchanged. |
| `"anatomy"` present, `"layers"` absent | **M1: Flat Anatomy Mode** | Single `ColorGrid` + `PartGrid` + `ProvenanceGrid` + `PartLineage` + `VacatedLedger` | Level 1 socket/remnant/max-cardinality-hole/cell-gap/area/ownership/restoration validation + 4x–8x failure crops + flattened exports. Does **not** provide toggleable complete layers. |
| `"anatomy"` present, `"layers"` present | **M2/M3: Multi-Layer Mode** | Ordered stack of per-layer `(ColorGrid, PartGrid, SegmentGrid)` (`opacity=255`) -> deterministic composite `Grid` | Frame-0 `expected_coverage_mask` equality & `composite(visible, f0) == master` + isolated-replay `--hide-layer` consistency + M1 validation + M3 `layers/` PNGs, `manifest.json`, and opt-in `--aseprite-experimental`. |
| `"anatomy"` absent, `"layers"` present | **Invalid (`SpecError`)** | Rejected at `load_spec()` | `"layers requires anatomy"`: prevents undefined layer stacks without semantic ownership. |

---

## 4. Architecture Alternatives Considered

1. **Option 0 ("Do less" — Whole-sprite `animlint` tuning without `PartGrid`)**: **Rejected** — blind whenever the sprite stays 1 global 8-connected component (`E3`, `S1`–`S4`) and cannot separate shared-palette claws from bark (`A4`).
2. **Option 1 (Chosen — Staged M1 Flat Anatomy -> M2 N-to-1 Render Layers & Underpainting -> M3 Standalone Layered PNG/Manifest + Experimental `.aseprite`)**: Fixes articulated limb/claw defects on flat sprites in M1 (spike-tested in `M1.0`), upgrades cleanly to multi-layer underpainting in M2, and ships standalone layered packages plus gated `.aseprite` output in M3. **Selected.**
3. **Option 2 (Mandatory Multi-Layer Decomposition for all sprites, skipping M1 Flat Mode)**: **Rejected** — forces layer splitting and hidden underpainting on simple sprites that never cross depth planes.
4. **Option 3 (Per-pixel variable-length multi-part depth stacks / heuristic depth inference)**: **Rejected** — prohibited by Part I/III; brittle and opaque to LLMs.

---

## 5. Architectural Design Decisions & Targeted Revisions

### 5A. Core Architectural Foundations (Revisions 1–2)
1. **Four-State `VacatedLedger` (No 4-Adjacency Heuristic)**: Every pixel `p` vacated by movement classifies into `OCCUPIED` (`C_F[p] >= 0`), `VALID_TRANSPARENT` (`E(p)` empty or certified via `expose X,Y,W,H`), `NEEDS_RESTORATION` (`|E(p)| == 1` -> `WARN [unrestored-vacated]`), or `STALE_OR_AMBIGUOUS` (`|E(p)| > 1` -> `WARN [restore-ambiguous]`), where `E(p)` comes strictly from `history_under[p]` and `behind`-translated `overlaps`.
2. **Rigid-Translated `restore` & Strict `PartGrid` Role**: `PartGrid` stores **only** `int16` visible `part_id` indices (never hidden colors). `restore <U> from <S> [in X,Y,W,H]` looks up `p_src = p - (net_delta_cur[U] - net_delta_S[U])` in `(ColorGrid_S, PartGrid_S)`, succeeding on rigidly bobbing bodies (`shift 0,1`), rejecting non-owning pixels (`restore-source-not-owner`), and rejecting flipped, non-rigidly deformed, or intermediate-edited hidden regions (`restore-stale`).
3. **5-Case `copy` Contract & Duplicate-Attachment Guard**: `copy X,Y,W,H to X2,Y2 [as <T>] [--over]` retains `A` for single-part non-attachment sources (`is_attachment_unit == False`), requires `as <T>` / `own <T>` for multi-part or `UNKNOWN` sources (`ambiguous-multipart-copy`), requires `--over` for cross-part occupied destinations (`copy-collision`), and forbids duplicating any existing `is_attachment_unit: true` part (`duplicate-attachment-copy`).
4. **Static Unique `z` & `opacity == 255` in `pixelsmith-layers/1`**: Duplicate `z` (`duplicate-layer-z`) and `opacity != 255` (`unsupported-layer-opacity`) are rejected on load in M2 (preserving exact indexed `composite == flattened` equivalence; translucency and disjoint equal-`z` / dynamic `z_overrides` are documented for `pixelsmith-layers/2`).
5. **Standalone M3-A + `--aseprite-experimental` M3-B & Cross-Model Governance**: `layers/` + `manifest.json` ship unconditionally on Multi-Layer builds; `.aseprite` stays behind `--aseprite-experimental` (verified by a separate-session `ase-file-specs.md` parser + MIT-clean byte vectors) until human reopen in commercial Aseprite. Phase 2 requires genuine cross-model cold-session review as Tier 1 (with same-model cold sessions strictly labelled as degraded fallback).

---

### 5B. Revision 3 Structural Foundations (`R3.1`–`R3.8`, Aligned with Revision 4 `R4.1`–`R4.4`)
1. **`R3.1` + `R4.1` Per-Pixel Motion Provenance (`prov`)**: Tracks `EMPTY`, `BASE_STATIONARY`, `DISPLACED`, and `NEWLY_PAINTED` during patch execution, keeping `prov = BASE_STATIONARY` on in-place same-part recolors (`replace`, `set`, `fill`, `at`) so color changes never mask unmoved remnants; full socket-anchor and geodesic remnant rules are specified in **`R4.1`** below.
2. **`R3.2` + `R4.2` Spatial Hole Identity (`new-part-hole`)**: Tracks spatial enclosed-hole regions rather than raw hole counts so filling hole `A` while opening hole `B` on the same frame fails deterministically; dual connectivity, coverage bounds, split/merge rules, and maximum-cardinality matching are specified in **`R4.2`** below.
3. **`R3.3` Mandatory Render Segment Pixel Ownership (`.segments` Grid)**: Every `u in anatomy.parts` maps to $K(u) \ge 1$ segments (`unmapped-part-in-layers`), with `<= 1` segment per `(part_id, layer_id)` (`duplicate-part-segment-on-layer`). Whenever **any** part has $K(u) > 1$, `"segments_grid": "master.segments"` (`pixelsmith-segments v1`) is **mandatory** (`missing-segments-grid-for-split-part`). Across every layer `L` and frame `k`, `(C_{L,k}[p] >= 0) <=> (P_{L,k}[p] != -1) <=> (S_{L,k}[p] != -1)` with $\pi(S_{L,k}[p]) == P_{L,k}[p]$ and $\operatorname{layer}(S_{L,k}[p]) == L$ (`segment-part-mismatch` / `unowned-segments`).
4. **`R3.4` Deterministic M2 `flip x` Semantics**: `flip x` **always** mirrors every layer `L` horizontally in place (`[:, ::-1]`) and **never** transfers pixels across `z`-layers, guaranteeing $\operatorname{Composite}(\operatorname{Flip}(\text{layers})) \equiv \operatorname{Flip}(\operatorname{Composite}(\text{layers}))$. In `layers.json`, `mirror_segment` is permitted **only** between counterpart segments on the **same** `layer_id` (`cross-layer-mirror-segment-forbidden` at load; asymmetric 3/4 rigs that execute `flip x` declare same-layer `_front`/`_back` counterpart segments, while calling `flip x` on an occupied `mirror_of != null` segment lacking `mirror_segment` raises `PatchError: flip-missing-mirror-segment`).
5. **`R3.5` Anatomy Lock Scope (`Policy B`: Static Rig Integrity Lock + `--require-lock`)**: `anatomy.lock.json` (`pixelsmith-rig-lock/1`) hashes the canonicalized static rig bundle (`master.pgrid`, `anatomy.json`, `master.parts`, and when M2 is active: `layers.json`, optional `master.segments`, `expected_coverage_mask` files, and `underpaint/*.{pgrid,segments}`). Validated via `--require-lock` (`WARN [lock-invalidated]`); editing animation `spec.json` or `*.patch` files does not invalidate the rig lock, and SHA-256 is documented strictly as drift/integrity verification, never human identity or patch approval.
6. **`R3.6` Complete Legacy `move`, `shift` & `own [--reown]` Semantics**: `shift DX,DY` and rectangular `move X,Y,W,H by DX,DY [--over]` propagate `PartGrid` (including `UNKNOWN (-2)`, never laundered) and ignore `NONE (-1)` source cells; partial selection of an `is_attachment_unit` flags `split-part-move`; cross-part `move` collisions require `--over` (`move-collision`); M2 coordinate ops require active `layer <L>` (`unscoped-coord-op-in-multilayer`); and `own <B>` (`B != A`) cannot reassign an already-owned pixel of `A` without explicit `--reown` (`ownership-reassignment-conflict`).
7. **`R3.7` Schema Single-Source Consistency**: `groups.<id>.members` is sole owner of group membership (`"group"` forbidden in `parts`) and `parts.<id>.parent` is sole owner of parent hierarchy (`"parent"` forbidden in `joints`; `duplicate-relationship-field` raised on either). Full schemas for `overlaps`, `separations`, `occlusions`, and `cavities` appear in Section 6.1.2 (with `R4.3` cell-boundary gap rules).
8. **`R3.8` + `R4.4` M2 `--hide-layer` Body Integrity & Reference Coverage**: Enforces Frame-0 exact `expected_coverage_mask` completeness (`underpaint-incomplete` / `underpaint-exceeds-expected-coverage`) plus all-frame isolated-layer replay equivalence ($C_{\text{body},k} \equiv C^{\text{iso}}_{\text{body},k}$, `hidden-layer-body-mismatch`) as refined in **`R4.4`** below.

---

### 5C. Revision 4 Validation-Correctness Hardening (`R4.1`–`R4.4`)

#### R4.1: Joint-Anchor / Attachment-Socket Transform, Granular Pinning & Geodesic Distal-Remnant Check
1. **Exact Design Decision**:
   - **Eliminate centroid-based parent movement inference**: Never infer parent movement from `centroid(M_F(parent)) - centroid(M_B(parent))` (which shifts during legitimate non-rigid squash/stretch even when the child's attachment socket has not moved).
   - **Explicit Joint Attachment Socket $K_B(J)$ & Socket-Motion Predicate `socket_moved(J)`**:
     - Each joint $J$ (`child = u`, `parent = p = parts[u].parent`) optionally declares `"anchor_box": [x, y, w, h]` in `master` coordinates (translated by `flipped_x` and `+ net_delta_B[p]`; must contain `>= 1` pixel of $M_0(p)$, else `AnatomyError("empty-joint-anchor")`).
     - In base frame $B$, the **active parent attachment socket** $K_B(J) \subseteq M_B(p)$ is the set of parent pixels inside `anchor_box_B(J)` (or all of $M_B(p)$ if `anchor_box` is `null`) that contact/overlap $M_B(u)$ under $J$'s connectivity (`E_{J.conn}` in M1, plus stacked socket overlap `M_B(u) & M_B(p)` in M2).
     - Let $K^{\text{stay}}_F(J) = \{q \in K_B(J) \mid P_F[q] == p \land \text{prov}[q] == \text{BASE\_STATIONARY}\}$ be the subset of those exact base-frame socket pixels on `parent` that remained un-lifted at their base coordinates in frame $F$ (recall that `move_part`, `shift`, `flip x`, rectangular `move`, and `set .` + `at` redraw all clear `BASE_STATIONARY` to `DISPLACED` / `EMPTY` / `NEWLY_PAINTED`, so even a `1px` rigid shift of `parent` yields $K^{\text{stay}}_F(J) == \emptyset$!).
     - **Rigid Socket Translation vs Non-Rigid Parent Deformation**:
       $$\operatorname{socket\_moved}(J) \iff \big(K_B(J) \ne \emptyset\big) \land \big(\operatorname{socket\_contacts}_{J}(M_B(u),\, K^{\text{stay}}_F(J)) < J.\text{min\_contact\_edges}\big)$$
       - *True socket movement* (rigid `move_part p`, `shift`, `flip x`, rectangular `move` covering $K_B(J)$, or manual erase-and-redraw moving the socket): $K^{\text{stay}}_F(J)$ loses contact capacity (`0 < min_contact_edges`) -> **`socket_moved(J) == True`**.
       - *Non-rigid parent deformation away from the socket* (e.g., upper `trunk` stretches `+4px` shifting `centroid(trunk)` by `-1.8px` while bottom root sockets stay `BASE_STATIONARY`, or inner palm swells `+3px` while outer claw socket stays `BASE_STATIONARY`): $K^{\text{stay}}_F(J) == K_B(J)$ retains `>= min_contact_edges` -> **`socket_moved(J) == False`**.
   - **Granular Pinning Policy (`joints.<j_id>.pin_policy`)**:
     - Schema: `{"mode": "none" | "whole_unit" | "tip_contact", "frames": "all" | [fid,...], "anchor_region": [x,y,w,h] | null}` (default `{"mode": "none"}`).
     - Let $P_{\text{pin},F}(u) \subseteq R_F(u)$ be the **permitted pinned pixel subset** on frame $F$:
       - `mode == "none"` or `F.id` not in `frames`: $P_{\text{pin},F}(u) = \emptyset$.
       - `mode == "whole_unit"` and `F.id in frames` (e.g., IK planted foot on stance frames `["f0","f1","f2"]`): $P_{\text{pin},F}(u) = R_F(u) \cap R_{\text{anchor}}$ (or all $R_F(u)$ if `anchor_region` is `null`), provided `joint-gap` with `M_F(p)` still passes.
       - `mode == "tip_contact"` and `F.id in frames` (requires non-null `anchor_region`, e.g., soil-planted root tip while upper root flexes with a squatting trunk): $P_{\text{pin},F}(u) = R_F(u) \cap R_{\text{anchor}}$.
     - Define unexcused stationary base pixels $R^*_F(u) = R_F(u) \setminus P_{\text{pin},F}(u)$, where $R_F(u) = \{c \in M_F(u) \mid \text{prov}[c] == \text{BASE\_STATIONARY}\}$ (immune to in-place recoloring!) and $D_F(u) = M_F(u) \setminus R_F(u)$.
   - **Attachment-Unit Behavior & Distal-Remnant Geodesic Algorithm**:
     - **Case 1 (`socket_moved(J) == True`)**:
       - If $|R^*_F(u)| == |M_F(u)| > 0$ (`D_F(u) == empty` and unpinned): emits **`WARN [left-behind]`**.
       - If $|R^*_F(u)| \ge 1$ and $|D_F(u)| \ge 1$ (`1+` unpinned pixels stayed `BASE_STATIONARY` while the rest moved): emits **`WARN [partial-left-behind]`** (regardless of connectivity, `min_contact_edges`, or color recoloring).
     - **Case 2 (`socket_moved(J) == False` — Stationary Socket, Including Parent Deformation)**:
       - **(2a) Stationary attachment unit (`D_F(u) == empty`)**: Completely valid (`0` warnings! When `trunk` squashes/stretches above a stationary shoulder/root socket, an unmoved limb/root on that stationary socket is valid).
       - **(2b) Active claw swing / curl on a stationary socket (`|D_F(u)| >= 1` and `|R^*_F(u)| >= 1`)**: Compute the base-frame geodesic graph distance $d_{\text{sock}}(c) \in \{0, 1, 2, \dots\}$ for every $c \in M_B(u)$ within $M_B(u)$ (`parts[u].connectivity`) starting from `0` at pixels directly contacting $K_B(J)$. Check **two** conditions on $R^*_F(u)$:
         1. **$R^*_F(u)$-Internal Socket-Component Rule**: Compute connected components of $R^*_F(u)$ **strictly within $R^*_F(u)$ alone (never bridging through $D_F(u)$!)**. Every component $C_{\text{rem}}$ of $R^*_F(u)$ MUST directly contact $K^{\text{stay}}_F(J)$! If a distal `1–2px` remnant $C_{\text{rem}}$ stayed at `(12, 17..18)` while middle claw pixels moved (`D_F(u)`) and bridged $C_{\text{rem}}$ back to a stationary proximal claw root `(12, 13)` touching `parent`, $C_{\text{rem}}$ is **disconnected from `parent` inside $R^*_F(u)$** -> emits **`WARN [partial-left-behind]`**!
         2. **Geodesic Branch-Tail Rule (Catches Un-Erased Stationary Strips Connected Inside $R^*_F(u)$)**: Let $d_{\text{attach}} = \min (\{0 \mid D_F(u) \text{ contacts } M_F(p)\} \cup \{d_{\text{sock}}(r) \mid r \in R^*_F(u) \text{ adjacent to } D_F(u)\})$ be the shallowest geodesic socket depth at which the moved/reshaped claw $D_F(u)$ branches off. In a legitimate distal curl (proximal shaft $d = 0..k$ stationary, tip $d > k$ curls -> $d_{\text{attach}} = k$, max depth in $R^*_F(u)$ is $k$) or full pivot rotation around a 1px root ($d=0$ stationary, $d_{\text{attach}} = 0$, max depth in $R^*_F(u)$ is $\le 1$), $R^*_F(u)$ contains no distal tail past $d_{\text{attach}} + 1$. If $\max_{r \in R^*_F(u)} d_{\text{sock}}(r) > d_{\text{attach}} + 1$ (meaning `D_F(u)` swung a new claw from near the root while leaving an un-erased stationary tail extending distally to the old tip!), those distal pixels ($d_{\text{sock}}(r) > d_{\text{attach}} + 1$) emit **`WARN [partial-left-behind]`**!
2. **Alternatives Considered**: (a) `||Δcentroid(parent)|| >= 1.0px` (rejected: false-positives whenever `trunk` squashes/stretches away from a stationary socket); (b) Checking connectivity of $R_F(u)$ inside $M_F(u)$ instead of $R^*_F(u)$ + geodesic depth (rejected: misses a distal remnant connected back to a stationary proximal root either via `D_F(u)` or via an un-erased stationary strip).
3. **Explicit Invariant**: `I_R4.1`: (a) When `socket_moved(J) == True`, $|R^*_F(u)| == 0$; (b) When `socket_moved(J) == False` and $|D_F(u)| \ge 1$, every component of $R^*_F(u)$ directly contacts $K^{\text{stay}}_F(J)$ and $\max_{r \in R^*_F(u)} d_{\text{sock}}(r) \le d_{\text{attach}} + 1$.
4. **Failure Cases**: (a) Hand moves `(0, -1)` leaving `1–2px` of claw on `trunk` (recolored, connected, `>=2` edges) -> `socket_moved == True`, `|R^*_F| == 2` -> `partial-left-behind`; (b) Hand stationary, claw swings from proximal root `(12,13)` while `1–2px` distal tip `(12,17..18)` stays on `trunk` connected back to `(12,13)` (either through moved middle pixels `D_F(u)` OR an un-erased stationary strip) -> `partial-left-behind`.
5. **Positive & Negative Regression Tests**:
   - *Negative*: `test_m1_r4_1_true_socket_move_catches_1_to_2px_recolored_remnant`, `test_m1_r4_1_distal_remnant_connected_to_proximal_root_touching_parent_fails` (tests **both** bridging through `D_F(u)` and un-erased Y-fork strip in `R_F(u)`), and `test_m1_r4_1_pinned_stance_frames_still_fail_left_behind_on_unpinned_jump_frame`.
   - *Positive*: `test_m1_r4_1_nonrigid_parent_squash_shifting_centroid_with_stationary_socket_passes` (`centroid(trunk)` shifts `>= 2.0px` while socket stays `BASE_STATIONARY` -> `0` warnings), `test_m1_r4_1_stationary_socket_legitimate_distal_tip_curl_passes`, and `test_m1_r4_1_tip_contact_pin_policy_allows_anchored_root_tip_during_trunk_squat`.

#### R4.2: Deterministic Maximum-Cardinality Hole Matching, Coverage Bounds & Dual `(8,4)/(4,8)` Connectivity
1. **Exact Design Decision**:
   - **Foreground / Background Jordan Dual Connectivity (`(c_fg, c_bg) in {(8, 4), (4, 8)}`)**:
     - For part $u$ with foreground connectivity $c_{\text{fg}} = \text{anatomy.parts}[u].\text{connectivity} \in \{8, 4\}$, background exterior floodfill and enclosed-hole component extraction MUST use the **topological dual** $c_{\text{bg}} = 4 \text{ if } c_{\text{fg}} == 8 \text{ else } 8$.
     - Specifically: pad `~M_F(u)` with a 1px `True` border `(H+2, W+2)`, flood-fill `~M_F(u)` from `(0, 0)` using **`c_bg`-connectivity** to mark `exterior_reachable`, and extract **`c_bg`-connected components** of `(~M_F(u)) & (~exterior_reachable[1:-1, 1:-1])` as $\mathcal{H}_F(u) = \{H_1, \dots, H_m\}$, ordered canonically by `(min_y, min_x)`.
     - Under `(c_fg=8, c_bg=4)`, a closed diagonal 8-connected outline diamond encloses its interior pixel (`c_bg=4` cannot leak diagonally from the exterior); under `(c_fg=4, c_bg=8)`, a diagonal corner opening between two 4-disconnected pixels is open to the exterior (`c_bg=8` reaches through the open diagonal notch, so it is **not** classified as an enclosed hole).
   - **Minimum Overlap / Coverage & Split / Merge Eligibility Rules**:
     - Transform each Frame-0 hole $H_{0,i} \in \mathcal{H}_0(u)$ by `flipped_x` (mirror across `W`) + `net_delta_F[u]` to obtain $\widehat{H}_{0,i}$. First discard any $H_j \in \mathcal{H}_F(u)$ completely contained inside an active frame-scoped `cavities` region.
     - **Merge Rejection Rule (`2+ -> 1` bridge breach)**: If a single Frame-$F$ hole $H_j$ has $|\operatorname{dilate}_8(\widehat{H}_{0,i}, 1) \cap H_j| \ge 1$ with **`>= 2` distinct** Frame-0 holes $\widehat{H}_{0,a}, \widehat{H}_{0,b}$ ($a \ne b$, where $H_j$ spans across both holes because the solid bridge between them was erased), $H_j$ is **marked ineligible for any 1-to-1 match** and fails `WARN [new-part-hole]` (`reason="merged-holes"`).
     - **Candidate Edge Eligibility $(i, j) \in E_{\text{valid}}$** (for non-merged $H_j$): Let $O^{\text{exact}}_{i,j} = |\widehat{H}_{0,i} \cap H_j|$, $O^{\text{dil}}_{i,j} = |\operatorname{dilate}_8(\widehat{H}_{0,i}, 1) \cap H_j|$, and $R^{\text{dil}}_{i,j} = |\widehat{H}_{0,i} \cap \operatorname{dilate}_8(H_j, 1)|$. Edge $(i, j)$ is valid **iff ALL three hold**:
       1. **Forward coverage**: $O^{\text{dil}}_{i,j} / |H_j| \ge 0.50$ (rejects 1px corner-kiss intersections on newly created holes!).
       2. **Reciprocal coverage & core anchor**: Either ($|\widehat{H}_{0,i}| == 1 \land |H_j| \le 2 \land O^{\text{dil}}_{i,j} == |H_j|$) OR ($O^{\text{exact}}_{i,j} \ge 1 \land R^{\text{dil}}_{i,j} / |\widehat{H}_{0,i}| \ge 0.50$).
       3. **Resize bound**: $0.25 \cdot |\widehat{H}_{0,i}| \le |H_j| \le \max(|\widehat{H}_{0,i}| + 2,\, 2 \cdot |\widehat{H}_{0,i}|)$.
   - **Deterministic Maximum-Cardinality, Maximum-Weight Bipartite Matching**:
     - Solve exact **maximum-cardinality bipartite matching** on $G = (\mathcal{H}_0(u), \mathcal{H}_F(u), E_{\text{valid}})$, breaking ties among maximum-cardinality matchings deterministically by maximizing $\sum_{(i,j)} (1000 \cdot O^{\text{exact}}_{i,j} + O^{\text{dil}}_{i,j})$ and canonical vertex index order `(i, j)` (implemented via exact augmenting-path min-cost max-flow on integer tuple weights in ~35 lines of pure stdlib Python).
     - **Lifecycle Summary**: *Translation* (`100%` overlap -> matched); *1px Deformation / Bounded Resize* (`>=50%` reciprocal dilated coverage within `[0.25x .. max(+2, 2x)]` -> matched); *Close* (`1 -> 0` -> `0` unmatched Frame-$F$ holes -> passes); *Split* (`1 -> 2+` -> 1-to-1 matching leaves `>=1` split fragment unmatched -> fails `new-part-hole`); *Merge* (`2+ -> 1` -> blocked by Merge Rejection Rule -> fails `new-part-hole`). Every unmatched $H_j \in \mathcal{H}_F(u)$ emits **`WARN [new-part-hole]`**.
2. **Alternatives Considered**: (a) Greedy largest-overlap matching (rejected: fails on 2-hole augmenting-path layouts where $\widehat{H}_{0,1}$ greedily takes $\widehat{H}_{0,2}$'s sole valid partner); (b) Any `>=1px` intersection (rejected: classifies a large new hole grazing a closed hole's 1px collar as the old hole); (c) Same `(8,8)` or `(4,4)` connectivity for foreground and background (rejected: violates discrete Jordan duality on diagonal corners).
3. **Explicit Invariant**: `I_R4.2`: Under `(c_fg, c_bg)` dual connectivity, `new-part-hole` passes on frame $F$ iff every non-`cavities` hole $H_j \in \mathcal{H}_F(u)$ is non-merged and covered by a deterministic maximum-cardinality matching $M^* \subseteq E_{\text{valid}}$ of size $|M^*| == |\mathcal{H}_F^{\text{non-cav}}(u)|$.
4. **Failure Cases**: (a) Greedy-trap 2-hole shift (`Ĥ_0,1` overlaps `H_1` by 5px & `H_2` by 4px; `Ĥ_0,2` overlaps only `H_1` by 4px) -> max-cardinality finds `|M^*| == 2` (`0` false positives where greedy failed!); (b) Closed `2x2` hole at `(10,10)` + new `4x4` hole at `(12,12)` touching `(12,12)` by `1px` (`1/16 < 0.50`) -> fails `new-part-hole`; (c) Splitting 1 hole into 2 or merging 2 eye holes across an erased bridge -> fails `new-part-hole`.
5. **Positive & Negative Regression Tests**:
   - *Negative*: `test_m1_r4_2_one_pixel_collar_graze_rejected_as_new_hole`, `test_m1_r4_2_hole_split_and_hole_merge_both_fail`, and `test_m1_r4_2_fill_a_open_b_same_count_fails`.
   - *Positive*: `test_m1_r4_2_max_cardinality_resolves_non_optimal_greedy_assignment`, `test_m1_r4_2_diagonal_exterior_duality_8_4_vs_4_8`, and `test_m1_r4_2_hole_translation_1px_wobble_and_close_pass`.

#### R4.3: Exact Pixel-Cell-Boundary Distance Metric for `separations` (`min_gap_px` & `max_distance_px`)
1. **Exact Design Decision**:
   - **Closed Unit Pixel-Cell Boundary Metric $d_{\text{cell}}$**: Model each pixel coordinate $(x, y) \in \mathbb{Z}^2$ as the closed unit square $[x, x+1] \times [y, y+1] \subset \mathbb{R}^2$ (measuring strictly between **pixel-cell boundaries**, NOT pixel centers). For any $p = (x_1, y_1) \in M_F(\text{child})$ and $q = (x_2, y_2) \in M_F(\text{parent})$:
     $$d_{\text{cell}}(p, q) = \sqrt{\max(0,\, |x_1 - x_2| - 1)^2 + \max(0,\, |y_1 - y_2| - 1)^2}, \qquad d_{\text{cell}}(M_C, M_P) = \min_{p \in M_C,\, q \in M_P} d_{\text{cell}}(p, q)$$
     - Overlapping pixels (`(10,10)` & `(10,10)`), orthogonally adjacent pixels (`(10,10)` & `(11,10)`), and diagonally corner-touching pixels (`(10,10)` & `(11,11)`) all share a boundary edge/vertex and therefore have **`d_cell == 0.0`** (`0` empty pixels between them).
     - Pixels separated along X or Y by `k` empty transparent cells (`k = 1, 2, 3, ...`, e.g. `(10,10)` and `(10 + k + 1, 10)`) have **`d_cell == float(k)`** (`1.0`, `2.0`, `3.0`, ...).
   - **Schema & Dual-Bound Enforcement on `separations` (`frames`)**:
     - Schema validation on `load_anatomy()`: `min_gap_px` is `int | float >= 0` (required); `max_distance_px` is `int | float | null`; if `max_distance_px is not None` and `max_distance_px < min_gap_px`, raises `AnatomyError("invalid-separation-bounds")`.
     - On every frame $F$ matching `separations.frames` (exempting `child` from `joint-gap`):
       1. **Minimum gap check**: If $d_{\text{cell}}(M_F(\text{child}), M_F(\text{parent})) < \text{min\_gap\_px}$, emits **`WARN [separation-gap-too-small]`** naming `frame_id`, `id`, `child`, `parent`, `d_cell`, and `min_gap_px`. (Thus `min_gap_px: 3` rejects gaps `0`, `1`, and `2`, and accepts `>= 3`!)
       2. **Maximum distance check**:
          - When `max_distance_px` is a number: if $d_{\text{cell}}(M_F(\text{child}), M_F(\text{parent})) > \text{max\_distance\_px}$, emits **`WARN [separation-distance-exceeded]`**.
          - **When `max_distance_px` is `null`**: Upper distance is **unbounded** (no upper-distance warning is emitted at any canvas distance, while `d_cell >= min_gap_px`, topology, and area checks remain active—supporting detached projectiles or shed leaves).
2. **Alternatives Considered**: (a) Center-to-center Euclidean distance $\sqrt{\Delta x^2 + \Delta y^2}$ (rejected: gives `1.0` for touching pixels with `0` gap and `1.414` for corner-touching pixels with `0` gap, off by `1` from pixel-art empty-cell counts); (b) Checking contact only when `min_gap_px >= 1` without comparing `d_cell < min_gap_px` (rejected: fails to enforce `min_gap_px >= 2`).
3. **Explicit Invariant**: `I_R4.3`: On every active separation frame $F$, $d_{\text{cell}}(M_F(\text{child}), M_F(\text{parent})) \ge \text{min\_gap\_px}$, and if $\text{max\_distance\_px} \ne \text{null}$, $d_{\text{cell}}(M_F(\text{child}), M_F(\text{parent})) \le \text{max\_distance\_px}$.
4. **Failure Cases**: With `min_gap_px: 2, max_distance_px: 3`: `gap = 0` (`d_cell=0.0`) and `gap = 1` (`d_cell=1.0`) fail `separation-gap-too-small`; `gap = 4` (`d_cell=4.0`) fails `separation-distance-exceeded`; `min_gap_px: 4, max_distance_px: 2` fails `invalid-separation-bounds` at load.
5. **Positive & Negative Regression Tests**:
   - *Negative & Boundary Suite*: `test_m1_r4_3_separation_gaps_0_1_2_3_and_max_distance_boundaries` (tests exact cell-boundary gaps `0`, `1`, `2`, `3`, `max_distance_px` inclusive pass, `max_distance_px + 1` fail, diagonal corner contact `d_cell == 0.0` failing `min_gap_px: 1`, and `invalid-separation-bounds`).
   - *Positive*: `test_m1_r4_3_max_distance_null_allows_unbounded_travel_while_enforcing_min_gap`.

#### R4.4: Trustworthy `expected_coverage_mask` Contract, Separate Preview Panels & Epistemic Honesty
1. **Exact Design Decision**:
   - **Exact Binary Silhouette Mask (`expected_coverage_mask`, `pixelsmith-mask v1`) vs Candidate Hints (`candidate_regions`)**:
     - `underpaint_contracts` replaces `required_coverage` with two distinct fields:
       1. `"candidate_regions": [[x, y, w, h], ...] | null` — **optional coarse bounding hints** used *only* by `pixelsmith layers propose` to highlight candidate overlap windows where `allowed_occluders` cross a hidden segment. Rectangles are **never** accepted as strict silhouette ground truth (`LayerError("rect-coverage-not-ground-truth")` if legacy/rect `required_coverage` is supplied).
       2. `"expected_coverage_mask": "underpaint/<layer>_expected.mask"` — **mandatory for `layers check --strict`, `anatomy lock --layers`, and `anim build --require-lock`** (`LayerError("missing-expected-coverage-mask")` if absent). Uses compact `pixelsmith-mask v1` text format (`size WxH`, `---`, `H` rows of `.` = not expected and `#` = expected hidden pixel of `segment` at Frame 0).
   - **Provenance of `expected_coverage_mask` (Preventing Circular Auto-Copy from `underpaint_grid`)**:
     - `expected_coverage_mask` defines the **intended hidden silhouette geometry** and is authored *prior to* or *independently of* painting `underpaint/<layer>.pgrid` (either hand-authored on the `.mask` grid or scaffolded as a silhouette-continuation draft by `pixelsmith layers propose` from `master.parts` + `candidate_regions`, **never** generated by thresholding `underpaint/<layer>.pgrid >= 0`!). Both `expected_coverage_mask` and `underpaint_grid` are hashed as separate entries in `anatomy.lock.json` (`Policy B`).
   - **Exact Frame-0 Set-Equality Validation ($M_{\text{up}} \equiv E_{\text{cov}}$)**:
     Let $E_{\text{cov}} = (\text{expected\_coverage\_mask} == \text{'\#'})$ and $M_{\text{up}} = (\text{underpaint\_grid}.\text{data} \ge 0)$:
     1. Every $p \in E_{\text{cov}}$ must satisfy $p \in M_0(\text{allowed\_occluders})$ and $C_{L,0}^{\text{vis}}[p] == -1$ (`LayerError("expected-coverage-outside-occluder")`).
     2. Missing underpaint pixels $E_{\text{cov}} \setminus M_{\text{up}} \ne \emptyset$ -> **`LayerError("underpaint-incomplete")`** naming exact `(x, y)` coordinates (catching even a `1px` missing exterior bark pixel!).
     3. Excess underpaint pixels $M_{\text{up}} \setminus E_{\text{cov}} \ne \emptyset$ -> **`LayerError("underpaint-exceeds-expected-coverage")`** naming exact `(x, y)` coordinates.
   - **Mandatory Separate Human-Review Preview Panels Before Rig Lock**:
     `pixelsmith layers preview <layers.json> -o <dir>` (required workflow step prior to `pixelsmith anatomy lock --layers`) renders **five separate, non-conflated panels** (both as a composite review sheet with coordinate rulers and individual PNGs):
     - *Panel 1*: Approved `master.pgrid`.
     - *Panel 2 — Expected Coverage Silhouette (`expected_coverage_mask` ONLY)*: Visible `L` silhouette in neutral gray + `E_cov` in solid amber over faint occluder outlines (lets the human verify contour continuity before looking at paint!).
     - *Panel 3 — Actual Underpaint (`underpaint_grid` ONLY) + Coverage Diff (`E_cov Δ M_up`)*: Actual painted underpaint colors, highlighting `E_cov \ M_up` in red and `M_up \ E_cov` in cyan.
     - *Panel 4 — Complete Layer `L` (`Visible L + Underpaint`, Foregrounds Hidden)*.
     - *Panel 5 — Frame-0 All-Layer Composite* (`0px` diff vs `master.pgrid`).
   - **Explicit Distinction: Automated Consistency vs Human-Validated Visual Ground Truth**:
     - *Automated verification* proves: (a) `M_up == E_cov` inside `allowed_occluders`, (b) `composite(visible, f0) == master.pgrid`, and (c) **runtime temporal/compositing consistency** via all-frame isolated replay (`C_{body,k} == C^{iso}_{body,k}`, proving foreground motions on `front_arms` never erase or corrupt `C_{body,0}` across frames `0..N-1`).
     - *Human visual review* of Panels 2 and 4 is the **sole source of visual ground truth**: if both `expected_coverage_mask` and `underpaint_grid` omit the same hypothetical bark pixel (or use ugly shading), automated checks see internal consistency, and only human visual inspection before locking `anatomy.lock.json` validates artistic correctness.
2. **Alternatives Considered**: (a) Rectangular `required_coverage` (rejected: forces open-air overpainting or misses curved silhouette edges); (b) Single combined underpaint preview without separate `expected_coverage_mask` panel (rejected: hides silhouette shape flaws under dark bark colors); (c) Claiming isolated replay proves visual ground-truth completeness (rejected: circular if Frame-0 underpaint omitted a pixel).
3. **Explicit Invariant**: `I_R4.4`: For every locked Multi-Layer rig, `expected_coverage_mask` exists, $E_{\text{cov}} \subseteq M_0(\text{allowed\_occluders}) \setminus M_{L,0}^{\text{vis}}$, $M_{\text{up}} \equiv E_{\text{cov}}$, and across all frames $k \in 0..N-1$, $C_{\text{body},k} \equiv C^{\text{iso}}_{\text{body},k}$.
4. **Failure Cases**: Supplying rectangles as `required_coverage` -> `rect-coverage-not-ground-truth`; omitting `expected_coverage_mask` under `--require-lock` -> `missing-expected-coverage-mask`; `underpaint/body.pgrid` missing 1 exterior pixel in `E_cov` -> `underpaint-incomplete`; painting 1 extra pixel outside `E_cov` -> `underpaint-exceeds-expected-coverage`.
5. **Positive & Negative Regression Tests**:
   - *Negative*: `test_m2_r4_4_rejects_rect_ground_truth_and_missing_or_mismatched_expected_coverage_mask` (tests `rect-coverage-not-ground-truth`, `missing-expected-coverage-mask`, 1px exterior `underpaint-incomplete`, and 1px `underpaint-exceeds-expected-coverage`).
   - *Positive*: `test_m2_r4_4_layers_preview_emits_separate_expected_and_actual_underpaint_panels_and_locks_both`.

---

## 6. Level 1 Specification: Canonical Schemas, Patch Table & Code Registry (M1)

### 6.1 Canonical `anatomy.json` Schema (`pixelsmith-anatomy/1`)

#### 6.1.1 Self-Validating Tree Enemy Example (Zero Duplicate Relationship Fields)
```json
{
  "schema": "pixelsmith-anatomy/1",
  "master": "master.pgrid",
  "parts_grid": "master.parts",
  "handedness": "character",
  "groups": {
    "right_arm": {"members": ["right_forearm", "right_hand", "right_claw_outer", "right_claw_middle", "right_claw_inner"]},
    "left_arm":  {"members": ["left_forearm", "left_hand", "left_claw_inner", "left_claw_middle", "left_claw_outer"]},
    "roots":     {"members": ["root_back", "root_left", "root_center", "root_right"]}
  },
  "parts": {
    "trunk":             {"parent": null,            "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
    "head_face":         {"parent": "trunk",         "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
    "canopy":            {"parent": "trunk",         "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
    "hanging_vines":     {"parent": "canopy",        "topology": {"mode": "multi", "max_components": 6}, "connectivity": 8},
    "root_back":         {"parent": "trunk",         "topology": {"mode": "multi", "max_components": 4}, "connectivity": 8},
    "root_left":         {"parent": "trunk",         "mirror_of": "root_right", "topology": "single", "connectivity": 8},
    "root_center":       {"parent": "trunk",         "topology": "single", "connectivity": 8},
    "root_right":        {"parent": "trunk",         "mirror_of": "root_left",  "topology": "single", "connectivity": 8},
    "right_forearm":     {"parent": "trunk",         "mirror_of": "left_forearm",      "topology": "single", "connectivity": 4},
    "right_hand":        {"parent": "right_forearm", "mirror_of": "left_hand",         "topology": "single", "connectivity": 4},
    "right_claw_outer":  {"parent": "right_hand",    "mirror_of": "left_claw_outer",   "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "forbidden_contacts": ["trunk", "group:roots"]},
    "right_claw_middle": {"parent": "right_hand",    "mirror_of": "left_claw_middle",  "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "forbidden_contacts": ["group:roots"]},
    "right_claw_inner":  {"parent": "right_hand",    "mirror_of": "left_claw_inner",   "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "forbidden_contacts": ["trunk", "group:roots"]},
    "left_forearm":      {"parent": "trunk",         "mirror_of": "right_forearm",     "topology": "single", "connectivity": 4},
    "left_hand":         {"parent": "left_forearm",  "mirror_of": "right_hand",        "topology": "single", "connectivity": 4},
    "left_claw_inner":   {"parent": "left_hand",     "mirror_of": "right_claw_inner",  "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "forbidden_contacts": ["trunk", "group:roots"]},
    "left_claw_middle":  {"parent": "left_hand",     "mirror_of": "right_claw_middle", "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "forbidden_contacts": ["trunk", "group:roots"]},
    "left_claw_outer":   {"parent": "left_hand",     "mirror_of": "right_claw_outer",  "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "forbidden_contacts": ["trunk", "group:roots"]}
  },
  "joints": {
    "j_head":              {"child": "head_face",         "connectivity": 4, "min_contact_edges": 4},
    "j_canopy":            {"child": "canopy",            "connectivity": 4, "min_contact_edges": 6},
    "j_vines":             {"child": "hanging_vines",     "connectivity": 8, "min_contact_edges": 2},
    "j_root_back":         {"child": "root_back",         "connectivity": 8, "min_contact_edges": 2},
    "j_root_left":         {"child": "root_left",         "connectivity": 4, "min_contact_edges": 2, "pin_policy": {"mode": "tip_contact", "frames": "all", "anchor_region": [18, 114, 24, 10]}},
    "j_root_center":       {"child": "root_center",       "connectivity": 4, "min_contact_edges": 2, "pin_policy": {"mode": "tip_contact", "frames": "all", "anchor_region": [42, 115, 28, 10]}},
    "j_root_right":        {"child": "root_right",        "connectivity": 4, "min_contact_edges": 2, "pin_policy": {"mode": "tip_contact", "frames": "all", "anchor_region": [70, 114, 30, 10]}},
    "j_right_shoulder":    {"child": "right_forearm",     "connectivity": 4, "min_contact_edges": 3, "anchor_box": [42, 62, 10, 14], "allowed_contact": [40, 62, 14, 16]},
    "j_right_wrist":       {"child": "right_hand",        "connectivity": 4, "min_contact_edges": 3, "anchor_box": [32, 81, 14, 6],  "allowed_contact": [30, 81, 18, 8]},
    "j_right_claw_outer":  {"child": "right_claw_outer",  "connectivity": 4, "min_contact_edges": 2},
    "j_right_claw_middle": {"child": "right_claw_middle", "connectivity": 4, "min_contact_edges": 2},
    "j_right_claw_inner":  {"child": "right_claw_inner",  "connectivity": 8, "min_contact_edges": 2},
    "j_left_shoulder":     {"child": "left_forearm",      "connectivity": 4, "min_contact_edges": 3, "anchor_box": [76, 72, 10, 14], "allowed_contact": [74, 72, 14, 16]},
    "j_left_wrist":        {"child": "left_hand",         "connectivity": 4, "min_contact_edges": 3, "anchor_box": [90, 84, 14, 6],  "allowed_contact": [88, 84, 18, 8]},
    "j_left_claw_inner":   {"child": "left_claw_inner",   "connectivity": 8, "min_contact_edges": 2},
    "j_left_claw_middle":  {"child": "left_claw_middle",  "connectivity": 4, "min_contact_edges": 2},
    "j_left_claw_outer":   {"child": "left_claw_outer",   "connectivity": 4, "min_contact_edges": 2}
  },
  "overlaps": [
    {"id": "ov_mid_claw_trunk", "occluder": "right_claw_middle", "behind": "trunk", "region": [34, 100, 8, 7], "coordinate_space": "behind_master"}
  ],
  "separations": [],
  "occlusions": [],
  "cavities": []
}
```

#### 6.1.2 Full Schemas, Coordinate Spaces & Frame-Scoping for `overlaps`, `separations`, `occlusions` & `cavities`

| Rule Block | Required & Optional Fields | Coordinate Space / Metric | Frame-Scoped Validation Behavior |
|---|---|---|---|
| **`overlaps`** | `{"id": str, "occluder": part_or_group, "behind": part_id, "region": [x,y,w,h], "coordinate_space": "behind_master", "frames": "all" \| [fid,...]}` | `"behind_master"`: `[x,y,w,h]` authored in `master` canvas space anchored to `behind`; mirrored (`[W-(x+w), y, w, h]`) if `flipped_x` is True, then translated by `+ net_delta_F[behind]`. | Active on `frames` (default `"all"`): populates `VacatedLedger` `E(p) = {behind}` when `occluder` vacates `p in R_eff`, and exempts `(occluder, behind)` inside `R_eff` from `forbidden-contact`. |
| **`separations`** | `{"id": str, "child": part_id, "frames": "all" \| [fid,...], "min_gap_px": int\|float (>=0), "max_distance_px": int\|float\|null}` | Closed unit pixel-cell boundary Euclidean distance $d_{\text{cell}}(M_F(\text{child}), M_F(\text{parent})) = \min \sqrt{\max(0,|\Delta x|-1)^2 + \max(0,|\Delta y|-1)^2}$ (`R4.3`). | Active ONLY on `frames` (`max_distance_px < min_gap_px` -> `invalid-separation-bounds`): exempts `child` from `joint-gap`; enforces **`d_cell >= min_gap_px`** (`separation-gap-too-small`) AND, when `max_distance_px != null`, **`d_cell <= max_distance_px`** (`separation-distance-exceeded`; unbounded above when `null`). |
| **`occlusions`** | `{"id": str, "part": part_id, "occluded_by": part_id, "frames": [fid,...], "region": [x,y,w,h], "coordinate_space": "occluder_master", "complete_occlusion": bool, "bridges_parent_joint": bool, "bridges_topology": bool}` | `"occluder_master"`: `[x,y,w,h]` in `master` space anchored to `occluded_by`; mirrored if `flipped_x` is True (swapping `part`/`occluded_by` via `mirror_of`), then translated by `+ net_delta_F[occluded_by]`. | Active ONLY on `frames` (`"all"` forbidden): (1) requires `|M_F(occluded_by) & R_eff| >= 1` else `invalid-occlusion`; (2) exempts up to `|M_F(occluded_by) & R_eff|` px from `part-area-drift` (and `missing-attachment-unit` iff `complete_occlusion: true`); (3) bridges `joint-gap` / `topology` across `M_F(occluded_by) & R_eff` when respective booleans are `true`. |
| **`cavities`** | `{"id": str, "part": part_id, "frames": [fid,...], "region": [x,y,w,h], "coordinate_space": "part_master"}` | `"part_master"`: mirrored on `flipped_x`, translated by `+ net_delta_F[part]`. | Exempts intentional frame-scoped interior openings (e.g., roaring mouth cavity opening on `f1..f2`) completely contained in `R_eff` from `new-part-hole`. |

### 6.2 Exhaustive Patch Operation Semantics Table (M1 & M2)

| Command / Directive | `ColorGrid` (`C`) | `PartGrid` (`P`), `SegmentGrid` (`S`), `prov`, `net_delta` & `VacatedLedger` | Collisions & Errors |
|---|---|---|---|
| `layer <L>` / `layer -` | No change | *(M2 only)* Sets/clears active target layer `<L>` for coordinate ops (`at`, `set`, `fill`, `move`, `copy`, `replace`). Rejected in M1 (`PatchError`). | Unknown `<L>` or unscoped coord op in M2 -> `unscoped-coord-op-in-multilayer`. |
| `own <part> [--reown]` / `own -` | No change | Sets/clears active `<part>` ownership (and optional `--reown` permission) for `at`, `set`, `fill`, `copy`. Ignored by `move`, `move_part`, `move_segment`, `shift`, `flip x`. | Unknown `<part>` -> `PatchError`; in M2 if `<part>` has no segment on active `<L>` -> `part-not-on-layer`. |
| `set X,Y .` / `fill X,Y,W,H .` | `C = -1` | `P = NONE (-1)` (`S = -1`), `prov = EMPTY`; records `edited_coords` & `explicitly_erased`. | Out-of-bounds -> `PatchError`. |
| `set X,Y C` / `fill X,Y,W,H C` (`C != '.'`, `[--reown]`) | `C = color` | On `P == -1` or `-2`: requires `own <A>` (sets `P = A`, `S = seg(A,L)`, `prov = NEWLY_PAINTED`), else sets `P = UNKNOWN (-2)` (`S = -2`). On `P == A >= 0`: with `own -` or `own A`, keeps `P = A` and **keeps `prov`** (`BASE_STATIONARY` preserved!); with `own B` (`B != A`), requires `--reown` (`P = B`, `prov = NEWLY_PAINTED`). | `P == -2` -> `WARN [unowned-pixels]`; `own B` on `P == A` (`B != A`) without `--reown` -> `PatchError: ownership-reassignment-conflict`. |
| `at X,Y [--reown]` + rows | `.` no-op, `~` keep, `C` write | `.` and `~` preserve `(P, S, prov)`. `C` follows the exact `set`/`fill` ownership, `--reown`, and `prov` rules per written cell. Multi-part regions use separate `own A` + `at` (`~` mask) + `own B` + `at`. | Same as `set`/`fill`. |
| `replace A B` | `C[C==A] = B` | If `B != '.'`: preserves `(P, S, prov)` everywhere (`BASE_STATIONARY` preserved!). If `B == '.'`: clears `(P, S)` to `-1` and `prov = EMPTY` where `C == A`. | `A == '.'` -> existing `PatchError`. |
| `shift DX,DY` | Shifts opaque by `(DX,DY)` | `(0,0)` is no-op. Else shifts `(P[, S])` identically (`UNKNOWN` preserved, uncovered = `NONE`), sets `prov = DISPLACED`, increments `net_delta[u]` & `delta_step[u]` for all shifted parts; `VacatedLedger` unchanged. | Off-canvas opaque pixel -> `PatchError`; inline `as` -> `PatchError`. |
| `flip x` | `C[:, ::-1]` | Mirrors `P[:, ::-1]` (and `S_L[:, ::-1]` in place per layer `L` in M2 — **zero cross-layer transfer**), toggles `flipped_x`, sets `prov = DISPLACED`, swaps `mirror_of` / same-layer `mirror_segment` pairs. | M2 `mirror_of != null` with `mirror_segment == null` on occupied cel -> `PatchError: flip-missing-mirror-segment`. |
| `move X,Y,W,H by DX,DY [--over]` | Clears `R_src` to `-1`, pastes `C_buf >= 0` at `R_dst` | `(0,0)` is no-op. Else clears `R_src` (`P = -1`, `prov = EMPTY`, logs `C_buf >= 0 & P_buf >= 0` in `vacated`), ignores `NONE` in `C_buf`, carries `P_buf` (including `UNKNOWN`) 1-to-1 to `R_dst` (`prov = DISPLACED`). Whole-part selection updates `net_delta`; partial selection marks non-rigid (if `is_attachment_unit`, flags `split-part-move`). | Cross-part occupied `R_dst` without `--over` -> `PatchError: move-collision`; unscoped in M2 -> `unscoped-coord-op-in-multilayer`. |
| `copy X,Y,W,H to X2,Y2 [as <T>] [--over]` | Pastes `C_buf >= 0` at `X2,Y2` | 5-case contract (`5A.3`): single non-attachment part keeps ID; multi-part/`UNKNOWN` requires `as`/`own`; sets `prov = NEWLY_PAINTED`. | `duplicate-attachment-copy`, `ambiguous-multipart-copy`, `copy-collision` -> `PatchError`. |
| `move_part <id> by DX,DY (--with-children \| --self-only) [--over \| --under]` | Lifts mask `M` across owning grid/layers, writes at `M+(DX,DY)` | Simultaneous subtree lift (`prov` on `M` -> `EMPTY`, placed -> `DISPLACED`), logs `vacated` (M1 / intra-layer), increments `net_delta` & `delta_step` for moved part(s). | Off-canvas, missing mode flag, or cross-part collision without `--over`/`--under` -> `PatchError: move-part-collision`. |
| `move_segment <seg_id> by DX,DY [--over \| --under]` | *(M2 only)* Lifts `S_L == seg_id` on `L = layer(seg_id)` | Moves `(C_L, P_L, S_L)` for `seg_id` on `L` (`prov = DISPLACED`), marks `part(seg_id)` non-rigidly deformed unless `K(part) == 1`. | Off-canvas or collision on `L` without `--over`/`--under` -> `PatchError`. |
| `restore <U> from <S> [in X,Y,W,H]` & `expose X,Y,W,H` | `restore` fills `-1` vacated cells from `C_S[p - d]` | Enforces rigid-offset lookup `p_src = p - (net_delta_cur[U] - net_delta_S[U])`, sets `P = U`, `prov = DISPLACED`. `expose` marks `VALID_TRANSPARENT`. | `restore-source-not-owner`, `restore-stale`, `restore-ambiguous`. |

### 6.3 Complete Canonical Error & Lint Finding Code Registry

| Code | Kind / Stage | Trigger Condition |
|---|---|---|
| `ai-approval-field-forbidden` | `AnatomyError` / `LayerError` | `anatomy.json` or `layers.json` contains `"approved"` / `"approval*"` key |
| `duplicate-relationship-field` / `part-in-multiple-groups` / `root-part-cannot-have-parent-joint` / `duplicate-child-joint` / `missing-joint-or-separation` / `empty-joint-anchor` / `invalid-separation-bounds` | `AnatomyError` (load) | Schema violation (`parts.group`, `joints.parent`, multi-group part, missing joint/separation, empty `anchor_box`, or `max_distance_px < min_gap_px`) |
| `unknown-frame-in-anatomy-rule` | `SpecError` (`load_spec`) | `overlaps`, `separations`, `occlusions`, `cavities`, or `pin_policy` names a frame ID absent from `spec.frames` |
| `frame0-ownership-mismatch` | `AnatomyError` (`anatomy check`) | `(master.data >= 0) != (parts.data >= 0)` or `UNKNOWN` present in Frame 0 |
| `missing-frame-parts` | `WARN` (resolve/lint) | Full-grid frame (`fs.grid`) in anatomy-enabled spec lacks `"parts": "<file>.parts"` |
| `unowned-pixels` / `unowned-segments` | `WARN` (frame lint) | Any opaque pixel has `PartGrid == UNKNOWN (-2)` or `SegmentGrid == UNKNOWN (-2)` |
| `ownership-reassignment-conflict` | `PatchError` | `own <B>` (`B != A`) writes onto already-owned pixel of `A` without `--reown` (`R3.6`) |
| `missing-attachment-unit` | `WARN` (frame lint) | `is_attachment_unit` non-empty in `master` has `0` pixels without active `complete_occlusion: true` |
| `part-area-drift` | `WARN` (frame lint) | Part area changes beyond `area_tolerance` vs `master` outside active `occlusions` (`N2`) |
| `new-part-hole` | `WARN` (frame lint) | Under `(c_fg, c_bg)` dual connectivity, hole $H_j \in \mathcal{H}_F(u)$ merges `>=2` Frame-0 holes or is left unmatched by max-cardinality matching on $E_{\text{valid}}$ (`R4.2`) |
| `joint-gap` / `wrong-contact-zone` | `WARN` (frame lint) | Valid edges in `parent`-translated `allowed_contact` `< min_contact_edges` (without / with out-of-zone contact) |
| `separation-gap-too-small` / `separation-distance-exceeded` | `WARN` (frame lint) | Closed-cell boundary distance $d_{\text{cell}} < \text{min\_gap\_px}$ or $d_{\text{cell}} > \text{max\_distance\_px}$ (`R4.3`) |
| `wrong-parent` / `forbidden-contact` | `WARN` (frame lint) | Detached child touches non-parent, or part touches `forbidden_contacts` (excluding M2 higher-`z` over lower-`z` pass-over) |
| `left-behind` / `partial-left-behind` | `WARN` (frame lint) | Unpinned `R^*_F(u)` non-empty when `socket_moved(J) == True`, or violates $R^*_F(u)$-socket-contact / geodesic `d_sock <= d_attach + 1` when `socket_moved(J) == False` (`R4.1`) |
| `topology-change` / `invalid-occlusion` | `WARN` (frame lint) | Component count exceeds `"single"` / `max_components`, or declared `occlusions` has `0` `occluded_by` px in `R_eff` |
| `unrestored-vacated` / `restore-ambiguous` | `WARN` (frame lint) | Vacated `-1` pixel has `|E(p)| == 1` (`unrestored-vacated`) or `|E(p)| > 1` (`restore-ambiguous`) |
| `restore-source-not-owner` / `restore-stale` | `PatchError` | `restore U from S` where `P_S[p-d] != U`, or `U` flipped/deformed/edited at `p-d` since `S` |
| `duplicate-attachment-copy` / `ambiguous-multipart-copy` | `PatchError` | `copy` duplicates an existing attachment unit or copies multi-part/`UNKNOWN` source without `as`/`own` |
| `copy-collision` / `move-collision` / `move-part-collision` | `PatchError` | Cross-part destination overwrite on `copy`, rectangular `move`, or `move_part` without `--over` (`--under`) |
| `split-part-move` | `WARN` (frame lint) | Rectangular `move` partially slices through an `is_attachment_unit` |
| `lock-invalidated` | `WARN` (`--require-lock`) | Missing `anatomy.lock.json`, M1 lock used on M2 spec, or canonical SHA-256 mismatch on any locked rig/coverage file (`R3.5`, `R4.4`) |
| `duplicate-layer-z` / `unsupported-layer-opacity` | `LayerError` (M2 load) | Duplicate `z` or `opacity != 255` in `pixelsmith-layers/1` |
| `unmapped-part-in-layers` / `missing-segments-grid-for-split-part` / `segment-multi-layer` / `duplicate-part-segment-on-layer` / `segment-part-mismatch` | `LayerError` (M2 load) | Missing part mapping, split part ($K(u)>1$) without `segments_grid`, duplicate `(part, layer)` segment, or $\pi(S) \ne P$ (`R3.3`) |
| `cross-layer-mirror-segment-forbidden` / `flip-missing-mirror-segment` | `LayerError` / `PatchError` | `mirror_segment` crosses layers at load, or `flip x` run on `mirror_of != null` segment lacking same-layer `mirror_segment` (`R3.4`) |
| `unscoped-coord-op-in-multilayer` / `part-not-on-layer` | `PatchError` (M2 patch) | Coordinate op (`move`/`copy`/`set`/`fill`/`at`/`replace`) run without `layer <L>` in M2, or `own <part>` not on `<L>` |
| `rect-coverage-not-ground-truth` / `missing-expected-coverage-mask` / `expected-coverage-outside-occluder` / `underpaint-outside-occluder` / `underpaint-overwrites-visible` / `invalid-underpaint-occluder` / `underpaint-incomplete` / `underpaint-exceeds-expected-coverage` / `composite-mismatch-f0` | `LayerError` (M2 check) | Frame-0 `expected_coverage_mask` validation (`R4.4`), underpaint occluder bounds, or `composite(f0) == master` failure |
| `hidden-layer-body-mismatch` / `segment-seam-gap` | `WARN` / `LayerError` (M2) | `--hide-layer` frame differs by `>=1px` in mask or color from isolated-replay `C^{iso}_{body,k}`, or split-part seam separates |

---

## 7. Level 2 Specification: `layers.json`, `.segments`, `.mask` & Underpainting (M2)

### 7.1 Self-Validating Tree Enemy `layers.json` (5 Layers, 18 Segments, Exact `expected_coverage_mask`)

In `claw_reach_layered` (non-flipping), each of the 18 parts maps 1-to-1 to one segment (`K(u) == 1`, `"segments_grid": null`), same-layer roots pair via `mirror_segment` on `body`, and `underpaint_contracts` separates coarse `candidate_regions` scaffolding hints from the mandatory `expected_coverage_mask` (`R4.4`):

```json
{
  "schema": "pixelsmith-layers/1",
  "anatomy": "anatomy.json",
  "segments_grid": null,
  "layers": [
    {"id": "back_roots",    "name": "Back Roots",    "z": 10, "visible": true, "opacity": 255},
    {"id": "back_limbs",    "name": "Back Limbs",    "z": 20, "visible": true, "opacity": 255},
    {"id": "body",          "name": "Body / Trunk",  "z": 30, "visible": true, "opacity": 255},
    {"id": "front_arms",    "name": "Front Arms",    "z": 40, "visible": true, "opacity": 255},
    {"id": "front_details", "name": "Front Details", "z": 50, "visible": true, "opacity": 255}
  ],
  "segments": {
    "seg_root_back":         {"part": "root_back",         "layer": "back_roots"},
    "seg_left_forearm":      {"part": "left_forearm",      "layer": "back_limbs"},
    "seg_left_hand":         {"part": "left_hand",         "layer": "back_limbs"},
    "seg_left_claw_inner":   {"part": "left_claw_inner",   "layer": "back_limbs"},
    "seg_left_claw_middle":  {"part": "left_claw_middle",  "layer": "back_limbs"},
    "seg_left_claw_outer":   {"part": "left_claw_outer",   "layer": "back_limbs"},
    "seg_trunk":             {"part": "trunk",             "layer": "body"},
    "seg_head_face":         {"part": "head_face",         "layer": "body"},
    "seg_canopy":            {"part": "canopy",            "layer": "body"},
    "seg_root_left":         {"part": "root_left",         "layer": "body", "mirror_segment": "seg_root_right"},
    "seg_root_center":       {"part": "root_center",       "layer": "body"},
    "seg_root_right":        {"part": "root_right",        "layer": "body", "mirror_segment": "seg_root_left"},
    "seg_right_forearm":     {"part": "right_forearm",     "layer": "front_arms"},
    "seg_right_hand":        {"part": "right_hand",        "layer": "front_arms"},
    "seg_right_claw_outer":  {"part": "right_claw_outer",  "layer": "front_arms"},
    "seg_right_claw_middle": {"part": "right_claw_middle", "layer": "front_arms"},
    "seg_right_claw_inner":  {"part": "right_claw_inner",  "layer": "front_arms"},
    "seg_hanging_vines":     {"part": "hanging_vines",     "layer": "front_details"}
  },
  "underpaint_contracts": [
    {
      "layer": "body",
      "segment": "seg_trunk",
      "underpaint_grid": "underpaint/body.pgrid",
      "underpaint_segments": null,
      "allowed_occluders": ["seg_right_forearm", "seg_right_hand", "seg_right_claw_middle", "seg_right_claw_inner", "seg_hanging_vines"],
      "candidate_regions": [[42, 64, 12, 20], [34, 100, 8, 7]],
      "expected_coverage_mask": "underpaint/body_expected.mask"
    }
  ]
}
```

### 7.2 `.segments` (`pixelsmith-segments v1`) & `.mask` (`pixelsmith-mask v1`) Grid Formats
1. **Mandatory Split-Part `.segments` Grid (`R3.3`)**: Required whenever any part has $K(u) > 1$ (including asymmetric rigs with same-layer `_front`/`_back` `mirror_segment` pairs): header `pixelsmith-segments v1`, `size WxH`, `segments`, `. none`, `? unknown`, `<char> <segment_id>`, `---`, `H` rows of `W` chars satisfying $\pi(S[p]) == P[p]$.
2. **Mandatory Exact Expected-Hidden-Coverage `.mask` Grid (`R4.4`)**: Header `pixelsmith-mask v1`, `size WxH`, `---`, `H` rows of `.` (not expected) and `#` (expected hidden pixel of `segment` behind `allowed_occluders` at Frame 0). Validated for exact equality $M_{\text{up}} \equiv E_{\text{cov}}$ (`underpaint-incomplete` / `underpaint-exceeds-expected-coverage`) and displayed separately from `underpaint_grid` in `layers preview`.

---

## 8. Two-Stage Rig Check, Five-Panel Preview & Integrity Lock (`anatomy.lock.json` — Policy B)

1. **Stage 1 (`pixelsmith anatomy check` / `pixelsmith layers check --strict`)**: Rejects schema errors, Frame-0 `.parts`/`.segments` mismatches, Frame-0 joint/hole/separation failures, missing or mismatched `expected_coverage_mask` ($M_{\text{up}} \ne E_{\text{cov}}$), and `composite(visible, f0) != master` before generating review sheets.
2. **Stage 2 (`pixelsmith anatomy preview` / `pixelsmith layers preview` -> Human Visual Ground-Truth Review -> `pixelsmith anatomy lock`)**:
   - Renders false-color anatomy/segment rulers, socket/attachment labels, and the **5 separate M2 panels** (`R4.4`: Master, **Expected Coverage Silhouette ONLY**, **Actual Underpaint + Coverage Diff**, Complete Foregrounds-Hidden Layer, and Frame-0 Composite).
   - Human visual review of Panels 2 and 4 establishes **visual ground-truth correctness** of the hidden silhouette and shading (which automated replay cannot prove on its own).
   - `pixelsmith anatomy lock` writes `anatomy.lock.json` (`pixelsmith-rig-lock/1`) hashing `master.pgrid`, `anatomy.json`, `master.parts`, and (when M2 is bound) `layers.json`, optional `master.segments`, `expected_coverage_mask` files, and `underpaint/*`. Checked via `--require-lock` (`WARN [lock-invalidated]`).

---

## 9. Level 3 Specification: Layered Export & Experimental `.aseprite` Delivery (M3)

- **M3-A (`layers/<layer_id>/frame_NNN.png` + `manifest.json` + `layers/import_aseprite.lua`)**: Emitted automatically on Multi-Layer `anim build` alongside preserved `NAME.png`, `NAME.json`, and `NAME.gif`. Automated verifier asserts `0` RGBA pixel difference between `composite(visible_layers, k)` and `frames/NAME_kk.png` across every frame `0..N-1` (guaranteed exact since `opacity == 255`).
- **M3-B (`--aseprite-experimental` -> `NAME.aseprite`)**: Stdlib 32bpp RGBA writer (`0xA5E0` header, `0xF1FA` frames, `0x2004` layers, `0x2005` zlib cels omitting `0x2005` on completely empty cels per `ase-file-specs.md`, `0x2007` sRGB, `0x2019`+`0x0004` palette, `0x2018` tags). Verified in Task M3.2 against a **separate-session spec parser** (`tests/aseprite_verify.py`) + MIT-clean programmatic byte conformance vectors + `@pytest.mark.skipif(shutil.which("aseprite") is None)` CLI reopen test. Kept opt-in behind `--aseprite-experimental` until a human opens and confirms a generated file in commercial Aseprite.

---

## 10. Three-Milestone Implementation Plan (With Per-Subtask Acceptance Gates)

> **Sequential Milestone & Git Rules**: Work directly on `main`; keep M1, M2, and M3 in separate commits; **never start M2 before M1 passes all automated checks AND human GIF review of `claw_reach.gif`**; never start M3 before M2 acceptance.

### Milestone 1: Semantic Anatomy & Flat Animation Mode (Size: **L**, ~990 src LOC / ~720 test LOC)
- **Dependencies**: 217-test baseline.
- **Files**: `[NEW] src/pixelsmith/anatomy.py`, `[MODIFY] src/pixelsmith/{patch,anim,animlint,cli}.py`, `[NEW] tests/test_anatomy_m1.py`, `[NEW] tests/fixtures/syn_3claw/*`, `[NEW] evals/corpus/anatomy_held_out/*`, `[NEW] examples/tree_enemy/{anatomy.json,master.parts,anatomy.lock.json,anims/claw_reach/*}`.
- **CLI Changes**: `pixelsmith anatomy check|preview|lock`, and `--require-lock` on `pixelsmith anim lint` / `pixelsmith anim build`.
- **Sub-tasks & Runnable Acceptance Checks**:
  - **M1.0 (Spike & Blind Frozen Corpus — Size `S`)**: (a) In a separate zero-context session without check-code tuning, author and SHA-256-freeze `evals/corpus/anatomy_held_out/` (`8` clips across `>=3` sprites, including `>=2` legitimate squash/stretch & rotational deformation clips + `4` structural defects) and commit `baseline_anatomy_v0_2_0.json`. (b) Label `examples/tree_enemy/master.parts` and prototype `claw_reach` + 1 squash/stretch key frame (`A5`). *Check*: `python -m pytest tests/test_evals.py -q` -> exits `0`.
  - **M1.1 (Canonical Schema `R3.7`, `.parts`, Policy-B `anatomy.lock.json` `R3.5` & `syn_3claw` Fixture — Size `M`)**: Implement single-source `AnatomySpec` (`anchor_box`, `pin_policy`, `overlaps`, `separations`, `occlusions`, `cavities`), `PartGrid`, Frame-0 check, false-color preview, and `--require-lock`. *Check*: `python -m pytest tests/test_anatomy_m1.py -k "schema or lock" -q && pixelsmith anatomy check examples/tree_enemy/anatomy.json` -> exits `0`.
  - **M1.2a (Complete Patch Ownership `R3.6`, `prov` Grid, `move_part` & `flip x` — Size `M`)**: Implement `own [--reown]`, `move_part`, `prov` (`BASE_STATIONARY`/`DISPLACED`/`NEWLY_PAINTED`), `net_delta` translation, and deterministic legacy `move`/`shift`/`replace`/`set`/`fill`/`at`/`flip x`. *Check*: `python -m pytest tests/test_anatomy_m1.py -k "patch_core or flip or move_part or r3_6" -q` -> exits `0`.
  - **M1.2b (`copy` 5-Case Contract, `VacatedLedger` & Rigid-Translated `restore` — Size `M`)**: Implement 5-case `copy` + duplicate-attachment guard, 4-state `VacatedLedger`, `expose`, and rigid-translated `restore`. *Check*: `python -m pytest tests/test_anatomy_m1.py -k "copy or restore or vacated" -q` -> exits `0`.
  - **M1.3 (Socket-Anchor Remnants `R4.1`, Max-Cardinality Dual-Connectivity Holes `R4.2`, Cell-Boundary Separations `R4.3`, `part-area-drift` & 4x–8x Crops — Size `M`)**: Wire all Level 1 checks + `out/anatomy/` crops (confirming every negative fixture fails first, then passes). *Check*: `python -m pytest tests/test_anatomy_m1.py -q` -> exits `0` (`0` regressions on 217 baseline tests).
  - **M1.4 (CLI, `claw_reach` Prototype & One-Shot Held-Out Evaluation — Size `S`)**: Build `examples/tree_enemy/anims/claw_reach/`, run one-shot untuned evaluation on `evals/corpus/anatomy_held_out/` (fallback if clean/deformation false positives `> 1/4`), and present `claw_reach.gif` for human review before starting M2. *Check*: `pixelsmith anim build examples/tree_enemy/anims/claw_reach/spec.json -o $env:TEMP\m1_out --strict --require-lock && python -m pytest -q` -> exits `0`.
- **Rollback**: `git revert <m1-commit>`.

### Milestone 2: Render Layers & Underpainting (Size: **L**, ~760 src LOC / ~600 test LOC)
- **Dependencies**: Milestone 1 accepted (tests + human `claw_reach.gif` sign-off).
- **Files**: `[NEW] src/pixelsmith/layers.py`, `[MODIFY] src/pixelsmith/{anatomy,patch,anim,cli}.py`, `[NEW] tests/test_layers_m2.py`, `[NEW] examples/tree_enemy/{layers.json,underpaint/body_expected.mask,underpaint/body.pgrid,anims/claw_reach_layered/*}`.
- **CLI Changes**: `pixelsmith layers propose|check|preview`, and repeatable `--hide-layer <layer_id>` on `anim build` / `anim lint` (writing to `<out>/hidden_<slug>/`).
- **Sub-tasks & Runnable Acceptance Checks**:
  - **M2.1 (`layers.json`, Mandatory `.segments` Grid `R3.3`, `expected_coverage_mask` `R4.4`, 5-Panel Preview & Frame-0 Composite — Size `M`)**: Load 5-layer / 18-segment stack, enforce mandatory `segments_grid` when $K(u)>1$ and $\pi(S)==P$, enforce $M_{\text{up}} \equiv E_{\text{cov}}$ (`underpaint-incomplete` / `underpaint-exceeds-expected-coverage`) + `composite(visible, f0) == master`, implement 5-panel `layers preview` (Expected Coverage separate from Actual Underpaint) and `anatomy lock --layers`. *Check*: `pixelsmith layers check examples/tree_enemy/layers.json --strict && python -m pytest tests/test_layers_m2.py -k "f0 or underpaint or segments or r4_4" -q` -> exits `0`.
  - **M2.2 (Multi-Layer Patch Inheritance, In-Place Same-Layer `flip x` `R3.4`, M2 Contact Domains & Isolated-Replay `--hide-layer` `R3.8` — Size `M`)**: Per-layer `(C_L, P_L, S_L)` propagation, `layer <L>` requirement on raw coord ops, `Composite(Flip(layers)) == Flip(Composite(layers))`, union-mask topology/hole/area + socket `joint-gap` + z-aware `forbidden-contact`, and all-frame `verify_hidden_layer_integrity` (`hidden-layer-body-mismatch`). *Check*: `python -m pytest tests/test_layers_m2.py -q` -> exits `0`.
  - **M2.3 (Tree Enemy Layered Prototype, Human 5-Panel Coverage Review & All-Frame Consistency Gate — Size `S`)**: Render `layers preview` for human visual check, build `claw_reach_layered` (0 `restore` commands), and verify `0px` mask/color mismatch vs isolated `body` replay across `f0..f7` under `--hide-layer front_arms`. *Check*: `pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o $env:TEMP\m2_out --strict --require-lock && pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o $env:TEMP\m2_out --hide-layer front_arms --strict` -> exits `0`.
- **Rollback**: `git revert <m2-commit>`.

### Milestone 3: Layered Export & Experimental Aseprite Delivery (Size: **M–L**, ~680 src LOC / ~460 test LOC)
- **Dependencies**: Milestone 2 accepted.
- **Files**: `[NEW] src/pixelsmith/export_layers.py`, `[NEW] src/pixelsmith/aseprite.py`, `[MODIFY] src/pixelsmith/{anim,cli}.py`, `[NEW] tests/{aseprite_verify.py,test_export_m3.py}`, `[MODIFY] {README.md,CHANGELOG.md,skills/pixelsmith/SKILL.md}`, `[NEW] skills/pixelsmith/references/anatomy-and-layers.md`.
- **CLI Changes**: Automatic `layers/` + `manifest.json` on Multi-Layer `anim build`, plus opt-in `--aseprite-experimental`.
- **Sub-tasks & Runnable Acceptance Checks**:
  - **M3.1 (Standalone `layers/` PNGs, `manifest.json`, `import_aseprite.lua` & Equivalence Verifier — Size `M`)**: Emit deterministic layered package and verify `0` RGBA diff vs flattened frames across `f0..f7`. *Check*: `python -m pytest tests/test_export_m3.py -k "manifest or png_layers" -q` -> exits `0`.
  - **M3.2 (`--aseprite-experimental` Writer Spike & Cross-Session Spec Verifier — Size `M`)**: Author `tests/aseprite_verify.py` in a separate session from `ase-file-specs.md`, run MIT-clean byte conformance vectors + Tree Enemy round-trip + `skipif` `aseprite -b` test. *Check*: `pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o $env:TEMP\m3_out --aseprite-experimental --strict && python -m pytest tests/test_export_m3.py -q` -> exits `0`.
  - **M3.3 (Lean Docs, Honesty Audit & Clean-Zip Fresh-Venv Gate — Size `S`)**: Update docs (`SKILL.md <= 110` lines), run `tests/test_prompts.py`, and run clean `git archive` / tracked-files zip install + full `pytest -q`. *Check*: `python -m pytest -q` in fresh venv -> `>= 325 passed, 0 failed`.
- **Rollback**: `git revert <m3-commit>`.

---

## 11. Regression Corpus & Independent Evaluation Design

### 11.1 Mandatory Regression Matrix (31 Core + 6 Round-1 + 8 Revision-3 + 8 Revision-4 = 53 Paired Fixtures)
Includes all **13 M1**, **10 M2**, and **8 M3** required cases (`M1.1`–`M1.13`, `M2.1`–`M2.10`, `M3.1`–`M3.8`), Round 1's 6 counterexamples (`N1`–`N6`), Revision 3's 8 architecture pairs (`R3.1`–`R3.8`), **PLUS** 8 dedicated Revision 4 validation-correctness pairs:
- **`R4.1a` (Socket deformation vs true socket movement)**: Non-rigid `trunk` squash/stretch shifting `centroid` by `>= 2px` with stationary `K_B(J)` passes (`0` warnings), whereas true socket move with `1–2px` recolored claw remnant fails `partial-left-behind`.
- **`R4.1b` (Distal remnant connected to proximal claw root + granular `pin_policy`)**: Stationary hand where claw swings from proximal root while `1–2px` distal remnant stays on `trunk` connected back to the proximal root (both via moved `D_F(u)` bridge and via un-erased `R_F(u)` Y-fork) fails `partial-left-behind`; `pin_policy` (`whole_unit` / `tip_contact`) passes on pinned frames and fails on unpinned frames.
- **`R4.2a` (Max-cardinality vs greedy + 1px false-match rejection)**: 2-hole greedy-trap layout passes under max-cardinality matching; closed `2x2` hole + new `4x4` hole touching 1px collar (`1/16 < 0.50`) fails `new-part-hole`.
- **`R4.2b` (Hole split, merge & `(8,4)` vs `(4,8)` diagonal exterior duality)**: Splitting `1 -> 2` holes and merging `2 -> 1` holes across an erased bridge both fail `new-part-hole`; closed 8-connected diamond encloses a hole (`c_bg=4`), whereas open 4-disconnected diagonal corner reaches exterior (`c_bg=8`).
- **`R4.3a` (Separation cell-boundary gaps `0, 1, 2, 3` & `max_distance_px`)**: Enforces exact $d_{\text{cell}}$ boundaries (`0` and `1` fail `separation-gap-too-small` when `min_gap_px=2`; `2` and `3` pass when `max_distance_px=3`; `4` fails `separation-distance-exceeded`; diagonal corner contact `d_cell=0.0` fails `min_gap_px=1`).
- **`R4.3b` (`max_distance_px: null` & `invalid-separation-bounds`)**: `max_distance_px: null` allows unbounded travel while enforcing `min_gap_px`; `max_distance_px < min_gap_px` fails schema load.
- **`R4.4a` (Strict `expected_coverage_mask` vs candidate rects)**: Rejects rectangle ground truth (`rect-coverage-not-ground-truth`), missing `.mask` under `--require-lock`, 1px exterior omission (`underpaint-incomplete`), and 1px excess (`underpaint-exceeds-expected-coverage`).
- **`R4.4b` (Separate 5-panel preview & dual lock hashing)**: Verifies separate Expected Coverage and Actual Underpaint preview outputs and `lock-invalidated` on editing either `body_expected.mask` or `body.pgrid`.

### 11.2 Separating Generalization, Runtime Consistency, and Independent Human Ground Truth
1. **Signal 1 — Blind-Session Frozen Structural & Deformation Corpus (`evals/corpus/anatomy_held_out/`)**: Authored in a separate session before M1.3 check wiring, SHA-256-locked, with `v0.2.0` baseline committed first (`baseline_anatomy_v0_2_0.json`) and `>=2` legitimate squash/stretch & rotational deformation animations (`>= 7/8` match, `<= 1/4` clean false positives).
2. **Signal 2 — Deterministic Composite, Coverage-Mask & Isolated-Replay Consistency (Automated Consistency Check — NOT Visual Ground Truth)**: `M_up == E_cov` at Frame 0, `0` RGBA diff across `128x128x8` between flattened frames, `layers/` PNGs, and decoded `.aseprite` cels, and `0` mask/color diff between `--hide-layer front_arms` and isolated `body` replay across `f0..f7` (proving runtime preservation of locked Frame-0 underpaint, not independent artistic truth if both `.mask` and `.pgrid` omitted a pixel).
3. **Signal 3 — Human Visual Inspection of Separate Coverage Panels, GIFs & Live Commercial Aseprite Reopen (Sole Independent Ground Truth)**: Human review of `layers preview` Panels 2 & 4 (validating hidden silhouette/shading ground truth before `anatomy lock --layers`), human review of `claw_reach.gif` before M2, and human reopen of `TreeEnemy.aseprite` in commercial Aseprite before removing `-experimental`.

---

## 12. Pre-Mortem & Risk Analysis (10 Distinct Failure Modes)

1. **Parent squash/stretch shifts whole-part centroid without moving the joint socket (`R4.1`)**: *Mitigation*: Socket-specific `socket_moved(J)` on `K^{stay}_F(J)` (`0` centroid heuristics).
2. **Distal claw remnant stays connected back to a stationary proximal root touching the hand (`R4.1`)**: *Mitigation*: $R^*_F(u)$-internal component check + geodesic branch-tail depth `d_sock <= d_attach + 1`.
3. **Greedy hole matcher picks a sub-optimal pair or matches a 1px corner graze / merged bridge (`R4.2`)**: *Mitigation*: Exact max-cardinality max-weight matching + `>=50%` reciprocal coverage + explicit merge guard + `(8,4)/(4,8)` Jordan duality.
4. **Hovering/separated part drifts closer than `min_gap_px` without touching (`R4.3`)**: *Mitigation*: Closed pixel-cell boundary metric $d_{\text{cell}}$ enforcing both `min_gap_px` and `max_distance_px`.
5. **Both `expected_coverage_mask` and `underpaint_grid` omit the same hidden exterior pixel (`R4.4`)**: *Mitigation*: Draft `.mask` independently of `.pgrid`, render separate Expected Coverage (Panel 2) and Foregrounds-Hidden (Panel 4) review PNGs, require human review before `anatomy lock --layers`, and never claim isolated replay proves visual ground truth on its own.
6. **M2 `flip x` teleports foreground arms behind `body` or breaks `layer(S_L) == L` (`R3.4`)**: *Mitigation*: Strictly in-place per-layer mirroring + same-layer-only `mirror_segment`.
7. **Stray active `own` block silently steals pixels from an adjacent part (`R3.6`)**: *Mitigation*: `ownership-reassignment-conflict` unless `--reown` is passed.
8. **Duplicate `group` or `parent` fields drift out of sync in `anatomy.json` (`R3.7`)**: *Mitigation*: Single canonical owners (`groups.<id>.members` and `parts.<id>.parent`).
9. **`--under` / `--over` permanently erodes a part across `fs.base` (`N2`)**: *Mitigation*: `part-area-drift` outside active frame-scoped `occlusions`.
10. **Same-author `.aseprite` writer/verifier blind spot (`B6`) or gitignored test dependency (`F1`)**: *Mitigation*: Separate-session verifier + `--aseprite-experimental` flag + tracked-only clean-zip CI check.

---

## 13. Unverifiable Items & Honest Labeling Policy

| Item | Why Unverifiable Here | Mandatory Label in Docs & Final Report |
|---|---|---|
| Live motion feel / appeal of `claw_reach.gif` & `claw_reach_layered.gif` | Agent inspects stills, contact/diff sheets, and metrics, not real-time human motion perception | *"Structural anatomy & smoothness checks passed; motion quality requires human GIF inspection."* |
| Visual ground-truth completeness of hidden underpaint (`expected_coverage_mask` + `underpaint_grid`) | Flat 2D master sprite lacks occluded ground truth; isolated replay proves runtime consistency only | *"Automated checks verify `underpaint_grid == expected_coverage_mask` and all-frame isolated-replay consistency; visual accuracy of the hidden silhouette requires human review of `layers preview` Panels 2 & 4."* |
| Commercial Aseprite GUI/CLI reopen of `.aseprite` | `aseprite` binary is not installed on this host | *"Experimental (`--aseprite-experimental`): verified against `ase-file-specs.md` via separate-session parser; not yet reopened in commercial Aseprite."* |
| Generated `layers/import_aseprite.lua` helper script | Requires Aseprite `>= 1.3` Lua runtime (`app.command` / `Sprite`) | *"Untested in live Aseprite; provided as an optional convenience importer for Aseprite >= 1.3."* |
| `anatomy.lock.json` & `--require-lock` (`Policy B`) | Unkeyed SHA-256 over static rig/coverage files only; fixture locks written by implementer | *"Verifies static rig/layer/coverage/underpaint SHA-256 integrity against drift; does not prove human identity and does not cover or approve animation patches."* |
| Unity `PixelsmithPostprocessor.cs` & macOS/Linux local runs | Unity not invoked in `pytest`; host is Windows (`Python 3.14.2`) | *"Experimental Unity importer (not compiled in CI); verified locally on Windows (Python 3.14)."* |

---

## 14. Backward Compatibility & Final Verification Plan

- **Backward Compatibility Proof (`test_backward_compat_legacy_suite`)**: Runs `build()` and `lint_animation()` across all **29 git-tracked legacy specs** (`examples/slime/anims/{idle,idle_choppy,idle_broken}` + `evals/corpus/{calibration,held_out,blind_extra}`) and asserts identical metrics, finding codes, and output files when `"anatomy"` is absent. Cross-version downgrade (`pixelsmith <= 0.2.0` opening an M1/M2 spec) is documented as requiring `pixelsmith >= 0.3.0`.
- **Final Verification Commands**:
  ```powershell
  $env:PYTHONPATH="src"; python -m pytest -q
  pixelsmith anim lint examples/slime/anims/idle/spec.json --strict
  pixelsmith anatomy check examples/tree_enemy/anatomy.json
  pixelsmith layers check examples/tree_enemy/layers.json --strict
  pixelsmith anim build examples/tree_enemy/anims/claw_reach/spec.json -o $env:TEMP\ps_m1 --strict --require-lock
  pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o $env:TEMP\ps_m3 --aseprite-experimental --strict --require-lock
  pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o $env:TEMP\ps_m3 --hide-layer front_arms --strict
  # Plus clean `git archive` zip -> fresh virtualenv `pip install ".[dev]"` -> `pytest -q`
  ```

---

## 15. Open Questions Requiring Human Decisions (Reply `default` to Accept All)

1. **Git tracking of `examples/tree_enemy/` in Phase 3**: Track `examples/tree_enemy/{brief.json,master.pgrid,anatomy.json,master.parts,anatomy.lock.json,layers.json,underpaint/body_expected.mask,underpaint/body.pgrid,anims/idle/*.patch,anims/idle/spec.json,anims/claw_reach/*,anims/claw_reach_layered/*}` on `main` (excluding `**/out/` and leaving `examples/player/` untouched) so clean-zip CI tests run the Tree Enemy prototypes? *(Default: **Yes**.)*
2. **`.aseprite` flag gating**: Ship `.aseprite` generation opt-in behind `--aseprite-experimental` (with `layers/` + `manifest.json` on by default for Multi-Layer builds) until you open a generated `.aseprite` file in Aseprite and confirm editability? *(Default: **Yes**.)*
3. **Milestone execution cadence on `main`**: Execute `M1 -> M2 -> M3` as three separate sequential commits directly on `main` (only after a fresh independent Phase 2 review of Revision 4 and your `APPROVED: docs/plans/PLAN-anatomy-attachments.md` reply, pausing for your `claw_reach.gif` and 5-panel `layers preview` checks)? *(Default: **Yes**.)*

---

## 16. Definition of Done Checklist

- [ ] All 217 pre-existing tests pass unmodified in intent (`0` regressions), and all 29 tracked legacy specs match `v0.2.0` output in `test_backward_compat_legacy_suite`.
- [ ] M1, M2, and M3 committed sequentially as separate commits on `main` only after a fresh Phase 2 assessment of Revision 4 (`APPROVE` / `APPROVE WITH CONDITIONS`) and human `APPROVED: docs/plans/PLAN-anatomy-attachments.md` (with human `claw_reach.gif` and 5-panel `layers preview` checks).
- [ ] All 53 paired negative + positive fixtures (31 core + `N1`–`N6` + `R3.1`–`R3.8` + `R4.1`–`R4.4`) confirmed failing for the intended code before wiring and passing afterward.
- [ ] Tree Enemy M1 (`claw_reach`), M2 (`claw_reach_layered` with `body_expected.mask == (body.pgrid >= 0)` + all-frame `--hide-layer front_arms` into `hidden_front_arms/` matching isolated `body` replay with `0` mask/color diff), and M3 (`layers/` + `manifest.json` + `--aseprite-experimental`) acceptance checks exit `0`.
- [ ] `SKILL.md` stays `<= 110` lines (`tests/test_prompts.py` green), `--require-lock` (`Policy B`) and all Section 13 epistemic/honesty labels are accurate, and clean tracked-only zip -> fresh-venv `pytest -q` passes.
