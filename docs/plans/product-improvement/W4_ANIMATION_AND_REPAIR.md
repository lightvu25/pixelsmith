# WAVE 4 — ANIMATION, CHOREOGRAPHY V1 INTEGRATION & GATE Q REMEDIATION

**Document Role:** Wave 4 Subplan (4 of 6)  
**Parent Plan:** [PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md](file:///D:/pixelsmith/docs/plans/product-improvement/PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md)  
**Upstream Dependency:** **Gate W3** ([W3_PROVENANCE_AND_QA.md](file:///D:/pixelsmith/docs/plans/product-improvement/W3_PROVENANCE_AND_QA.md))  
**Exit Gate:** **GATE Q — Primary Visual Quality & Owner Acceptance Gate** *(Hard blocker for Wave 6 Aseprite/Unity integration)*

---

## 1. Objective

Integrate **Choreography V1 (`pixelsmith-choreography/1`)** natively into `D:\pixelsmith` on top of W2 Visual Contracts and W3 Provenance/Scope/QA, build the interactive **HTML Look-Round Review Pack** for live motion inspection and bounded repair, and achieve **Gate Q** by remediating the `tree_enemy` master and delivering owner-accepted animations for all three previously rejected action cases (`tree_enemy/anims/claw_strike_vslice`, `player_rigged/anims/sword_slash`, and `player_rigged/anims/idle_breathe`).

## 2. Scope

- **In Scope:**
  - Native Choreography V1 schema, validator, planner, and action-specific motion contracts (`src/pixelsmith/choreo.py`) preserving frozen `pixelsmith-choreography/1` and the accepted V1 phase vocabulary (**no `Impact` phase or schema field**).
  - Hybrid discrete pixel motion execution (rigid integer translation via `move_part`/`move_segment` combined with ownership-aware localized discrete pixel poses; **no automatic rotation, warping, or motion blur as default**).
  - Action-specific Tier-2/Tier-3 motion QA (`choreo-phase-mismatch`, `choreo-pin-violation`, `choreo-off-action-budget`, `pose-distinctness`, `body-participation`, `arc-continuity`) plus silhouette strip renderer (`*_silhouettes.png`).
  - Self-contained HTML **Look-Round Review Pack** (`src/pixelsmith/review_pack.py`) supporting 1×/3×/6× live GIF playback, 0.5× slow loop, frame-by-frame stepping, contact sheet, diff sheet, provenance MC-diff, silhouette strip, layer toggles, defect overlays, 4-tier QA verdicts, NEXT-round diagnosis prompt, and signed `acceptance.json` export.
  - Master cleanup of `examples/tree_enemy/` (15 blue/teal bark contamination pixels, 6 trunk orphan specks, `(44,70..71)` underpaint seam) + `examples/player_rigged/` rig creation (`anatomy.json`, `layers.json`, underpaint, Policy B lock) + full Choreography V1 authoring, repair rounds, and owner visual acceptance of:
    1. `tree_enemy/anims/claw_strike_vslice` (`B19`/`P09`)
    2. `player_rigged/anims/sword_slash` (`B20`/`P10`)
    3. `player_rigged/anims/idle_breathe` (`B21`/`P11`)
  - Blind cross-rig validation on 1–2 non-tuned action archetypes (`B22` linear spear thrust, `B23`/`P12` held-out quadruped trot, `B24` stoic cast) to verify zero hardcoding to `tree_enemy`/`player_rigged`.
- **Not In Scope:** Formal C2 A/B evaluation (explicitly kept separate and deferred to W6), Reference Intelligence decomposition (Wave 5), native `.aseprite` writer/reader and Unity layered importer (Wave 6, strictly gated behind Gate Q).

## 3. Current Dependencies

- **Gate W3** passed: W3 `provenance.py` (`0% UNKNOWN`, `pixelsmith trace`, `*_mcdiff.png`), `repair.py` (Level-1/Level-2 scope lock & `FrameSpec.base` DAG rebuild), and `qa.py` (4-tier epistemic QA + fault-injection verified detectors).
- **Owner Decision `OD-04`:** Confirm canonical master for `examples/player_rigged/` (`examples/player/master.pgrid` default) and confirm exact `pixelsmith-choreography/1` V1 field specification prior to freezing `choreo.py` parser.
- **Current Repo Reality Verified in Part 0:** `D:\pixelsmith` currently has **zero** `choreo` code, **zero** `player_rigged` assets, and **none** of the three rejected animation folders. All W4 Choreography code is built cleanly and natively inside `D:\pixelsmith` (no external Git clone dependency).

## 4. Proposed Architecture

### 4.1 Binding Choreography V1 Constraints

1. **Frozen Schema:** `schema == "pixelsmith-choreography/1"` (closed keys, strict types, zero `"approved"`/`"approval*"` keys).
2. **Preserved V1 Phase Vocabulary:** Accepted V1 phases ONLY — `neutral`, `anticipation`, `strike`, `follow_through`, `recovery` (plus cyclic/locomotion V1 phases `contact`, `down`, `passing`, `up`, `inhale`, `peak`, `exhale`, `settle` where applicable). **STRICTLY FORBIDDEN:** Do **NOT** add `Impact` (or `impact`) as a phase enum value or schema field; hit-stop emphasis continues to use existing `spec.json` `"events": ["hit"]` + extended `duration_ms` holds.
3. **Hybrid Discrete Motion Default:** Rigid integer part/segment translation (`move_part`, `move_segment`) combined with ownership-aware localized discrete pixel poses (`own`, `layer`, bounded `at`/`set`). Automatic raster rotation, sub-pixel warping, interpolation, and motion blur are **prohibited as default behavior**.
4. **Action-Specific Motion Contracts:** Each action declares its own `motion_contract` (`action_class`, `part_roles`, `expected_silhouette_change`, `body_participation_range`, `trajectory_kind` = `arc | linear | oscillatory | minimal`, `grip_contacts`, `off_action_budgets`). A straight thrust (`trajectory_kind: "linear"`) never requires a slash arc; a stoic spell-caster (`body_participation_range: [0.0, 0.25]`) never requires torso lean!
5. **C2 Formal Evaluation Separation:** Review-pack ratings and Gate Q acceptance are *exploratory/production acceptance* and NEVER substitute for formal C2 (deferred to W6).

### 4.2 Choreography Interaction Matrix Across Pixelsmith's Architecture

| System / Domain | Exact Interaction with Choreography V1 |
|---|---|
| **Anatomy & Topology (D3)** | Reads `anatomy.json` part tree, `groups`, `joints`, `is_attachment_unit`, `pin_policy`, and `allowed_contacts` as authoritative rig topology. Never invents a parallel skeleton format. |
| **Plane & Occlusion (D2)** | Reads `layers.json` z-order, segments, and `underpaint_contracts`. Plans limb crossings across `front_arms`/`body`/`back_limbs` so foreground motion reveals verified underpaint cleanly (`--hide-layer` replay passes). |
| **Part Ownership (System B)** | Every beat assignment names semantic `part` or `group` IDs from `anatomy.json`. Generated/validated patches enforce `own <part>` and `layer <layer_id>` scoping—no cross-part pixel bleeding. |
| **Provenance (System A)** | Every choreographed frame runs with W3 `trace_enabled=True` (`Advanced` profile), recording `choreo_beat_id` in `OperationRecord` metadata and emitting `trace/op_table.json` + `*_mcdiff.png` with `0% UNKNOWN`. |
| **Frame Dependencies (System B)** | Preserves `FrameSpec.base` DAG flexibility (`base: "f0"` for independent key poses, chained `base: "fK"` for in-betweens or follow-through). Level-2 repair guard rebuilds downstream dependents automatically. |
| **Editability & Repair (System B)** | Look-Round repairs target specific `(beat/frame, part/layer, target_region)` via `repair_scope.json`, guaranteeing 0px corruption on unedited regions while permitting valid `UNDERPAINT_REVEAL`. |
| **Pixel Grammar (D8)** | Runs continuously at key-pose pass (`--keys-only`), full pass, and every repair round (`part-local-orphan`, `underpaint-boundary-orphan`, `material-color-violation`, `cluster-anomaly`). |
| **Visual Review (System C)** | Emits silhouette strip (`*_silhouettes.png`), 4-tier `qa_report.json`, and HTML Look-Round Review Pack evaluating *actual perceived action*—not just frame diffs or test pass counts. |

```mermaid
flowchart LR
  VP["visual_plan.json (W2)"] --> CH["choreo.py<br/>pixelsmith-choreography/1<br/>(Beat × Part/Group Plan +<br/>Action-Specific Motion Contract)"]
  AN["anatomy.json + layers.json<br/>+ anatomy.lock.json"] --> CH
  CH --> KP["Key Poses (--keys-only)<br/>+ Silhouette Strip Check"]
  KP --> IB["In-Betweens & Secondary Lag<br/>(Hybrid Rigid + Discrete Pixel Poses)"]
  IB --> QA["W3 Provenance + MC-Diff +<br/>4-Tier Epistemic QA"]
  QA --> RP["review_pack.py<br/>HTML Look-Round Reviewer<br/>(1x/3x/6x, 0.5x, Layers, Trace)"]
  RP -->|"Defect Found"| REP["Bounded Repair (W3 Scope Lock)<br/>Max 3 Look Rounds per Pass"]
  REP --> QA
  RP -->|"Owner Rating >=4/5<br/>0 Stray Ticks"| ACC["Signed acceptance.json<br/>-> GATE Q"]
```

## 5. Detailed Work Packages

### WP4.1 — Choreography V1 Engine & Action Contracts (`src/pixelsmith/choreo.py`)
- Implement closed `pixelsmith-choreography/1` loader, strict validator (enforcing V1 phase vocabulary and explicitly rejecting `"impact"` / `"Impact"`), beat × part/group table (`primary_driver`, `supporting`, `counterbalance`, `secondary_lag`, `pinned_anchor`), and `motion_contract` profiles (`slash`, `thrust`, `claw_swipe`, `idle`, `walk`, `run`, `hurt`, `death`, `stoic_cast`, `custom`).
- Implement `choreo init` (scaffolds `choreography.json` from `anatomy.json` + `visual_plan.json` + action template as starting points, never rigid mandatory frame counts), `choreo check` (validates schema, rig-ID alignment, phase timing rules, pin enforcement, off-action quiet budgets, grip contact length, and action-specific pose-distinctness/body-participation/arc checks), and `choreo silhouettes` (`*_silhouettes.png` solid black 1× & zoomed key-pose strip).
- Wire `pixelsmith choreo init|check|review-pack` into [cli.py](file:///D:/pixelsmith/src/pixelsmith/cli.py) and link `spec.json`'s optional `"choreography": "choreography.json"` field inside `anim.py` (with `trusted_workspace_root` containment!).

### WP4.2 — Interactive HTML Look-Round Review Pack (`src/pixelsmith/review_pack.py`)
- Build a zero-dependency, self-contained HTML generator (`review_pack/index.html`, openable directly via `file://` in any browser) embedding base64/relative local assets:
  - Live animated playback at **1× native**, **3×**, **6×** at true frame `duration_ms`, plus **0.5× slow-motion loop** and **frame-by-frame step controls (`<` / `>`)**.
  - Side-by-side panels: Contact Sheet, Standard Diff (`*_diff.png`), Provenance Motion-Compensated Diff (`*_mcdiff.png`), Key-Pose Silhouette Strip (`*_silhouettes.png`), Interactive Layer Toggles (for M2 rigs), Part-Ownership Overlay, and QA Defect Crop Overlay with click-to-inspect provenance trace (`op_ref`, `part`, `layer`, `lineage_class`).
  - Explicit **Four-Tier Verdict Banner** (`TIER 1`, `TIER 2`, `TIER 3`, `TIER 4: PENDING HUMAN REVIEW`) plus any `overridden_checks` or `INDETERMINATE` notices.
  - Structured Owner Review Form (<= 3 min target): defect checkboxes (`stray_pixels`, `body_frozen`, `weapon_detached`, `phase_unclear`, `frames_too_similar`, `underpaint_seam`, `other`), 1–5 Visual Quality & 1–5 Motion Quality scores, freeform notes, and 1-click download/save of canonical `acceptance.json` (`pixelsmith-acceptance/1`) stamped with input asset SHA-256 hashes and review timestamp.
  - Structured **NEXT Look-Round Verdict block** for iterative AI repair rounds (`OBSERVED_DEFECTS`, `DIAGNOSED_SCOPE`, `NEXT_REPAIR_ACTION`, `HANDOVER_READY: yes|no`).

### WP4.3 — Master Remediation & Rig Setup (`tree_enemy` & `player_rigged`)
- **Clean `examples/tree_enemy/` master & underpaint (using W3 Repair Scope Lock!):**
  - Repair the 15 confirmed cool blue/teal bark contamination pixels (`(46,77..78)`, `(60..61,42..43)`, `(49..50,51..52)`, `(44,101..102)`, `(33,85)`, `(32,86)`, `(31,107)`, `(30,108)`).
  - Clean the 6 confirmed accidental yellow trunk orphan specks (`(52,66)`, `(61,81)`, `(64,85)`, `(66,87)`, `(76,94)`, `(74,97)`) while preserving intentional `head_face` eye glints.
  - Repair `underpaint/body.pgrid` at `(44,70..71)` (`#5d275d`) so sliding `front_arms` never births the `(45,71)` orphan pixel.
  - Re-verify `anatomy check --strict`, `layers check --strict`, 5-panel `layers preview` (`0px` composite diff), re-lock `anatomy.lock.json`, and obtain signed `master_acceptance.json` (`B08`/`P04`).
- **Create & lock `examples/player_rigged/` (per `OD-04`):**
  - Starting from accepted `examples/player/master.pgrid` (verified clean at 1×/6×), author `visual_plan.json`, `anatomy.json` + `master.parts` (torso, head/hair, scarf, front_arm, back_arm, sword with grip joint `min_grip_contact_px >= 3`, hips/legs, boots), `layers.json` + `master.segments` + `underpaint/` + expected coverage masks, pass `anatomy check --strict` & `layers check --strict`, visually inspect 5-panel preview, lock `anatomy.lock.json`, and obtain signed `master_acceptance.json`.

### WP4.4 — Choreography V1 Authoring, Repair Rounds & Gate Q Acceptance
- Author and iterate (key poses first → silhouette strip → full animation → W3 provenance + MC-diff + 4-tier QA → bounded Look-Round repairs → HTML Review Pack) for all three Gate Q animations:
  1. **`examples/tree_enemy/anims/claw_strike_vslice`** (`B19`/`P09`): Multi-part coordinated claw swipe (`neutral → anticipation` torso/arm coil + canopy lag → `strike` wide forward-down claw extension + trunk lean + hit-stop event hold → `follow_through` overshoot + vine/canopy sway → `recovery` return to rest). Clean underpaint reveal, 0 stray pixels, strong silhouette separation.
  2. **`examples/player_rigged/anims/sword_slash`** (`B20`/`P10`): Coordinated slash (`neutral → anticipation` hip/torso coil back + shoulder turn + scarf trail → `strike` torso lunge + wrist/arm drive + discrete pixel sword pose maintaining continuous hand grip + optional declared `VFX_SMEAR` layer → `follow_through` lean & scarf whip → `recovery`).
  3. **`examples/player_rigged/anims/idle_breathe`** (`B21`/`P11`): Layered subtle breathing idle with overlapping chest/head/scarf/sword rhythm, conserved cyan sword glow (`#73eff7`), 0 stray pixels, smooth loop seam.
- Author 2 non-tuned cross-rig verification cases (`B22` linear spear thrust + `B23`/`P12` held-out quadruped walk) and verify frozen thresholds report honestly without hardcoding to `tree_enemy` or `player_rigged`.
- Deliver unified HTML Review Pack for owner live inspection and record signed `acceptance.json` files under `docs/plans/product-improvement/evidence/gate-q/`.

## 6. Implementation Sequence

1. Confirm `OD-04` (`player_rigged` master + exact `pixelsmith-choreography/1` V1 field list).
2. Implement `choreo.py` schema, validator, action-contract QA, and silhouette strip (`tests/test_choreo.py`).
3. Implement `review_pack.py` HTML generator and `acceptance.json` schema verifier (`tests/test_review_pack.py`).
4. Remediate `examples/tree_enemy/` master + underpaint and rig `examples/player_rigged/`; obtain owner `master_acceptance.json` for both.
5. Build key poses (`--keys-only`) + full animations + Look-Round bounded repairs for `claw_strike_vslice`, `sword_slash`, and `idle_breathe`.
6. Execute cross-rig generalization checks (`B22`, `B23`) and hold **Gate Q** owner live review session.

## 7. Interfaces and Data Contracts

- **`choreography.json` (`pixelsmith-choreography/1` — frozen schema preserved):**
  - Top-level closed keys: `schema` (`"pixelsmith-choreography/1"`), `spec`, `anatomy`, `layers` (optional), `visual_plan` (optional), `action_class`, `motion_contract`, `part_roles`, `beats[]`.
  - `beats[i].phase` strictly validated against accepted V1 phase vocabulary (`neutral`, `anticipation`, `strike`, `follow_through`, `recovery`, plus cyclic V1 motion phases). **Explicit negative check rejects `"impact"` / `"Impact"`.**
  - `motion_contract` declares `trajectory_kind`, `expected_key_iou_max` (optional), `body_participation_min` (optional), `grip_contacts[]`, `off_action_quiet_parts[]`, `vfx_layers[]`.
- **`acceptance.json` (`pixelsmith-acceptance/1`):**
  - Closed keys: `schema`, `animation_name`, `spec_path`, `build_input_hashes` (SHA-256 of `spec.json`, `master.pgrid`, `anatomy.lock.json`, `choreography.json`, all `.patch` files), `reviewer`, `reviewed_at`, `visual_rating` (`1..5`), `motion_rating` (`1..5`), `defect_ticks[]`, `verdict` (`accepted` | `rejected`), `notes`, `evaluation_scope` (`"exploratory_gate_q_not_formal_c2"`).

## 8. Acceptance Criteria (Gate Q — Observable Outcomes & Required Evidence)

All six **Gate Q** requirements MUST pass with archived evidence:
1. **Choreography V1 contract & constraints enforced:** `test_choreo.py` proves `pixelsmith-choreography/1` validation, rejects `"Impact"`/`"impact"` phase or field, confirms zero default auto-rotation/warping/blur, and passes action-specific contracts for slash (`arc`), thrust (`linear`), stoic cast (`minimal` torso), and idle (`oscillatory`).
2. **Master visual baseline accepted:** Cleaned `tree_enemy` master (0 blue bark leaks, 0 accidental trunk specks, clean `(44,70..71)` underpaint) and `player_rigged` master pass Tier 1–3 QA and have hash-matched owner `master_acceptance.json` (`accepted`).
3. **Provenance & repair safety verified across all 3 target animations:** `0% UNKNOWN` provenance pixels, `0px` Level-1/Level-2 scope violations during Look-Round repairs, `0px` RGBA composite equivalence in `manifest.json`, and `--hide-layer` isolated replay passes on every frame.
4. **Owner live visual acceptance of all 3 remediated cases:** `claw_strike_vslice`, `sword_slash`, and `idle_breathe` each have hash-matched owner-signed `acceptance.json` with `visual_rating >= 4`, `motion_rating >= 4`, `defect_ticks` containing **zero** `stray_pixels`, `body_frozen`, or `weapon_detached` ticks, and `verdict == "accepted"`. *Evidence:* `docs/plans/product-improvement/evidence/gate-q/` (HTML pack + `acceptance.json` + `qa_report.json` + `*_silhouettes.png` + `*_mcdiff.png`).
5. **Cross-rig & frozen-corpus non-regression:** Zero regressions on `evals/corpus/anatomy_held_out/` (`8/8`), `evals/corpus/held_out/` (`12/12`), and 12-task pilot; `B22` (thrust) & `B23` (held-out quadruped) results reported verbatim with any failures documented honestly.
6. **Review usability target measured:** Recorded owner review time for the 3-animation HTML pack (`<= 3 min`/animation target logged honestly).

## 9. Required Tests and Evidence

- `tests/test_choreo.py`: schema positive/negative tests (explicitly testing rejection of `Impact`), action-specific contract positive/negative tests (frozen-torso slash fails, stoic cast passes; straight thrust passes without arc; near-static claw strike fails `pose-distinctness`, idle passes), pin violation tests, off-action quiet budget tests.
- `tests/test_review_pack.py`: self-contained HTML generation test (verifies 1×/3×/6×/0.5× controls, 4-tier verdict sections, no external CDN URLs), `acceptance.json` hash-drift invalidation test, explicit `evaluation_scope != formal_c2` check.
- `tests/test_gate_q_animations.py`: deterministic build + `--require-lock` + `--trace` + `--hide-layer` + `0px` composite verification on `claw_strike_vslice`, `sword_slash`, and `idle_breathe`.

## 10. Risks and Mitigations

- **Risk (R-08):** Discrete pixel poses for `sword_slash` look stiff or morph sword length across frames. *Mitigation:* Verify sword blade pixel length & grip contact at every key pose via `--keys-only` silhouette strip + `grip-contact-insufficient` Tier-2 check before filling in-betweens.
- **Risk (R-09):** Adding helper metadata leaks into frozen `pixelsmith-choreography/1`. *Mitigation:* Keep visual-contract fields in `visual_plan.json` (linked by path) and review/acceptance fields in `acceptance.json`; never mutate frozen Choreography V1 schema or V1 phase vocabulary.
- **Risk (R-14):** Owner finds issues during Gate Q review requiring rework. *Mitigation:* Budget explicit W4 Look-Round repair iterations using W3 `RepairScope` lock so fixes touch only the flagged frames/parts without regressing already-accepted frames.

## 11. Rollback or Fallback Strategy

- If a newly authored `player_rigged` layered split proves overly complex on a specific frame, fall back cleanly to M1 flat anatomy on non-overlapping limbs while keeping M2 layers strictly where torso/weapon occlusion occurs; never bypass Gate Q owner acceptance.
- If `examples/tree_enemy/master.pgrid` cleanup causes any legacy example (`claw_reach`, `claw_reach_layered`) lock drift, re-verify and re-lock `examples/tree_enemy/anatomy.lock.json` atomically alongside updated `claw_reach`/`claw_reach_layered` builds and assert `test_evals.py` stays 100% green.

## 12. Owner Decisions Required

- **`OD-04`:** Select canonical master for `player_rigged`, confirm exact `pixelsmith-choreography/1` schema reference, and perform live Gate Q owner review signing `acceptance.json` for all 3 remediated animations.

## 13. Explicit Out-of-Scope Items

- Automatic raster rotation (`RotSprite`), warping, or motion blur as default behavior (explicitly forbidden by REV3 constraints).
- Adding `Impact` as a Choreography V1 phase or schema field (explicitly forbidden).
- Running formal C2 A/B evaluation (deferred to W6).
- Automated Reference Intelligence decomposition (Wave 5).
- Native `.aseprite` writer/reader and Unity layered importer (Wave 6 — hard-blocked until Gate Q passes).
