# Adversarial Phase 2 Assessment (Revision 4): `PLAN-anatomy-attachments.md`

> **Reviewer Provenance & Independence Disclosure**
> - **Session & Model Provenance**: Executed in a **fresh zero-context session** on **Gemini 4 Carbon (High)** with no prior memory of authoring `PLAN-anatomy-attachments.md`. Per Section 5A.5 governance rules, this session is explicitly labelled as a **same-model-family fresh-session fallback** because third-party Claude quota is currently exhausted on this host.
> - **Zero-Trust Verification Methodology**: No self-reported verification claims from the plan author were trusted. Every referenced governance file, source module (`src/pixelsmith/*.py`), test (`tests/test_prompts.py`, `tests/test_evals.py`), Unity script (`unity/Editor/PixelsmithPostprocessor.cs`), and untracked Tree Enemy asset (`examples/tree_enemy/master.pgrid`, `brief.json`, `anims/idle/*`) was re-read directly from disk on `main` (`HEAD 6d8ff80`). The full test suite (`217 passed in 15.20s`), all six Section 2.3 baseline failure cases (`E3`, `E5`, `S1`–`S4`), and independent Python simulations of Revision 4's exact `R4.1`–`R4.4` mathematical formulas were executed in isolated temporary directories outside `d:\pixelsmith`, leaving zero scratch files in the repository.
> - **Target Reviewed**: [PLAN-anatomy-attachments.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments.md) (**Revision 4**, lines 1–585).

---

## 1. Explicit Verdict

**Verdict: `REVISE`**

Revision 4's three-level architecture (`M1` Semantic Anatomy -> `M2` Render Layers & Underpainting -> `M3` Layered PNGs + experimental `.aseprite`), Jordan dual `(8,4)/(4,8)` hole floodfill, five-panel human review separation, and Section 13 epistemic honesty are strong structural foundations, **but independent Python simulation broke all four Revision 4 validation specifications (`R4.1`–`R4.4`) and falsified core claims that Tasks `M1.1`, `M1.3`, `M2.1`, and `M3.1` directly depend on**. Most critically: (1) `R4.2`'s Merge Rejection Rule mathematically kills every multi-candidate bipartite edge—causing Revision 4's own flagship greedy-trap positive test (`line 210, 213`) and unmerged `1px`-shifted eye pairs to fail as `merged-holes`; (2) `R4.1` fails bidirectionally on `socket_moved` (`+1/-1` round-trips, in-place redraws, and partial socket moves retaining `1–2` stationary pixels), misses `2px` claw remnants at depth `d_attach + 1` while false-positiving on `3x5` pivots, `1px` knuckle edits, and Y-claws; (3) Section 6.1.1's "Self-Validating Tree Enemy Example" fails Frame-0 `forbidden-contact` on real `examples/tree_enemy/master.pgrid`; and (4) `R4.3` crashes on empty masks, `R4.4` passes `0px` blank masks while `#` collides with `grid.py` comment stripping, and `manifest.json` has no schema.

---

## 2. Rubric Scores (`/50`) & Per-Section Scores

### 2.1 `2-assess-plan.md` 10-Criterion Rubric (`35 / 50`)

| Criterion | Score | Concrete Evidence |
|---|---:|---|
| **Problem fit** | **4 / 5** | Directly targets articulated limb/claw severing, remnants, wrong-parent drift, occluded torso underpaint, and layered export demonstrated in `E3` and `S1`–`S4`, while honestly acknowledging (`line 19`) that rigid `move_part` does not automate non-rigid squash/stretch. |
| **Evidence** | **4 / 5** | All `v0.2.0` baselines (`217 passed`, `128x128` `6655px` `tree_enemy`, `2,511` idle patch commands, `A4` palette sharing, `E3`/`E5`/`S1`–`S4`) reproduced identically, **except** Section 6.1.1's Tree Enemy `anatomy.json` was not checked against `master.pgrid` (`right_claw_inner` and `right_claw_outer` touch `trunk`/roots at Frame 0). |
| **Measurement independence** | **4 / 5** | Cleanly separates blind-session frozen `anatomy_held_out` (`Signal 1`), runtime isolated-replay consistency (`Signal 2`, explicitly labelled *not* visual ground truth), and human 5-panel/GIF/Aseprite inspection (`Signal 3`), though `M1.4` (`line 481`) leaves its `> 1/4` false-positive fallback undefined. |
| **Scope discipline** | **3 / 5** | Deferring translucency (`opacity != 255`), dynamic `z`, and automated in-betweening is disciplined, but ~2,430 src LOC + ~1,780 test LOC across four new file formats (`.parts`, `.segments`, `.mask`, `.aseprite`) and 61 error codes in one plan leaves high surface area for subtle edge bugs. |
| **Task quality** | **3 / 5** | Subtasks are sequentially gated, but `M1.0`'s check (`pytest tests/test_evals.py -q`) already passes today without `tests/test_evals.py` in `[MODIFY]`, `M3.1` lacks a `manifest.json` schema, `M1` omits untracked `examples/tree_enemy/master.pgrid` needed by `M3.3` `git archive`, and `line 469` says commit directly on `main` vs `3-implement.md:14`. |
| **Testability** | **2 / 5** | *(Triggers `REVISE`)* Independent simulation proves Revision 4's own equations fail several of its own planned positive/negative tests: `R4.2` rejects its own `line 210` greedy-trap case, `R4.1` misses `d_attach + 1` remnants while rejecting `3x5` pivots and `1px` root edits, `R4.3` raises raw `ValueError` on empty masks, and `6.1.1` fails Frame-0 `forbidden-contact`. |
| **Backward compatibility** | **4 / 5** | Legacy specs without `"anatomy"` bypass `PartGrid` completely and are tested across all 29 git-tracked specs (`line 556`), though standalone `pixelsmith patch` (`cli.py:249`) and `retime` (`retime.py:66`) interactions with M1/M2 patch directives are omitted from `[MODIFY]` / CLI specs. |
| **Risk coverage** | **3 / 5** | Section 12 identifies 10 domain-specific risks, yet missed provenance-vs-geometry drift (`+1/-1` moves, in-place redraws), partial socket shifts retaining `1–2` pixels, Merge Rejection degeneracy, `d_cell` empty-mask crashes, `.mask` `#` comment collisions, and `0px` empty `.mask` bypasses. |
| **Honesty** | **5 / 5** | Section 13 exemplary: explicitly states unkeyed SHA-256 locks (`Policy B`) do not prove human identity or patch approval, distinguishes isolated-replay consistency from visual ground truth, and gates unverified `.aseprite` output behind `--aseprite-experimental`. |
| **Simplicity and reuse** | **3 / 5** | Reuses `Grid`, `anim`, `lint`, and stdlib `zlib`/`struct`, but `R4.1` and `R4.2` rely on brittle transient-provenance and dilated-collar rules where final-geometry socket comparison and unmatched-hole absorption are both simpler and strictly more accurate. |
| **TOTAL** | **35 / 50** | **Decision rule triggered**: `Testability <= 2`, falsified claims depended on by `M1.1`/`M1.3`, and vacuous `M1.0` acceptance check -> **`REVISE`**. |

### 2.2 Per-Section & Revision-4 Hardening Area Scores (`1–5`)

