# Plan: Semantic Anatomy, Render Layers, Underpainting, and Editable Asset Delivery (`anatomy-attachments` — Revision 5.1)

> **Phase 1 Planning Document — Revision 5.1 (Targeted Mathematical, Schema & Multi-Layer Mirror Corrections on Revision 5)**
> - **Status**: **DRAFT — NOT YET APPROVED FOR PHASE 3 IMPLEMENTATION.** Revision 5.1 resolves 8 targeted architectural, mathematical, and schema defects found in [PLAN-anatomy-attachments-R5.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.md) without weakening any validated requirement from Revisions 1–5. All earlier planning and review files ([PLAN-anatomy-attachments.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments.md), [PLAN-anatomy-attachments-R5.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.md), [ASSESSMENT-anatomy-attachments.md](file:///d:/pixelsmith/docs/plans/ASSESSMENT-anatomy-attachments.md), [ASSESSMENT-anatomy-attachments-R4.md](file:///d:/pixelsmith/docs/plans/ASSESSMENT-anatomy-attachments-R4.md), and [VERIFICATION-anatomy-attachments-R4.md](file:///d:/pixelsmith/docs/plans/VERIFICATION-anatomy-attachments-R4.md)) remain completely intact.
> - **Repository State (verified)**: `D:/pixelsmith` (`d:\pixelsmith`), branch `main`, `HEAD 6d8ff80`, `git diff` empty, `git diff --cached` empty, `217 passed in 8.28s` (`tests/test_evals.py`: `7 passed in 3.78s`), Windows Python `3.14.2`.

---

## 1. Revision 5.1 Change Log & Targeted Corrections (`C1`–`C8`)

Every Revision 5.1 correction below records its exact defect, root cause, revised design/formulas, minimal counterexample, positive & negative tests, rejected alternatives, and remaining limitations. (All Revision 5 `B1`–`B8` resolutions remain preserved unless explicitly refined below; see Section 16 for the complete `R5 -> R5.1` change map.)

### `C1` — Non-Commutative Transform Composition (`move`/`shift` and `flip x`)
- **Exact defect**: Revision 5 represented a part's cumulative Frame-0 transform as `(flipped_x: bool, net_delta: (dx, dy))`, adding `(DX, DY)` on `move`/`shift` and toggling `flipped_x` on `flip x` without updating horizontal offset or Frame-0 source part identity. Because horizontal reflection and horizontal translation do not commute, applying `move +2,0` followed by `flip x` computed `mirror(x0) + 2 = 9` instead of `mirror(x0 + 2) = 5` (off by `4px` on `W = 10, x0 = 2`).
- **Root cause**: Treating an element of the non-abelian discrete reflection-translation group as two independent commuting scalars `(flipped_x, net_delta)`.
- **Revised design** (full equations in Section 3.3 & Section 4.1): Replace `(flipped_x, net_delta)` per part $u$ with the exact **discrete 2D affine state** $(T_u, \sigma_u)$ where:
  - $\sigma_u \in \{u, \mu(u)\}$ is the **Frame-0 source part** whose pixels currently occupy part ID $u$ (initialized to $\sigma_u^{(0)} = u$).
  - $T_u = (s_x, t_x, t_y) \in \{+1, -1\} \times \mathbb{Z} \times \mathbb{Z}$ maps Frame-0 coordinates of $\sigma_u$ to current frame coordinates of $u$: $T_u(x, y) = (s_x x + t_x,\; y + t_y)$ (initialized to $T_u^{(0)} = (+1, 0, 0)$).
  - Translation `+(dx, dy)` updates $T_u \leftarrow (s_x,\; t_x + dx,\; t_y + dy)$, $\sigma_u$ unchanged.
  - `flip x` simultaneously swaps part IDs across `mirror_of` and left-composes $\text{Flip}_W(x, y) = (W - 1 - x,\, y)$: for every part $u$, $T_u^{\text{new}} = (-s_x^{\text{old}}(\mu(u)),\; W - 1 - t_x^{\text{old}}(\mu(u)),\; t_y^{\text{old}}(\mu(u)))$ and $\sigma_u^{\text{new}} = \sigma_{\mu(u)}^{\text{old}}$.
  - Frame-0 rectangle $[x, y, w, h]$ transforms under $T_u$ to $[x + t_x, y + t_y, w, h]$ if $s_x = +1$, or $[t_x - (x + w - 1), y + t_y, w, h]$ if $s_x = -1$.
  - Canvas-level `canvas_flipped_x` ($s_{\text{canvas}} \in \{+1, -1\}$, toggled on `flip x`) governs `"world_master"` anchors (`pin_policy.anchor_region`) independently of per-part translation.
  - Per-pixel `origin_F[y, x]` moves pixel-by-pixel with every op (`move`, `shift`, `move_part`, `move_segment`, `flip x`), remaining exact under arbitrary non-commutative sequences.
  - `restore <U> from <S>` computes exact inverse lookup $p_{\text{src}} = (T_U^{(S)} \circ (T_U^{(F)})^{-1})(p)$ where $(s_x, t_x, t_y)^{-1} = (s_x, -s_x t_x, -t_y)$, rejecting mismatched orientation ($s_x^{(F)} \ne s_x^{(S)}$), swapped source part ($\sigma_U^{(F)} \ne \sigma_U^{(S)}$), or non-rigid deformation (`restore-stale`).
- **Minimal numerical proof (`W = 10`, $p_0 = (2, 3)$, rect `[2, 3, 2, 2]`)**:
  - `move(+2,0) -> flip x`: $T = (-1, 7, 0) \implies p = (-2+7, 3) = \mathbf{(5, 3)}$, rect `[4, 3, 2, 2]` (direct sim: `(2,3)->(4,3)->(5,3)`).
  - `flip x -> move(+2,0)`: $T = (-1, 11, 0) \implies p = (-2+11, 3) = \mathbf{(9, 3)}$, rect `[8, 3, 2, 2]` (direct sim: `(2,3)->(7,3)->(9,3)`).
  - `move(+2,0) -> flip x -> move(+1,0)`: $T = (-1, 8, 0) \implies p = \mathbf{(6, 3)}$, rect `[5, 3, 2, 2]`.
  - `move(+2,0) -> flip x -> flip x`: $T = (+1, 2, 0) \implies p = \mathbf{(4, 3)}$, rect `[4, 3, 2, 2]`.
  - Asymmetric mirror pair (`right_arm` at `(2,1)`, `left_arm` at `(6,4)`): `move_part right_arm +1,0` then `flip x` -> post-flip `left_arm` gets $\sigma = \text{right\_arm}, T = (-1, 8, 0)$, mapping `(2,1) -> (6,1)`; post-flip `right_arm` gets $\sigma = \text{left\_arm}, T = (-1, 9, 0)$, mapping `(6,4) -> (3,4)`.
- **Positive test**: `test_m1_c1_noncommutative_move_flip_sequences_and_asymmetric_pair_pass` (verifies exact point, rect, hole, joint anchor, `allowed_contact`, overlap, occlusion, cavity, `origin_F`, and `restore` across `move->flip`, `flip->move`, `move->flip->move`, `move->flip->flip`).
- **Negative test**: `test_m1_c1_restore_across_unmatched_flip_parity_fails_restore_stale` (`move -> flip` followed by `restore` from unflipped `master` fails `PatchError("restore-stale")`).
- **Rejected alternatives**: (a) Forbidding `flip x` after `move`/`shift` (unnecessarily breaks walk/turnaround authoring); (b) Storing a raw list of all historical ops instead of closed-form $T_u = (s_x, t_x, t_y)$ (O(k) replay cost when the affine group closes in 3 integers).
- **Remaining limitations**: Applies only to rigid combinations of integer translations and horizontal reflections (`flip x`); non-rigid pixel edits set `rigid[u] = False` (disabling `restore` and leaving $T_u$ at its last rigid value).

### `C2` — Multi-Layer Mirror Compatibility (`flip_x_policy` & Same-Layer Counterpart Segments)
- **Exact defect**: In Revision 5 Section 8.2–8.3, Tree Enemy's `right_arm` (`mirror_of: left_*`) resided on layer `front_arms (z=40)` while `left_arm` resided on `back_limbs (z=20)`. Because R5 simultaneously forbade cross-layer `mirror_segment`, prohibited cross-layer pixel transfer on `flip x`, and raised `flip-missing-mirror-segment` whenever `flip x` ran on an occupied mirrored part without a same-layer `mirror_segment`, the canonical Tree Enemy `layers.json` could neither execute `flip x` nor declare `mirror_segment` for its arms.
- **Root cause**: `layers.json` lacked an explicit `flip_x_policy` contract and omitted same-layer reserve counterpart segments (`_front` / `_back`) for bilateral limbs that span different depth layers.
- **Revised design** (details in Section 4.4, Section 6.3, Section 8.3):
  - Add required enum `"flip_x_policy": "forbidden" | "in_place_same_layer"` to `layers.json` (`LayerError("invalid-flip-x-policy")` otherwise).
  - **`"flip_x_policy": "in_place_same_layer"`** (chosen for canonical Tree Enemy):
    - `flip x` mirrors every layer strictly in place (`[:, ::-1]`, zero cross-layer transfer), preserving $\operatorname{Composite}(\operatorname{Flip}(\text{layers})) \equiv \operatorname{Flip}(\operatorname{Composite}(\text{layers}))$.
    - At `layers check` load time, **every** segment `s` whose part `u = s.part` has `mirror_of = v != null` MUST declare a symmetric **same-layer** `mirror_segment = s'` (`s'.layer == s.layer`, `s'.part == v`, `s'.mirror_segment == s`; else `LayerError("missing-same-layer-mirror-segment")` or `LayerError("cross-layer-mirror-segment-forbidden")`).
    - When a character faces 3/4 and mirrors horizontally in place, the foreground arm stays foreground (`front_arms`) while swapping character handedness (`right_* -> left_*`). Thus each bilateral arm part declares two segments (`K(u) = 2`): e.g. `seg_right_forearm_front` <-> `seg_left_forearm_front` on `front_arms`, and `seg_left_forearm_back` <-> `seg_right_forearm_back` on `back_limbs`, with mandatory `master.segments` assigning all Frame-0 pixels (`seg_left_*_front` and `seg_right_*_back` hold `0` pixels at Frame 0 and become occupied upon `flip x`).
    - Clarify `segment-seam-gap`: applies only to segment pairs of the same part that are **both non-empty at Frame 0** (genuine visual depth seams), NOT mutually exclusive flip-reserve segments.
  - **`"flip_x_policy": "forbidden"`** (compact non-flipping option): No empty reserve segments required (`K(u) = 1`, `segments_grid: null` allowed); executing `flip x` in any patch raises `PatchError("flip-x-forbidden-by-layers")`.
- **Minimal counterexample**: R5 Section 8.3 (`18` segments, arms on `front_arms` vs `back_limbs`, no `mirror_segment`) crashed on `flip x` (`flip-missing-mirror-segment`), while linking `seg_right_forearm -> seg_left_forearm` crashed at load (`cross-layer-mirror-segment-forbidden`).
- **Positive test**: `test_m2_c2_tree_enemy_28seg_in_place_flip_x_preserves_composite_and_part_segment_projection` (executes `flip x` on Tree Enemy's 28-segment `layers.json`, asserting `Composite(Flip(L)) == Flip(Composite(L))`, $\pi(S_{L,k}) \equiv P_{L,k}$, and `layer(S_{L,k}) == L`).
- **Negative test**: `test_m2_c2_cross_layer_mirror_missing_reserve_and_forbidden_policy_fail` (verifies `cross-layer-mirror-segment-forbidden`, `missing-same-layer-mirror-segment`, and `flip-x-forbidden-by-layers`).
- **Rejected alternatives**: (a) Allowing cross-layer pixel transfer on `flip x` (breaks `Composite(Flip(layers)) == Flip(Composite(layers))` and causes hidden body underpaint behind `front_arms` to pop over `back_limbs`); (b) Keeping `right_arm` unswapped on `flip x` (violates `"handedness": "character"`); (c) Dropping the mirror-segment check (violates $\pi(S) \equiv P$).
- **Remaining limitations**: Bilateral 3/4 rigs opting into `"flip_x_policy": "in_place_same_layer"` must author `master.segments` (`K(u) = 2`) and list the mirror-reserve segments in `layers.json`.

### `C3` — `B1` Exact Thin-Shift Counterexample (`Z`-Tetromino `2px` Teleport)
- **Exact defect**: On $H = \{(0,0), (1,0), (1,1), (2,1)\}$ and $H_F = H + (2, 0) = \{(2,0), (3,0), (3,1), (4,1)\}$ ($O^{\text{exact}} = 0$), Revision 5's `O_exact == 0` rule picked the unrelated diagonal thin axis $v = (1, -1)$ where $H \cap (H + v) = \emptyset$, $|(H + v) \cap H_F| / \max(|H|, |H_F|) = 2/4 = 0.50$, and forward dilated coverage $O^{\text{dil}} / |H_F| = 3/4 = 0.75$ — erroneously accepting a `2px` horizontal teleport with `0` warnings!
- **Root cause**: Checking existence of *some* thin axis $v$ with `50%` shifted overlap did not constrain the remaining pixels of $H$ and $H_F$ to lie within Chebyshev distance `1` of each other (`(4,1) ∈ H_F` was distance `2` from $H$, and `(0,0) ∈ H` was distance `2` from $H_F$).
- **Revised design** (full proof in Section 5.1): For $O^{\text{exact}}_{i,j} = 0$, allow $(i, j) \in E_{\text{valid}}$ **iff ALL four hold**:
  1. **Clean closure**: $\widehat{H}_{0,i} \subseteq M_F(u)$.
  2. **Exact unit Chebyshev Hausdorff bound ($d_H^\infty(\widehat{H}_{0,i}, H_j) = 1$)**:
     $$O^{\text{dil}}_{i,j} = |H_j| \quad \land \quad R^{\text{dil}}_{i,j} = |\widehat{H}_{0,i}|$$
     *(Every pixel of $H_j$ lies in $\operatorname{dilate}_8(\widehat{H}_{0,i}, 1)$ AND every pixel of $\widehat{H}_{0,i}$ lies in $\operatorname{dilate}_8(H_j, 1)$.)*
  3. **Thin-axis existence & shifted alignment**: $\exists v \in \{-1, 0, 1\}^2 \setminus \{(0,0)\}$ such that $(\widehat{H}_{0,i} + v) \cap \widehat{H}_{0,i} = \emptyset$, $|(\widehat{H}_{0,i} + v) \cap H_j| / \max(|\widehat{H}_{0,i}|, |H_j|) \ge 0.50$, **and** $H_j \subseteq \operatorname{dilate}_8(\widehat{H}_{0,i} + v, 1)$.
  - **Proof of Non-Teleportation (Deterministic Algorithmic Behavior)**: Let $H \subset \mathbb{Z}^2$ be any finite non-empty set and $H_F = H + (\Delta_x, \Delta_y)$ with $\|\Delta\|_\infty \ge 2$. Without loss of generality assume $\Delta_x \ge 2$, and choose $(x_{\max}, y^*) \in H$ maximizing $x$. Then $q = (x_{\max} + \Delta_x, y^* + \Delta_y) \in H_F$ satisfies $\|q - p\|_\infty \ge (x_{\max} + \Delta_x) - x \ge 2$ for every $p = (x, y) \in H$, so $q \notin \operatorname{dilate}_8(H, 1)$, hence $O^{\text{dil}} < |H_F|$ ($d_H^\infty(H, H_F) \ge \|\Delta\|_\infty \ge 2 > 1$). Therefore **no rigid translation $\|\Delta\|_\infty \ge 2$ of any shape whatsoever can pass Condition 2**, without altering the `0.50` overlap threshold.
- **Minimal counterexample**: $H = \{(0,0),(1,0),(1,1),(2,1)\}$, $H_F = H + (2,0)$: R5 gave `warns=[]`; R5.1 computes $O^{\text{dil}} = 3 < 4$ and $R^{\text{dil}} = 3 < 4$ ($d_H^\infty = 2$) -> `WARN [new-part-hole]` (`unmatched-or-split`).
- **Positive test**: `test_m1_c3_thin_slit_diagonal_l_shape_and_z_1px_diagonal_wobbles_pass` (`1x3` slit `(1,0)` + 1px end growth, diagonal 1px line `(1,0)`, L-shape `(1,-1)`, `1x1` `(1,0)` + 1px growth, and Z-tetromino genuine `1px` diagonal shift `(1,-1)` -> `0` warnings).
- **Negative test**: `test_m1_c3_z_tetromino_2px_teleport_shrunk_teleport_and_2x2_collar_wrap_fail` (Z-tetromino `+(2,0)`, shrunk Z-teleport `{(2,0),(3,0),(3,1)}`, `1x3` `+(2,0)`, `2x2` `+(2,0)`, and `2x2` collar-wrap U-shape -> `WARN [new-part-hole]`).
- **Rejected alternatives**: (a) Raising `0.50` to `0.75` or `1.0` (breaks legitimate `1px`-shifted slits that grow/shrink by `1px`, and still lacks a geometric proof against shaped teleports); (b) Banning all $O^{\text{exact}} = 0$ matches (breaks `1xN` slit and diagonal `1px` wobbles).
- **Remaining limitations**: The theorem proves rejection for rigid teleports $\|\Delta\|_\infty \ge 2$; non-rigid shape distortions that keep $d_H^\infty = 1$ still rely on the empirically tested `0.50` shifted-overlap heuristic.

### `C4` — `B3` Pinned-Component Gap in Hard Invariant 1
- **Exact defect**: Revision 5 Section 5.3.2 checked only `if |R*_F| == |M_F| > 0: left-behind` and `elif |R*_F| >= 1 and |D_F| >= 1: partial-left-behind`. When `socket_moved == True`, `D_F == ∅`, one stationary component $C_1$ intersected `tip_contact` `anchor_region` ($C_1 = P_{\text{pin},F} \ne \emptyset$), and a second stationary component $C_2$ lay outside `anchor_region` ($C_2 = R^*_F \ne \emptyset$), both conditions were `False` and `0` warnings were emitted!
- **Root cause**: Non-exhaustive branch partition (`|R*_F| == |M_F|` vs `|D_F| >= 1` omitted the case `D_F == ∅` AND `P_pin != ∅` AND `R*_F != ∅`).
- **Revised design** (Section 5.3.2): Whenever `socket_moved(J) == True` (outside active `separations`) and $|R^*_F(u)| \ge 1$:
  - If $|R^*_F(u)| == |M_F(u)|$: emit **`WARN [left-behind]`** (entire unit unpinned and stationary).
  - **Else** ($1 \le |R^*_F(u)| < |M_F(u)|$, covering BOTH $|D_F(u)| \ge 1$ AND $D_F(u) = \emptyset \land P_{\text{pin},F}(u) \ne \emptyset$): emit **`WARN [partial-left-behind]`** (`reason="unpinned-stationary-remnant-on-moved-socket"`).
  - *Exhaustiveness proof*: Since $R^*_F(u) \subseteq M_F(u)$, $|R^*_F(u)| \ge 1$ partitions cleanly into $|R^*_F| = |M_F|$ and $1 \le |R^*_F| < |M_F|$. Every non-empty $R^*_F(u)$ is handled without exception.
- **Minimal counterexample**: `socket_moved = True`, `D_F = ∅`, `C1 = {(5,11),(5,12)}` inside `anchor_region` (pinned), `C2 = {(5,7),(5,8)}` outside `anchor_region` (unpinned): R5 returned `None`; R5.1 returns `WARN [partial-left-behind]`.
- **Positive test**: `test_m1_c4_single_connected_tip_contact_root_all_pinned_passes` (single component intersecting `anchor_region` -> $R^*_F = \emptyset$ -> `0` warnings).
- **Negative test**: `test_m1_c4_moved_socket_df_empty_with_one_pinned_and_one_unpinned_component_fails` -> `WARN [partial-left-behind]`; fully unpinned `D_F = ∅` -> `WARN [left-behind]`.
- **Rejected alternatives**: Requiring `D_F != ∅` whenever `tip_contact` is active (falsely rejects a rigid whole-root stance frame where the entire root stays connected to `anchor_region`).
- **Remaining limitations**: Still subject to `B3` Case 2b-ii (stationary-socket connected distal stubs remain unresolved by structural invariants).

### `C5` — Complete `flip x` Metadata Mapping
- **Exact defect**: Revision 5 specified `flip x` behavior for `joints`, `overlaps`, `occlusions`, and `cavities`, but left `parts.parent`, `forbidden_contacts`, `separations.child`, `groups`, `underpaint_contracts.allowed_occluders`, `candidate_regions`, and `segments` partially unspecified.
- **Root cause**: Ad-hoc per-rule prose instead of an exhaustive field-by-field `flip x` contract table and load-time `mirror_of` hierarchy validation.
- **Revised design**: Added load-time parent-hierarchy mirror symmetry (`AnatomyError("asymmetric-mirror-hierarchy")`: `parts[μ(u)].parent == μ(parts[u].parent)`) and the complete 11-item `flip x` transformation table in Section 3.4 covering `transformed`, `swapped`, `mirrored`, `preserved`, and `rejected` behavior for every schema field.
- **Minimal counterexample**: A rig where `right_hand.parent == right_forearm` but `left_hand.parent == trunk` breaks joint-parent lookup after `flip x` ID swap; a `separations` entry on a flipped frame needed explicit confirmation that `separations.child` refers to frame-$F$ post-flip IDs (preserved, not double-swapped).
- **Positive test**: `test_m1_m2_c5_all_11_metadata_fields_consistent_under_flip_x`.
- **Negative test**: `test_m1_c5_asymmetric_mirror_parent_hierarchy_rejected_at_load` (`asymmetric-mirror-hierarchy`).
- **Rejected alternatives**: Rewriting `anatomy.json` in memory on `flip x` (duplicates schema state instead of evaluating via $(T_u, \sigma_u)$).
- **Remaining limitations**: `forbidden_contacts` on post-flip IDs assumes bilateral semantic intent matches `parts[u].forbidden_contacts` (documented in Section 3.4).

### `C6` — Formal Schema Validation Contracts
- **Exact defect**: Revision 5 Section 6 used illustrative `jsonc` blocks without explicit formal validation tables for `manifest.json`, `anatomy.lock.json`, `spec.json` extensions, `coordinate_space` enums, unknown-field policy, required vs optional fields, and relative-path / referenced-file / canvas-dimension validation.
- **Root cause**: Relying on annotated JSON examples in place of normative validation contracts.
- **Revised design**: Replaced illustrative snippets in Section 6 with complete formal field-level validation tables for every artifact, explicit closed-object vs open-object unknown-field policies (`unknown-schema-field`, `invalid-spec-field`), exact per-block `coordinate_space` enum table (`invalid-coordinate-space`), and uniform path/existence/dimension checks (`invalid-relative-path`, `missing-referenced-file`, `grid-dimension-mismatch`).
- **Positive & negative tests**: `test_m1_m2_m3_c6_formal_schema_contracts_accept_valid_and_reject_unknown_bad_path_and_dim_mismatch`.
- **Rejected alternatives**: Adding `jsonschema` as a runtime dependency (violates `pyproject.toml` Pillow + numpy-only constraint `A1`).
- **Remaining limitations**: Validation is implemented directly in stdlib Python validators matching Section 6 tables.

### `C7` — Strict Calibration vs Frozen Held-Out Separation (`M1.0` / `M1.4`)
- **Exact defect**: Revision 5 Section 5.3.4 stated *"During M1.0, the frozen blind corpus `evals/corpus/anatomy_held_out/` plus synthetic calibration benchmarks evaluate candidate heuristic settings"*, inadvertently contaminating the blind held-out split with threshold selection.
- **Root cause**: Conflating calibration data with held-out evaluation data in the `M1.0` description.
- **Revised design** (Sections 5.3.4, 10, 11.2):
  1. Create **two strictly separate directories**: `evals/corpus/anatomy_calibration/` (synthetic fixtures covering all 9 `B3` categories + `B1`/`B2` edge cases — **used** during `M1.0`–`M1.3` to select thresholds) and `evals/corpus/anatomy_held_out/` (authored in a separate zero-context session, SHA-256-frozen in `M1.0`, **NEVER** read or used to select thresholds).
  2. Freeze all selected heuristic parameters into `evals/corpus/anatomy_params_frozen.json` **before** running the single one-shot evaluation on `anatomy_held_out/` in `M1.4`.
  3. If `M1.4` fails targets (`< 7/8` exact or `> 1/4` clean FPs), **NEVER tune thresholds on `anatomy_held_out/`** — diagnose structural defects against `anatomy_calibration/` / unit tests, fix the root cause, and evaluate on a brand-new blind split (`anatomy_held_out_v2`) or escalate to the human.
- **Positive & negative tests**: `tests/test_evals.py` verifies `anatomy_held_out/freeze_manifest.json` SHA-256 lock and asserts `anatomy_params_frozen.json` exists with locked parameters prior to `M1.4` reporting.
- **Rejected alternatives**: K-fold cross-validation on 8 clips (still leaks held-out labels into design decisions).
- **Remaining limitations**: Operational discipline is still required so the implementer does not manually inspect `anatomy_held_out/` before `M1.4`.

### `C8` — 4-Tier Guarantee & Epistemic Language Discipline
- **Exact defect**: Revision 5 Section 5.3.2 & Section 15 used over-broad phrases ("Mathematically Guaranteed Hard Invariants", "`0` known false positives") that conflated algorithmic determinism with universal freedom from false positives across all possible animations and authoring choices.
- **Root cause**: Insufficient separation between algorithmic theorems, anatomy-conditional structural checks, empirically tested heuristics, and human visual judgment.
- **Revised design**: Every claim in Sections 5 and 15 now uses the strict **4-tier taxonomy**: (1) **Deterministic Algorithmic Behavior**, (2) **Structural Invariants Conditional on Correctly Authored Anatomy** (explicitly noting finite test suites prove observed passes on those fixtures only, never zero FPs globally), (3) **Empirically Tested Heuristics**, and (4) **Human Visual Judgment**.
- **Remaining limitations**: None (documentation accuracy fix).

---

## 2. Updated Architecture Overview

### 2.1 Problem Statement & Verified `v0.2.0` Failure Baseline
`pixelsmith` (`v0.2.0`) stores each sprite frame as a single flat indexed `Grid` (`(H, W)` `int16`, `-1` transparent) validated only by whole-sprite heuristics (`animlint.py`). Because palette indices are shared across anatomy (verified on `examples/tree_enemy/master.pgrid`: indices `0, 1, 2, 3` span canopy, trunk, claws, and roots) and global 8-connectivity stays `1` whenever any limb touches the trunk, `v0.2.0` produces `findings = []` (`0` warnings) on reproduced defects `E3` (25px severed forearm on `tree_enemy`), `S1` (stranded inner claw), `S2` (wrong-parent claw), `S3` (1-frame wrist sever), and `S4` (punched `4x2` trunk hole), while rectangular `move` tears foliage tips (`E5`, `new-orphans` `24` vs `10`).

### 2.2 Three Distinct Architectural Levels & Four Separated Concepts
Lower levels never depend on higher levels; legacy specs without `"anatomy"` stay on the untouched `v0.2.0` codepath.

```mermaid
flowchart TD
    subgraph L1["LEVEL 1 — Semantic Anatomy (M1)"]
        A1["anatomy.json (pixelsmith-anatomy/1)<br/>Groups, Parts, Joints, Separations, Overlaps, Occlusions, Cavities"]
        A2["master.parts (pixelsmith-parts v1)<br/>Visible-only (H, W) int16 PartGrid"]
        A3["Affine Transform (T_u, sigma_u) + OriginGrid<br/>Conditional Invariants + Calibration-Frozen Heuristics"]
        A1 --> A3
        A2 --> A3
    end

    subgraph L2["LEVEL 2 — Render Layers & Underpainting (M2)"]
        B1["layers.json (pixelsmith-layers/1, unique z, opacity=255)<br/>flip_x_policy + Layers + N->1 Segments"]
        B2["master.segments (if K>1) + underpaint/<layer>.{pgrid,segments}<br/>+ expected_coverage_mask (pixelsmith-mask v1, '1'/'.')"]
        B3["Per-Layer Stack: (ColorGrid, PartGrid, SegmentGrid)<br/>5-Panel Manual Preview + Isolated-Replay Consistency"]
        B1 --> B3
        B2 --> B3
    end

    subgraph L3["LEVEL 3 — Editable Asset Delivery (M3)"]
        C1["Flattened Outputs (Preserved)<br/>NAME.png, NAME.json, NAME.gif, contact, diff"]
        C2["M3-A: Layered PNGs + manifest.json<br/>pixelsmith-layer-manifest/1 (Standalone)"]
        C3["M3-B: .aseprite (--aseprite-experimental)<br/>Cross-Session Verifier + Human Reopen Gate"]
    end

    A3 -->|"Flat Mode (no layers.json)"| C1
    A3 -->|"pi(SegmentGrid) == PartGrid"| B3
    B3 -->|"Composite == Flattened"| C1
    B3 --> C2
    C2 --> C3
```

| Concept | Level | Canonical Owner | Role & Invariants |
|---|---|---|---|
| **1. Anatomical Group** | Level 1 | `anatomy.json` `groups.<gid>.members` (sole owner; `"group"` forbidden on `parts`) | Logical grouping (`right_arm`, `roots`). Owns no pixels directly; each part belongs to `<= 1` group; may span multiple render layers/segments. |
| **2. Anatomical Part** | Level 1 | `anatomy.json` `parts.<pid>` + `.parts` legend | Semantic ownership (`PartGrid`), hierarchy (`parent`), topology, hole identity, area conservation, and Attachment Units (`is_attachment_unit: true`). Never inferred from palette colors. |
| **3. Anatomical Joint** | Level 1 | `anatomy.json` `joints.<jid>` (`child` only; `"parent"` forbidden in `joints`) | Contact contract between `child` and `parts[child].parent`. `<= 1` parent joint per child. **Render-segment splits NEVER imply an anatomical joint.** |
| **4. Render Segment** | Level 2 | `layers.json` `segments.<sid>` + `.segments` grid | Depth-routing unit assigning pixels of one `part_id` to one `layer_id`. `N segments -> 1 layer`, `1 part -> 1..K segments`, `<= 1` segment of a part per layer, $\pi(S_{L,k}[p]) \equiv P_{L,k}[p]$. |

### 2.3 Operating Modes Dispatch Table

| Condition in `spec.json` | Mode | Runtime State | Validation & Exports |
|---|---|---|---|
| `"anatomy"` absent, `"layers"` absent | **Legacy Mode (`v0.2.0`)** | Single `Grid` only | Untouched `v0.2.0` path; `0` `PartGrid` allocation; 217 tests + 29 legacy specs unchanged. |
| `"anatomy"` present, `"layers"` absent | **M1: Flat Anatomy Mode** | `(ColorGrid, PartGrid, ProvGrid, OriginGrid, AffineState(T_u, σ_u), VacatedLedger)` | Level 1 validation + 4x–8x crops + flattened exports. |
| `"anatomy"` present, `"layers"` present | **M2/M3: Multi-Layer Mode** | Per-layer `(ColorGrid, PartGrid, SegmentGrid, ProvGrid, OriginGrid)` (`opacity == 255`) + `AffineState` -> exact composite `Grid` | Frame-0 `expected_coverage_mask` equality + `composite(f0) == master` + isolated-replay `--hide-layer` consistency + M1 checks + M3 `layers/` PNGs, `manifest.json`, opt-in `--aseprite-experimental`. |
| `"anatomy"` absent, `"layers"` present | **Invalid (`SpecError`)** | Rejected at `load_spec()` | `SpecError("layers-requires-anatomy")`. |

---

## 3. Semantic Anatomy, Joints, Affine Transforms & Flip Mapping

### 3.1 Single-Source Hierarchy & Strict `PartGrid` Role
- Group membership lives ONLY in `groups.<gid>.members`; parent hierarchy lives ONLY in `parts.<pid>.parent` (`AnatomyError("duplicate-relationship-field")`).
- Every non-root part (`parent != null`) requires either a parent joint OR full-coverage `separations` (`missing-joint-or-separation`); root parts cannot have a parent joint (`root-part-cannot-have-parent-joint`).
- `PartGrid` stores **only** visible `int16` `part_id` indices (`-1 = NONE`, `-2 = UNKNOWN`), never hidden colors. Frame 0 enforces `(master.data >= 0) == (parts.data >= 0)` with zero `UNKNOWN` (`frame0-ownership-mismatch`).

### 3.2 `handedness` & `mirror_of` Hierarchy Symmetry (`N-B4.1`, `C5`)
- `handedness` enum: `"character" | "viewer" | "none"` (`invalid-handedness`). Under `"character"`, all bilateral groups (arms, claws, roots) use character-right = viewer-left and character-left = viewer-right.
- `mirror_of` must be symmetric (`parts[B].mirror_of == A`), irreflexive (`A != B`, `asymmetric-mirror-of`), and preserve parent hierarchy: for every part $u$, `parts[μ(u)].parent == μ(parts[u].parent)` where $\mu(x) = \text{parts}[x].\text{mirror\_of}$ if non-null else $x$ (with $\mu(\text{null}) = \text{null}$), else `AnatomyError("asymmetric-mirror-hierarchy")`.

### 3.3 Exact Non-Commutative Affine Transform Algebra $(T_u, \sigma_u)$ (`C1`)
Each part $u$ carries rigid transform state $(T_u, \sigma_u, \text{rigid}_u)$ initialized at Frame 0 to $T_u^{(0)} = (+1, 0, 0)$, $\sigma_u^{(0)} = u$, $\text{rigid}_u^{(0)} = \text{True}$, plus canvas-level `canvas_flipped_x` ($s_{\text{canvas}} \in \{+1, -1\}$, initialized to `+1`).
- **Point map**: $T_u(x, y) = (s_x \cdot x + t_x,\; y + t_y)$.
- **Rectangle map**: For Frame-0 box $R = [x, y, w, h]$:
  $$T_u(R) = \begin{cases} [x + t_x,\; y + t_y,\; w,\; h] & \text{if } s_x = +1 \\ [t_x - (x + w - 1),\; y + t_y,\; w,\; h] & \text{if } s_x = -1 \end{cases}$$
- **Inverse**: $T_u^{-1} = (s_x,\; -s_x t_x,\; -t_y)$, satisfying $T_u^{-1}(T_u(p)) = p$ for all $p \in \mathbb{Z}^2$.
- **Composition on translation `+(dx, dy)`**: $T_u \leftarrow (s_x,\; t_x + dx,\; t_y + dy)$; $\sigma_u$ unchanged.
- **Composition on `flip x` (canvas width $W$)**: Simultaneously for all parts $u$:
  $$T_u^{\text{new}} = \big(-s_x^{\text{old}}(\mu(u)),\; W - 1 - t_x^{\text{old}}(\mu(u)),\; t_y^{\text{old}}(\mu(u))\big), \qquad \sigma_u^{\text{new}} = \sigma_{\mu(u)}^{\text{old}}, \qquad \text{rigid}_u^{\text{new}} = \text{rigid}_{\mu(u)}^{\text{old}}$$
  and $s_{\text{canvas}} \leftarrow -s_{\text{canvas}}$.
- **Consistent consumers**: Hole Frame-0 masks ($\widehat{H}_{0,i} = \{T_u(p) \mid p \in H_{0,i}(\sigma_u)\}$), joint `anchor_box` and `allowed_contact` ($T_{\text{parent}}(R)$ from $J_0 = \text{joint}(\sigma_u)$), `overlaps` ($T_{\text{behind}}(R)$), `occlusions` ($T_{\text{occluded\_by}}(R)$), `cavities` ($T_u(R)$), and `restore <U> from <S>` ($p_{\text{src}} = (T_U^{(S)} \circ (T_U^{(F)})^{-1})(p)$) ALL evaluate through this single affine group.

### 3.4 Complete `flip x` Metadata Mapping Table (`C5`)

| Schema Field / Entity | Behavior Under `flip x` | Exact Rule |
|---|---|---|
| **`parts.<id>.parent`** | **Preserved** (invariant via load check) | Enforced symmetric at load (`parts[μ(u)].parent == μ(parts[u].parent)`, `asymmetric-mirror-hierarchy`), so parent links remain valid on swapped post-flip pixel IDs. |
| **`parts.<id>.forbidden_contacts`** | **Preserved** on schema; evaluated on **swapped** pixel IDs | Evaluated dynamically via `parts[u].forbidden_contacts` on post-flip `PartGrid` IDs (`group:<gid>` expanded on post-flip IDs). |
| **`separations.child`** | **Preserved** (frame-$F$ authored ID) | `separations` has no Frame-0 coordinates; `child` names the actual frame-$F$ post-flip semantic part ID, and `d_cell` compares `M_F(child)` vs `M_F(parts[child].parent)` directly on frame $F$. |
| **`groups` & `group:<gid>`** | **Preserved** as definitions; member-**swapped** in Frame-0 rules | For Frame-0 spatial rules (`overlaps`, `occlusions`), expand `group:<gid>` to member part IDs first, then match against $\sigma_u$ so `group:right_arm` maps cleanly to flipped `group:left_arm`. |
| **`joints`** (`anchor_box`, `allowed_contact`, `connectivity`, `min_contact_edges`) | **Swapped** via $\sigma_u$ + **Transformed** via $T_{\text{parent}}$ | Look up $J_0 = \text{joint}(\sigma_u)$; transform `anchor_box` & `allowed_contact` via $T_{\text{parent}}(R)$. |
| **`joints.pin_policy`** (`anchor_region`, `mode`, `frames`) | **Swapped** via $\sigma_u$ + **Mirrored** via $s_{\text{canvas}}$ | Look up $J_0 = \text{joint}(\sigma_u)$ (`"world_master"`): if $s_{\text{canvas}} = -1$, mirror `anchor_region` to $[W - (x + w), y, w, h]$ (no per-part translation added). |
| **`overlaps`** (`occluder`, `behind`, `region`) | **Swapped** via $(\sigma_{\text{occ}}, \sigma_{\text{beh}})$ + **Transformed** via $T_{\text{behind}}$ | Match Frame-0 `(occluder, behind)` (with `group:` expanded) against current frame's $(\sigma_{\text{occ}}, \sigma_{\text{beh}})$; transform `region` via $T_{\text{behind}}(R)$. |
| **`occlusions`** (`part`, `occluded_by`, `region`) | **Swapped** via $(\sigma_{\text{part}}, \sigma_{\text{occ}})$ + **Transformed** via $T_{\text{occluded\_by}}$ | Match Frame-0 `(part, occluded_by)` against $(\sigma_{\text{part}}, \sigma_{\text{occ}})$; transform `region` via $T_{\text{occluded\_by}}(R)$. |
| **`cavities`** (`part`, `region`) | **Swapped** via $\sigma_u$ + **Transformed** via $T_u$ | Match Frame-0 `part` against $\sigma_u$; transform `region` via $T_u(R)$. |
| **`underpaint_contracts.allowed_occluders`** | **Preserved** (Frame-0 ONLY) | Validated strictly at Frame 0 (`layers check`) before patches run; never transformed at runtime. |
| **`underpaint_contracts.candidate_regions`** | **Preserved** (Frame-0 ONLY) | Scaffolding hint for `layers propose` at Frame 0 only; never transformed at runtime. |
| **`segments` & `mirror_segment`** | **Swapped** in place on same layer OR **Rejected** | Under `flip_x_policy: "in_place_same_layer"`, every pixel's `segment_id` swaps to `segments[s].mirror_segment` (or stays `s` if `mirror_of == null`) on the same layer; under `"forbidden"`, `flip x` is **rejected** (`flip-x-forbidden-by-layers`). Cross-layer `mirror_segment` is always **rejected** at load. |

---

## 4. Flat Mode and Multi-Layer Mode

### 4.1 Per-Pixel Identity (`origin_F`), Provenance (`prov`) & Affine State
At the start of patching frame $F$ from base frame $B$: `prov[y, x]` = `BASE_STATIONARY` where $C_B[y, x] \ge 0$ else `EMPTY`; `origin[y, x]` = `(x, y)` where $C_B[y, x] \ge 0$ else `(-1, -1)` (`None`); $(T_u, \sigma_u, \text{rigid}_u)$ and $s_{\text{canvas}}$ are copied from frame $B$.

### 4.2 Exhaustive Patch Operation Semantics Table (M1 & M2)
> Canonical `--reown` syntax: valid **solely** on `own <part> [--reown]` (passing `--reown` on `set`/`fill`/`at` raises `PatchError("invalid-patch-syntax")`).

| Command / Directive | `ColorGrid` (`C`) | `PartGrid` (`P`), `SegmentGrid` (`S`), `prov`, `origin`, `(T_u, σ_u)` & `VacatedLedger` | Errors & Warnings |
|---|---|---|---|
| `layer <L>` / `layer -` | No change | *(M2 only)* Sets/clears active layer `<L>` for coord ops. | M1 -> `layer-directive-in-flat-mode`; unknown `<L>` -> `unknown-layer-in-patch`. |
| `own <part> [--reown]` / `own -` | No change | Sets/clears active `<part>` + `--reown` for `at`/`set`/`fill`/`copy`. Ignored by `move`, `move_part`, `move_segment`, `shift`, `flip x`. | Unknown `<part>` -> `unknown-part-in-patch`; M2 `<part>` not on `<L>` -> `part-not-on-layer`. |
| `set X,Y .` / `fill X,Y,W,H .` | `C = -1` | `P = -1`, `S = -1`, `prov = EMPTY`, `origin = None`, marks affected `rigid = False`. | M2 unscoped -> `unscoped-coord-op-in-multilayer`. |
| `set X,Y C` / `fill X,Y,W,H C` (`C != '.'`) | `C = color` | On `P in {-1, -2}`: uses `own <A>` (`P = A, S = seg(A,L), prov = NEWLY_PAINTED, origin = None`), else `P = -2`. On `P == A >= 0`: with `own -`/`own A`, **preserves `(P, S, prov, origin)`**; with `own B` (`B != A`), requires `--reown` (`P = B, prov = NEWLY_PAINTED, origin = None`, marks `A, B` non-rigid). | `P == -2` -> `WARN [unowned-pixels]`; missing `--reown` -> `ownership-reassignment-conflict`. |
| `at X,Y` + rows | `.` no-op, `~` keep, `C` write | `.` and `~` preserve `(P, S, prov, origin)`. `C` follows `set`/`fill` rules. | Same as `set`/`fill`. |
| `replace A B` | `C[C==A] = B` | `B != '.'`: **preserves `(P, S, prov, origin)`** everywhere. `B == '.'`: clears `(P, S)` to `-1`, `prov = EMPTY`, `origin = None`, `rigid = False`. | `A == '.'` -> `PatchError`; M2 unscoped -> `unscoped-coord-op-in-multilayer`. |
| `shift DX,DY` | Shifts opaque by `(DX,DY)` | `(0,0)` no-op. Else shifts `(P, S, origin)` identically, sets `prov = DISPLACED`, left-composes `+(DX,DY)` onto $T_u$ for every shifted part. | Off-canvas -> `PatchError`; inline `as` -> `invalid-patch-syntax`. |
| `flip x` | `C[:, ::-1]` | Mirrors `(P, S, origin)` horizontally in place per layer (**zero cross-layer transfer**), swaps `mirror_of` / same-layer `mirror_segment`, sets `prov = DISPLACED`, left-composes $\text{Flip}_W$ onto $(T_u, \sigma_u)$ and negates $s_{\text{canvas}}$. | M2 `flip_x_policy == "forbidden"` -> `flip-x-forbidden-by-layers`. |
| `move X,Y,W,H by DX,DY [--over]` | Clears `R_src`, pastes `C_buf >= 0` | `(0,0)` no-op. Clears `R_src` (`P=-1, prov=EMPTY, origin=None`, logs `VacatedLedger`), carries `(P_buf, S_buf, origin_buf)` (`prov = DISPLACED`). Whole-part move left-composes `+(DX,DY)` onto $T_u$; partial move sets `rigid = False` (`WARN [split-part-move]` if attachment unit). | Cross-part collision without `--over` -> `move-collision`; M2 unscoped -> `unscoped-coord-op-in-multilayer`. |
| `copy X,Y,W,H to X2,Y2 [as <T>] [--over]` | Pastes `C_buf >= 0` | 5-case contract (single non-attachment keeps ID; multi-part/`UNKNOWN` requires `as`/`own`; cross-part dest requires `--over`; forbids duplicating existing `is_attachment_unit: true`); sets `prov = NEWLY_PAINTED`, `origin = None`, `rigid = False`. | `duplicate-attachment-copy`, `ambiguous-multipart-copy`, `copy-collision`, `unknown-part-in-patch`. |
| `move_part <id> by DX,DY (--with-children \| --self-only) [--over \| --under]` | Lifts mask `M`, writes at `M+(DX,DY)` | Simultaneous lift (recursive descendants on `--with-children`; skips `whole_unit`-pinned children on active frames and keeps `tip_contact` roots unlifted unless targeted directly); carries `(P, S, origin)` (`prov = DISPLACED`), logs `VacatedLedger`, left-composes `+(DX,DY)` onto $T_u$. | `invalid-patch-syntax`, `unknown-part-in-patch`, `move-part-collision`. |
| `move_segment <seg_id> by DX,DY [--over \| --under]` | *(M2 only)* Lifts `S_L == seg_id` | Moves `(C_L, P_L, S_L, origin_L)` on `L`, `prov = DISPLACED`, sets `rigid = False` unless $K(\text{part}) == 1$ (or only 1 segment occupied). | `move-segment-in-flat-mode`, `unknown-segment-in-patch`, `move-segment-collision`. |
| `restore <U> from <S> [in X,Y,W,H]` & `expose X,Y,W,H` | `restore` fills `-1` vacated cells from `C_S[p_src]` | Computes $p_{\text{src}} = (T_U^{(S)} \circ (T_U^{(F)})^{-1})(p)$; requires `rigid[U] == True`, $s_x^{(F)} == s_x^{(S)}$, $\sigma_U^{(F)} == \sigma_U^{(S)}$, and unedited `p_src` (`restore-stale`); requires `P_S[p_src] == U` (`restore-source-not-owner`). Sets `P = U, prov = DISPLACED, origin = None`. `expose` marks `VALID_TRANSPARENT`. | `restore-source-not-owner`, `restore-stale`, `unknown-part-in-patch`. |

### 4.3 Flat Mode 4-State `VacatedLedger`
Every vacated pixel $p$ classifies using $E(p)$ (`history_under[p]` + active $T_{\text{behind}}$-transformed `overlaps`): **`OCCUPIED`** ($C_F[p] \ge 0$), **`VALID_TRANSPARENT`** ($E(p) = \emptyset$ or `expose`), **`NEEDS_RESTORATION`** ($|E(p)| = 1 \implies$ `WARN [unrestored-vacated]`), or **`STALE_OR_AMBIGUOUS`** ($|E(p)| > 1 \implies$ `WARN [restore-ambiguous]`).

### 4.4 Multi-Layer Mode (`M2`) Invariants (`C2`)
- Unique `z`, `opacity == 255` (`duplicate-layer-z`, `unsupported-layer-opacity`); every part maps to $K(u) \ge 1$ segments (`unmapped-part-in-layers`), `<= 1` segment per `(part, layer)` (`duplicate-part-segment-on-layer`). Whenever any part has $K(u) > 1$, `"segments_grid"` is mandatory (`missing-segments-grid-for-split-part`). Across every layer $L$ and frame $k$: $(C_{L,k}[p] \ge 0) \iff (P_{L,k}[p] \ne -1) \iff (S_{L,k}[p] \ne -1)$ with $\pi(S_{L,k}[p]) = P_{L,k}[p]$ and $\operatorname{layer}(S_{L,k}[p]) = L$ (`segment-part-mismatch`, `unowned-segments`).
- **`flip_x_policy`**: `"in_place_same_layer"` validates at load time that every segment whose part has `mirror_of != null` declares a symmetric same-layer `mirror_segment` (`missing-same-layer-mirror-segment` / `cross-layer-mirror-segment-forbidden`), guaranteeing exact $\operatorname{Composite}(\operatorname{Flip}(\text{layers})) \equiv \operatorname{Flip}(\operatorname{Composite}(\text{layers}))$ with zero cross-layer pixel transfer. `"forbidden"` rejects `flip x` at patch time (`flip-x-forbidden-by-layers`).
- **`segment-seam-gap`**: Evaluated only on segment pairs of the same part that are **simultaneously occupied at Frame 0** (never on mutually exclusive `0px` flip-reserve segments).
- **All-frame `--hide-layer` isolated replay**: Writes `<out>/hidden_<slug>/` and checks $C_{L,k} \equiv C^{\text{iso}}_{L,k}$ for all remaining layers (`WARN [hidden-layer-body-mismatch]`), proving deterministic runtime compositing consistency only (not visual artistic ground truth).

---

## 5. Animation and Geometry Validation

Every check is tagged by its exact epistemic tier (`C8`): **[TIER 1 — DETERMINISTIC ALGORITHMIC]**, **[TIER 2 — CONDITIONAL STRUCTURAL INVARIANT]**, **[TIER 3 — EMPIRICALLY TESTED HEURISTIC]**, or **[TIER 4 — HUMAN VISUAL JUDGMENT]**.

### 5.1 `B1` + `C3` — Hole Matching, Jordan Duality & Hausdorff Thin-Shift Rule
1. **Jordan Dual Connectivity [TIER 1]**: Exterior floodfill on 1px-padded `~M_F(u)` from `(0,0)` and enclosed-hole extraction use $c_{\text{bg}} = 4$ when $c_{\text{fg}} = 8$ and $c_{\text{bg}} = 8$ when $c_{\text{fg}} = 4$. Holes are ordered canonically by `(min_y, min_x)`.
2. **Affine Frame-0 Transform & Cavity Exemption [TIER 1 / TIER 2]**: Transform each Frame-0 hole $H_{0,i}(\sigma_u)$ via exact affine map $T_u$ (`C1`) to $\widehat{H}_{0,i}$. Discard $H_j$ completely inside an active transformed `cavities` box $T_u(R)$. Never delete ambiguous $H_j$ prior to bipartite matching.
3. **Candidate Edge Eligibility $(i, j) \in E_{\text{valid}}$ [TIER 1 NON-TELEPORT PROOF + TIER 3 HEURISTICS]**:
   Let $O^{\text{exact}}_{i,j} = |\widehat{H}_{0,i} \cap H_j|$, $O^{\text{dil}}_{i,j} = |\operatorname{dilate}_8(\widehat{H}_{0,i}, 1) \cap H_j|$, $R^{\text{dil}}_{i,j} = |\widehat{H}_{0,i} \cap \operatorname{dilate}_8(H_j, 1)|$. Edge $(i, j) \in E_{\text{valid}}$ iff ALL three hold:
   - **Forward coverage** *(Tier 3, calibrated in `anatomy_calibration/`)*: $O^{\text{dil}}_{i,j} / |H_j| \ge 0.50$.
   - **Core anchor / Redesigned Hausdorff Thin-Shift Rule (`C3`)**:
     - If $O^{\text{exact}}_{i,j} \ge 1$: require $R^{\text{dil}}_{i,j} / |\widehat{H}_{0,i}| \ge 0.50$ *(Tier 3)*.
     - If $O^{\text{exact}}_{i,j} = 0$: allow $(i, j)$ **iff**:
       1. $\widehat{H}_{0,i} \subseteq M_F(u)$ (old hole closed cleanly),
       2. **$d_H^\infty(\widehat{H}_{0,i}, H_j) = 1$**: $O^{\text{dil}}_{i,j} = |H_j| \land R^{\text{dil}}_{i,j} = |\widehat{H}_{0,i}|$ *(Tier 1: provably rejects every rigid translation $\|\Delta\|_\infty \ge 2$ of any shape, including the Z-tetromino `+(2,0)` counterexample!)*, AND
       3. $\exists v \in \{-1, 0, 1\}^2 \setminus \{(0,0)\}$ such that $(\widehat{H}_{0,i} + v) \cap \widehat{H}_{0,i} = \emptyset$, $|(\widehat{H}_{0,i} + v) \cap H_j| / \max(|\widehat{H}_{0,i}|, |H_j|) \ge 0.50$, **and** $H_j \subseteq \operatorname{dilate}_8(\widehat{H}_{0,i} + v, 1)$ *(Tier 3 alignment gate)*.
   - **Resize bound** *(Tier 3)*: $0.25 \cdot |\widehat{H}_{0,i}| \le |H_j| \le \max(|\widehat{H}_{0,i}| + 2,\; 2 \cdot |\widehat{H}_{0,i}|)$.
4. **Deterministic Optimal Matching [TIER 1]**: Exact max-cardinality bipartite matching on $G = (\mathcal{H}_0(\sigma_u), \mathcal{H}_F^{\text{non-cav}}(u), E_{\text{valid}})$, breaking ties deterministically by maximizing lexicographic integer sum $\sum_{(i,j) \in M} (O^{\text{exact}}_{i,j}, O^{\text{dil}}_{i,j})$, then lexicographically smallest sorted edge list `[(i_0, j_0), ...]`.
5. **Post-Matching Evaluation**:
   - Unmatched $H_j \notin \operatorname{ran}(M^*)$ -> `WARN [new-part-hole]` (`unmatched-or-split`) **[TIER 2 conditional on $E_{\text{valid}}$]**.
   - Unmatched $\widehat{H}_{0,u} \notin \operatorname{dom}(M^*)$ intersecting no matched enclosed hole (closed into solid foreground OR opened to canvas exterior) -> passes cleanly **[TIER 1]**.
   - Unmatched $\widehat{H}_{0,u}$ with $|\widehat{H}_{0,u} \cap H_j| / |\widehat{H}_{0,u}| \ge 0.50$ for some matched $H_j$ -> `WARN [new-part-hole]` (`merged-holes`) **[TIER 3]**.

### 5.2 `B2` — Origin-Aware Socket Movement Evaluation
1. **Base Socket $K_B(J)$ [TIER 2]**: Parent pixels in $T_{\text{parent}}^{(B)}(J_0.\text{anchor\_box})$ (or all $M_B(p)$ if `null`) contacting/overlapping $M_B(u)$ under $J_0.\text{connectivity}$.
2. **Unmoved Socket Set $K^{\text{eff}}_F(J)$ [TIER 1 ORIGIN + TIER 2 LOCAL BAND]**:
   - $K^{\text{orig}}_F(J) = \{q \in K_B(J) \mid P_F[q] = p \land \text{origin}_F[q] = q\}$.
   - Let `band_unchanged(J)` $\iff (M_F(p) \cap \operatorname{dilate}_8(K_B(J), 1)) \equiv (M_B(p) \cap \operatorname{dilate}_8(K_B(J), 1))$.
   - If `band_unchanged(J)`: $K^{\text{eff}}_F(J) = \{q \in K_B(J) \mid P_F[q] = p \land (\text{origin}_F[q] = q \lor \text{prov}_F[q] = \text{NEWLY\_PAINTED})\}$. Else $K^{\text{eff}}_F(J) = K^{\text{orig}}_F(J)$.
3. **Predicate**:
   $$\operatorname{socket\_moved}(J) \iff \big(K_B(J) \ne \emptyset\big) \land \left(\operatorname{socket\_contacts}_{J_0}(M_B(u), K^{\text{eff}}_F(J)) < J_0.\text{min\_contact\_edges} \;\lor\; \frac{|K^{\text{eff}}_F(J)|}{|K_B(J)|} < \text{min\_retain}\right)$$
   - `min_retain` **[TIER 3]**: Provisional default `0.50`, calibrated on `anatomy_calibration/` and frozen in `anatomy_params_frozen.json` prior to `M1.4` (unconditional `0.75` pure-geometry rule rejected).

### 5.3 `B3` + `C4` — Attachment Remnant Detection, `pin_policy` & Calibration Protocol
Applies strictly to `is_attachment_unit: true`. Let $R_F(u) = \{c \in M_F(u) \mid \text{origin}_F[c] = c\}$, $D_F(u) = M_F(u) \setminus R_F(u)$, $E_F(u) = M_B(u) \setminus M_F(u)$.
- **`pin_policy` [TIER 2]**: Requires `is_attachment_unit: true` when `mode != "none"` (`pin-policy-requires-attachment-unit`). On active frames (`anchor_region` looked up from $J_0 = \text{joint}(\sigma_u)$ and mirrored across $W$ if $s_{\text{canvas}} = -1$): `whole_unit` pins $R_F(u)$ (or $R_F(u) \cap R_{\text{anchor}}$) if `joint-gap` passes; `tip_contact` pins $\bigcup \{C \in \operatorname{components}(R_F(u), c_u) \mid C \cap R_{\text{anchor}} \ne \emptyset\}$. Unexcused stationary pixels: $R^*_F(u) = R_F(u) \setminus P_{\text{pin},F}(u)$.
- **Structural Invariant 1 (`socket_moved(J) == True`, outside active `separations`) [TIER 1 EXHAUSTIVE PARTITION / TIER 2 CONDITIONAL] (`C4`)**:
  - Whenever $|R^*_F(u)| \ge 1$:
    - If $|R^*_F(u)| = |M_F(u)|$: emit **`WARN [left-behind]`**.
    - Else ($1 \le |R^*_F(u)| < |M_F(u)|$, exhaustively covering BOTH $|D_F(u)| \ge 1$ AND $D_F(u) = \emptyset \land P_{\text{pin},F}(u) \ne \emptyset$): emit **`WARN [partial-left-behind]`** (`reason="unpinned-stationary-remnant-on-moved-socket"`).
- **Structural Invariant 2 (`socket_moved(J) == False`, $|D_F(u)| \ge 1$, $|R^*_F(u)| \ge 1$, $|E_F(u)| \ge 1$) [TIER 2]**:
  - Every component $C$ of $R^*_F(u)$ (under `parts[u].connectivity`) MUST directly contact **both** $K^{\text{eff}}_F(J)$ (under $J_0.\text{connectivity}$) **and** $D_F(u)$ (under `parts[u].connectivity`), else emit **`WARN [partial-left-behind]`** (`reason="detached-stationary-remnant"`).
  - *Observed behavior*: Passed all 6 tested legitimate stationary-socket classes (curling, prong flex, 25°/30° rotations, flexible bend, foreshortening, knuckle edits) and caught bridged distal (`2E-1`) and detached `d_sock == 0` (`ATTACK-B3-2`) remnants on our synthetic fixture suite (does not prove zero FPs globally across arbitrary unseen art).
- **Explicitly Unresolved Boundary — Stationary-Socket Connected Distal Stubs (`2A`, `2E-2`)**: Intentionally excluded from default structural invariants; covered by `part-area-drift`, `topology-change`, human diff/crop review, and optional research calibration below.
- **Strict Calibration vs Held-Out Protocol (`C7`)**:
  - `evals/corpus/anatomy_calibration/` (synthetic fixtures covering all 9 `B3` categories + `B1`/`B2` edges) is used during `M1.0`–`M1.3` to calibrate Tier 3 constants (`min_retain`, hole coverage/resize/merge ratios, `area_tolerance`, and any opt-in connected-stub experiment), logging per-clip TP/TN/FP/FN to `evals/corpus/anatomy_calibration_log.json`.
  - **Before `M1.4`**, all chosen parameters are frozen into `evals/corpus/anatomy_params_frozen.json`.
  - `evals/corpus/anatomy_held_out/` (authored in a separate zero-context session, SHA-256-frozen in `M1.0`) is **NEVER** used to tune thresholds; it is executed **once** in `M1.4` against `anatomy_params_frozen.json`. Any failed held-out run triggers structural diagnosis on `anatomy_calibration/` + a fresh blind split (`anatomy_held_out_v2`) or human escalation, never parameter tuning on `anatomy_held_out/`.

### 5.4 `B5` — Closed-Cell Separation Metric & Rule Interactions
- **Metric [TIER 1]**: $d_{\text{cell}}(M_C, M_P) = \min_{p \in M_C, q \in M_P} \sqrt{\max(0, |x_p - x_q| - 1)^2 + \max(0, |y_p - y_q| - 1)^2}$. (Note: 1-cell diagonal gap yields $\sqrt{2} \approx 1.4142$.)
- **Empty-Mask Guard [TIER 1]**: If $M_C = \emptyset$ or $M_P = \emptyset$, skip `d_cell` (never raise `ValueError`); pass if covered by active `complete_occlusion: true`, else emit `WARN [missing-separated-part]` (`role="child"|"parent"`).
- **Load Checks & Interactions [TIER 2]**: `min_gap_px >= 0` & `max_distance_px >= min_gap_px` (`invalid-separation-bounds`); no duplicate `(child, frame)` separation (`duplicate-separation-rule`); expand `group:` IDs in `overlaps.occluder` and reject explicit non-`"all"` `overlaps` conflicting with `min_gap_px > 0` `separations` (`conflicting-overlap-and-separation`), while explicit frame-scoped `separations` supersedes default `overlaps.frames: "all"`. Active `separations` exempts `joint-gap` and `left-behind` (hovering), **never** suppressing Structural Invariant 2 (`partial-left-behind` on detached remnants when `min_gap_px == 0`).

### 5.5 Other Level 1 Checks & Failure Crops
- `joint-gap`, `wrong-contact-zone`, `topology-change`, `forbidden-contact`, `wrong-parent` **[TIER 2]**; `part-area-drift` (default `area_tolerance: 0.25`, `null` disables) **[TIER 3]**; 4x–8x failure crops written to `<out>/anatomy/<frame_id>_<code>.png` **[TIER 1]**.

---

## 6. Complete Formal Artifact Schemas (`B7` + `C6`)

### 6.1 Global Path, Serialization, Dimension & Unknown-Field Validation Contracts
1. **Canonical serialization**: Text grids (`.pgrid`, `.parts`, `.segments`, `.mask`) emit UTF-8 LF (`\n`), accept CRLF or LF on read, and normalize `\r\n`/`\r` -> `\n` before SHA-256 hashing. JSON files hash via `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")`.
2. **Path & referenced-file contract**: Every referenced file path MUST be a non-empty relative POSIX path (forward slashes `/`, no NUL bytes, no drive prefix or leading `/`; else `invalid-relative-path`), MUST resolve to an existing regular file on disk (`missing-referenced-file`), and every referenced pixel/mask grid (`.parts`, `.segments`, `.mask`, `underpaint/*.pgrid`) MUST exactly match `master.pgrid`'s `(W, H)` (`grid-dimension-mismatch`).
3. **Unknown-field policy**:
   - **Closed schemas** (`anatomy.json`, `layers.json`, `manifest.json`, `anatomy.lock.json`, `freeze_manifest.json`, `anatomy_params_frozen.json`): Any key not listed in the schema tables below raises `AnatomyError`/`LayerError`/`SpecError("unknown-schema-field")` (with `"approved"` / `"approval*"` raising the dedicated `ai-approval-field-forbidden`).
   - **Open legacy-compatible schema** (`spec.json`): Unknown top-level keys remain ignored (preserving `v0.2.0` `anim.py:load_spec()`), while known M1/M2 keys (`anatomy`, `layers`, per-frame `parts`, known `checks`) are strictly type-validated (`SpecError("invalid-spec-field")`).
4. **Canonical `coordinate_space` Enum Table** (`AnatomyError("invalid-coordinate-space")` on any other value):

| Block / Field | Required Exact Literal | Anchor & Transform Applied |
|---|---|---|
| `joints.<id>.anchor_box` / `allowed_contact` | *(implicit `"parent_master"`)* | Frame-0 `parent` space -> $T_{\text{parent}}(R)$ on $J_0 = \text{joint}(\sigma_u)$. |
| `joints.<id>.pin_policy.coordinate_space` | `"world_master"` (default `"world_master"`) | Canvas world space -> mirrors $[W-(x+w),y,w,h]$ iff $s_{\text{canvas}} = -1$; never translates with `parent`. |
| `overlaps[].coordinate_space` | `"behind_master"` (required) | Frame-0 `behind` space -> $T_{\text{behind}}(R)$. |
| `occlusions[].coordinate_space` | `"occluder_master"` (required) | Frame-0 `occluded_by` space -> $T_{\text{occluded\_by}}(R)$. |
| `cavities[].coordinate_space` | `"part_master"` (required) | Frame-0 `part` space -> $T_u(R)$. |

### 6.2 `anatomy.json` (`pixelsmith-anatomy/1`, Closed Schema)

| Field Path | Req? | Type / Exact Enum / Constraints | Default |
|---|---|---|---|
| `schema` | Yes | Exact literal `"pixelsmith-anatomy/1"` | — |
| `master` | Yes | Relative POSIX path to `.pgrid` | — |
| `parts_grid` | Yes | Relative POSIX path to `.parts` (same `(W, H)` as `master`) | — |
| `handedness` | Yes | Enum `"character" \| "viewer" \| "none"` (`invalid-handedness`) | — |
| `groups` | No | Object `{group_id: {"members": [part_id, ...]}}` (non-empty unique list; part in `<=1` group) | `{}` |
| `parts` | Yes | Non-empty object `{part_id: PartObj}` | — |
| `parts.<id>.parent` | Yes | `part_id \| null` (acyclic DAG; `"group"` key forbidden) | — |
| `parts.<id>.mirror_of` | No | `part_id \| null` (symmetric, irreflexive, preserves `parent` under $\mu$) | `null` |
| `parts.<id>.is_attachment_unit` | No | `bool` | `false` |
| `parts.<id>.topology` | Yes | `"single"` OR `{"mode": "multi", "max_components": int >= 2}` | — |
| `parts.<id>.connectivity` | Yes | Exact int `4 \| 8` | — |
| `parts.<id>.area_tolerance` | No | `float >= 0.0 \| null` (`null` disables `part-area-drift`) | `0.25` |
| `parts.<id>.forbidden_contacts` | No | List of `part_id` or `"group:<gid>"` | `[]` |
| `joints` | Yes | Object `{joint_id: JointObj}` (`"parent"` key forbidden) | — |
| `joints.<id>.child` | Yes | `part_id` (unique across joints; `parts[child].parent != null`) | — |
| `joints.<id>.connectivity` | Yes | Exact int `4 \| 8` | — |
| `joints.<id>.min_contact_edges` | Yes | `int >= 1` | — |
| `joints.<id>.anchor_box` / `allowed_contact` | No | `[x:int, y:int, w:int>=1, h:int>=1] \| null` (`anchor_box` must hit `>=1` parent px at f0) | `null` |
| `joints.<id>.pin_policy` | No | `{"mode": "none"\|"whole_unit"\|"tip_contact", "frames": "all"\|[fid,...], "anchor_region": rect\|null, "coordinate_space": "world_master"}` (`mode!="none"` requires `is_attachment_unit: true`; `tip_contact` requires non-null `anchor_region`) | `{"mode":"none", "frames":"all", "anchor_region":null, "coordinate_space":"world_master"}` |
| `overlaps[]` | No | `{"id": str, "occluder": part_or_group, "behind": part_id, "region": rect, "coordinate_space": "behind_master", "frames": "all"\|[fid,...]}` (`frames` optional default `"all"`) | `[]` |
| `separations[]` | No | `{"id": str, "child": part_id, "frames": "all"\|non-empty [fid,...], "min_gap_px": num>=0, "max_distance_px": num\|null}` | `[]` |
| `occlusions[]` | No | `{"id": str, "part": part_id, "occluded_by": part_id, "frames": non-empty [fid,...], "region": rect, "coordinate_space": "occluder_master", "complete_occlusion": bool, "bridges_parent_joint": bool, "bridges_topology": bool}` (`"all"` forbidden) | `[]` |
| `cavities[]` | No | `{"id": str, "part": part_id, "frames": non-empty [fid,...], "region": rect, "coordinate_space": "part_master"}` (`"all"` forbidden) | `[]` |

### 6.3 `layers.json` (`pixelsmith-layers/1`, Closed Schema)

| Field Path | Req? | Type / Exact Enum / Constraints | Default |
|---|---|---|---|
| `schema` | Yes | Exact literal `"pixelsmith-layers/1"` | — |
| `anatomy` | Yes | Relative POSIX path to `anatomy.json` | — |
| `flip_x_policy` | Yes | Exact enum `"forbidden" \| "in_place_same_layer"` (`invalid-flip-x-policy`) | — |
| `segments_grid` | Yes | Relative POSIX path to `.segments` (required non-null if any part has $K(u) > 1$) `\| null` | — |
| `layers[]` | Yes | Non-empty list of `{"id": str (unique), "name": str, "z": int (unique), "visible": bool, "opacity": 255}` | — |
| `segments.<sid>` | Yes | `{"part": part_id, "layer": layer_id, "mirror_segment": seg_id \| null}` (`<=1` seg per `(part, layer)`; all `anatomy.parts` covered; if `flip_x_policy == "in_place_same_layer"`, mirrored parts MUST have same-layer symmetric `mirror_segment`) | `mirror_segment: null` |
| `underpaint_contracts[]` | No | List of `{"layer": layer_id, "segment": seg_id, "underpaint_grid": path, "underpaint_segments": path\|null, "allowed_occluders": non-empty [seg_id,...] (all `z > layer.z`), "candidate_regions": [rect,...]\|null, "expected_coverage_mask": path}` (`"required_coverage"` forbidden; `underpaint_segments` required non-null if layer has `>=2` contracts) | `[]` |

### 6.4 `spec.json` M1/M2 Extensions (Open Top-Level Schema)

| Field Path | Req? | Type / Validation Rule | Default |
|---|---|---|---|
| `anatomy` | No | Relative POSIX path to `anatomy.json` (`\| null`). If non-null, file must exist (`missing-referenced-file`). | `null` |
| `layers` | No | Relative POSIX path to `layers.json` (`\| null`). Requires `anatomy != null` (`layers-requires-anatomy`). | `null` |
| `frames[i].parts` | No | Relative POSIX path to `.parts` (`\| null`). Expected when `frames[i].grid` is set on an anatomy spec (`WARN [missing-frame-parts]` if omitted). | `null` |
| `checks.min_socket_retain` | No | `float` in `(0.0, 1.0]` (`invalid-spec-field` if outside range). Ignored in Legacy Mode. | `0.50` |

### 6.5 `manifest.json` (`pixelsmith-layer-manifest/1`, Closed Schema — M3-A)

| Field Path | Req? | Type / Constraints |
|---|---|---|
| `schema` | Yes | Exact literal `"pixelsmith-layer-manifest/1"` |
| `app` / `version` / `name` | Yes | `"pixelsmith"`, semver string (`__version__`), non-empty clip name |
| `size` | Yes | `{"w": int >= 1, "h": int >= 1}` |
| `ppu` / `pivot` / `loop` / `direction` | Yes | `int >= 1`, `[float, float]`, `bool`, `"forward" \| "reverse" \| "pingpong"` |
| `palette` | Yes | Non-empty list of `"#rrggbb"` strings |
| `layers[]` | Yes | Ordered ascending by `z`: `{"id": str, "name": str, "z": int, "visible": bool, "opacity": 255}` |
| `frames[]` | Yes | Ordered `0..N-1`: `{"index": int, "id": str, "kind": "key"\|"inbetween", "duration_ms": int >= 1, "events": [str,...], "flattened_png": rel_posix_path, "layer_pngs": {layer_id: rel_posix_path}}` (every `layer.id` present in `layer_pngs`, every PNG exists with exact `(w, h)`) |

### 6.6 `anatomy.lock.json` (`pixelsmith-rig-lock/1`, Closed Schema — Policy B)

| Field Path | Req? | Type / Constraints |
|---|---|---|
| `schema` | Yes | Exact literal `"pixelsmith-rig-lock/1"` |
| `mode` | Yes | Exact enum `"m1" \| "m2"` (`"m2"` required when `spec.layers != null`) |
| `canonicalization` | Yes | Exact object `{"text": "utf8-lf", "json": "utf8-sorted-keys-compact"}` |
| `files` | Yes | Non-empty object `{rel_posix_path: lowercase_64_hex_sha256}`. Must contain exact required file set for `mode` (`master.pgrid`, `anatomy.json`, `master.parts`; plus for `"m2"`: `layers.json`, non-null `segments_grid`, all `expected_coverage_mask`, `underpaint_grid`, and non-null `underpaint_segments`). Extra or missing entries trigger `WARN [lock-invalidated]`. |

### 6.7 Text Grid Grammars (`.parts`, `.segments`, `.mask`)
- **`pixelsmith-parts v1`**: Line 1 `pixelsmith-parts v1`; `size WxH`; `parts`; `. none`; `? unknown`; `<char> <part_id>` (`CHARSET` excl. `.`, `?`); `---`; exactly `H` verbatim rows of width `W` (no `#` stripping after `---`). Unknown `<part_id>` -> `unknown-part-in-parts-grid`.
- **`pixelsmith-segments v1`**: Identical structure with header `pixelsmith-segments v1` and keyword `segments`. Unknown `<segment_id>` -> `unknown-segment-in-segments-grid`.
- **`pixelsmith-mask v1`**: Line 1 `pixelsmith-mask v1`; `size WxH`; optional `#` comments before `---`; `---`; exactly `H` verbatim rows of width `W` containing ONLY `'.'` (`0`) and `'1'` (`1`) (`#` forbidden -> `invalid-mask-character`).

### 6.8 Calibration & Held-Out Corpus Schemas (`evals/corpus/`)
- `anatomy_held_out/expected.json` & `anatomy_calibration/expected.json`: list of `{"id": str, "sprite": str, "category": "clean_deformation"|"defect", "expect_warn": bool, "expect_codes": [str,...], "notes": str}`.
- `anatomy_held_out/freeze_manifest.json` (Closed): `{"schema": "pixelsmith-corpus-freeze/1", "canonicalization": {"text": "utf8-lf", "json": "utf8-sorted-keys-compact"}, "files": {rel_posix_path: sha256}}`.
- `anatomy_params_frozen.json` (Closed): `{"schema": "pixelsmith-anatomy-params/1", "min_socket_retain": float, "hole_fwd_cov": float, "hole_recip_cov": float, "hole_resize_min": float, "hole_resize_max": float, "hole_merge_absorb": float, "default_area_tolerance": float, "calibration_log_sha256": sha256}`.
- `baseline_anatomy_v0_2_0.json`: `{"version": "0.2.0", "clips": [{"id", "v0_2_0_codes", "matched_expected"}], "summary": {"total": 8, "exact_matches": int, "clean_false_positives": int, "defect_recall": int}}`.

---

## 7. Complete Canonical Error & Lint Code Registry (`91` Audited Codes)

| Code | Kind / Stage | Trigger Condition |
|---|---|---|
| `layers-requires-anatomy` / `invalid-spec-field` / `unknown-frame-in-anatomy-rule` | `SpecError` (`load_spec`) | `layers` without `anatomy`, invalid M1/M2 field in `spec.json`, or anatomy rule naming nonexistent frame ID |
| `unknown-schema-field` / `invalid-relative-path` / `missing-referenced-file` / `grid-dimension-mismatch` | `AnatomyError` / `LayerError` / `SpecError` | Unknown key in closed schema, non-relative/invalid POSIX path, missing referenced file, or `(W, H)` mismatch vs `master.pgrid` |
| `ai-approval-field-forbidden` | `AnatomyError` / `LayerError` | `"approved"` or `"approval*"` key present at any depth |
| `invalid-handedness` / `asymmetric-mirror-of` / `asymmetric-mirror-hierarchy` / `invalid-coordinate-space` | `AnatomyError` (load) | Bad `handedness`, non-symmetric `mirror_of`, `parts[μ(u)].parent != μ(parts[u].parent)`, or invalid `coordinate_space` enum |
| `duplicate-relationship-field` / `part-in-multiple-groups` / `root-part-cannot-have-parent-joint` / `duplicate-child-joint` / `missing-joint-or-separation` / `empty-joint-anchor` | `AnatomyError` (load) | Forbidden `"group"` in `parts` or `"parent"` in `joints`, multi-group part, invalid joint hierarchy, or empty Frame-0 `anchor_box` |
| `invalid-pin-policy` / `pin-policy-requires-attachment-unit` | `AnatomyError` (load) | Bad `pin_policy.mode`, `tip_contact` with null `anchor_region`, or non-`"none"` `pin_policy` on `is_attachment_unit: false` |
| `invalid-separation-bounds` / `duplicate-separation-rule` / `conflicting-overlap-and-separation` | `AnatomyError` (load) | `min_gap_px < 0` or `max_distance_px < min_gap_px`, duplicate `(child, frame)` separation, or explicit non-`"all"` overlap conflicting with `min_gap_px > 0` separation |
| `invalid-occlusion-or-cavity-frames` | `AnatomyError` (load) | `occlusions` or `cavities` uses `"frames": "all"` or empty `frames` list |
| `unknown-part-in-parts-grid` / `frame0-ownership-mismatch` | `AnatomyError` (`anatomy check`) | Unknown part in `.parts`, `(master >= 0) != (parts >= 0)`, or `UNKNOWN` at Frame 0 |
| `invalid-patch-syntax` / `layer-directive-in-flat-mode` / `move-segment-in-flat-mode` / `unknown-part-in-patch` / `unknown-layer-in-patch` / `unknown-segment-in-patch` | `PatchError` | Malformed syntax (incl. `--reown` outside `own`), M2 directives in M1, or unknown part/layer/segment ID |
| `unscoped-coord-op-in-multilayer` / `part-not-on-layer` / `ownership-reassignment-conflict` | `PatchError` | M2 coord op without `layer <L>`, `own <part>` absent on `<L>`, or cross-part write without `own --reown` |
| `copy-collision` / `move-collision` / `move-part-collision` / `move-segment-collision` / `duplicate-attachment-copy` / `ambiguous-multipart-copy` | `PatchError` | Unflagged cross-part overwrite, attachment duplication via `copy`, or ambiguous multi-part `copy` |
| `restore-source-not-owner` / `restore-stale` / `flip-x-forbidden-by-layers` | `PatchError` | Invalid restore owner, flipped/non-rigid/edited restore source, or `flip x` executed under `flip_x_policy: "forbidden"` |
| `invalid-flip-x-policy` / `duplicate-layer-z` / `unsupported-layer-opacity` / `unmapped-part-in-layers` / `missing-segments-grid-for-split-part` / `segment-multi-layer` / `duplicate-part-segment-on-layer` / `unknown-segment-in-segments-grid` / `segment-part-mismatch` | `LayerError` (M2 load) | Bad `flip_x_policy`, duplicate `z`, `opacity != 255`, unmapped part, split part missing `segments_grid`, duplicate `(part, layer)` segment, unknown `.segments` ID, or $\pi(S) \ne P$ |
| `cross-layer-mirror-segment-forbidden` / `missing-same-layer-mirror-segment` | `LayerError` (M2 load) | Cross-layer/asymmetric `mirror_segment`, or `flip_x_policy: "in_place_same_layer"` segment with `mirror_of != null` lacking same-layer `mirror_segment` |
| `rect-coverage-not-ground-truth` / `missing-expected-coverage-mask` / `invalid-mask-character` / `empty-expected-coverage-mask` / `overlapping-expected-coverage-masks` / `missing-underpaint-segments-for-multi-contract` | `LayerError` (M2 check) | Legacy `required_coverage`, missing `.mask`, non-`'.'`/`'1'` char in `.mask`, `E_cov == ∅`, overlapping same-layer `E_cov`, or multi-contract layer missing `underpaint_segments` |
| `expected-coverage-outside-occluder` / `underpaint-outside-occluder` / `underpaint-overwrites-visible` / `invalid-underpaint-occluder` / `underpaint-incomplete` / `underpaint-exceeds-expected-coverage` / `composite-mismatch-f0` | `LayerError` (M2 check) | Frame-0 coverage/underpaint bounds, $M_{\text{up}, c} \ne E_{\text{cov}, c}$, or `composite(visible, f0) != master` |
| `segment-seam-gap` | `LayerError` / `WARN` (M2) | Frame-0 simultaneously occupied split-part segments separate across frames |
| `missing-frame-parts` / `unowned-pixels` / `unowned-segments` / `missing-attachment-unit` / `missing-separated-part` | `WARN` (frame lint) | Full-grid frame lacks `.parts`, `UNKNOWN` pixels/segments, or vanished attachment/separated part without `complete_occlusion: true` |
| `part-area-drift` / `new-part-hole` / `joint-gap` / `wrong-contact-zone` / `separation-gap-too-small` / `separation-distance-exceeded` / `wrong-parent` / `forbidden-contact` | `WARN` (frame lint) | Area drift (`Tier 3`), hole failure (`B1`/`C3`), joint contact gap, separation bounds (`B5`), wrong parent, or unexempted forbidden contact |
| `left-behind` / `partial-left-behind` / `topology-change` / `invalid-occlusion` / `unrestored-vacated` / `restore-ambiguous` / `split-part-move` | `WARN` (frame lint) | Unpinned stationary remnants (`B2`/`B3`/`C4`), topology breach, empty occlusion, vacated ledger warnings, or partial raw `move` on attachment unit |
| `lock-invalidated` / `hidden-layer-body-mismatch` | `WARN` (`--require-lock` / `--hide-layer`) | Rig lock canonical SHA-256 mismatch, or hidden-layer render differing from isolated-layer replay `C^{iso}_{L,k}` |

---

## 8. Tree Enemy Canonical Example (`B4`, `C2`, `N-B4.1`, `N-B4.2`)

### 8.1 Pixel-Verified Coordinate Evidence (`examples/tree_enemy/master.pgrid`, `128x128`, `6,655` opaque px)
- `right_claw_inner` (`(48,94..95)`, `(47..48,95)`) 4-connects to `trunk` (`(49,94..95)`, `(47..48,96)`) -> `ov_right_claw_inner_trunk` `[45,93,6,4]` (`18px`).
- `right_claw_middle` (`(38..40,104..105)`) & `right_claw_outer` (`(31..33,104)`) 4-connect to lower dark root flange `(32..44,105..106)` (`root_right`, seam with `trunk` at `x=44|45`) -> `ov_right_claw_mid_root` `[36,100,7,7]` (`32px`) & `ov_right_claw_outer_root` `[30,103,5,4]` (`12px`).
- Character-handed root `anchor_region` boxes (`0px` pairwise overlap; `0` opaque px in gap `x=66..72, y=114..121`): `j_root_right` `[22,110,14,6]` (`26px`, viewer-left), `j_root_center` `[36,114,30,8]` (`97px`), `j_root_left` `[73,110,32,10]` (`120px`, viewer-right).
- Asymmetric shoulder/wrist `anchor_box` pairs (`j_right_shoulder` `[42,62,10,14]` `109px` vs `j_left_shoulder` `[76,72,10,14]` `118px`; `j_right_wrist` `[32,81,14,6]` `62px` vs `j_left_wrist` `[90,84,14,6]` `75px`) transform via $(T_u, \sigma_u)$ (`C1`).

### 8.2 Canonical `anatomy.json` (`pixelsmith-anatomy/1`)
```json
{
  "schema": "pixelsmith-anatomy/1",
  "master": "master.pgrid",
  "parts_grid": "master.parts",
  "handedness": "character",
  "groups": {
    "right_arm": {"members": ["right_forearm", "right_hand", "right_claw_outer", "right_claw_middle", "right_claw_inner"]},
    "left_arm":  {"members": ["left_forearm", "left_hand", "left_claw_inner", "left_claw_middle", "left_claw_outer"]},
    "roots":     {"members": ["root_back", "root_right", "root_center", "root_left"]}
  },
  "parts": {
    "trunk":             {"parent": null,            "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
    "head_face":         {"parent": "trunk",         "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
    "canopy":            {"parent": "trunk",         "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
    "hanging_vines":     {"parent": "canopy",        "topology": {"mode": "multi", "max_components": 6}, "connectivity": 8, "area_tolerance": 0.25},
    "root_back":         {"parent": "trunk",         "topology": {"mode": "multi", "max_components": 4}, "connectivity": 8, "area_tolerance": 0.25},
    "root_right":        {"parent": "trunk",         "mirror_of": "root_left",  "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
    "root_center":       {"parent": "trunk",         "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
    "root_left":         {"parent": "trunk",         "mirror_of": "root_right", "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
    "right_forearm":     {"parent": "trunk",         "mirror_of": "left_forearm",      "topology": "single", "connectivity": 4, "area_tolerance": 0.25},
    "right_hand":        {"parent": "right_forearm", "mirror_of": "left_hand",         "topology": "single", "connectivity": 4, "area_tolerance": 0.25},
    "right_claw_outer":  {"parent": "right_hand",    "mirror_of": "left_claw_outer",   "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "forbidden_contacts": ["trunk", "group:roots"]},
    "right_claw_middle": {"parent": "right_hand",    "mirror_of": "left_claw_middle",  "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "forbidden_contacts": ["trunk", "group:roots"]},
    "right_claw_inner":  {"parent": "right_hand",    "mirror_of": "left_claw_inner",   "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "forbidden_contacts": ["trunk", "group:roots"]},
    "left_forearm":      {"parent": "trunk",         "mirror_of": "right_forearm",     "topology": "single", "connectivity": 4, "area_tolerance": 0.25},
    "left_hand":         {"parent": "left_forearm",  "mirror_of": "right_hand",        "topology": "single", "connectivity": 4, "area_tolerance": 0.25},
    "left_claw_inner":   {"parent": "left_hand",     "mirror_of": "right_claw_inner",  "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "forbidden_contacts": ["trunk", "group:roots"]},
    "left_claw_middle":  {"parent": "left_hand",     "mirror_of": "right_claw_middle", "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "forbidden_contacts": ["trunk", "group:roots"]},
    "left_claw_outer":   {"parent": "left_hand",     "mirror_of": "right_claw_outer",  "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "forbidden_contacts": ["trunk", "group:roots"]}
  },
  "joints": {
    "j_head":              {"child": "head_face",         "connectivity": 4, "min_contact_edges": 4},
    "j_canopy":            {"child": "canopy",            "connectivity": 4, "min_contact_edges": 6},
    "j_vines":             {"child": "hanging_vines",     "connectivity": 8, "min_contact_edges": 2},
    "j_root_back":         {"child": "root_back",         "connectivity": 8, "min_contact_edges": 2},
    "j_root_right":        {"child": "root_right",        "connectivity": 4, "min_contact_edges": 2, "pin_policy": {"mode": "tip_contact", "frames": "all", "anchor_region": [22, 110, 14, 6],  "coordinate_space": "world_master"}},
    "j_root_center":       {"child": "root_center",       "connectivity": 4, "min_contact_edges": 2, "pin_policy": {"mode": "tip_contact", "frames": "all", "anchor_region": [36, 114, 30, 8],  "coordinate_space": "world_master"}},
    "j_root_left":         {"child": "root_left",         "connectivity": 4, "min_contact_edges": 2, "pin_policy": {"mode": "tip_contact", "frames": "all", "anchor_region": [73, 110, 32, 10], "coordinate_space": "world_master"}},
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
    {"id": "ov_right_claw_inner_trunk", "occluder": "right_claw_inner",  "behind": "trunk",      "region": [45, 93, 6, 4],  "coordinate_space": "behind_master", "frames": "all"},
    {"id": "ov_right_claw_mid_root",    "occluder": "right_claw_middle", "behind": "root_right", "region": [36, 100, 7, 7], "coordinate_space": "behind_master", "frames": "all"},
    {"id": "ov_right_claw_outer_root",  "occluder": "right_claw_outer",  "behind": "root_right", "region": [30, 103, 5, 4], "coordinate_space": "behind_master", "frames": "all"}
  ],
  "separations": [],
  "occlusions": [],
  "cavities": []
}
```

### 8.3 Canonical Flip-Capable `layers.json` (`28` Segments, `flip_x_policy: "in_place_same_layer"`, `C2`)
*(A non-flipping rig may instead set `"flip_x_policy": "forbidden"`, `"segments_grid": null`, and omit the 10 `_back`/`_front` mirror-reserve segments.)*
```json
{
  "schema": "pixelsmith-layers/1",
  "anatomy": "anatomy.json",
  "flip_x_policy": "in_place_same_layer",
  "segments_grid": "master.segments",
  "layers": [
    {"id": "back_roots",    "name": "Back Roots",    "z": 10, "visible": true, "opacity": 255},
    {"id": "back_limbs",    "name": "Back Limbs",    "z": 20, "visible": true, "opacity": 255},
    {"id": "body",          "name": "Body / Trunk",  "z": 30, "visible": true, "opacity": 255},
    {"id": "front_arms",    "name": "Front Arms",    "z": 40, "visible": true, "opacity": 255},
    {"id": "front_details", "name": "Front Details", "z": 50, "visible": true, "opacity": 255}
  ],
  "segments": {
    "seg_root_back":              {"part": "root_back",         "layer": "back_roots",    "mirror_segment": null},
    "seg_left_forearm_back":      {"part": "left_forearm",      "layer": "back_limbs",    "mirror_segment": "seg_right_forearm_back"},
    "seg_right_forearm_back":     {"part": "right_forearm",     "layer": "back_limbs",    "mirror_segment": "seg_left_forearm_back"},
    "seg_left_hand_back":         {"part": "left_hand",         "layer": "back_limbs",    "mirror_segment": "seg_right_hand_back"},
    "seg_right_hand_back":        {"part": "right_hand",        "layer": "back_limbs",    "mirror_segment": "seg_left_hand_back"},
    "seg_left_claw_inner_back":   {"part": "left_claw_inner",   "layer": "back_limbs",    "mirror_segment": "seg_right_claw_inner_back"},
    "seg_right_claw_inner_back":  {"part": "right_claw_inner",  "layer": "back_limbs",    "mirror_segment": "seg_left_claw_inner_back"},
    "seg_left_claw_middle_back":  {"part": "left_claw_middle",  "layer": "back_limbs",    "mirror_segment": "seg_right_claw_middle_back"},
    "seg_right_claw_middle_back": {"part": "right_claw_middle", "layer": "back_limbs",    "mirror_segment": "seg_left_claw_middle_back"},
    "seg_left_claw_outer_back":   {"part": "left_claw_outer",   "layer": "back_limbs",    "mirror_segment": "seg_right_claw_outer_back"},
    "seg_right_claw_outer_back":  {"part": "right_claw_outer",  "layer": "back_limbs",    "mirror_segment": "seg_left_claw_outer_back"},
    "seg_trunk":                  {"part": "trunk",             "layer": "body",          "mirror_segment": null},
    "seg_head_face":              {"part": "head_face",         "layer": "body",          "mirror_segment": null},
    "seg_canopy":                 {"part": "canopy",            "layer": "body",          "mirror_segment": null},
    "seg_root_right":             {"part": "root_right",        "layer": "body",          "mirror_segment": "seg_root_left"},
    "seg_root_center":            {"part": "root_center",       "layer": "body",          "mirror_segment": null},
    "seg_root_left":              {"part": "root_left",         "layer": "body",          "mirror_segment": "seg_root_right"},
    "seg_right_forearm_front":    {"part": "right_forearm",     "layer": "front_arms",    "mirror_segment": "seg_left_forearm_front"},
    "seg_left_forearm_front":     {"part": "left_forearm",      "layer": "front_arms",    "mirror_segment": "seg_right_forearm_front"},
    "seg_right_hand_front":       {"part": "right_hand",        "layer": "front_arms",    "mirror_segment": "seg_left_hand_front"},
    "seg_left_hand_front":        {"part": "left_hand",         "layer": "front_arms",    "mirror_segment": "seg_right_hand_front"},
    "seg_right_claw_outer_front": {"part": "right_claw_outer",  "layer": "front_arms",    "mirror_segment": "seg_left_claw_outer_front"},
    "seg_left_claw_outer_front":  {"part": "left_claw_outer",   "layer": "front_arms",    "mirror_segment": "seg_right_claw_outer_front"},
    "seg_right_claw_middle_front":{"part": "right_claw_middle", "layer": "front_arms",    "mirror_segment": "seg_left_claw_middle_front"},
    "seg_left_claw_middle_front": {"part": "left_claw_middle",  "layer": "front_arms",    "mirror_segment": "seg_right_claw_middle_front"},
    "seg_right_claw_inner_front": {"part": "right_claw_inner",  "layer": "front_arms",    "mirror_segment": "seg_left_claw_inner_front"},
    "seg_left_claw_inner_front":  {"part": "left_claw_inner",   "layer": "front_arms",    "mirror_segment": "seg_right_claw_inner_front"},
    "seg_hanging_vines":          {"part": "hanging_vines",     "layer": "front_details", "mirror_segment": null}
  },
  "underpaint_contracts": [
    {
      "layer": "body",
      "segment": "seg_trunk",
      "underpaint_grid": "underpaint/body.pgrid",
      "underpaint_segments": "underpaint/body.segments",
      "allowed_occluders": ["seg_right_forearm_front", "seg_right_hand_front", "seg_right_claw_inner_front", "seg_hanging_vines"],
      "candidate_regions": [[42, 64, 12, 20], [45, 91, 6, 6], [40, 40, 24, 19]],
      "expected_coverage_mask": "underpaint/body_trunk_expected.mask"
    },
    {
      "layer": "body",
      "segment": "seg_root_right",
      "underpaint_grid": "underpaint/body.pgrid",
      "underpaint_segments": "underpaint/body.segments",
      "allowed_occluders": ["seg_right_claw_middle_front", "seg_right_claw_outer_front"],
      "candidate_regions": [[30, 100, 13, 7]],
      "expected_coverage_mask": "underpaint/body_root_right_expected.mask"
    }
  ]
}
```

---

## 9. Expected Coverage and Human Review Workflow (`B6`)

- **Safe `.mask` Parsing [TIER 1]**: `'1'`/`'.'` only, parsed verbatim after `---` (`invalid-mask-character` on `#`), `empty-expected-coverage-mask` on `|E_cov| == 0`.
- **Multi-Contract Scoping [TIER 1 / TIER 2]**: Mandatory `underpaint_segments` when a layer has `>= 2` contracts (`missing-underpaint-segments-for-multi-contract`), pairwise disjoint `E_cov` (`overlapping-expected-coverage-masks`), exact per-contract equality $M_{\text{up}, c} \equiv E_{\text{cov}, c}$ (`underpaint-incomplete` / `underpaint-exceeds-expected-coverage`), and `composite(visible, f0) == master.pgrid` (`composite-mismatch-f0`).
- **Moving-Occluder Review Gate [TIER 4]**: Opposite-neighbor and `>= 2`-neighbor cutout heuristics remain rejected. Visual completeness of hidden cutouts is enforced by mandatory human inspection of **5-panel `layers preview`** (Panel 1 Master, Panel 2 Expected Coverage ONLY, Panel 3 Actual Underpaint + Diff, Panel 4 Complete Layer Foregrounds Hidden, Panel 5 Frame-0 Composite) prior to `anatomy lock --layers`, paired with runtime isolated-replay consistency ($C_{L,k} \equiv C^{\text{iso}}_{L,k}$). Unkeyed Policy B locks verify static rig integrity only and cannot cryptographically prevent an autonomous shell agent from running `anatomy lock` without human sign-off.

---

## 10. M1 / M2 / M3 Milestones (`B8`, `C7`)

> **Direct-`main` Git Workflow (Explicit User-Authorized Override)**: Phase 3 executes sequential commits (`M1`, `M2`, `M3`) directly on `main` (overriding [3-implement.md](file:///d:/pixelsmith/prompts/3-implement.md#L14) / [context.md](file:///d:/pixelsmith/prompts/context.md#L92) and logged in `PROGRESS-anatomy-attachments.md`), pausing for human review of `claw_reach.gif` after M1 and 5-panel `layers preview` + `claw_reach_layered.gif` after M2.

- **Exact CLI Additions**:
  - M1: `pixelsmith anatomy check|preview|lock`, `pixelsmith anim lint|build --require-lock`.
  - M2: `pixelsmith layers propose|check|preview`, `pixelsmith anim lint|build [--hide-layer <id>]...`.
  - M3: Automatic M3-A `layers/` + `manifest.json` on Multi-Layer builds; opt-in `--aseprite-experimental`.
- **Milestone 1 (`M1.0` -> `M1.1` -> `M1.2a` -> `M1.2b` -> `M1.3a` -> `M1.3b` -> `M1.4`)**:
  - **`M1.0`**: (a) Author synthetic **`evals/corpus/anatomy_calibration/`** (used for threshold selection in `M1.0`–`M1.3`). (b) In a separate zero-context session, author and SHA-256-freeze **`evals/corpus/anatomy_held_out/`** (`8` clips + `freeze_manifest.json` + `baseline_anatomy_v0_2_0.json`) — **never read for tuning**. (c) `[MODIFY] tests/test_evals.py` to enforce `anatomy_held_out/` integrity & baseline (verified failing before files exist, passing after!). (d) Track `examples/tree_enemy/{brief.json,master.pgrid,anims/idle/spec.json,anims/idle/*.patch}` (excluding `**/out/`), author `master.parts`, prototype `claw_reach`.
  - **`M1.1`**: Formal schemas (`Section 6`), `.parts`, canonical LF/JSON `anatomy.lock.json`, `syn_3claw`, `anatomy check|preview|lock`.
  - **`M1.2a`**: Patch engine, `origin_F`/`prov`, exact non-commutative affine $(T_u, \sigma_u)$ (`C1`), `move_part`, complete `flip x` metadata mapping (`C5`).
  - **`M1.2b`**: 5-case `copy`, 4-state `VacatedLedger`, `expose`, affine `restore`.
  - **`M1.3a`**: Origin-aware `socket_moved` (`B2`), partition-complete Hard Invariants 1 & 2 (`B3`, `C4`), `tip_contact` pinning, guarded `d_cell` separations (`B5`).
  - **`M1.3b`**: Jordan dual holes + Hausdorff thin-shift rule (`B1`, `C3`), `part-area-drift`, 4x–8x failure crops; **freeze all tuned parameters into `evals/corpus/anatomy_params_frozen.json`** based strictly on `anatomy_calibration/` (`C7`).
  - **`M1.4`**: Build `claw_reach`; run **one-shot evaluation** on `evals/corpus/anatomy_held_out/` using `anatomy_params_frozen.json` (target: `>= 7/8` exact, `<= 1/4` clean FPs; **Non-Goodhart Fallback**: never tune parameters on `anatomy_held_out/` — diagnose structural bugs on `anatomy_calibration/` and evaluate on fresh `anatomy_held_out_v2` or escalate to human); pause for human review of `claw_reach.gif`.
- **Milestone 2 (`M2.1` -> `M2.2` -> `M2.3`)**: `layers.json` (`flip_x_policy`, `28` segments, `master.segments`), safe `.mask` (`'1'`/`.`), multi-contract `underpaint_segments`, 5-panel `layers preview`, `anatomy lock --layers`, in-place `flip x` (`C2`), isolated-replay `--hide-layer`, human 5-panel review + `claw_reach_layered.gif` sign-off.
- **Milestone 3 (`M3.1` -> `M3.2` -> `M3.3`)**: Standalone `layers/` PNGs + `manifest.json` (`pixelsmith-layer-manifest/1`) with `0px` RGBA composite equivalence; opt-in `--aseprite-experimental` verified by separate-session `tests/aseprite_verify.py` + `skipif` CLI test; `import_aseprite.lua` placed in `skills/pixelsmith/references/` (labelled untested); `SKILL.md <= 110` lines (`tests/test_prompts.py` green); clean `git archive HEAD` fresh-venv full `pytest -q` + Tree Enemy M1/M2/M3 checks.

---

## 11. Regression and Held-Out Test Matrix

- **Paired Regression Suite (`67` Paired Cases)**: All `53` R1–R4 cases (updated to R5.1) + `8` R5 blocker suites (`R5.B1`–`R5.B8`) + **`6` dedicated R5.1 correction suites (`R5_1.C1`–`R5_1.C6`)**:
  - `R5_1.C1`: `move -> flip`, `flip -> move`, `move -> flip -> move`, `move -> flip -> flip`, asymmetric `mirror_of` pair transform, and `restore-stale` across flip parity.
  - `R5_1.C2`: Tree Enemy 28-segment `in_place_same_layer` `flip x`, `cross-layer-mirror-segment-forbidden`, `missing-same-layer-mirror-segment`, `flip-x-forbidden-by-layers`, and non-triggering `segment-seam-gap` on `0px` flip-reserve segments.
  - `R5_1.C3`: Z-tetromino `+(2,0)` teleport, shrunk Z-teleport, `2x2` collar-wrap U-shape (all FAIL) vs `1x3` slit + growth, diagonal line, L-shape, and Z-tetromino genuine `+(1,-1)` shift (all PASS).
  - `R5_1.C4`: `socket_moved=True, D_F=∅` with 1 pinned + 1 unpinned component -> `partial-left-behind`; single pinned component -> `0` warns; fully unpinned -> `left-behind`.
  - `R5_1.C5`: All 11 metadata fields under `flip x` + `asymmetric-mirror-hierarchy` load rejection.
  - `R5_1.C6`: Closed-schema `unknown-schema-field`, `invalid-spec-field`, `invalid-relative-path`, `missing-referenced-file`, `grid-dimension-mismatch`, `invalid-coordinate-space`.
- **Strict Separation of 4 Measurement Artifacts (`C7`)**: `anatomy_calibration/` (tuning allowed) -> `anatomy_params_frozen.json` (locked pre-`M1.4`) -> `anatomy_held_out/` (one-shot untuned) -> Human Visual Review (GIFs, Panels 2 & 4, live Aseprite).

---

## 12. Risks and Unresolved Decisions

- **Risks**: (1) Stationary-socket connected distal stubs (`2A`/`2E-2`) remain outside structural invariants; (2) Calibrated heuristics (`min_retain`, hole ratios, `area_tolerance`) could still misclassify unforeseen styles; (3) Manual redraw altering a pixel inside `dilate_8(K_B)` conservatively flags `socket_moved = True`; (4) Non-rigid `1px`-shifted asymmetric hole merge (`ATTACK-B1-4`); (5) Mutual omission in `.mask` + `.pgrid` or autonomous self-locking under unkeyed Policy B; (6) Untested commercial `.aseprite` reopen (`A6`).
- **Unresolved Decisions for Human Confirmation**: (1) Whether `M1.0` tracks `examples/tree_enemy/master_x4.png` alongside text base files (recommended: omit PNGs, rebuildable); (2) Confirmation that stationary-socket connected stubs (`B3` Case 2b-ii) remain scoped to `M1.0` calibration research rather than blocking Phase 2 on a separate geometry spike.

---

## 13. Backward Compatibility

- **29 git-tracked legacy specs** (`examples/slime/` + `evals/corpus/`) execute on the untouched `v0.2.0` path (`test_backward_compat_legacy_suite`).
- `pixelsmith anim retime` works transparently on M1/M2 specs via `resolve_frames(spec)`.
- Standalone `pixelsmith patch` rejects M1/M2 anatomy/layer directives with an actionable `PatchError` pointing to `anim build`/`anim lint`.
- M1/M2 specs require `pixelsmith >= 0.3.0`.

---

## 14. Verification and Acceptance Criteria

```powershell
$env:PYTHONPATH="src"; python -m pytest -q
pixelsmith anim lint examples/slime/anims/idle/spec.json --strict
pixelsmith anatomy check examples/tree_enemy/anatomy.json --strict
pixelsmith layers check examples/tree_enemy/layers.json --strict
pixelsmith anim build examples/tree_enemy/anims/claw_reach/spec.json -o $env:TEMP\ps_m1 --strict --require-lock
pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o $env:TEMP\ps_m3 --aseprite-experimental --strict --require-lock
pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o $env:TEMP\ps_m3 --hide-layer front_arms --strict
# Plus clean `git archive HEAD` zip -> fresh virtualenv `pip install ".[dev]"` -> `pytest -q`
```
- **Definition of Done**: `217` baseline tests + `29` legacy specs unchanged; sequential `M1`/`M2`/`M3` commits on `main` only after Phase 2 approval + human `APPROVED:` reply; `anatomy_calibration/` vs `anatomy_held_out/` separation enforced (`anatomy_params_frozen.json` committed before one-shot `M1.4`); all `67` paired fixtures + all `91` registered error codes covered; `SKILL.md <= 110` lines (`tests/test_prompts.py` green); clean `git archive HEAD` fresh-venv green; Section 15 honest labels verbatim.

---

## 15. Explicit Guarantees, Heuristics & Limitations (`C8`)

| Epistemic Tier | Exact Scope & Mandatory Honest Boundary |
|---|---|
| **Tier 1 — Deterministic Algorithmic Behavior** *(code-level mathematical properties independent of art)* | (1) Affine group closure $(T_u, \sigma_u)$ across arbitrary `move`/`shift`/`flip x` sequences (`C1`); (2) Hausdorff non-teleport theorem $d_H^\infty(H, H + \Delta) \ge \|\Delta\|_\infty \ge 2$ rejecting every rigid $\ge 2\text{px}$ hole teleport (`C3`); (3) Exact Jordan dual `(8,4)/(4,8)` floodfill & deterministic bipartite tie-breaking; (4) Exact in-place M2 flip equivalence $\operatorname{Composite}(\operatorname{Flip}(\text{layers})) \equiv \operatorname{Flip}(\operatorname{Composite}(\text{layers}))$ (`C2`); (5) Exhaustive Hard Invariant 1 partition firing on every non-empty $R^*_F$ on moved sockets (`C4`); (6) Crash-free empty-mask guards in `d_cell`; (7) Exact `'1'`/`.`, verbatim post-`---` `.mask` parsing & LF/canonical-JSON SHA-256 parity; (8) `0px` RGBA composite diff for M3-A `layers/` PNGs & all-frame isolated-replay consistency check. |
| **Tier 2 — Structural Invariants Conditional on Correctly Authored Anatomy** *(hold assuming accurate `.parts`, `anatomy.json`, `layers.json`, `.mask`; finite tests never prove zero FPs globally)* | Frame-0 ownership & $\pi(S) \equiv P$; single-source & mirror-parent hierarchy; `joint-gap`, `wrong-contact-zone`, `forbidden-contact`, `wrong-parent`, `topology-change`, `separation-gap-too-small`, `separation-distance-exceeded`, `missing-separated-part`, `left-behind`, `partial-left-behind` (Invariants 1 & 2), `unrestored-vacated`, `restore-ambiguous`, and Frame-0 $M_{\text{up}, c} \equiv E_{\text{cov}, c}$. **Observed `0` FPs on our synthetic fixture matrix does not guarantee `0` FPs across all unseen sprites or authoring styles.** |
| **Tier 3 — Empirically Tested Heuristics** *(calibrated on `anatomy_calibration/`, frozen before `M1.4`; emit `WARN` only, never hard errors)* | `B1` hole coverage (`0.50`), shifted-alignment (`0.50`), resize bounds (`0.25x..max(+2,2x)`), post-merge absorption (`0.50`); `B2` partial-socket retention (`min_retain = 0.50`); `part-area-drift` default `area_tolerance` (`0.25`, `0.20` on claws); any future opt-in stationary-socket stub heuristic. |
| **Tier 4 — Human Visual Judgment & Unverifiable Host Items** *(mandatory honest labels)* | (1) Live GIF motion appeal (*"Structural checks passed; motion quality requires human GIF inspection."*). (2) Artistic truth of hidden underpaint & moving-occluder cutouts (*"Automated checks verify `M_up == E_cov` and isolated-replay consistency; visual silhouette accuracy requires human review of `layers preview` Panels 2 & 4."*). (3) Commercial Aseprite reopen & `import_aseprite.lua` (*"Experimental (`--aseprite-experimental`): verified via separate-session parser; not yet reopened in commercial Aseprite."*). (4) Unkeyed `anatomy.lock.json` (*"Verifies canonical SHA-256 drift only; does not prove human identity or approve patches."*). (5) Unity C# compilation & macOS/Linux execution (*"Not compiled in Unity; verified locally on Windows Python 3.14."*). |

---

## 16. Revision 5 -> Revision 5.1 Change Map

| Revision 5 ([PLAN-anatomy-attachments-R5.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.md)) | Revision 5.1 ([PLAN-anatomy-attachments-R5.1.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.1.md)) | Exact Correction Applied |
|---|---|---|
| Sec 3.3 & 4.1–4.2 (`(flipped_x, net_delta)`) | Sec 1 (`C1`), Sec 3.3, Sec 4.1–4.2 | Replaced commuting scalars with exact non-commutative affine state $(T_u, \sigma_u)$ + $s_{\text{canvas}}$ and inverse `restore` lookup. |
| Sec 4.4 & 8.3 (18 segments, arms on different layers, `flip x` broken) | Sec 1 (`C2`), Sec 4.4, Sec 6.3, Sec 8.3 | Added `flip_x_policy` (`"forbidden" \| "in_place_same_layer"`), load-time `missing-same-layer-mirror-segment`, 28-segment flip-capable Tree Enemy `layers.json`, and Frame-0 non-empty scoping for `segment-seam-gap`. |
| Sec 5.1 (`O_exact == 0` thin-axis only -> Z-tetromino teleport bug) | Sec 1 (`C3`), Sec 5.1 | Added exact $d_H^\infty(\widehat{H}_{0,i}, H_j) = 1$ ($O^{\text{dil}} = |H_j| \land R^{\text{dil}} = |\widehat{H}_{0,i}|$) + $H_j \subseteq \operatorname{dilate}_8(\widehat{H}_{0,i} + v, 1)$ with formal non-teleport proof. |
| Sec 5.3.2 (Hard Invariant 1 gap when `D_F == ∅` & `P_pin != ∅`) | Sec 1 (`C4`), Sec 5.3 | Made Hard Invariant 1 an exhaustive partition (`|R*_F| == |M_F|` -> `left-behind`, else `1 <= |R*_F| < |M_F|` -> `partial-left-behind`). |
| Sec 3.3 (partial `flip x` list) | Sec 1 (`C5`), Sec 3.2 & 3.4 | Added `asymmetric-mirror-hierarchy` load check and exhaustive 11-entry `flip x` metadata mapping table. |
| Sec 6 (illustrative `jsonc` blocks) | Sec 1 (`C6`), Sec 6 | Replaced with formal required/optional/type/default/enum tables, closed vs open unknown-field policies, `coordinate_space` enum table, and path/existence/dimension validation. |
| Sec 5.3.4 & 10 (`M1.0` mixed `anatomy_held_out/` with calibration) | Sec 1 (`C7`), Sec 5.3, Sec 10, Sec 11 | Strictly split `anatomy_calibration/` (tuning) -> `anatomy_params_frozen.json` (freeze gate) -> `anatomy_held_out/` (one-shot untuned only). |
| Sec 5 & 15 (`82` codes; "Mathematically Guaranteed" / "`0` FPs") | Sec 1 (`C8`), Sec 5, Sec 7 (`91` codes), Sec 15 | Adopted 4-tier epistemic taxonomy (Deterministic / Conditional Invariant / Empirically Tested Heuristic / Human Judgment); audited all `91` codes (`+10` new R5.1 codes, `-1` superseded `flip-missing-mirror-segment`). |