| Plan Section / Area | Score | Summary Evidence |
|---|---:|---|
| **Sections 1–2 (Understanding & Evidence)** | **4.5 / 5** | Accurate repo facts, honest problem framing, and 6 reproducible `v0.2.0` failure cases verified in `tempfile.TemporaryDirectory()`. |
| **Sections 3–5B (3-Level Architecture & R3 Foundations)** | **4 / 5** | Clean separation of Groups, Parts, Joints, and N-to-1 Render Segments; in-place same-layer `flip x` (`R3.4`) and `Policy B` lock scope (`R3.5`) are sound. |
| **Section 5C — `R4.1` (Socket Transform & Geodesic Remnants)** | **2 / 5** | Eliminating centroid inference was right, but `socket_moved` fails both ways (Suites 1A–1C), `d_attach + 1` misses depth-`1` remnants while false-positiving on pivots/knuckles/Y-claws (Suite 2), and `pin_policy` contradicts `is_attachment_unit` scope. |
| **Section 5C — `R4.2` (Hole Matching & Dual Connectivity)** | **2 / 5** | `(8,4)/(4,8)` Jordan duality is exact, but the Merge Rejection Rule (`line 200`) mathematically destroys max-cardinality greedy-trap resolution (`line 210`) and rejects unmerged adjacent shifted holes, while `O_exact >= 1` rejects `1x3` 1px slit wobbles (Suite 3). |
| **Section 5C — `R4.3` (Cell-Boundary Separation Metric)** | **3 / 5** | Closed-cell boundary Euclidean formula `d_cell` is clean on non-empty masks, but crashes with `ValueError` on empty masks and forgets to exempt separated children from `R4.1` `left-behind` (Suite 4). |
| **Section 5C — `R4.4` (`expected_coverage_mask` & 5-Panel Review)** | **3 / 5** | 5-panel preview and epistemic distinction are strong, but `R4.4` permits `0px` empty `.mask` + `.pgrid` without warning when moving foregrounds expose torso cutouts, `#` collides with `grid.py` comments, and multi-contract layers break `M_up == E_cov` (Suite 5). |
| **Section 6 (Level 1 Schema, Patch Table & Code Registry)** | **2.5 / 5** | Single-source relationship rules are clean, but Section 6.1.1's Tree Enemy `anatomy.json` fails Frame-0 `forbidden-contact` on `master.pgrid`, `--reown` has 3 conflicting syntaxes, `.parts` grammar is omitted, and 4 error conditions lack Section 6.3 codes. |
| **Sections 7–8 (Level 2 `layers.json`, `.segments`, `.mask` & Lock)** | **3 / 5** | Layer/segment invariants are crisp, but `anatomy.lock.json` lacks JSON schema and CRLF/LF canonicalization rules, `candidate_regions` in `7.1` misses `right_claw_inner` and `hanging_vines`, and multi-segment `underpaint_contracts` on one layer collide. |
| **Section 9 (Level 3 Layered PNGs & `--aseprite-experimental`)** | **3 / 5** | `--aseprite-experimental` gating and cross-session spec parser are well-governed, **but `manifest.json` (`M3-A`) has zero schema specification anywhere in the document**. |
| **Sections 10–16 (Milestones, Corpus, Pre-Mortem, DoD)** | **3 / 5** | Vacuous `M1.0` pytest check, untracked `examples/tree_enemy/master.pgrid` omitted from M1 file tracking (breaking `M3.3` `git archive`), undefined `M1.4` FP fallback, and `main`-commit conflict with `3-implement.md:14`. |

---

## 3. Claim Verification Table

### 3.1 Verified Repository & Baseline Facts (`VERIFIED`)

| Plan Location | Claim | How Checked | Result |
|---|---|---|---|
| Header (`L5–6`), `2.2` (`L44–45`) | Branch `main` (`6d8ff80`), clean tracked tree, `217 passed` on Windows Python `3.14.2`, untracked `examples/{player,tree_enemy}/` | Ran `git status --short`, `git rev-parse --short HEAD`, `python -m pytest -q` (`217 passed in 15.20s`, Python `3.14.2`) | **VERIFIED** |
| `A1` (`L25`) | `pyproject.toml:11-12` restricts runtime deps to `Pillow>=10.0` and `numpy>=1.24` on Python `>=3.12` | Read [pyproject.toml](file:///d:/pixelsmith/pyproject.toml#L11-L12) | **VERIFIED** |
| `A2` (`L26`) | `anim.py:load_spec()` (`109-172`) ignores unknown top-level keys; `patch.py:apply_patch()` (`199-202`) raises `PatchError` on unknown commands | Read [anim.py](file:///d:/pixelsmith/src/pixelsmith/anim.py#L109-L172) and [patch.py](file:///d:/pixelsmith/src/pixelsmith/patch.py#L199-L202) | **VERIFIED** |
| `A4` (`L28`) | Palette indices `0`, `1`, `2`, `3` share pixels across canopy, trunk, right/left claws, and roots at the exact coordinates listed | Checked all 19 `(x, y)` coordinates on `examples/tree_enemy/master.pgrid` via Python (`19/19` exact index matches) | **VERIFIED** |
| `A6` (`L30`) | `aseprite` binary is not installed on this host (`PATH`, `Program Files`, Steam) | Checked `shutil.which("aseprite")` and standard Windows/Steam paths (`None` / `False`) | **VERIFIED** |
| `2.1` (`L37, 39`) | `.gitignore:22` ignores `pixelsmith_logo/`; `SKILL.md` is 70 lines; `tests/test_prompts.py:106` enforces `<= 110` lines and `bad_commands == []` | Read [.gitignore](file:///d:/pixelsmith/.gitignore#L22), [SKILL.md](file:///d:/pixelsmith/skills/pixelsmith/SKILL.md#L1-L70), [test_prompts.py](file:///d:/pixelsmith/tests/test_prompts.py#L102-L111) | **VERIFIED** |
| `2.2` (`L47–50`) | Slime lint baselines (`[]`, `['too-few-frames','no-ease','no-ease']`, 5 warnings on `idle_broken`) and Tree Enemy `idle` (`128x128`, 16 colors, `6655` opaque px, `1` component, `2,511` commands = `1973 set` + `531 fill` + `7 at`, `0 move`, `codes=[]`) | Executed `lint_animation()` and parsed all 7 patch files in `examples/tree_enemy/anims/idle/` | **VERIFIED** |
| `2.3` (`L58–63`) | `E3` (`25` px severed, `1` component, `findings=[]`), `E5` (`new-orphans` `24` vs `10`), and `S1`–`S4` (`213` px, `1` component, `findings=[]`) on `v0.2.0` | Reproduced all 6 cases from scratch inside `tempfile.TemporaryDirectory()` | **VERIFIED** |
| `14` (`L556`) | Exactly 29 git-tracked legacy `spec.json` files (`3` in `examples/slime/` + `26` in `evals/corpus/`) | Ran `git ls-files` filter (`29` `spec.json` files: `10` calibration + `12` held_out + `4` blind_extra + `3` slime) | **VERIFIED** |

### 3.2 Falsified Plan Claims (`FALSIFIED`)

| Plan Location | Plan Claim | How Falsified | Result |
|---|---|---|---|
| `Summary` (`L10`), `R4.2` (`L200–213`), `11.1` (`L512`) | `R4.2` resolves 2-hole greedy traps (`Ĥ_0,1` overlaps `H_1` by 5px & `H_2` by 4px; `Ĥ_0,2` overlaps `H_1` by 4px -> `|M^*| == 2`, `0` false positives) while passing 1px hole shifts/wobbles | Mathematical proof + Python Suite 3: Merge Rejection Rule (`L200`) deletes every $H_j$ intersecting `dilate_8` of `>=2` Frame-0 holes *before* matching, reducing every surviving $H_j$ in $E_{\text{valid}}$ to degree `<= 1`. Plan's exact `L210` layout fails with `merged_j=[1], warns=1`; two unmerged `2x2` eye holes shifting `1px` left fail as `merged-holes`; a `1x3` slit wobbling `1px` sideways fails `O_exact >= 1`. | **FALSIFIED** |
| `Summary` (`L9`), `R4.1` (`L182–190`), `11.1` (`L511`) | `R4.1` catches `1–2px` distal claw remnants connected to a stationary proximal root while passing legitimate pivots and distal curls | Python Suite 2: `max d_sock(r) > d_attach + 1` **misses** a `2px` un-erased claw remnant at `d_sock = 1 == d_attach + 1` (`0` warnings, `2A`), while **false-positiving** (`partial-left-behind`) on a legitimate 25° pivot of a `3x5` claw (`2B`), a `1px` root/knuckle edit on a stationary `5px` claw (`2C-knuckle`), and flexing 1 prong of a Y-shaped 2-prong claw (`2D`). | **FALSIFIED** |
| `Summary` (`L9`), `R4.1` (`L163–168`) | `socket_moved(J)` cleanly separates true socket movement from stationary sockets via `prov == BASE_STATIONARY` and `< min_contact_edges` | Python Suite 1: Fails both ways—`+1px` then `-1px` in one patch (`1A`) and erase+redraw at identical coords (`1B`) yield `socket_moved=True` -> false-positive `left-behind`; moving 67% (`4/6` px, 4-conn) or 75% (`3/4` px, 8-conn `min_contact_edges=2`) of a socket `+6px` away while `1–2` px stay `BASE_STATIONARY` yields `socket_moved=False` -> `0` warnings (`1C-i`, `1C-ii`). | **FALSIFIED** |
| `6.1.1` (`L271, 289–324`), `M1.1` (`L477`) | Section 6.1.1 is a "Self-Validating Tree Enemy Example" passing `pixelsmith anatomy check examples/tree_enemy/anatomy.json` | Audited `examples/tree_enemy/master.pgrid`: at Frame 0, `right_claw_inner` (`x=45..48, y=93..95`) 4-connects directly to `trunk` (`(49,94..95)`, `(48,96)`) and `right_claw_outer` (`(31..33,104)`) 4-connects directly to `(32..33,105)` (`trunk`/`root_left`), both violating `"forbidden_contacts": ["trunk", "group:roots"]` with no `overlaps` entry; `root_left/center/right` have `pin_policy` on `joints` while `is_attachment_unit` is `false`. | **FALSIFIED** |
| `M1.0` (`L473, 476`) | `python -m pytest tests/test_evals.py -q` serves as a valid acceptance gate for `M1.0` (`anatomy_held_out` + `baseline_anatomy_v0_2_0.json`) | Read [test_evals.py](file:///d:/pixelsmith/tests/test_evals.py#L58-L77): it tests only `calibration`, `held_out`, and `blind_extra` (exiting `0` today), and `tests/test_evals.py` is omitted from M1's `[MODIFY]` list (`L473`). | **FALSIFIED** |

### 3.3 Unverified / Unverifiable Assumptions (`UNVERIFIABLE / ESTIMATE`)

| Plan Location | Assumption / Claim | Status | Notes |
|---|---|---|---|
| `A5` (`L29`), `10` (`L471, 484, 494`) | Rigid `move_part` authoring reduction on `claw_reach` + LOC estimates (`~990 / ~760 / ~680` src LOC) | **ESTIMATE** | Appropriately gated on `M1.0` spike (`A5`), though total ~4.2k LOC estimate is ambitious. |
| `11.1` (`L202–204, 284–301`) | Hole thresholds (`0.50` coverage, `0.25x..max(+2,2x)` resize) and `area_tolerance` (`0.25`, `0.20`) generalize without tuning | **UNVERIFIED HEURISTIC** | Not derived from corpus measurements; should be explicitly labelled as uncalibrated heuristics per `context.md:85`. |
| `13` (`L545–550`) | Live GIF motion quality, hidden silhouette artistic truth, commercial Aseprite reopen, `import_aseprite.lua`, and Unity C# compilation | **UNVERIFIABLE HERE** | Properly disclosed and labelled in Section 13. |

---

## 4. Mandatory Adversarial Test Results (Suites 1–6)

All simulations implemented Revision 4's exact equations from Sections 5C and 6.1–6.2 in Python (`numpy` + stdlib) and executed in memory / outside `d:\pixelsmith`.

### Suite 1: `R4.1` — Provenance (`prov`) versus Final Geometry
*Fixture*: `16x16` grid; `parent` (`id=1`) at `x=4..9, y=4..6` (`6px` wide socket at `y=6`), `child` (`id=2`, `is_attachment_unit=True`) at `x=4..9, y=7..9` (`min_contact_edges=2`). Also tested `4px` wide 8-connected joint (`1C-ii`, matching `j_right_claw_inner`: `connectivity=8, min_contact_edges=2`).

| Case | Patch / Grid Scenario | Final Parent Socket Moved? | `|K_B|` | `|K_stay|` | `stay_contacts` | `socket_moved(J)` | R4.1 Output | Verdict |
|---|---|---|---:|---:|---:|---|---|---|
| **1A** | `parent` moves `+1,0` then `-1,0` in same patch (`M_F(p) == M_B(p)`, `prov = DISPLACED`) | **No (`0px` net)** | 6 | 0 | 0 | `True` | `WARN [left-behind]` | **FAIL (False Positive)** |
| **1B** | `parent` socket erased (`fill .`) & redrawn identically (`own parent` + `fill`/`at`, `prov = NEWLY_PAINTED`) | **No (`0px` net)** | 6 | 0 | 0 | `True` | `WARN [left-behind]` | **FAIL (False Positive)** |
| **1C-i** | `4/6` (67%) of 4-conn socket moves `+6,0` via `move 4,4,4,3 by 6,0`; `2px` `(8..9,6)` stay `BASE_STATIONARY`; `child` unmoved | **Yes (67% shifted `+6px`)** | 6 | 2 | 2 (`>= 2`) | `False` | `[]` (`0` warns) | **FAIL (False Negative)** |
| **1C-ii** *(Reviewer extra)* | `3/4` (75%) of 8-conn socket (`min_contact_edges=2`) moves `+6,0`; **only `1px`** `(7,6)` stays `BASE_STATIONARY` (forms `2` 8-edges to `(6,7),(7,7)`); `child` unmoved | **Yes (75% shifted `+6px`)** | 4 | 1 | 2 (`>= 2`) | `False` | `[]` (`0` warns) | **FAIL (False Negative)** |
| **1C-iii** | Full `move_part parent by 2,0 --self-only` (`prov = DISPLACED` on all `6px`); `child` unmoved | **Yes (`+2px`)** | 6 | 0 | 0 | `True` | `WARN [left-behind]` | **PASS** |
| **1D** | `parent` upper rows stretch `+3px` (`y=1..3` `NEWLY_PAINTED`) while socket `y=6` stays `BASE_STATIONARY`; `child` unmoved | **No** | 6 | 6 | 6 | `False` | `[]` (`0` warns) | **PASS** |

---

### Suite 2: `R4.1` — Geodesic Distal Remnants & `pin_policy`

| Case | Concrete Pixel-Grid Scenario (`16x16`) | `|R*_F|` | `|D_F|` | `comp_fail` | `d_attach` | `max d_sock` | R4.1 Output | Expected | Verdict |
|---|---|---:|---:|---|---:|---:|---|---|---|
| **2A (`d_attach + 1` Remnant)** | `2x3` claw (`x=5..6, y=7..9`, `d_sock=0,1,2`) swings right from `(6,7)` to `(7..9,7)` (`d_attach=0`), **leaving `2px` old claw remnant `(5,8),(6,8)` at `d_sock = 1 == d_attach + 1`** | 3 | 3 | `False` | `0` | `1` (`<= 1`) | **`[]` (`0` warns)** | `partial-left-behind` | **FAIL (False Negative — falsifies `1–2px` claim)** |
| **2B (Legitimate `3x5` Pivot)** | `3x5` claw (`x=5..7, y=6..10`) pivots ~25° right around `(5,6)`; `5` overlapping base px (`(5..6,6..7),(5,8)`, `d_sock=0..2`) stay `BASE_STATIONARY`; rotated `(8,6)` contacts `parent` (`d_attach=0`) | 5 | 8 | `False` | `0` | `2` (`> 1`) | **`WARN [partial-left-behind]`** | `[]` (`0` warns) | **FAIL (False Positive)** |
| **2C (Legitimate Distal Curl)** | `2x5` claw (`x=5..6, y=6..10`): shaft `y=6..8` (`d_sock=0..2`) stationary, tip curls to `(7..8,9),(8,10)` touching `(6,8)` (`d_attach=2`) | 6 | 3 | `False` | `2` | `2` (`<= 3`) | `[]` (`0` warns) | `[]` (`0` warns) | **PASS** |
| **2C-knuckle (1px Root Edit)** | Stationary `2x5` claw (`x=5..6, y=6..10`, `0` pixels erased!) gets `1px` knuckle highlight/widening at `(7,6)` touching `parent` (`d_attach=0`) | 10 | 1 | `False` | `0` | `4` (`> 1`) | **`WARN [partial-left-behind]`** | `[]` (`0` warns) | **FAIL (False Positive)** |
| **2D (Y-Shaped 2-Prong Claw)** | Frame-0 forked pincer: stem `(5..6,5..6)` (`d=0..1`), upper prong `(7..9,4)` (`d=2..4`), lower prong `(7..9,7)` (`d=2..4`). Upper prong closes `1px` to `(7..9,5)` (`d_attach=1`); lower prong stays stationary | 7 | 3 | `False` | `1` | `4` (`> 2`) | **`WARN [partial-left-behind]`** | `[]` (`0` warns) | **FAIL (False Positive)** |
| **2E-1 (Distal Remnant via `D_F`)** | `2x5` claw: root `(5..6,6)` (`d=0`) & tip `(5,10)` (`d=4`) stay `BASE_STATIONARY`, bridged by displaced middle `(6..7,7..8),(6,9)` | 3 | 5 | `True` | `0` | `4` (`> 1`) | `WARN [partial-left-behind]` | `partial-left-behind` | **PASS** |
| **2E-2 (Distal Remnant via `R*_F`)** | `2x5` claw: un-erased stationary strip `(5, 6..10)` (`d=0..4`) left behind while swung claw branches to `(6,6),(7..8,7),(9,8)` | 5 | 4 | `False` | `0` | `4` (`> 1`) | `WARN [partial-left-behind]` | `partial-left-behind` | **PASS** |
| **2F (`pin_policy` `tip_contact`)** | Root `y=6..12`, `anchor_region` covers tip `y=11..12`; `trunk` squats `+1px` (`socket_moved=True`), upper root `y=7..8` compresses (`DISPLACED`), middle `y=9..10` + tip `y=11..12` stay stationary | 4 | 4 | n/a | n/a | n/a | **`WARN [partial-left-behind]`** | `[]` (plus `anchor_region` lacks `flip x` mirror!) | **FAIL (False Positive + Missing `flip x` Spec)** |

---

### Suite 3: `R4.2` — Hole Matching, Merge Rejection & Dual Connectivity

**Mathematical Proof of `R4.2` Degeneracy**: Every candidate edge $(i, j) \in E_{\text{valid}}$ requires $O^{\text{dil}}_{i,j} / |H_j| \ge 0.50 > 0 \implies |\operatorname{dilate}_8(\widehat{H}_{0,i}, 1) \cap H_j| \ge 1$. Under the Merge Rejection Rule (`line 200`), any $H_j$ satisfying $|\operatorname{dilate}_8(\widehat{H}_{0,i}, 1) \cap H_j| \ge 1$ for `>= 2` Frame-0 holes is **deleted prior to matching**. Consequently, **every surviving $H_j$ in $E_{\text{valid}}$ has degree $\le 1$**, making augmenting paths of length $\ge 3$ mathematically impossible across all inputs!

| Case | Concrete Grid Scenario (`c_fg=8, c_bg=4`) | `|H_0| -> |H_F|` | `merged_j` | `E_valid` | `best_match` | R4.2 Warns | Expected | Verdict |
|---|---|---:|---|---|---|---:|---:|---|
| **3A (`Line-210` Greedy Trap)** | Exact `line 210` overlaps: `H0_0` (`10px`) overlaps `HF_1` (`10px`) by `5px` & `HF_0` (`4px`) by `4px`; `H0_1` (`4px`) overlaps `HF_1` by `4px` | `2 -> 2` | **`[1]`** | `{(0,0): 4004}` | `[(0,0)]` | **`1` (`new-part-hole`)** | `0` (`|M*|=2`) | **FAIL (Falsifies `line 210` & `test_m1_r4_2_max_cardinality...`)** |
| **3B (Adjacent Unmerged Eyes)** | Two `2x2` eye holes `[5..6]x[5..6]` and `[8..9]x[5..6]` (1px bridge `x=7`) shift `1px` left to `[4..5]` and `[7..8]` (bridge `x=6` intact; still 2 separate `2x2` holes!) | `2 -> 2` | **`[1]`** | `{(0,0): 2004}` | `[(0,0)]` | **`1` (`new-part-hole`)** | `0` | **FAIL (False Positive `merged-holes`)** |
| **3C (`1x3` Slit Wobble)** | `1x3` vertical slit `x=7, y=5..7` shifts `1px` sideways to `x=8, y=5..7` in non-rigid twist (`O_exact = 0`, `O_dil = 3/3 = 100%`) | `1 -> 1` | `[]` | **`{}`** (`O_exact=0` fails Cond 2) | `[]` | **`1` (`new-part-hole`)** | `0` | **FAIL (False Positive on 1px wobble)** |
| **3D (Closed `1x1` + New `1x2`)** | Frame-0 `1x1` hole `(7,5)` is filled solid while a brand-new `1x2` hole opens at `(8, 5..6)` (`O_exact = 0`, inside 8-collar) | `1 -> 1` | `[]` | `{(0,0): 2}` | `[(0,0)]` | **`0`** | Inconsistent vs `3C` (`1x2 -> 1x2` fails!) | **FAIL (Discontinuous Boundary Bug)** |
| **3E (1px Corner Kiss)** | Frame-0 `2x2` hole `[5..6]x[5..6]` closes; new `4x4` hole `[7..10]x[7..10]` kisses `dilate_8` at `(7,7)` (`O_dil/16 = 0.0625 < 0.50`) | `1 -> 1` | `[]` | `{}` | `[]` | `1` | `1` | **PASS** |
| **3F (Hole Split & True Merge)** | `2x5` hole split by solid row `y=7` (`1 -> 2`); inverse `2 -> 1` bridge erase | `1->2` / `2->1` | `[]` / `[0]` | `{(0,0),(0,1)}` / `{}` | `[(0,0)]` / `[]` | `1` / `1` | `1` / `1` | **PASS** |
| **3G (Empty Baseline `H_0 = ∅`)** | Solid `6x6` square stays solid (`0 -> 0`) vs punches `1x1` hole `(4,4)` (`0 -> 1`) | `0->0` / `0->1` | `[]` / `[]` | `{}` / `{}` | `[]` / `[]` | `0` / `1` | `0` / `1` | **PASS** |
| **3H (Equal-Weight Tie)** | `3x3` hole splits symmetrically into two `3x2` holes with identical `(O_exact=3, O_dil=6)` -> deterministically picks `(0,0)` | `1 -> 2` | `[]` | `{(0,0):3006, (0,1):3006}` | `[(0,0)]` | `1` | `1` (deterministic) | **PASS** *(note `1000*O_exact` overflows if `O_dil >= 1000`)* |

---

### Suite 4: `R4.3` — Separation Metric (`d_cell`) & Rule Interactions

| Case | Pixel Configuration | Computed `d_cell` | Behavior Under `R4.3` & `R4.1` | Verdict |
|---|---|---:|---|---|
| **4A (Orthogonal Adjacency)** | `(10,10)` and `(11,10)` | `0.0` | Rejects when `min_gap_px > 0`; passes when `min_gap_px == 0` | **PASS** |
| **4B (Diagonal Corner Contact)** | `(10,10)` and `(11,11)` | `0.0` | Shared cell vertex gives `0.0` (fails `min_gap_px: 1` even on 4-connected parts; intentional per `L219`) | **PASS** |
| **4C (1, 2, 3 Empty Cells)** | Orthogonal: `(10,10)` to `(12..14,10)`<br/>Diagonal: `(10,10)` to `(12..14,12..14)` | Ortho: `1.0, 2.0, 3.0`<br/>Diag: `1.4142, 2.8284, 4.2426` | Exact on orthogonal gaps; note `min_gap_px: 1, max_distance_px: 1` rejects a 1-cell diagonal gap (`1.4142 > 1`) | **PASS (Document diagonal `sqrt(2)` vs integer `max_distance_px`)** |
| **4D (Empty Child Mask)** | `M_F(child) == ∅` (e.g., `complete_occlusion: true` or dissipated projectile/leaf) | **`ValueError`** | **`min() iterable argument is empty`** — unhandled crash instead of occlusion skip / lint finding | **FAIL (Crash)** |
| **4E (Empty Parent Mask)** | `M_F(parent) == ∅` | **`ValueError`** | **`min() iterable argument is empty`** — unhandled crash | **FAIL (Crash)** |
| **4F (Fractional Thresholds)** | `min_gap_px = 1.5` on `(10,10)` vs `(12,12)` (`1` diag empty cell) | `1.4142 < 1.5` | Emits `separation-gap-too-small` cleanly | **PASS** |
| **4G (`separations` vs `R4.1` Conflict)** *(Reviewer extra)* | `separations` active (`min_gap_px: 2`); `parent` pulls back `3px` (`y=5..6 -> 2..3`) leaving separated `is_attachment_unit` child hovering at `y=7..8` (`d_cell = 3.0`) | `3.0` (`R4.3` passes) | `R4.3` (`L223, 336`) exempts **only `joint-gap`**, so `R4.1` sees `socket_moved=True` & `D_F=∅` and emits **`WARN [left-behind]`**! Also multiple `separations` rules on one `(child, frame)` can set `min=3, max=1` without load rejection. | **FAIL (Missing `R4.1` Exemption & Conflict Check)** |

---

### Suite 5: `R4.4` — Expected Coverage Ground Truth & Bypass Vectors

Simulated on a `32x32` 2-layer rig (`body` `z=30`, `front_arms` `z=40` occluding `30px` of `trunk` at Frame 0 and swinging `-6px` left on `f1` to expose all `30px`):

1. **Bypass 5.1 — All-Empty `0px` `.mask` + `0px` `underpaint/body.pgrid`**: With `E_cov = ∅` and `M_up = ∅`, all three `R4.4` equations (`E_cov ⊆ M_0(occ)`, `E_cov \ M_up == ∅`, `M_up \ E_cov == ∅`), `composite(f0) == master`, all-frame isolated replay (`C_{body,1} == C^{iso}_{body,1}`, `0px` diff), and M1 union checks (`1` component, `0` enclosed holes, `0.0%` area drift) **pass with `0` errors and `0` warnings**—while `f1` renders a **gaping `30px` arm-shaped transparent cutout in the side of `trunk`**!
2. **Bypass 5.2 — Script Auto-Copy (`E_cov = (body.pgrid >= 0)`)**: An agent paints only `5/30` hidden pixels and generates `body_expected.mask` directly from `body.pgrid.data >= 0`. Every automated check (`layers check --strict`, `anatomy lock --layers`, `anim build --strict --require-lock --hide-layer front_arms`) passes (`0` warnings) while `25px` of `trunk` vanishes on `f1`.
3. **Bypass 5.3 — Autonomous Agent Self-Locking (`Policy B`)**: `pixelsmith anatomy lock --layers` requires no human interactive confirmation or external token; an agent with shell access can execute `layers preview` -> `anatomy lock --layers` -> `anim build --require-lock` end-to-end without showing Panels 2 or 4 to a human.
4. **Bypass 5.4 — Isolated-Replay Blindness to `body` Self-Deformation Tears**: If `layer body` squashes `trunk` in `f2` via `move`/`at` while forgetting to shift its own underpainted pixels, `C^{iso}_{body,2}` replays the exact same buggy `layer body` commands and matches `C_{body,2}` with `0px` diff despite sheared bark under `--hide-layer front_arms`.
5. **Parser & Schema Bugs Found in `R4.4`**:
   - **Column-0 `#` Comment Collision *(Reviewer extra)***: `pixelsmith-mask v1` (`L240, 446`) uses `#` for expected pixels, whereas `grid.py:144,168` strips any line where `ln.strip().startswith("#")` as a comment! Any `.mask` row whose leftmost pixel (`x=0`) is `#` will be silently dropped if `grid.py`'s row reader is reused or modeled.
   - **Multi-Contract Layer Collision**: `R4.4` (`L244`) defines $M_{\text{up}} = (\text{underpaint\_grid}.\text{data} \ge 0)$ across the whole layer grid without filtering by `underpaint_segments == contract.segment`. Two contracts on `body` (e.g., `seg_trunk` and `seg_canopy`) sharing `underpaint/body.pgrid` immediately fail `M_up \ E_cov != ∅` (`underpaint-exceeds-expected-coverage`).

---

### Suite 6: Full Document Consistency Audit (Sections 1–16)

1. **Section 6.1.1 Tree Enemy Coordinates vs Real `examples/tree_enemy/master.pgrid`**:
   - `right_claw_inner` (`x=45..48, y=91..95`) 4-connects directly to `trunk` at `(49,94)`, `(49,95)`, `(48,96)` -> fails `"forbidden_contacts": ["trunk", "group:roots"]` at Frame 0 (missing `overlaps` entry).
   - `right_claw_outer` (`(31..33,104)`) 4-connects directly to `(32..33,105)` (`trunk` or `root_left`) -> fails `"forbidden_contacts": ["trunk", "group:roots"]` at Frame 0 (missing `overlaps` entry; Catch-22 with `right_claw_middle` if `(32..40,105)` is `root_left`).
   - `right_claw_middle` (`["group:roots"]`) vs `left_claw_middle` (`["trunk", "group:roots"]`) have asymmetric `forbidden_contacts`, and `overlaps` (`6.1.2, L335`) omits `mirror_of` part-ID swapping under `flip x` (unlike `occlusions` on `L337`).
   - `j_root_left.pin_policy.anchor_region` `[18, 114, 24, 10]` hits only `1px` `(23,114)` of the left root tendril while slicing `x=38..41` of `root_center` (`x=37..47, y=114..117`).
   - `root_left/center/right` (`L289–291`) omit `"is_attachment_unit": true` while `j_root_left/center/right` (`L308–310`) declare `pin_policy`.
   - `layers.json` (`7.1, L436–437`) lists `seg_right_claw_inner` and `seg_hanging_vines` in `allowed_occluders` while omitting both from `candidate_regions`.
2. **Undefined Schemas / Formats**:
   - **`manifest.json` (`M3-A`, `L462, 499`)**: Zero schema or field definitions anywhere in Sections 1–16.
   - **`anatomy.lock.json` (`pixelsmith-rig-lock/1`, `L149, 456`)**: No JSON structure or CRLF/LF/canonical-JSON byte normalization specification (critical on Windows where `examples/tree_enemy/` uses CRLF).
   - **`.parts` (`pixelsmith-parts v1`, `L74`)**: Missing explicit header/legend grammar in Section 6 (unlike `.segments` and `.mask` in Section 7.2).
   - **`pin_policy.anchor_region` (`L170`) & `cavities` (`L338`)**: `anchor_region` lacks `coordinate_space` and `flip x` mirroring; `cavities` does not forbid `"frames": "all"`.
3. **Missing Error Codes in Section 6.3 (`61` registered codes audited)**:
   - Missing canonical codes for: (a) `"layers requires anatomy"` (`SpecError`, `L120`), (b) `pin_policy` `mode == "tip_contact"` with `anchor_region == null` (`L174`), (c) `layer <L>` directive used in M1 Flat Mode (`PatchError`, `L344`), and (d) `move_segment` collision without `--over`/`--under` (`PatchError`, `L355`; `L380` lists `copy-collision`, `move-collision`, `move-part-collision` only).
4. **CLI & Patch Table Discrepancies**:
   - `--reown` appears in three different positions across `L345` (`own <part> [--reown]`), `L347` (`set`/`fill ... [--reown]`), and `L348` (`at X,Y [--reown]`).
   - `pixelsmith anatomy lock --layers` (`L240, 249, 489`) is omitted from M2 `CLI Changes` (`L487`), and exact positional/flag signatures for `anatomy check|preview|lock` and `layers propose|check|preview` are unspecified.
   - Standalone `pixelsmith patch` (`cli.py:249`) and `retime.py` are not addressed for M1/M2 specs.
5. **Milestone, Git & Untracked-File Hazards**:
   - `M1.0` check `pytest tests/test_evals.py -q` (`L476`) is vacuous (`tests/test_evals.py` already passes and is absent from `[MODIFY]`).
   - `examples/tree_enemy/master.pgrid` is untracked (`?? examples/tree_enemy/`, alongside 41 build files in `anims/idle/out/`) and omitted from M1's `[NEW]` list (`L473`), breaking `M3.3`'s `git archive` clean-zip test (`L501`).
   - `L469` mandates committing directly on `main`, conflicting with `prompts/3-implement.md:14` (`git checkout -b feat/<topic>`) and `prompts/context.md:92`.

---

## 5. Numbered Blocking Findings

### `B1` — `R4.2` Merge Rejection Rule Mathematically Kills Bipartite Matching, Adjacent Eye Shifts & `1xN` Slit Wobbles
- **(a) Section / Line & Evidence**: Section 5C `R4.2` (`L199–213`) and Section 11.1 (`L512`). As proven in Suite 3 (`3A`, `3B`, `3C`, `3D`), marking any $H_j$ ineligible whenever $|\operatorname{dilate}_8(\widehat{H}_{0,i}, 1) \cap H_j| \ge 1$ holds for `>= 2` Frame-0 holes forces every surviving $H_j$ in $E_{\text{valid}}$ to have degree `<= 1`, causing Revision 4's own `line 210` greedy-trap case and two unmerged `2x2` eye holes shifting `1px` left (`3B`) to fail with `WARN [new-part-hole]` (`reason="merged-holes"`). Meanwhile, `O_exact >= 1` (`L203`) rejects a `1x3` slit hole wobbling `1px` sideways (`3C`), whereas closing a `1x1` hole and opening a `1x2` hole next to it (`3D`) passes.
- **(b) Exact Fix Required**:
  1. **Remove pre-matching `dilate_8` deletion** and run exact maximum-cardinality, maximum-weight bipartite matching directly on $G = (\mathcal{H}_0(u), \mathcal{H}_F(u), E_{\text{valid}})$ using tuple weights `(O_exact, O_dil, -i, -j)`.
  2. **Post-matching Merge Rejection Rule (`2+ -> 1`)**: After computing $M^*$, every unmatched Frame-$F$ hole $H_j \notin \operatorname{ran}(M^*)$ fails `new-part-hole` (`reason="unmatched-or-split"`). Every unmatched Frame-0 hole $\widehat{H}_{0,u} \notin \operatorname{dom}(M^*)$ passes **iff** it closed into solid foreground ($\widehat{H}_{0,u} \subseteq M_F(u)$, or $|\widehat{H}_{0,u} \cap H_j| == 0$ for all $H_j \in \mathcal{H}_F(u)$); if $|\widehat{H}_{0,u} \cap H_j| \ge 1$ for some matched $H_j$, emit `WARN [new-part-hole]` (`reason="merged-holes"`).
  3. **`1px`-Thin Hole Wobble Rule**: Replace the `|Ĥ_{0,i}| == 1` special case in Condition 2 (`L203`) with a uniform rigid `1px`-step check: when $O^{\text{exact}}_{i,j} == 0$, allow $(i, j) \in E_{\text{valid}}$ iff $\widehat{H}_{0,i} \subseteq M_F(u)$ (old pixels closed cleanly) **and** there exists $(\delta_x, \delta_y) \in \{-1, 0, 1\}^2$ such that $|(\widehat{H}_{0,i} + (\delta_x, \delta_y)) \cap H_j| / \max(|\widehat{H}_{0,i}|, |H_j|) \ge 0.50$.
- **(c) Concrete Evidence Resolving `B1`**: Updated `R4.2` formulas in the plan verified by a simulation truth table where `3A` (`line 210` greedy trap), `3B` (shifted `2x2` eye pair with `1px` bridge), and `3C` (`1x3` slit `1px` wobble) all produce `0` warnings while `3E` (`1px` corner kiss) and `3F` (`1 -> 2` split and `2 -> 1` merge) all produce `WARN [new-part-hole]`.

### `B2` — `R4.1` `socket_moved(J)` Fails on Same-Frame Round-Trips, In-Place Redraws & Partial Socket Shifts
- **(a) Section / Line & Evidence**: Section 5C `R4.1` (`L162–168`). Suite 1 proved `1A` (`+1px` then `-1px` move) and `1B` (erase + identical redraw of parent socket) false-positive (`socket_moved=True` -> `left-behind`), while `1C-i` (`4/6` of a 4-conn socket shifted `+6px`) and `1C-ii` (`3/4` of an 8-conn `min_contact_edges=2` socket shifted `+6px`, leaving `1` pixel with `2` 8-edges) false-negative (`socket_moved=False` -> `0` warnings on an unmoved child).
- **(b) Exact Fix Required**:
  1. Evaluate `socket_moved(J)` on **final geometry** $K^{\text{geom}}_F(J) = \{q \in K_B(J) \mid P_F[q] == p\}$ rather than requiring `prov[q] == BASE_STATIONARY` on parent pixels: if all base socket pixels still belong to `parent` at their base coordinates ($K^{\text{geom}}_F(J) == K_B(J)$) and `child` contacts them with `>= min_contact_edges`, `socket_moved(J)` MUST be `False` (fixing `1A` and `1B`).
  2. Require **socket-pixel retention** in addition to edge count: `socket_moved(J)` is `True` whenever $\operatorname{socket\_contacts}_J(M_B(u), K^{\text{geom}}_F(J)) < J.\text{min\_contact\_edges}$ **OR** $|K^{\text{geom}}_F(J)| < \lceil 0.75 \cdot |K_B(J)| \rceil$ (i.e., `> 25%` of base socket pixels on `parent` vacated `K_B(J)`, catching `1C-i` and `1C-ii` even when `1–2` stationary pixels still supply `min_contact_edges`).
- **(c) Concrete Evidence Resolving `B2`**: Revised `socket_moved(J)` equation passing all 6 cases (`1A`, `1B`, `1C-i`, `1C-ii`, `1C-iii`, `1D`).

### `B3` — `R4.1` Geodesic `d_attach + 1` Misses Depth-`1` Remnants, Rejects Valid Pivots/Root Edits/Y-Claws & Contradicts `pin_policy` Scope
- **(a) Section / Line & Evidence**: Section 5C `R4.1` (`L169–190`) and Section 6.1.1 (`L289–291, 308–310`). Suite 2 proved: `2A` (`2px` un-erased remnant at `d_sock = 1 == d_attach + 1`) slips through with `0` warnings; `2B` (`3x5` rigid pivot), `2C-knuckle` (`1px` knuckle edit with `0` erased pixels), and `2D` (Y-shaped 2-prong claw flexing 1 prong) all false-positive with `partial-left-behind`; `root_left/center/right` have `pin_policy` on their joints despite `is_attachment_unit == False`; and `pin_policy.anchor_region` lacks `coordinate_space` and `flip x` mirroring (`2F`).
- **(b) Exact Fix Required**:
  1. **Explicitly scope `R4.1`**: Run unpinned remnant checks **only** on parts with `is_attachment_unit: true` (so `canopy` leaf sway and `head_face` blinks never trigger `partial-left-behind`), and either set `"is_attachment_unit": true` on `root_left/center/right` if root remnant checking is desired OR decouple `pin_policy` from attachment-unit remnant checks (with `tip_contact` requiring only that `R_F(u) & anchor_region != ∅` when pinned, not penalizing uncompressed mid-root pixels).
  2. **Specify `pin_policy.anchor_region` space & `flip x`**: Define `coordinate_space: "world_master"`, mirror `[W-(x+w), y, w, h]` on `flipped_x` (swapping `mirror_of` joint policies), define `move_part --with-children` interaction with pinned joints, and register `invalid-pin-policy` in Section 6.3 when `tip_contact` has `anchor_region: null`.
  3. **Fix Case 2b Remnant Rule**: Require $|E_F(u)| = |M_B(u) \setminus M_F(u)| \ge 1$ before running branch-tail remnant checks (immediately fixing `2C-knuckle` where nothing was erased!). Replace global scalar `max d_sock > d_attach + 1` with **vacated-branch protrusion detection**: a stationary pixel $r \in R^*_F(u)$ is a left-behind remnant iff (i) its $R^*_F(u)$-component fails to contact $K^{\text{geom}}_F(J)$, **or** (ii) $r$ lies on a branch adjacent to erased pixels $E_F(u)$ that does **not** lead to $D_F(u)$ (i.e., $r$ is strictly deeper than its nearest ancestor on the shortest path in $M_B(u) \cup D_F(u)$ from $K^{\text{geom}}_F(J)$ to $D_F(u)$'s active pixels and is not enclosed/8-surrounded by $M_F(u)$, with **no `+ 1` blind spot** on dead-end vacated stubs, and ignoring untouched Frame-0 prongs that have `0` adjacent pixels in $E_F(u) \cup D_F(u)$).
- **(c) Concrete Evidence Resolving `B3`**: Revised `R4.1` specification passing `2A` (catching the `d_sock = 1` 2px remnant), `2B`, `2C`, `2C-knuckle`, `2D`, `2E-1`, `2E-2`, and `2F`.

### `B4` — Section 6.1.1 "Self-Validating Tree Enemy Example" Violates Frame-0 `forbidden_contacts` & Root Regions on `master.pgrid`
- **(a) Section / Line & Evidence**: Section 6.1.1 (`L271, 289–324`) and Section 7.1 (`L436–438`). Direct pixel inspection of `examples/tree_enemy/master.pgrid` proved `right_claw_inner` (`(48,94..95)`) 4-connects to `trunk` (`(49,94..95),(48,96)`) and `right_claw_outer` (`(31..33,104)`) 4-connects to `(32..33,105)` (`trunk`/`root_left`), both failing `"forbidden_contacts": ["trunk", "group:roots"]` at Frame 0; `j_root_left.pin_policy.anchor_region` `[18,114,24,10]` misses rows `109..113` of `root_left` while cutting through `root_center` (`x=38..41`); `right_claw_middle` and `left_claw_middle` have asymmetric `forbidden_contacts`; `overlaps` (`L335`) omits `mirror_of` swapping under `flip x`; and `7.1` `candidate_regions` omits `seg_right_claw_inner` and `seg_hanging_vines`.
- **(b) Exact Fix Required**: Update Section 6.1.1's `overlaps` (adding `ov_inner_claw_trunk` and `ov_outer_claw_root_or_trunk` with exact `master.pgrid` boxes), harmonize `forbidden_contacts` across `mirror_of` pairs + specify `mirror_of` swapping for `overlaps` in Section 6.1.2, fix `j_root_left` / `j_root_center` `anchor_region` coordinates against `master.pgrid` rows `108..121`, and include all `allowed_occluders` overlap windows in Section 7.1's `candidate_regions`.
- **(c) Concrete Evidence Resolving `B4`**: Verified coordinate boxes checked against `examples/tree_enemy/master.pgrid` with zero Frame-0 unexempted `forbidden-contact` edges.

### `B5` — `R4.3` Crashes on Empty Masks (`ValueError`) & Fails to Exempt Separated Parts from `R4.1` `left-behind`
- **(a) Section / Line & Evidence**: Section 5C `R4.3` (`L218–227`) and Section 6.1.2 (`L336`). Suite 4 proved `d_cell(M_C, M_P)` raises unhandled `ValueError: min() iterable argument is empty` when `M_F(child) == ∅` or `M_F(parent) == ∅` (`4D`, `4E`), `separations` only exempts `joint-gap` so `R4.1` emits false-positive `WARN [left-behind]` when `parent` pulls back from a stationary separated child (`4G`), and multiple `separations` entries on the same `(child, frame)` can specify contradictory bounds (`min=3, max=1`).
- **(b) Exact Fix Required**:
  1. Guard `d_cell`: if `M_F(child) == ∅` or `M_F(parent) == ∅`, skip `d_cell` when exempted by active `complete_occlusion: true`; otherwise skip `d_cell` without crashing and let `missing-attachment-unit` / `part-area-drift` report the vanished part cleanly.
  2. On active `separations` frames for `child`, exempt `child` from **both** `joint-gap` and `R4.1` `left-behind` / `partial-left-behind`.
  3. Reject duplicate/contradictory `separations` rules (and `separations` with `min_gap_px > 0` overlapping `overlaps` on the same `(child, parent, frame)`) at `load_anatomy()` (`invalid-separation-bounds`).
- **(c) Concrete Evidence Resolving `B5`**: Explicit empty-mask, `R4.1`-exemption, and duplicate-rule clauses in `R4.3` / `6.1.2` + unit test coverage in `R4.3b`.

### `B6` — `R4.4` Allows `0px` Blank Coverage Masks, Collides with `#` Comment Parsing & Breaks Multi-Contract Layers
- **(a) Section / Line & Evidence**: Section 5C `R4.4` (`L240–247`) and Section 7.1–7.2 (`L430–446`). Suite 5 (`5.1`, `5.2`) proved an all-`.` (`0px`) `.mask` + blank `underpaint/body.pgrid` passes every check in M1/M2/M3 while exposing a `30px` cutout hole in `trunk` when `front_arms` swings; `pixelsmith-mask v1` uses `#` for active pixels while `grid.py:144,168` strips lines starting with `#` as comments; and $M_{\text{up}} = (\text{underpaint\_grid}.\text{data} \ge 0)$ fails whenever `>= 2` contracts share one layer's `underpaint_grid`.
- **(b) Exact Fix Required**:
  1. Change `pixelsmith-mask v1` active char from `#` to `1` (`'.'` = `0`, `'1'` = expected) **or** mandate verbatim non-comment row parsing after `---` with a regression test having expected pixels at column `x = 0`.
  2. Scope $M_{\text{up}}$ per contract: when a layer has `>= 2` `underpaint_contracts`, require `underpaint_segments` and evaluate $M_{\text{up}, c} = (\text{underpaint\_grid}.\text{data} \ge 0) \land (\text{underpaint\_segments} == c.\text{segment})$.
  3. Reject all-empty `E_cov == ∅` on declared `underpaint_contracts` (`LayerError("empty-expected-coverage-mask")` in Section 6.3), **and** add an M2 runtime revealed-pixel check: when an `allowed_occluder` vacates Frame-0 pixels $p \in M_0(\text{occ}) \setminus M_k(\text{occ})$ inside `candidate_regions` leaving $C_{L,k}[p] == -1$ immediately adjacent between two opaque pixels of `contract.segment`, emit `WARN [unpainted-revealed-occlusion]` unless exempted by `expose` / `cavities`. Also note in Section 8/13 that `--require-lock` cannot stop an autonomous shell agent from running `anatomy lock` itself without a human workflow gate.
- **(c) Concrete Evidence Resolving `B6`**: Updated `R4.4` / `7.2` spec + negative tests for `x=0` mask pixels, `empty-expected-coverage-mask`, multi-contract `underpaint_segments`, and `unpainted-revealed-occlusion`.

### `B7` — Undefined `manifest.json`, `.parts` & `anatomy.lock.json` Schemas + 4 Missing Section 6.3 Error Codes
- **(a) Section / Line & Evidence**: Section 3.2 (`L120`), Section 5B (`L149`), Section 5C (`L174`), Section 6.2 (`L344, 355`), Section 6.3 (`L360–388`), Section 8 (`L456`), and Section 9 (`L462, 499`). `manifest.json` has zero schema definition anywhere; `anatomy.lock.json` specifies neither its JSON keys nor CRLF/LF canonicalization; `pixelsmith-parts v1` lacks a grammar block in Section 6; and 4 error conditions lack Section 6.3 codes.
- **(b) Exact Fix Required**:
  1. Define exact JSON schemas for `manifest.json` (`schema: "pixelsmith-layer-manifest/1"`, `name`, `size`, `ppu`, `pivot`, `loop`, `direction`, `palette`, ordered `layers` `[id, name, z, visible, opacity]`, `frames` `[id, index, duration_ms, events, layer_pngs]`) and `anatomy.lock.json` (`schema: "pixelsmith-rig-lock/1"`, `mode: "m1"|"m2"`, `files: {posix_rel_path: sha256_of_lf_normalized_utf8_or_canonical_json}`).
  2. Add the explicit 4-line `pixelsmith-parts v1` grammar in Section 6 matching Section 7.2's `.segments` grammar.
  3. Add `layers-requires-anatomy` (`SpecError`), `invalid-pin-policy` (`AnatomyError`), `layer-directive-in-flat-mode` (`PatchError`), and `move-segment-collision` (`PatchError`) to Section 6.3 (`cavities` also explicitly forbidding `"frames": "all"`).
- **(c) Concrete Evidence Resolving `B7`**: Canonical schema blocks for `manifest.json`, `anatomy.lock.json`, and `.parts` in Sections 6/8/9, and 1-to-1 error code parity in Section 6.3.

### `B8` — Vacuous `M1.0` Acceptance Gate, Untracked `tree_enemy` `git archive` Breakage & Branch-Rule Conflict
- **(a) Section / Line & Evidence**: Section 10 (`L469, 473, 476, 481, 501`) and Section 15 (`L573`). `pytest tests/test_evals.py -q` already passes today (`tests/test_evals.py` is not in `[MODIFY]`); `examples/tree_enemy/master.pgrid` is untracked (`??`) and absent from M1's `[NEW]` list (`L473`), which breaks `M3.3`'s `git archive` fresh-venv check (`L501`); `M1.4` leaves its `> 1/4` false-positive fallback undefined; and `L469` says *"Work directly on `main`"*, violating `prompts/3-implement.md:14` and `context.md:92`.
- **(b) Exact Fix Required**:
  1. Add `[MODIFY] tests/test_evals.py` to `M1.0` with tests verifying `anatomy_held_out` (`8` clips, SHA-256 manifest, `baseline_anatomy_v0_2_0.json`) that provably fail before `M1.0` runs.
  2. Explicitly include `examples/tree_enemy/{brief.json,master.pgrid,anims/idle/spec.json,anims/idle/*.patch}` (excluding `anims/idle/out/**`) in `M1.0`/`M1.1` tracked files (pending Human Question 1).
  3. Define `M1.4`'s fallback: if one-shot evaluation on `anatomy_held_out` exceeds `1/4` clean/deformation false positives or misses `< 7/8`, **never tune thresholds against `anatomy_held_out`**—fix the structural bug against unit fixtures and evaluate on a fresh blind split (or escalate to the human).
  4. Align Section 10 (`L469`) and Section 15 (`L575`) with `prompts/3-implement.md:14`: work on branch `feat/anatomy-attachments` with one commit per task/milestone unless the human explicitly requests direct `main` commits.
- **(c) Concrete Evidence Resolving `B8`**: Updated Section 10 file lists, non-vacuous `M1.0` check, explicit non-Goodhart `M1.4` fallback, and branch-first default.

---

## 6. Non-Blocking Findings & Suggestions

1. **`NB1` — Replace `1000 * O_exact + O_dil` (`L206`) with Python tuple `(O_exact, O_dil, -i, -j)`**: On `128x128` sprites, a large cavity with `O_dil >= 1000` overflows the `1000` multiplier; exact tuple comparison in augmenting-path matching is cleaner and resolution-independent.
2. **`NB2` — Canonicalize `--reown` syntax in Section 6.2 (`L345, 347–348`)**: Put `--reown` solely on `own <part> [--reown]` rather than duplicating `[--reown]` across `set`, `fill`, and `at` (which keeps `patch.py` line regexes clean and unambiguous).
3. **`NB3` — Document `pixelsmith patch` and `pixelsmith anim retime` behavior on M1/M2 specs**: Ensure `resolve_frames(spec)` lets `retime` work transparently on M1/M2 specs, and have standalone `pixelsmith patch` either accept `--anatomy` or emit an actionable error pointing to `anim build`/`anim lint`.
4. **`NB4` — List exact CLI signatures (including `anatomy lock --layers`) in Section 10**: Ensures every command added to `SKILL.md` / `README.md` passes `tests/test_prompts.py:bad_commands()`.
5. **`NB5` — Label heuristic constants in Section 13**: Explicitly note that `area_tolerance` (`0.25`/`0.20`), socket retention (`0.75`), and hole coverage/resize bounds (`0.50`, `0.25x..2x`) are uncalibrated heuristics (`context.md:85`).
6. **`NB6` — Clarify Frame-0 `anatomy check` vs M2 `layers check` when foregrounds split a background part**: Note that if a background part is split in flat `master.pgrid` only because a foreground arm crosses it, M1 uses `topology: {"mode": "multi", ...}` while M2 validates `"single"` on the full per-layer `P_{L,0}` (visible + underpaint).

---

## 7. Missing Tasks, Tasks to Cut & Task Ordering

- **Missing Tasks to Fold into Existing Subtasks**:
  1. In **`M1.0`**: Modify `tests/test_evals.py` to enforce `anatomy_held_out` + `baseline_anatomy_v0_2_0.json` (so the gate fails before `M1.0` data exists), and stage untracked `examples/tree_enemy/{brief.json,master.pgrid,anims/idle/spec.json,anims/idle/*.patch}` (excluding `**/out/`).
  2. In **`M3.1`**: Implement and validate the explicit `manifest.json` (`pixelsmith-layer-manifest/1`) schema.
- **Tasks to Cut (If Tightening Scope)**:
  - **`layers/import_aseprite.lua` (`M3.1`, `L462, 499`)** can be cut or kept strictly as a static 25-line template in `references/`: because `aseprite` is absent on this host (`L548`), emitting an untested Lua script into every user build directory adds unverified runtime surface when `layers/` PNGs + `manifest.json` + `--aseprite-experimental` already cover Level 3.
- **Task Ordering**: Keep `M1.0 -> M1.1 -> M1.2a -> M1.2b -> M1.3 -> M1.4 -> M2.1 -> M2.2 -> M2.3 -> M3.1 -> M3.2 -> M3.3` unchanged (scheduling `M1.0` spike + frozen corpus first is the right fail-fast order once `B1`–`B8` are fixed).

---

## 8. Red-Team Answers (`prompts/2-assess-plan.md` Questions 1–9)

1. **Goodhart**: `M1.0` freezes `evals/corpus/anatomy_held_out/` in a separate zero-context session before `M1.3` validator code is written and evaluates it one-shot in `M1.4`, while `Signal 3` requires human GIF and 5-panel review. However, `M1.4` must explicitly forbid tuning thresholds on `anatomy_held_out` if its `<= 1/4` FP check fails (`B8`).
2. **Checks pass, animation still looks bad**: Section 10 pauses after `M1.4` (`claw_reach.gif`) and `M2.3` (5-panel `layers preview` + `claw_reach_layered.gif`) for human inspection, because structural/smoothness linters cannot judge arcs, weight, or appeal. If the owner dislikes the motion, the patches/timings—not the structural checks—must be reworked before advancing milestones.
3. **Where smoothness signal (CoM + durations) is blind**: Whole-sprite CoM + durations is completely blind to severed wrists, claws stranded on the trunk, wrong-parent reattachment, and punched torso holes whenever global component count stays `1` (`E3`, `S1`–`S4`). The plan is explicitly built around fixing that exact blindness via `PartGrid` and joint/hole validators, while honestly noting limb-arc appeal still needs visual inspection.
4. **Cheapest experiment that could falsify the plan**: Authoring `master.parts` + `claw_reach` + 1 squash/stretch key frame on `tree_enemy` before writing the full validator stack. It **is** in the plan as Task `M1.0` (`L476`), though our review already caught Frame-0 `forbidden-contact` bugs in `6.1.1` before `M1.0` even ran (`B4`).
5. **Which task is secretly two tasks / riskiest**: **`M1.3`** (`R4.1` socket/geodesic remnants + `R4.2` bipartite hole matcher + `R4.3` separations + area drift + failure crops) is secretly two tasks and is the highest-risk algorithmic unit (proven by Suites 1–4 breaking `R4.1`–`R4.3`). Splitting `M1.3a` (joints, sockets, remnants, separations) from `M1.3b` (dual-connectivity holes, area drift, failure crops) after `M1.0` fails fast and isolates risk.
6. **Assumptions about agent behavior**: Assumes agents will author `.parts`/`.mask` faithfully rather than script-copying `E_cov = (body.pgrid >= 0)` or running `anatomy lock` themselves without showing `layers preview` to the human, with no empirical `evals/` data yet (`context.md:82`). Adding `empty-expected-coverage-mask` and `unpainted-revealed-occlusion` (`B6`) hardens against lazy agent shortcuts.
7. **Existing users' specs and habits**: All 29 existing specs without `"anatomy"` run on the untouched `v0.2.0` codepath with zero new files or flags (`L117, 556`). Opting into M1/M2 requires learning `.parts` grids and `own`/`move_part`/`layer` directives, and M1/M2 specs require `pixelsmith >= 0.3.0`.
8. **What to cut to halve the work while keeping most value**: Ship **Milestone 1 (`Flat Anatomy Mode` + `move_part` + `VacatedLedger`/`restore`) + Milestone 3-A (`manifest.json` export when M2 is added later)** first, deferring `M3-B` (`.aseprite` binary writer + cross-session parser) and split-part `.segments` (`K(u) > 1`, keeping `1 part -> 1 layer` in v1) to a follow-up PR.
9. **Hardest final-doc claim to substantiate**: Any claim that Multi-Layer underpainting produces "complete, artistically accurate hidden body layers" or "editable Aseprite files." Section 13 (`L546–547`) rightly forbids overclaiming both, mandating explicit human-review and `--aseprite-experimental` caveats.

---

## 9. Questions for the Human (Maximum 3, With Recommended Defaults)

1. **Git workflow (`feat/anatomy-attachments` branch vs `main`)**: Should Phase 3 follow the repository's standard feature-branch rule in `prompts/3-implement.md:14` (`git checkout -b feat/anatomy-attachments` with small per-task commits), rather than Revision 4's proposal (`L469, 575`) to commit directly onto `main`? *(Recommended default: **Yes — use branch `feat/anatomy-attachments`**.)*
2. **Tracking `examples/tree_enemy/` base assets**: Should Phase 3 commit `examples/tree_enemy/{brief.json,master.pgrid,anims/idle/spec.json,anims/idle/*.patch}` (strictly excluding `anims/idle/out/**` and leaving `examples/player/` untouched) in `M1.0` so `git archive` clean-zip tests can run the Tree Enemy checks? *(Recommended default: **Yes**.)*
3. **Keeping `.aseprite` behind `--aseprite-experimental` and dropping untested `import_aseprite.lua` from build outputs**: Since commercial Aseprite is not installed on this host, keep `.aseprite` gated behind `--aseprite-experimental` and move `import_aseprite.lua` to `skills/pixelsmith/references/` rather than emitting an untested Lua script into every Multi-Layer build folder? *(Recommended default: **Yes**.)*

---

PHASE 2 COMPLETE: REVISE. Return to Phase 1 with this assessment; re-assess in a fresh session. (Maximum two revision rounds, then escalate to the human.)
