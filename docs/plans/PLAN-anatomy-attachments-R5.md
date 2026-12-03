# Plan: Semantic Anatomy, Render Layers, Underpainting, and Editable Asset Delivery (`anatomy-attachments` — Revision 5)

> **Phase 1 Planning Document — Revision 5 Draft (Post-Verification Blocker Resolution; Awaiting Fresh Phase 2 Review)**
> - **Status**: **DRAFT — NOT YET APPROVED FOR PHASE 3 IMPLEMENTATION.** Revision 5 resolves all verified blockers `B1`–`B8` and newly discovered findings `N-B4.1`, `N-B4.2`, and `N-B7.1` documented in [ASSESSMENT-anatomy-attachments-R4.md](file:///d:/pixelsmith/docs/plans/ASSESSMENT-anatomy-attachments-R4.md) and [VERIFICATION-anatomy-attachments-R4.md](file:///d:/pixelsmith/docs/plans/VERIFICATION-anatomy-attachments-R4.md), while leaving [PLAN-anatomy-attachments.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments.md) (Revision 4), both assessments, and the verification report completely intact.
> - **Design Philosophy**: Prefer the **smallest reliable architecture** that catches real animation defects without rejecting legitimate pixel animation. Hard invariants, uncalibrated heuristics, and manual review gates are strictly separated; no heuristic is promoted to a hard mathematical guarantee or hard error.
> - **Observed Repository State (verified before drafting)**:
>   - Workspace: `D:/pixelsmith` (`d:\pixelsmith`), branch `main`, `HEAD 6d8ff80`, `git diff` empty, `git diff --cached` empty.
>   - Test baseline: `$env:PYTHONPATH="src"; python -m pytest -q` -> **`217 passed in 8.28s`** (`pytest tests/test_evals.py -q` -> **`7 passed in 3.78s`**) on Windows, Python `3.14.2`.
>   - Untracked files (`git status --short --untracked-files=all`): `docs/plans/{ASSESSMENT-anatomy-attachments.md,ASSESSMENT-anatomy-attachments-R4.md,PLAN-anatomy-attachments.md,VERIFICATION-anatomy-attachments-R4.md}`, `examples/player/` (`11` files), and `examples/tree_enemy/` (`11` untracked non-`out/` files + `34` gitignored files in `anims/idle/out/`).

---

## 1. Revision 5 Change Log & Per-Blocker Resolution Ledger

Revision 5 preserves the three-level architecture (`M1` Semantic Anatomy -> `M2` Render Layers & Underpainting -> `M3` Layered PNGs + `--aseprite-experimental`), every core M1–M3 capability from Revision 4 (`VacatedLedger`, rigid-translated `restore`, 5-case `copy`, mandatory `.segments` for split parts, in-place same-layer `flip x`, Policy B `anatomy.lock.json`, 4x–8x failure crops, 5-panel human review), and the 6 verified `v0.2.0` failure baselines (`E3`, `E5`, `S1`–`S4`). Every blocker resolved below records its exact defect, root cause, revised design, counterexample, tests, and remaining limitations.

### 1.1 `B1` — Hole Matching & Post-Matching Merge Validation (`R4.2`)
- **Original defect**: Pre-matching Merge Rejection ([PLAN R4](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments.md#L200)) deleted any Frame-$F$ hole $H_j$ intersecting $\operatorname{dilate}_8(\widehat{H}_{0,i}, 1)$ of `>= 2` Frame-0 holes *before* matching; Condition 2 ([PLAN R4](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments.md#L203)) required $O^{\text{exact}} \ge 1$ except for `|Ĥ_{0,i}| == 1`; weight `1000 * O_exact + O_dil` risked overflow on large holes.
- **Root cause**: Every valid bipartite edge $(i,j) \in E_{\text{valid}}$ implies $O^{\text{dil}}_{i,j} \ge 1$, so pre-filtering $H_j$ hitting `>= 2` Frame-0 collars bounded every surviving $H_j$ to $\deg(H_j) \le 1$, mathematically eliminating augmenting paths of length $\ge 3$. Meanwhile, `|Ĥ_{0,i}| == 1` failed to characterize `1px`-thin holes whose `1px` shift produces $O^{\text{exact}} = 0$.
- **Revised design** (details in Section 5.1): (1) Remove pre-matching `dilate_8` deletion and match directly via exact max-cardinality, max-weight bipartite matching on lexicographic integer tuples `(O_exact, O_dil, -i, -j)`; (2) For $O^{\text{exact}}_{i,j} = 0$, allow $(i,j) \in E_{\text{valid}}$ **iff** $\widehat{H}_{0,i} \subseteq M_F(u)$ and $\exists v = (\delta_x,\delta_y) \in \{-1,0,1\}^2 \setminus \{(0,0)\}$ satisfying the exact geometric thinness condition $(\widehat{H}_{0,i} + v) \cap \widehat{H}_{0,i} = \emptyset$ and $|(\widehat{H}_{0,i} + v) \cap H_j| / \max(|\widehat{H}_{0,i}|, |H_j|) \ge 0.50$; (3) Evaluate merges **post-matching**: unmatched $H_j$ fails `new-part-hole` (`unmatched-or-split`), and unmatched $\widehat{H}_{0,u}$ fails `new-part-hole` (`merged-holes`) iff $|\widehat{H}_{0,u} \cap H_j| / |\widehat{H}_{0,u}| \ge 0.50$ for some matched enclosed hole $H_j$ (explicitly permitting holes that close to solid foreground OR break open to the exterior).
- **Rejected Assessment remedy**: Assessment's `O_exact == 0` rule without $(\widehat{H}_{0,i}+v) \cap \widehat{H}_{0,i} = \emptyset$ allowed `2x2`/`2x4` holes to close at `A` and teleport `2px` away to `B` (`ATTACK-B1-1`/`2`); its `>= 1px` post-merge rule false-positived when diagonally adjacent `c_bg=4` holes shifted `(1,1)` after one closed (`ATTACK-B1-3`); its two closing clauses (`H0_u ⊆ M_F` vs `|H0_u & H_j| == 0`) were non-equivalent on exterior-opening holes (`ATTACK-B1-5`).
- **Minimal counterexample**: Two `2x2` eye holes `[5..6]x[5..6]` and `[8..9]x[5..6]` (1px bridge `x=7`) shifting `1px` left to `[4..5]` and `[7..8]` failed R4 (`merged_j=[1]`); valid `5/4/4` greedy trap (`3A`) failed R4 (`merged_j=[1]`); `1x3` slit shifting `1px` right (`3C`) failed R4 (`E_valid=[]`).
- **Positive test**: `test_m1_b1_greedy_trap_eye_shift_thin_slit_diag_close_and_exterior_open_pass` (`3A`, `3B`, `3C`, diagonal `1px`-thin line, L-shaped `1px`-thin shift, `ATTACK-B1-3` diag neighbor close+shift, exterior-opening hole -> `0` warnings).
- **Negative test**: `test_m1_b1_split_merge_corner_kiss_and_2px_teleport_fail` (`3E` corner kiss, `3F` split, `3F` same-size & asymmetric merges, `2x2`/`2x4`/`1x3`/`1x1` `2px` teleports -> `WARN [new-part-hole]`).
- **Remaining limitations**: Coverage (`0.50`), resize bounds (`0.25x..max(+2,2x)`), and post-merge absorption (`0.50`) remain **uncalibrated heuristics** to be validated on `M1.0`. A non-rigid `1px` shift combined with an asymmetric merge (`ATTACK-B1-4`, where $|\widehat{H}_{0,u} \cap H_j| = 0$ and the combined hole stays `<= 2x` the larger hole) can still evade post-matching merge detection without pixel-flow tracking.

### 1.2 `B2` — Socket Movement (`R4.1`)
- **Original defect**: `socket_moved(J)` ([PLAN R4](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments.md#L164-L166)) relied solely on `prov == BASE_STATIONARY` and `< min_contact_edges`, false-positiving on `+1/-1` same-patch round-trips (`1A`) and identical erase+redraw (`1B`), and false-negativing when `67%–75%` of a socket moved `+6px` while `1–2` stationary pixels still supplied `min_contact_edges` (`1C-i`, `1C-ii`).
- **Root cause**: Boolean `BASE_STATIONARY` discarded per-pixel net origin coordinates, while checking only contact edge count ignored large-fraction socket loss.
- **Revised design** (details in Section 5.2): Track per-pixel **origin coordinate** `origin_F[q] -> (bx, by) | None` alongside `prov` across all patch ops. Compute unmoved socket pixels $K^{\text{eff}}_F(J)$ using **origin identity** (`P_F[q] == p and origin_F[q] == q`), plus an explicit **identical local-band redraw rule** for `NEWLY_PAINTED` pixels only when $M_F(p) \cap \operatorname{dilate}_8(K_B(J)) \equiv M_B(p) \cap \operatorname{dilate}_8(K_B(J))$ and $K_B(J) \subseteq M_F(p)$. Trigger `socket_moved(J)` when `socket_contacts_J(M_B(u), K_eff) < min_contact_edges` **OR** `|K_eff| / |K_B(J)| < min_retain` (`min_retain` default `0.50`, explicitly marked as a **provisional M1.0-calibrated heuristic**).
- **Rejected Assessment remedy**: Assessment's pure final-geometry `K_geom_F` + `ceil(0.75 * |K_B|)` was **rejected** after failing `5/5` adversarial tests: rigid `move_part parent +1,0 --self-only` on a `6px` socket (`5/6 >= 5`), `move_part parent 0,+1 --self-only` on a `6x3` parent (`6/6`), `+2,0` on an `8px` shoulder (`6/8 >= 6`), and manual `+1,0` erase+redraw all produced `socket_moved=False` (missing stranded claws completely!), while trimming `1` edge pixel on a `3px` socket (`2/3 < ceil(2.25)=3`) false-positived.
- **Minimal counterexample**: `6px` wide socket moved `+1,0` then `-1,0` (`1A`) failed R4; `4/6` socket moved `+6,0` (`1C-i`) evaded R4; rigid `+1,0` slide on `6px` socket broke Assessment's pure-geometry fix.
- **Positive test**: `test_m1_b2_roundtrip_identical_redraw_upper_stretch_and_3px_1px_trim_pass` (`1A`, `1B`, `1D`, `3px` socket trimming `1px` edge -> `socket_moved == False`).
- **Negative test**: `test_m1_b2_rigid_horizontal_inward_partial_and_shifted_redraw_socket_moves_fail` (`1C-i`, `1C-ii`, `1C-iii`, `+1,0` on `6px`, `0,+1` on `6x3`, `+2,0` on `8px`, shifted `+1,0` erase+redraw -> `socket_moved == True`).
- **Remaining limitations**: Passing 11 hand-crafted synthetic cases does **not** prove general correctness. `min_retain` (`0.50`) is uncalibrated until `M1.0`. Manual erase+redraw that simultaneously reshapes an unrelated pixel inside $\operatorname{dilate}_8(K_B)$ while leaving the socket in place will conservatively set `socket_moved == True` (false-positive risk on heavy manual redraws).

### 1.3 `B3` — Remnant Detection & Granular `pin_policy` (`R4.1`)
- **Original defect**: Geodesic scalar `max d_sock(r) > d_attach + 1` ([PLAN R4](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments.md#L184)) missed `2px` remnants at `d_sock == d_attach + 1` (`2A`) while false-positiving on `3x5` 25° pivots (`2B`), `1px` knuckle edits with `E_F == empty` (`2C-knuckle`), and Y-claw single-prong flexes (`2D`); `root_*` lacked `is_attachment_unit: true` despite `pin_policy`; `tip_contact` false-positived on uncompressed mid-root pixels (`2F`) and lacked `coordinate_space` / `flip x`.
- **Root cause**: A scalar minimum attachment depth collapses to `0` whenever *any* pixel of `D_F` touches `parent` (pivots, bends, knuckle edits), and on 2–3px-thick pixel sprites a stationary-socket *connected* stub (`2A`) is locally indistinguishable in static pixel graphs from a rotating/bending base (`2B`, `2C`, `ATTACK-B3-1`).
- **Revised design** (details in Section 5.3): Strictly separate **Hard Invariants** from **Heuristics** and **Human Review**:
  1. Scope unpinned remnant checks strictly to `is_attachment_unit: true`; require `is_attachment_unit: true` whenever `pin_policy.mode != "none"` (`AnatomyError("pin-policy-requires-attachment-unit")`).
  2. **Hard Invariant 1 (`socket_moved == True`)**: Any $|R^*_F(u)| \ge 1$ emits `WARN [left-behind]` ($D_F = \emptyset$) or `WARN [partial-left-behind]` ($D_F \ne \emptyset$), immune to recoloring and connectivity.
  3. **Hard Invariant 2 (`socket_moved == False`, $|D_F| \ge 1$, $|E_F| \ge 1$)**: Every connected component of $R^*_F(u)$ MUST directly contact **both** $K^{\text{eff}}_F(J)$ **and** $D_F(u)$ (catching `2E-1` bridged distal remnants and `ATTACK-B3-2` detached `d_sock == 0` remnants, with `0` false positives across all legitimate curls, prongs, rotations, bends, foreshortening, and knuckle edits!).
  4. **Fix `tip_contact` pinning**: Under `mode == "tip_contact"` (explicit `"coordinate_space": "world_master"`, mirrored + `mirror_of`-swapped on `flip x`), any connected component $C$ of $R_F(u)$ intersecting `anchor_region` is pinned ($C \subseteq P_{\text{pin},F}(u)$), resolving `2F` while still catching disconnected remnants left at the trunk socket.
  5. **Explicit Unresolved Boundary — Stationary-Socket Connected Stubs (`2A`, `2E-2`)**: **Do NOT ship an unverified geometric stub rule as a hard invariant.** Document stationary-socket connected stubs explicitly as unresolved in M1 core, define an opt-in diagnostic/research hook calibrated on the `M1.0` corpus (recording FPs/FNs in `calibration_report.json`), and rely on `part-area-drift`, `topology-change`, and human contact/diff-sheet inspection until corpus data supports a reliable heuristic.
- **Rejected Assessment remedy**: Assessment's shortest-path dead-end branch rule was **rejected** because shortest paths hug the inside curve of multi-pixel-wide limbs, breaking **`2C`** (a legitimate `2x5` curl R4 passed!), still failing `2B` (`3x5` pivot), failing `3x6` flexible bends, `2x5` 30° pivots, and `1px` foreshortening + knuckle edits, while still missing `ATTACK-B3-2` (`1px` remnant at `d_sock == 0`).
- **Minimal counterexample**: `2A` (`2px` remnant at `d_sock=1`) evaded R4; `2B` (`3x5` pivot), `2C-knuckle`, `2D` (Y-claw) failed R4; `2C` (`2x5` curl) failed Assessment's dead-end fix.
- **Positive test**: `test_m1_b3_curl_prong_rotations_flex_foreshorten_knuckle_and_tip_contact_pass` (covers all 6 legitimate motion classes + `2F` -> `0` warnings).
- **Negative test**: `test_m1_b3_moved_socket_remnant_bridged_distal_and_d0_detached_remnant_fail` (covers Case 1 recolored 1–2px remnant, `2E-1` bridged distal remnant, `ATTACK-B3-2` `d_sock==0` detached remnant, unpinned jump frame -> `WARN [partial-left-behind]` / `WARN [left-behind]`).
- **Remaining limitations**: When the parent socket is **completely stationary** (`socket_moved == False`) AND the artist leaves a `1–2px` old claw stub (`2A`) or un-erased stationary strip (`2E-2`) *directly connected to both* the stationary root and `D_F` without exceeding `area_tolerance`, M1 hard invariants will **not** flag it (`WARN [partial-left-behind]` is intentionally omitted to avoid rejecting valid rotations/bends); see Section 5.3.4 for the `M1.0` calibration protocol.

### 1.4 `B4` + `N-B4.1` + `N-B4.2` — Tree Enemy Coordinates, Handedness & Asymmetric `flip x`
- **Original defect**: On real `examples/tree_enemy/master.pgrid`, `right_claw_inner` (`(48,94..95)`) and `right_claw_outer` (`(31..33,104)`) 4-connect to `trunk`/`root_right` with no `overlaps` entries; `j_root_left` `[18,114,24,10]` hit only `1px` `(23,114)` while slicing `root_center`; `root_left`/`root_right` inverted `"handedness": "character"` (`N-B4.1`); `flip x` failed to swap `mirror_of` counterparts on asymmetric `joints` (`anchor_box`, `allowed_contact`, `pin_policy`), `overlaps`, and `cavities` (`N-B4.2`); `layers.json` `candidate_regions` omitted `seg_right_claw_inner` and `seg_hanging_vines`.
- **Root cause**: Section 6.1.1 boxes were estimated without programmatic verification against `master.pgrid`, root names followed viewer orientation instead of `"handedness": "character"`, and `mirror_of` swapping was specified only for `occlusions` (`L337`).
- **Revised design** (details in Sections 3.3 & 8): (1) Enforce strict `"handedness": "character"` across BOTH arms and roots (`root_right` = viewer-left `x=22..35`, `root_center` = `x=36..65`, `root_left` = viewer-right `x=73..104`; `0px` overlap across all 3 root `anchor_region` boxes, `0px` opaque in the `x=66..72` gap); (2) Add verified Frame-0 `overlaps` for all 3 right claws (`ov_right_claw_inner_trunk` `[45,93,6,4]`, `ov_right_claw_mid_root` `[36,100,7,7]`, `ov_right_claw_outer_root` `[30,103,5,4]`) with identical symmetric `"forbidden_contacts": ["trunk", "group:roots"]` on all 6 claws; (3) Specify uniform `flip x` transform rule for ALL spatial metadata (`joints`, `overlaps`, `occlusions`, `cavities`): mirror `[W-(x+w), y, w, h]` **AND** swap part/joint references via `mirror_of`; (4) Add multi-contract `underpaint_contracts` (`seg_trunk` + `seg_root_right` via `underpaint/body.segments`) and complete `candidate_regions` in Section 8.3.
- **Minimal counterexample**: Loading R4 Section 6.1.1 on `master.pgrid` hits `(48,94)-(49,94)` and `(32,104)-(32,105)` `forbidden-contact` at Frame 0; running `flip x` on asymmetric `j_right_shoulder` `[42,62,10,14]` vs `j_left_shoulder` `[76,72,10,14]` without `mirror_of` joint swap checks `left_forearm` against the wrong side of the canvas.
- **Positive test**: `test_m1_b4_tree_enemy_frame0_and_asymmetric_flip_x_pass` (Frame-0 `anatomy check` exits `0`; `flip x` on asymmetric rig evaluates swapped mirrored joint/overlap/cavity boxes cleanly).
- **Negative test**: `test_m1_b4_removing_claw_overlap_or_skipping_mirror_swap_fails` (removing `ov_right_claw_inner_trunk` fails `forbidden-contact` at `(48,94)-(49,94)`; skipping `mirror_of` joint swap fails `joint-gap` / `wrong-contact-zone`).
- **Remaining limitations**: `examples/tree_enemy/master.parts` does not exist yet (authored in `M1.0` and checked automatically by `M1.1`). Exact trunk-vs-`root_right` seam column (`x=44|45` at `y=103..109`) is an authoring convention verified in `M1.0`.

### 1.5 `B5` — Separation Empty Masks, Defaults & `R4.1` Interaction (`R4.3`)
- **Original defect**: `d_cell(M_C, M_P)` ([PLAN R4](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments.md#L218)) raised unhandled `ValueError` on empty child or parent masks; active `separations` exempted only `joint-gap` (causing `R4.1` `left-behind` FPs); contradictory duplicate `separations` rules were not rejected; `area_tolerance` had no specified default.
- **Root cause**: Unchecked `min()` over Cartesian products, incomplete interaction table between `separations` and `R4.1`/`overlaps`, and unspecified schema defaults.
- **Revised design** (details in Section 5.4): (1) Guard empty masks before `d_cell`: if `M_F(child) == ∅`, skip `d_cell` when active `complete_occlusion: true` covers `child`, else emit `WARN [missing-separated-part]` (never crash, never silently pass on non-attachment parts); if `M_F(parent) == ∅`, skip `d_cell` when active `complete_occlusion: true` covers `parent`, else emit `WARN [missing-separated-part]` (`role="parent"`); (2) Specify explicit default `"area_tolerance": 0.25` for all parts when omitted (and `"area_tolerance": null` to opt out explicitly); (3) On active `separations` frames, exempt `joint-gap` and `R4.1` **`left-behind`** (stationary hovering), **but retain `R4.1` `partial-left-behind` Hard Invariant 2** (detached stationary component) whenever `min_gap_px == 0` and $|D_F| \ge 1, |R^*_F| \ge 1$, so `separations` never silently suppresses partial remnants; (4) Reject duplicate `(child, frame)` `separations` rules (`AnatomyError("duplicate-separation-rule")`), expand `group:` IDs when checking `overlaps` vs `separations` conflicts, and reject explicit non-`"all"` frame overlap where `min_gap_px > 0` (`AnatomyError("conflicting-overlap-and-separation")`), while letting an explicit frame-scoped `separations` rule supersede a default `overlaps.frames: "all"` entry on those frames.
- **Rejected Assessment remedy**: Assessment's blank reliance on `missing-attachment-unit`/`part-area-drift` failed silently if a separated non-attachment part had `area_tolerance: null` (`ATTACK-B5-1`); its blanket `R4.1` exemption missed `min_gap_px == 0` partial remnants (`ATTACK-B5-2`); naive overlap/separation rejection broke default `overlaps.frames: "all"`.
- **Minimal counterexample**: `d_cell(set(), {(10,10)})` raises `ValueError`; parent pulling back `3px` from hovering separated child triggers `WARN [left-behind]` under R4.
- **Positive test**: `test_m1_b5_separation_hover_complete_occlusion_and_explicit_supersede_pass`.
- **Negative test**: `test_m1_b5_empty_mask_warns_not_crashes_min_gap_0_remnant_and_duplicate_rule_fail`.
- **Remaining limitations**: Diagonal 1-cell separation yields `d_cell == sqrt(2) ≈ 1.4142`, so integer `max_distance_px: 1` rejects a 1-cell diagonal gap (documented explicitly in Section 5.4).

### 1.6 `B6` — Expected Coverage Mask Parsing, Multi-Contract Scoping & Review Gate (`R4.4`)
- **Original defect**: `pixelsmith-mask v1` used `#` for active pixels while [grid.py](file:///d:/pixelsmith/src/pixelsmith/grid.py#L168) drops `#`-prefixed lines (breaking any active pixel at `x = 0`); `0px` blank `.mask` + blank `underpaint_grid` passed all checks while leaving a `30px` cutout exposed on `f1`; whole-grid $M_{\text{up}} = (\text{underpaint\_grid}.\text{data} \ge 0)$ broke whenever `>= 2` contracts shared a layer's `underpaint_grid`.
- **Root cause**: Character collision with `#` comment convention, missing non-empty contract check, and missing per-segment partitioning of `underpaint_grid`.
- **Revised design** (details in Section 9): (1) Replace `#` with **`1`** (`'.'` = `0`, `'1'` = expected) in `pixelsmith-mask v1` AND mandate verbatim non-comment row parsing after `---` (header comments `#` allowed ONLY before `---`); (2) Reject all-empty `E_cov == ∅` on any declared `underpaint_contracts` entry (`LayerError("empty-expected-coverage-mask")`); (3) Require `underpaint_segments` whenever a layer has `>= 2` `underpaint_contracts`, validate pairwise disjointness of `E_cov` across contracts on the same layer (`LayerError("overlapping-expected-coverage-masks")`), and scope $M_{\text{up}, c} = (\text{underpaint\_grid}.\text{data} \ge 0) \land (\text{underpaint\_segments} == c.\text{segment})$; (4) Reject any unmapped opaque pixel in `underpaint_grid` not claimed by any contract on that layer (`underpaint-exceeds-expected-coverage`).
- **Rejected Assessment remedy**: Assessment's proposed `unpainted-revealed-occlusion` runtime check was **rejected** because: (a) it depended on optional `candidate_regions` (which may be `null`, turning it into a no-op); (b) opposite-neighbor (`N&S` or `E&W`) missed a `5px` side cutout bitten out of a trunk edge (`0` hits); and (c) `>= 2` 4-neighbors false-positived with identical hits (`2` corners) on a legitimate concave trunk waist under an overhanging arm. Instead, Revision 5 explicitly establishes the **5-panel `layers preview` manual human review gate** (Section 9.4) as the authoritative safeguard against mutually omitted hidden pixels, with its exact limitations documented in Section 15.
- **Minimal counterexample**: `Grid.from_text()` drops `"#000"` at row 0 (`4x2 != 4x3`); `0px` `.mask` + `0px` `.pgrid` passes R4 while leaving a `30px` cutout; 2 contracts (`16px` + `12px`) on shared `underpaint/body.pgrid` fail R4 with `12px` / `16px` excess.
- **Positive test**: `test_m2_b6_mask_col0_active_and_multi_contract_disjoint_segments_pass`.
- **Negative test**: `test_m2_b6_empty_mask_overlapping_contracts_and_hash_in_mask_body_fail`.
- **Remaining limitations**: If both `expected_coverage_mask` and `underpaint_grid` intentionally or mistakenly omit the same hidden silhouette pixels (while remaining non-empty), **no automated pixel rule can reliably distinguish an omitted exterior cutout from a legitimate concave body silhouette**; human review of Panels 2 and 4 prior to `anatomy lock --layers` is mandatory. Unkeyed Policy B locks cannot cryptographically prevent an autonomous shell agent from running `anatomy lock` without human inspection.

### 1.7 `B7` + `N-B7.1` — Complete Artifact Schemas, Canonicalization & Audited Error Codes
- **Original defect**: `manifest.json`, `anatomy.lock.json` (+ CRLF/LF normalization on Windows where `examples/tree_enemy/` is 100% CRLF), `.parts` grammar, `spec.json` M1/M2 extensions, `anatomy_held_out` manifest, `area_tolerance` default, `handedness` enum, and `joints` optionality were undefined or ambiguous; `--reown` appeared in 3 conflicting syntaxes; 9 error conditions (`4` in Assessment + `5` in Verification) lacked Section 6.3 codes.
- **Root cause**: Schema details were scattered in prose instead of unified formal grammar/JSON schema blocks, and the error registry was not cross-checked against every inline error mention.
- **Revised design**: Unified Section 6 (complete formal schemas for all 9 artifact formats, exact enums, defaults, LF + sorted-key UTF-8 JSON canonicalization) and unified Section 7 (complete 1-to-1 audited error code registry with **82** canonical codes, verified programmatically so zero referenced codes are missing). `--reown` is canonicalized solely on `own <part> [--reown]`. `"frames": "all"` is explicitly forbidden on both `occlusions` and `cavities`.
- **Minimal counterexample**: Hashing Windows CRLF `examples/tree_enemy/master.pgrid` (`149` CRLF, `0` LF) produces a different SHA-256 on Linux/macOS CI without LF normalization; `manifest.json` had 9 references and 0 schema fields in R4.
- **Positive test**: `test_m1_m2_m3_b7_schema_canonical_lock_crlf_lf_parity_and_manifest_pass`.
- **Negative test**: `test_m1_m2_b7_all_missing_codes_and_invalid_reown_syntax_fail`.
- **Remaining limitations**: JSON schemas are enforced via lightweight stdlib validation in Python (no `jsonschema` dependency per `pyproject.toml` constraint `A1`).

### 1.8 `B8` — Milestones, Non-Vacuous `M1.0` Gate, `git archive` & Direct-`main` Workflow
- **Original defect**: `M1.0` check `pytest tests/test_evals.py -q` already passed (`7 passed`) before `M1.0` ran because `tests/test_evals.py` was omitted from M1 `[MODIFY]`; untracked `examples/tree_enemy/` broke `M3.3`'s `git archive` clean-zip check (`0` `tree_enemy` files in `git archive HEAD`); `M1.4` left its `> 1/4` FP fallback undefined; `PLAN` L469 direct-`main` workflow contradicted `prompts/3-implement.md:14` without declaring an explicit governance override.
- **Root cause**: Missing test wiring in `M1.0` file list, omitted tracking of pre-existing untracked example files, and unstated reconciliation between user direct-`main` instructions and repo prompt template.
- **Revised design** (details in Section 10): (1) Add `[MODIFY] tests/test_evals.py` to `M1.0` with failing-first assertions validating `evals/corpus/anatomy_held_out/` (`8` clips + SHA-256 freeze manifest + `baseline_anatomy_v0_2_0.json`); (2) Track `examples/tree_enemy/{brief.json,master.pgrid,anims/idle/spec.json,anims/idle/*.patch}` (strictly excluding `**/out/` and leaving `examples/player/` untouched) in `M1.0` so `git archive` clean-zip tests run Tree Enemy checks cleanly; (3) Define `M1.4`'s strict non-Goodhart fallback (never tune thresholds against `anatomy_held_out`; fix structural bugs against synthetic unit tests and evaluate on a fresh blind split or escalate to the human); (4) **Align explicitly with the established direct-`main` workflow**: Phase 3 executes sequential commits directly on `main` (`M1`, `M2`, `M3`), explicitly documented as a user-authorized override of `prompts/3-implement.md:14` / `prompts/context.md:92` (logged in `PROGRESS-anatomy-attachments.md`; `prompts/3-implement.md` is not modified during this planning task); (5) Split `M1.3` into `M1.3a` (joints, sockets, remnants, separations) and `M1.3b` (holes, area drift, failure crops) and move untested `import_aseprite.lua` from runtime build output to `skills/pixelsmith/references/` (documented as untested).
- **Minimal counterexample**: Running `pytest tests/test_evals.py -q` at `HEAD 6d8ff80` exits `0` today (`7 passed`); running `git archive --format=tar HEAD` yields `[]` for `tree_enemy`.
- **Positive test**: `M1.0` new `test_anatomy_held_out_corpus_and_baseline_exist` fails before `M1.0` files are written and passes after; `M3.3` clean `git archive` venv runs all Tree Enemy checks and exits `0`.
- **Negative test**: Tampering with any clip in `evals/corpus/anatomy_held_out/` fails the SHA-256 freeze manifest test in `tests/test_evals.py`.
- **Remaining limitations**: `M1.0` blind corpus independence relies on operational discipline (authoring in a fresh zero-context session before `M1.3a`/`M1.3b` exist).

---

## 2. Updated Architecture Overview

### 2.1 Problem Statement & Verified `v0.2.0` Failure Baseline
`pixelsmith` (`v0.2.0`) stores every sprite frame as a flat indexed `Grid` (`(H, W)` `int16`, `-1` transparent) and checks animations only with whole-sprite heuristics (`animlint.py`). Because palette indices are shared across anatomy (verified on `examples/tree_enemy/master.pgrid`: indices `0`, `1`, `2`, `3` all span canopy, trunk, claws, and roots) and global 8-connectivity stays `1` whenever a limb touches the trunk, `v0.2.0` yields **`findings = []` (0 warnings)** on six reproduced failure cases:
- **`E3` (Real `tree_enemy`)**: Severs 25px across the viewer-left forearm on `f2` (`fill 31,74,13,2 .`); lower claws keep global components `== 1` -> `0` warnings.
- **`E5` (Real `tree_enemy`)**: Rectangular `move 38,20,52,18 by 0,-2` tears irregular canopy tips -> `WARN [new-orphans]` (`24` vs `10`).
- **`S1`–`S4` (`syn_3claw` 24x24 3-claw fixture)**: Stranded inner claw on trunk (`S1`), claw detached onto wrong parent (`S2`), 1-frame wrist sever (`S3`), and punched `4x2` torso hole (`S4`) all stay 1 global component -> `0` warnings.

### 2.2 Three Distinct Architectural Levels
Lower levels never depend on higher levels; legacy specs without `"anatomy"` remain on the untouched `v0.2.0` codepath.

```mermaid
flowchart TD
    subgraph L1["LEVEL 1 — Semantic Anatomy (M1)"]
        A1["anatomy.json (pixelsmith-anatomy/1)<br/>Groups (members), Parts (parent, area_tolerance),<br/>Joints (child, anchor_box, pin_policy), Separations"]
        A2["master.parts (pixelsmith-parts v1)<br/>Visible-only (H, W) int16 PartGrid"]
        A3["Hard Invariants + Calibrated Heuristics<br/>Origin-Aware Socket, Remnant Invariants, Exact-Thin Holes, Guarded d_cell"]
        A1 --> A3
        A2 --> A3
    end

    subgraph L2["LEVEL 2 — Render Layers & Underpainting (M2)"]
        B1["layers.json (pixelsmith-layers/1, unique z, opacity=255)<br/>Layers + Segments (N->1 Layer, same-layer mirror_segment)"]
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

### 2.3 Four Explicitly Separated Structural Concepts

| Concept | Level | Canonical Owner | Role & Invariants |
|---|---|---|---|
| **1. Anatomical Group** | Level 1 | `anatomy.json` `groups.<gid>.members` (sole owner; `"group"` forbidden on `parts`) | Logical collection of parts (`right_arm`, `roots`). Owns **no** pixels directly; each part belongs to `<= 1` group. May span multiple render layers/segments. |
| **2. Anatomical Part** | Level 1 | `anatomy.json` `parts.<pid>` + `.parts` legend | Fundamental unit of semantic ownership (`PartGrid`), hierarchy (`parent`), topology, hole identity, and area conservation. Includes **Attachment Units** (`is_attachment_unit: true`). Never inferred from palette colors. |
| **3. Anatomical Joint** | Level 1 | `anatomy.json` `joints.<jid>` (`child` only; `"parent"` forbidden in `joints`) | Kinematic & socket contact contract between `child` and `parts[child].parent`. `<= 1` parent joint per child. **Render-segment splits NEVER imply an anatomical joint.** |
| **4. Render Segment** | Level 2 | `layers.json` `segments.<sid>` + `.segments` grid | Depth-routing unit mapping pixels of one `part_id` to exactly one `layer_id`. `N segments -> 1 layer`, `1 part -> 1..K segments`, `<= 1` segment of a part per layer, $\pi(S_{L,k}[p]) \equiv P_{L,k}[p]$. |

- **Internal Render Layer vs Aseprite Layer**: An internal `RenderLayer` is an engine state `(ColorGrid, PartGrid, SegmentGrid, z, visible)` participating in patch inheritance and semantic checks; an Aseprite Layer (`Chunk 0x2004`) is a Level 3 pixel-cel container (`Chunk 0x2005`) with no `PartGrid`/`SegmentGrid` semantics.

### 2.4 Operating Modes Dispatch Table

| Condition in `spec.json` | Mode | Runtime State | Validation & Exports |
|---|---|---|---|
| `"anatomy"` absent, `"layers"` absent | **Legacy Mode (`v0.2.0`)** | Single `Grid` only | Exact existing behavior; `0` `PartGrid` allocation; all 217 tests + 29 legacy specs unchanged. |
| `"anatomy"` present, `"layers"` absent | **M1: Flat Anatomy Mode** | Single `(ColorGrid, PartGrid, ProvGrid, OriginGrid, PartLineage, VacatedLedger)` | Level 1 validation + 4x–8x crops + flattened exports. Does **not** provide toggleable layers. |
| `"anatomy"` present, `"layers"` present | **M2/M3: Multi-Layer Mode** | Ordered per-layer `(ColorGrid, PartGrid, SegmentGrid, ProvGrid, OriginGrid)` (`opacity == 255`) -> exact composite `Grid` | Frame-0 `expected_coverage_mask` equality + `composite(f0) == master` + isolated-replay `--hide-layer` consistency + M1 checks + M3 `layers/` PNGs, `manifest.json`, and opt-in `--aseprite-experimental`. |
| `"anatomy"` absent, `"layers"` present | **Invalid (`SpecError`)** | Rejected at `load_spec()` | `SpecError("layers-requires-anatomy")`. |

---

## 3. Semantic Anatomy, Joints, Attachments, and Ownership

### 3.1 Single-Source Hierarchy & Strict `PartGrid` Role
- **Sole ownership of graph edges**: Group membership lives ONLY in `groups.<gid>.members`; parent-child links live ONLY in `parts.<pid>.parent`. Any `"group"` key in `parts` or `"parent"` key in `joints` raises `AnatomyError("duplicate-relationship-field")`.
- **Root and non-root contracts**: Every non-root part (`parent != null`) must have either a parent joint in `joints` OR cover all frames with `separations` (`AnatomyError("missing-joint-or-separation")`); root parts (`parent == null`) cannot have a parent joint (`AnatomyError("root-part-cannot-have-parent-joint")`).
- **Strict `PartGrid` role**: `PartGrid` is an `(H, W)` `int16` array storing **only visible pixel ownership** (`-1 = NONE`, `-2 = UNKNOWN`, `0..M-1 = part_id`). `PartGrid` **never** stores hidden pixel colors or depth stacks. At Frame 0, `(master.data >= 0) == (parts.data >= 0)` and `UNKNOWN` is forbidden (`AnatomyError("frame0-ownership-mismatch")`).

### 3.2 `handedness` Convention & `mirror_of` Symmetry (`N-B4.1`)
- `"handedness"` in `anatomy.json` is a required enum: `"character" | "viewer" | "none"`.
  - `"character"`: `right_*` / `*_right` parts belong to the character's anatomical right side (viewer-left on front-facing sprites) and `left_*` / `*_left` to the character's anatomical left side (viewer-right on front-facing sprites). **All bilateral groups (arms, legs, claws, roots) MUST follow the declared convention consistently.**
  - `"viewer"`: `left_*` / `*_left` are viewer-left and `right_*` / `*_right` are viewer-right.
  - `"none"`: non-bilateral sprites (e.g., symmetric blobs, props).
- `mirror_of` is strictly symmetric and irreflexive: if `parts[A].mirror_of == B`, then `parts[B].mirror_of == A` and `A != B` (`AnatomyError("asymmetric-mirror-of")`).

### 3.3 Unified Asymmetric `flip x` Transform for ALL Spatial Metadata (`N-B4.2`)
When `flipped_x == True` on frame $F$ (canvas width $W$):
1. Every pixel grid mirrors horizontally (`[:, ::-1]`), and every part ID $u$ swaps to $\mu(u) = \text{parts}[u].\text{mirror\_of}$ (or $u$ if `null`).
2. **Counterpart rule lookup before geometric mirroring**: On an asymmetric sprite (such as `tree_enemy`, where the character's right shoulder `y=62..75` is higher than the left shoulder `y=72..85`), after `flip x` the physical pixels of the high right arm now carry ID `left_forearm` on the viewer-right side! Therefore, evaluating **any** spatial rule for part $u$ (or joint $J$ with `child = u`) when `flipped_x == True` MUST:
   - Look up the Frame-0 spatial metadata from the **mirror counterpart** $\mu(u)$ (i.e., counterpart joint $J' = \text{joint}(\mu(u))$ for `anchor_box`, `allowed_contact`, and `pin_policy.anchor_region`; counterpart rule entries with `part -> \mu(part)` and `occluder/behind/occluded_by -> \mu(...)` for `overlaps`, `occlusions`, and `cavities`).
   - Mirror the counterpart rectangle horizontally across $W$: $[x, y, w, h] \mapsto [W - (x + w),\, y,\, w,\, h]$.
   - Translate by $+ \text{net\_delta}_F[\text{anchor\_part}]$ (for `"part_master"`, `"behind_master"`, `"occluder_master"`, and parent-anchored `anchor_box`/`allowed_contact`; `"world_master"` `pin_policy.anchor_region` mirrors across $W$ without adding `net_delta`).
   - For `"overlaps"` / `"occlusions"` / `"cavities"` whose `occluder` or `part` is a `group:<gid>`, apply $\mu$ element-wise to each member part.

---

## 4. Flat Mode and Multi-Layer Mode

### 4.1 Per-Pixel Identity (`origin_F`) & Provenance (`prov`) State Machine (`B2`)
For each frame $F$ derived from base frame $B$, the patch engine initializes:
- `prov[y, x]`: `BASE_STATIONARY` where $C_B[y, x] \ge 0$, else `EMPTY`.
- `origin[y, x]`: `(x, y)` (int16 pair) where $C_B[y, x] \ge 0$, else `(-1, -1)` (`None`).
- `net_delta[u]`: `(dx, dy)` cumulative rigid translation of part $u$ from Frame 0 (carried from $B$), plus `rigid[u]: bool` (set `False` on any non-rigid partial edit of $u$).

### 4.2 Exhaustive Patch Operation Semantics Table (M1 & M2)

> **Canonical `--reown` syntax**: `--reown` is valid **solely** on the `own <part> [--reown]` directive (never duplicated onto `set`, `fill`, or `at`; passing `--reown` to `set`/`fill`/`at` raises `PatchError("invalid-patch-syntax")`).

| Command / Directive | `ColorGrid` (`C`) | `PartGrid` (`P`), `SegmentGrid` (`S`), `prov`, `origin`, `net_delta` & `VacatedLedger` | Errors & Warnings |
|---|---|---|---|
| `layer <L>` / `layer -` | No change | *(M2 only)* Sets/clears active target layer `<L>` for coordinate ops (`at`, `set`, `fill`, `move`, `copy`, `replace`). | In M1 Flat Mode -> `PatchError("layer-directive-in-flat-mode")`; unknown `<L>` -> `PatchError("unknown-layer-in-patch")`. |
| `own <part> [--reown]` / `own -` | No change | Sets/clears active `<part>` ownership and optional `--reown` flag for `at`, `set`, `fill`, `copy`. Ignored by `move`, `move_part`, `move_segment`, `shift`, `flip x`. | Unknown `<part>` -> `PatchError("unknown-part-in-patch")`; in M2 if `<part>` has no segment on active `<L>` -> `PatchError("part-not-on-layer")`. |
| `set X,Y .` / `fill X,Y,W,H .` | `C = -1` | `P = -1` (`S = -1`), `prov = EMPTY`, `origin = None`; records `edited_coords` & `explicitly_erased`; marks affected part `rigid = False`. | Out-of-bounds -> existing `PatchError`; M2 without `layer <L>` -> `PatchError("unscoped-coord-op-in-multilayer")`. |
| `set X,Y C` / `fill X,Y,W,H C` (`C != '.'`) | `C = color` | On `P in {-1, -2}`: uses active `own <A>` (`P = A`, `S = seg(A,L)`, `prov = NEWLY_PAINTED`, `origin = None`), else `P = -2` (`S = -2`, `prov = NEWLY_PAINTED`, `origin = None`). On `P == A >= 0`: with `own -` or `own A`, keeps `P = A`, **preserves `prov` AND preserves `origin`** (in-place recoloring never masks remnants or fakes movement!); with `own B` (`B != A`), requires active `--reown` (`P = B`, `S = seg(B,L)`, `prov = NEWLY_PAINTED`, `origin = None`, marks `A, B` non-rigid). | `P == -2` -> `WARN [unowned-pixels]`; cross-part write without `--reown` -> `PatchError("ownership-reassignment-conflict")`. |
| `at X,Y` + rows | `.` no-op, `~` keep, `C` write | `.` and `~` preserve `(P, S, prov, origin)`. `C` follows exact `set`/`fill` ownership, `--reown`, `prov`, and `origin` rules per written cell. | Same as `set`/`fill`. |
| `replace A B` | `C[C==A] = B` | If `B != '.'`: **preserves `(P, S, prov, origin)` everywhere**. If `B == '.'`: clears `(P, S)` to `-1`, `prov = EMPTY`, `origin = None` where `C == A`. | `A == '.'` -> existing `PatchError`; M2 without `layer <L>` -> `PatchError("unscoped-coord-op-in-multilayer")`. |
| `shift DX,DY` | Shifts opaque by `(DX,DY)` | `(0,0)` is no-op. Else shifts `(P, S, origin)` identically (`origin[dst] = origin[src]`; uncovered = `-1`/`None`), sets `prov = DISPLACED` on moved cells, adds `(DX,DY)` to `net_delta[u]` for all shifted parts. *(Note: `shift +1,0` then `shift -1,0` restores `origin[q] == q`!)* | Off-canvas opaque -> existing `PatchError`; inline `as` -> `PatchError("invalid-patch-syntax")`. |
| `flip x` | `C[:, ::-1]` | Mirrors `(P, S)` in place per layer (**zero cross-layer transfer in M2**), toggles `flipped_x`, swaps `mirror_of` / same-layer `mirror_segment`, sets `prov = DISPLACED`, mirrors `origin` (`origin[y, W-1-x] = origin_prev[y, x]`, so double `flip x` restores `origin[q] == q`!). | M2 occupied `mirror_of != null` lacking same-layer `mirror_segment` -> `PatchError("flip-missing-mirror-segment")`. |
| `move X,Y,W,H by DX,DY [--over]` | Clears `R_src` to `-1`, pastes `C_buf >= 0` at `R_dst` | `(0,0)` is no-op. Clears `R_src` (`P = -1`, `prov = EMPTY`, `origin = None`, logs vacated owned cells in `VacatedLedger`), ignores `NONE` cells in `C_buf`, carries `(P_buf, S_buf, origin_buf)` 1-to-1 to `R_dst` (`prov = DISPLACED`). Whole-part selection adds `(DX,DY)` to `net_delta`; partial selection marks `rigid = False` (and if `is_attachment_unit`, records `WARN [split-part-move]`). | Cross-part occupied `R_dst` without `--over` -> `PatchError("move-collision")`; M2 without `layer <L>` -> `PatchError("unscoped-coord-op-in-multilayer")`. |
| `copy X,Y,W,H to X2,Y2 [as <T>] [--over]` | Pastes `C_buf >= 0` at `X2,Y2` | **5-case contract**: (1) Single non-attachment part `A` keeps `A` unless `as <T>` given; (2) Multi-part or `UNKNOWN` source requires `as <T>` or active `own <T>` (`ambiguous-multipart-copy`); (3) Destination transparent writes cleanly; (4) Destination occupied by another part requires `--over` (`copy-collision`); (5) Forbids duplicating any existing `is_attachment_unit: true` part (`duplicate-attachment-copy`). Always sets `prov = NEWLY_PAINTED`, `origin = None`. | `duplicate-attachment-copy`, `ambiguous-multipart-copy`, `copy-collision`, `unknown-part-in-patch` -> `PatchError`. |
| `move_part <id> by DX,DY (--with-children \| --self-only) [--over \| --under]` | Lifts mask `M` across owning grid/layers, writes at `M+(DX,DY)` | Simultaneous lift of `<id>` (and recursive descendants if `--with-children`; **pinned joints with `pin_policy.mode == "whole_unit"` on frame $F$ are skipped unless moved directly, while `"tip_contact"` roots stay unlifted unless `--self-only` is called on the root**). Carries `(P, S, origin)` 1-to-1 (`origin[p+(DX,DY)] = origin[p]`), sets `prov = DISPLACED`, logs vacated cells in `VacatedLedger` (M1 / intra-layer), updates `net_delta`. | Missing mode flag -> `PatchError("invalid-patch-syntax")`; unknown `<id>` -> `PatchError("unknown-part-in-patch")`; cross-part collision without `--over`/`--under` -> `PatchError("move-part-collision")`. |
| `move_segment <seg_id> by DX,DY [--over \| --under]` | *(M2 only)* Lifts `S_L == seg_id` on `L = layer(seg_id)` | Moves `(C_L, P_L, S_L, origin_L)` on `L` (`prov = DISPLACED`), marks `part(seg_id)` non-rigid unless $K(\text{part}) == 1$. | In M1 Flat Mode -> `PatchError("move-segment-in-flat-mode")`; unknown `<seg_id>` -> `PatchError("unknown-segment-in-patch")`; collision without `--over`/`--under` -> `PatchError("move-segment-collision")`. |
| `restore <U> from <S> [in X,Y,W,H]` & `expose X,Y,W,H` | `restore` fills `-1` vacated cells from `C_S[p - d]` | Enforces rigid offset `p_src = p - (net_delta_cur[U] - net_delta_S[U])`, sets `P = U`, `prov = DISPLACED`, `origin = None`. Rejects non-owning `P_S[p_src] != U` (`restore-source-not-owner`) and flipped, non-rigid, or intermediate-edited hidden coords (`restore-stale`). `expose` marks vacated cells `VALID_TRANSPARENT`. | `restore-source-not-owner`, `restore-stale`, `unknown-part-in-patch` -> `PatchError`. |

### 4.3 Flat Mode 4-State `VacatedLedger` (No 4-Adjacency Heuristic)
Every pixel $p$ vacated by movement in Flat Mode (or intra-layer in M2) is classified into exactly one state using $E(p)$ (the set of expected behind-parts from `history_under[p]` plus active `behind`-translated `overlaps`):
1. **`OCCUPIED`**: $C_F[p] \ge 0$ (no warning).
2. **`VALID_TRANSPARENT`**: $E(p) = \emptyset$ OR explicitly certified by `expose X,Y,W,H` (no warning).
3. **`NEEDS_RESTORATION`**: $|E(p)| = 1$ -> emits `WARN [unrestored-vacated]`.
4. **`STALE_OR_AMBIGUOUS`**: $|E(p)| > 1$ -> emits `WARN [restore-ambiguous]`.

### 4.4 Multi-Layer Mode (`M2`) Invariants
- **Strict Layer & Segment Partition**: Unique `z`, `opacity == 255` (`duplicate-layer-z`, `unsupported-layer-opacity`); every part in `anatomy.json` maps to $K(u) \ge 1$ segments (`unmapped-part-in-layers`), with `<= 1` segment per `(part_id, layer_id)` (`duplicate-part-segment-on-layer`). Whenever **any** part has $K(u) > 1$, `"segments_grid": "master.segments"` is mandatory (`missing-segments-grid-for-split-part`). Across every layer $L$ and frame $k$, $(C_{L,k}[p] \ge 0) \iff (P_{L,k}[p] \ne -1) \iff (S_{L,k}[p] \ne -1)$ with $\pi(S_{L,k}[p]) = P_{L,k}[p]$ and $\operatorname{layer}(S_{L,k}[p]) = L$ (`segment-part-mismatch`, `unowned-segments`).
- **Frame-0 Background Split Note**: If a background part is visually split in flat `master.pgrid` only because a foreground arm crosses it, M1 Flat Mode declares `topology: {"mode": "multi", ...}`, whereas M2 validates `"single"` on the full per-layer $P_{L,0}$ (visible + underpaint).
- **Deterministic In-Place `flip x` (`R3.4`)**: Every layer mirrors horizontally in place (`[:, ::-1]`) with **zero cross-layer transfer**, guaranteeing $\operatorname{Composite}(\operatorname{Flip}(\text{layers})) \equiv \operatorname{Flip}(\operatorname{Composite}(\text{layers}))$. `mirror_segment` is allowed only between two segments on the **same** layer (`cross-layer-mirror-segment-forbidden`).
- **All-Frame Isolated-Replay `--hide-layer` Consistency (`R3.8`)**: Running `anim build --hide-layer <L_hide>` outputs to `<out>/hidden_<slug>/` and checks that for every remaining visible layer $L \ne L_{\text{hide}}$ and every frame $k \in 0..N-1$, the rendered layer state $C_{L,k}$ matches an isolated replay $C^{\text{iso}}_{L,k}$ (`0px` mask or color diff, else `WARN [hidden-layer-body-mismatch]`). As emphasized in Section 15, this proves **runtime compositing consistency**, never artistic visual ground truth.

---

## 5. Animation and Geometry Validation

Every check below is explicitly tagged as **[HARD INVARIANT]** (exact structural/topological contract, zero tuning constants), **[CALIBRATED HEURISTIC]** (contains empirical constants validated/tuned against `M1.0`, emits `WARN` only, never a hard schema error), or **[MANUAL REVIEW GATE]**.

### 5.1 `B1` — Hole Matching, Jordan Duality & Post-Matching Merge Detection
1. **Jordan Dual Connectivity [HARD INVARIANT]**: For part $u$ with foreground connectivity $c_{\text{fg}} \in \{8, 4\}$, exterior floodfill (on 1px-padded `~M_F(u)` from `(0,0)`) and enclosed-hole component extraction MUST use $c_{\text{bg}} = 4 \text{ if } c_{\text{fg}} == 8 \text{ else } 8$. Order extracted holes canonically by `(min_y, min_x)`.
2. **Transform & Cavity Exemption [HARD INVARIANT]**: Transform each Frame-0 hole $H_{0,i} \in \mathcal{H}_0(u)$ by `flipped_x` (plus `mirror_of` swap of $u$) and $+ \text{net\_delta}_F[u]$ to get $\widehat{H}_{0,i}$. Discard any $H_j \in \mathcal{H}_F(u)$ completely contained inside an active frame-scoped `cavities` region $R_{\text{eff}}$. **Never delete ambiguous $H_j$ before bipartite matching.**
3. **Candidate Edge Eligibility $(i, j) \in E_{\text{valid}}$ [CALIBRATED HEURISTIC + EXACT THIN-SHIFT THEOREM]**:
   Let $O^{\text{exact}}_{i,j} = |\widehat{H}_{0,i} \cap H_j|$, $O^{\text{dil}}_{i,j} = |\operatorname{dilate}_8(\widehat{H}_{0,i}, 1) \cap H_j|$, and $R^{\text{dil}}_{i,j} = |\widehat{H}_{0,i} \cap \operatorname{dilate}_8(H_j, 1)|$. Edge $(i,j) \in E_{\text{valid}}$ iff ALL three hold:
   - **Forward coverage** *(heuristic `0.50`)*: $O^{\text{dil}}_{i,j} / |H_j| \ge 0.50$.
   - **Core anchor / Proven `1px`-thin wobble rule**:
     - If $O^{\text{exact}}_{i,j} \ge 1$: require $R^{\text{dil}}_{i,j} / |\widehat{H}_{0,i}| \ge 0.50$.
     - If $O^{\text{exact}}_{i,j} = 0$: allow $(i, j)$ **iff** $\widehat{H}_{0,i} \subseteq M_F(u)$ (old hole pixels closed cleanly) **AND** there exists a unit step $v = (\delta_x, \delta_y) \in \{-1, 0, 1\}^2 \setminus \{(0,0)\}$ such that:
       $$(\widehat{H}_{0,i} + v) \cap \widehat{H}_{0,i} = \emptyset \quad \land \quad \frac{|(\widehat{H}_{0,i} + v) \cap H_j|}{\max(|\widehat{H}_{0,i}|,\, |H_j|)} \ge 0.50$$
       *Geometric Proof*: For any finite non-empty set $H \subset \mathbb{Z}^2$ and unit step $v \ne (0,0)$, $(H + v) \cap H = \emptyset$ holds **if and only if** $H$ contains no pair of pixels $p, q$ with $q - p = v$ (thickness $\le 1$ along $v$, covering `1x1`, `1xN` slits, diagonal 1px lines, and L-shapes along their thin axis). Conversely, for any block of thickness $\ge 2$ along $v$ (such as any `2x2` or `2x4` hole along any of the 8 unit steps), $(H + v) \cap H \ne \emptyset$, so any genuine `1px` rigid shift **must** satisfy $O^{\text{exact}} \ge 1$. Hence observing $O^{\text{exact}} = 0$ when $(H + v) \cap H \ne \emptyset$ proves a $\ge 2\text{px}$ teleport and is deterministically rejected!
   - **Resize bound** *(heuristic `[0.25x .. max(+2, 2x)]`)*: $0.25 \cdot |\widehat{H}_{0,i}| \le |H_j| \le \max(|\widehat{H}_{0,i}| + 2,\, 2 \cdot |\widehat{H}_{0,i}|)$.
4. **Deterministic Exact Matching [HARD INVARIANT]**: Solve exact maximum-cardinality bipartite matching on $G = (\mathcal{H}_0(u), \mathcal{H}_F^{\text{non-cav}}(u), E_{\text{valid}})$, breaking ties deterministically by maximizing lexicographic integer sum $\sum_{(i,j) \in M} (O^{\text{exact}}_{i,j},\, O^{\text{dil}}_{i,j})$, and final tie-break by lexicographically smallest sorted edge list `[(i_0, j_0), ...]` (no `1000 * O_exact` integer overflow).
5. **Post-Matching Evaluation (Splits, Merges, Closures, Exterior Openings)**:
   - **Splits & New Holes [HARD INVARIANT given $E_{\text{valid}}$]**: Every unmatched Frame-$F$ hole $H_j \notin \operatorname{ran}(M^*)$ emits `WARN [new-part-hole]` (`reason="unmatched-or-split"`).
   - **Closures & Exterior Openings [HARD INVARIANT]**: An unmatched Frame-0 hole $\widehat{H}_{0,u} \notin \operatorname{dom}(M^*)$ that intersects no matched enclosed hole (whether filled into solid foreground $\widehat{H}_{0,u} \subseteq M_F(u)$ OR opened out to the canvas exterior) passes with `0` warnings.
   - **Merged Holes [CALIBRATED HEURISTIC `0.50`]**: If an unmatched Frame-0 hole $\widehat{H}_{0,u} \notin \operatorname{dom}(M^*)$ satisfies $|\widehat{H}_{0,u} \cap H_j| / |\widehat{H}_{0,u}| \ge 0.50$ for some matched enclosed hole $H_j \in \operatorname{ran}(M^*)$, emit `WARN [new-part-hole]` (`reason="merged-holes"`). (Catches asymmetric bridge merges such as `3x3 + 1x2 -> 13px`, while preventing false positives when two diagonally adjacent `c_bg=4` holes have one close and the other shift `(1,1)` by `1px`, where overlap is `1/4 = 0.25 < 0.50`.)

### 5.2 `B2` — Origin-Aware Socket Movement Evaluation
1. **Base Socket $K_B(J)$ [HARD INVARIANT]**: For joint $J$ (`child = u`, `parent = p`), $K_B(J) \subseteq M_B(p)$ is the set of parent pixels inside `anchor_box_B(J)` (transformed by `flipped_x` + `mirror_of` joint swap + `net_delta_B[p]`, or all $M_B(p)$ if `anchor_box` is `null`) that contact/overlap $M_B(u)$ under $J$'s connectivity (plus stacked overlap $M_B(u) \cap M_B(p)$ in M2).
2. **Unmoved Socket Set $K^{\text{eff}}_F(J)$ [ORIGIN PROVENANCE + FINAL GEOMETRY]**:
   - **Origin-verified unmoved pixels**: $K^{\text{orig}}_F(J) = \{q \in K_B(J) \mid P_F[q] = p \land \text{origin}_F[q] = q\}$.
     - *Guaranteed behavior*: Same-patch round-trips (`+1,0` then `-1,0`, or double `flip x`) preserve `origin_F[q] == q` ($K^{\text{orig}}_F = K_B$). Any rigid `move_part` / `shift` / `move` of `parent` by even `1px` horizontally (`+1,0` on a `6px` wide socket) or inward (`0,+1` on a `6x3` parent) moves pixels from $q - \Delta$ onto $q$, so `origin_F[q] != q` everywhere ($K^{\text{orig}}_F = \emptyset$)!
   - **Identical local-band redraw check (handles `1B` without breaking `+1,0` redraw shifts)**: Let $B_{\text{loc}}(J) = \operatorname{dilate}_8(K_B(J), 1)$. Define `band_unchanged(J)` $\iff (M_F(p) \cap B_{\text{loc}}(J)) \equiv (M_B(p) \cap B_{\text{loc}}(J))$.
     - If `band_unchanged(J)` is `True`, newly painted parent pixels at their exact base socket coordinates also count as unmoved: $K^{\text{eff}}_F(J) = \{q \in K_B(J) \mid P_F[q] = p \land (\text{origin}_F[q] = q \lor \text{prov}_F[q] = \text{NEWLY\_PAINTED})\}$.
     - If `band_unchanged(J)` is `False` (e.g., manual erase+redraw shifted `parent` by `+1,0`, changing $B_{\text{loc}}(J)$), newly painted pixels do **not** count: $K^{\text{eff}}_F(J) = K^{\text{orig}}_F(J)$.
3. **Socket Motion Predicate**:
   $$\operatorname{socket\_moved}(J) \iff \big(K_B(J) \ne \emptyset\big) \land \left(\operatorname{socket\_contacts}_J(M_B(u),\, K^{\text{eff}}_F(J)) < J.\text{min\_contact\_edges} \;\lor\; \frac{|K^{\text{eff}}_F(J)|}{|K_B(J)|} < \text{min\_retain}\right)$$
   - **`min_retain` [CALIBRATED HEURISTIC]**: Provisional default **`0.50`** (requiring at least half of base socket pixels to remain unmoved). **Explicitly uncalibrated** until measured on `M1.0` `anatomy_held_out`; `0.75` is rejected because it has no corpus support and false-positives on `1px` edge trims of `2px–3px` sockets.
4. **Guaranteed vs Uncertain Cases**:
   - *Guaranteed*: Rigid parent moves (`move_part`, `shift`, `move`, `flip x` in any direction including horizontal/inward `1px`), same-patch round-trips (`+1/-1`), pure non-rigid parent edits outside $K_B(J)$ (`1D`), and exact in-place socket redraws (`1B`).
   - *Uncertain / Heuristic*: Partial socket slicing (`1C-i`/`1C-ii` vs `1px` edge trimming near `min_retain = 0.50`), and manual erase+redraw that simultaneously alters an adjacent non-socket pixel inside $\operatorname{dilate}_8(K_B(J))$ (`band_unchanged == False` conservatively flags `socket_moved = True`).

### 5.3 `B3` — Attachment Remnant Detection, `pin_policy` & `M1.0` Calibration Plan
Let $u$ have `is_attachment_unit: true`, $R_F(u) = \{c \in M_F(u) \mid \text{origin}_F[c] = c\}$ (note: using `origin_F[c] == c` instead of `BASE_STATIONARY` ensures in-place recoloring AND `+1/-1` round-trips stay consistent!), $D_F(u) = M_F(u) \setminus R_F(u)$, and $E_F(u) = M_B(u) \setminus M_F(u)$.

#### 5.3.1 Granular `pin_policy` (`joints.<jid>.pin_policy`)
- Valid ONLY when `parts[child].is_attachment_unit == true` (`AnatomyError("pin-policy-requires-attachment-unit")` otherwise).
- Schema: `{"mode": "none" | "whole_unit" | "tip_contact", "frames": "all" | [fid,...], "anchor_region": [x,y,w,h] | null, "coordinate_space": "world_master"}`. (`mode == "tip_contact"` requires non-null `anchor_region`, else `AnatomyError("invalid-pin-policy")`.) On `flipped_x`, `anchor_region` swaps via `mirror_of` joint counterpart and mirrors `[W-(x+w), y, w, h]`.
- Permitted pinned pixels $P_{\text{pin},F}(u) \subseteq R_F(u)$ on active frames:
  - `mode == "none"` or frame inactive: $P_{\text{pin},F}(u) = \emptyset$.
  - `mode == "whole_unit"`: $P_{\text{pin},F}(u) = R_F(u)$ (or $R_F(u) \cap R_{\text{anchor}}$ if `anchor_region != null`), provided `joint-gap` passes.
  - `mode == "tip_contact"`: $P_{\text{pin},F}(u) = \bigcup \{C \in \operatorname{components}(R_F(u), c_u) \mid C \cap R_{\text{anchor}} \ne \emptyset\}$ — any continuous stationary root component anchored in `anchor_region` is pinned (passing `2F` trunk squat while still catching disconnected stationary remnants left behind at the trunk socket!).
- Unexcused stationary pixels: $R^*_F(u) = R_F(u) \setminus P_{\text{pin},F}(u)$.

#### 5.3.2 Hard Invariants (Mandatory M1 Checks — `0` Known False Positives on Legitimate Motion)
1. **Hard Invariant 1 (`socket_moved(J) == True`, outside active `separations`)**:
   - If $|R^*_F(u)| = |M_F(u)| > 0$ ($D_F = \emptyset$): emit **`WARN [left-behind]`**.
   - If $|R^*_F(u)| \ge 1$ and $|D_F(u)| \ge 1$: emit **`WARN [partial-left-behind]`** (`reason="moved-socket-remnant"`), regardless of connectivity, `min_contact_edges`, or recoloring.
2. **Hard Invariant 2 (`socket_moved(J) == False`, $|D_F(u)| \ge 1$, $|R^*_F(u)| \ge 1$, $|E_F(u)| \ge 1$)**:
   - Compute connected components of $R^*_F(u)$ strictly within $R^*_F(u)$ (`parts[u].connectivity`).
   - Every component $C \subseteq R^*_F(u)$ MUST directly contact **both** $K^{\text{eff}}_F(J)$ (under $J.\text{connectivity}$) **and** $D_F(u)$ (under $u.\text{connectivity}$).
   - If any component fails either contact (catching bridged distal remnants like `2E-1` AND detached `d_sock == 0` remnants like `ATTACK-B3-2`), emit **`WARN [partial-left-behind]`** (`reason="detached-stationary-remnant"`).
   - *Verified across all 6 legitimate stationary-socket classes*: Passes claw curling (`2C`), individual prong flex (`2D`), `3x5` 25° & `2x5` 30° pivots (`2B`), `3x6` flexible bends, foreshortening + knuckle edits, and knuckle edits (`E_F == ∅`) with **`0` false positives**.

#### 5.3.3 Explicitly Unresolved Problem: Stationary-Socket Connected Distal Stubs (`2A`, `2E-2`)
When `socket_moved(J) == False` AND an artist leaves a `1–2px` old claw stub (`2A`) or stationary strip (`2E-2`) **directly connected inside $R^*_F(u)$ to both $K^{\text{eff}}_F(J)$ and $D_F(u)$** (while staying within `area_tolerance`), **no static pixel-graph rule verified to date separates these stubs from legitimate 2–3px-thick rotations/bends without high false positives** (both R4's `d_attach + 1` and Assessment's shortest-path dead-end rule failed adversarial testing). Therefore:
- Revision 5 **does NOT enforce a stationary-socket connected-stub rule as a hard invariant or default warning**.
- Large un-erased stationary duplicates (double claws) remain caught by `part-area-drift` (`+20%`) and `topology-change`.
- Small `1–2px` stationary-socket connected stubs remain caught by **Human Review** (diff sheet + 4x–8x `out/anatomy/` crops) unless an `M1.0`-calibrated opt-in heuristic earns promotion.

#### 5.3.4 `M1.0` Calibration & FP/FN Recording Plan
During `M1.0` (before `M1.3a` is finalized), the frozen blind corpus `evals/corpus/anatomy_held_out/` plus synthetic calibration benchmarks (outside `held_out`) evaluate candidate heuristic settings (`min_retain`, hole coverage/resize/merge ratios, and any candidate stationary-socket stub detector). Every run records `evals/corpus/anatomy_calibration_log.json` with per-clip `{clip_id, frame_id, rule, expected, actual, outcome: "TP"|"TN"|"FP"|"FN", failure_category, notes}`. A candidate stationary-socket connected-stub heuristic may be enabled **only** as an opt-in diagnostic warning (`info`/`warn` behind explicit `checks`) and **only** if it achieves `0` false positives across all 6 legitimate motion classes (curling, prong flex, rotation, flexible bend, foreshortening, knuckle edits) on calibration fixtures AND `<= 1/4` FPs on `anatomy_held_out`.

### 5.4 `B5` — Closed-Cell Separation Metric & Rule Interactions (`R4.3`)
1. **Metric [HARD INVARIANT]**: On non-empty $M_C = M_F(\text{child})$ and $M_P = M_F(\text{parent})$:
   $$d_{\text{cell}}(M_C, M_P) = \min_{p \in M_C,\, q \in M_P} \sqrt{\max(0, |x_p - x_q| - 1)^2 + \max(0, |y_p - y_q| - 1)^2}$$
   (Overlap, orthogonal adjacency, and diagonal corner contact all yield `0.0`; `1, 2, 3` empty orthogonal cells yield `1.0, 2.0, 3.0`; `1` empty diagonal cell yields $\sqrt{2} \approx 1.4142$, so integer `max_distance_px: 1` rejects diagonal 1-cell separation.)
2. **Empty-Mask Behavior [HARD INVARIANT]**: Before calling `d_cell`:
   - If $M_C = \emptyset$: skip `d_cell`. If an active `occlusions` rule on `child` has `complete_occlusion: true`, pass cleanly; otherwise emit **`WARN [missing-separated-part]`** (`role="child"`, in addition to `missing-attachment-unit` if `is_attachment_unit: true`, and `part-area-drift` if `area_tolerance != null`).
   - If $M_P = \emptyset$: skip `d_cell`. If an active `occlusions` rule on `parent` has `complete_occlusion: true`, pass cleanly; otherwise emit **`WARN [missing-separated-part]`** (`role="parent"`).
3. **Bounds & Load-Time Conflict Validation [HARD INVARIANT]**:
   - `min_gap_px >= 0` required; if `max_distance_px != null` and `max_distance_px < min_gap_px`, raise `AnatomyError("invalid-separation-bounds")`.
   - Duplicate/overlapping `separations` entries targeting the same `(child, frame)` raise `AnatomyError("duplicate-separation-rule")`.
   - Expand `group:` IDs in `overlaps.occluder` before checking `(child, parent)` conflicts: if an explicit non-`"all"` `overlaps` rule and a `separations` rule with `min_gap_px > 0` share any frame for the same `(child, parent)`, raise `AnatomyError("conflicting-overlap-and-separation")`. If `overlaps.frames == "all"`, an explicit frame-scoped `separations` rule cleanly supersedes `overlaps` on its listed frames.
4. **Interaction with `R4.1` Remnant Checks & `min_gap_px == 0` [HARD INVARIANT]**:
   - Active `separations` exempts `child` from `joint-gap` and from `R4.1` **`left-behind`** (allowing a separated child to hover stationary when `parent` moves).
   - Active `separations` does **NOT** suppress `R4.1` Hard Invariant 2 (`partial-left-behind` for detached stationary components when $|D_F| \ge 1, |R^*_F| \ge 1, |E_F| \ge 1$). Specifically, when `min_gap_px == 0` and a separated child moves away leaving a `2px` remnant stuck on `parent`, `d_cell == 0.0 >= 0` passes separation bounds while Hard Invariant 2 still catches the detached remnant!

### 5.5 Other Level 1 Structural Checks & Diagnostic Crops
- **Joint contact (`joint-gap`, `wrong-contact-zone`) [HARD INVARIANT]**: Edges between $M_F(u)$ and $M_F(p)$ inside transformed `allowed_contact` (or all $M_F(p)$ if `null`) must be `>= min_contact_edges` (bridged across `occlusions` when `bridges_parent_joint: true`; exempted on active `separations`).
- **Topology (`topology-change`) [HARD INVARIANT]**: Component count of $M_F(u)$ under `parts[u].connectivity` must be `== 1` (`"single"`) or `<= max_components` (`"multi"`), bridged across `occlusions` when `bridges_topology: true`.
- **Forbidden contacts & wrong parent (`forbidden-contact`, `wrong-parent`) [HARD INVARIANT]**: Flag unexempted contact with `forbidden_contacts` (excluding M2 higher-`z` over lower-`z` pass-overs and active `overlaps` inside $R_{\text{eff}}$), and flag detached children touching non-parents.
- **Area conservation (`part-area-drift`) [CALIBRATED HEURISTIC]**: Default `area_tolerance: 0.25` whenever omitted on a part (`null` explicitly disables). Flags $| |M_F(u)| - |M_0(u)| | / |M_0(u)| > \text{area\_tolerance}$ outside active `occlusions` (exempting up to $|M_F(\text{occluded\_by}) \cap R_{\text{eff}}|$ pixels).
- **Diagnostic crops**: On any anatomy lint warning, emit 4x–8x annotated PNG crops around failing coordinates into `<out>/anatomy/<frame_id>_<code>.png`.

---

## 6. Complete Artifact Schemas (`B7` + `N-B7.1`)

### 6.1 Canonical Serialization & Newline Normalization Rules
- **Text grids (`.pgrid`, `.parts`, `.segments`, `.mask`)**: Writers emit UTF-8 with `\n` (LF) endings and a trailing `\n`. Readers accept `\r\n` (CRLF) or `\n` (LF). For `anatomy.lock.json` SHA-256 hashing, every text file MUST be normalized by replacing `\r\n` -> `\n` (and lone `\r` -> `\n`) before UTF-8 byte hashing, guaranteeing identical hashes across Windows, macOS, and Linux.
- **JSON files (`anatomy.json`, `layers.json`, `manifest.json`, `anatomy.lock.json`)**: For SHA-256 hashing in `anatomy.lock.json`, JSON files are parsed and re-serialized via `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")` (canonical JSON), making rig locks immune to whitespace or CRLF differences.
- **Relative paths**: Always stored as POSIX forward-slash strings (`"underpaint/body.pgrid"`) relative to the declaring file's directory; `..` traversal outside the project root is rejected where inappropriate, and lock paths are POSIX paths relative to the directory containing `anatomy.lock.json`.

### 6.2 `anatomy.json` (`pixelsmith-anatomy/1`)
```jsonc
{
  "schema": "pixelsmith-anatomy/1",        // REQUIRED, exact literal
  "master": "master.pgrid",                // REQUIRED, relative path
  "parts_grid": "master.parts",            // REQUIRED, relative path
  "handedness": "character",               // REQUIRED enum: "character" | "viewer" | "none"
  "groups": {                              // OPTIONAL (default {})
    "<group_id>": {
      "members": ["<part_id>", "..."]      // REQUIRED non-empty unique list; part in <=1 group
    }
  },
  "parts": {                               // REQUIRED non-empty map
    "<part_id>": {
      "parent": "<part_id>" | null,        // REQUIRED (root has null; DAG acyclic; "group" FORBIDDEN)
      "mirror_of": "<part_id>" | null,     // OPTIONAL (default null; symmetric & irreflexive)
      "is_attachment_unit": false,         // OPTIONAL bool (default false)
      "topology": "single" | {"mode": "multi", "max_components": 4}, // REQUIRED
      "connectivity": 8,                   // REQUIRED enum: 4 | 8
      "area_tolerance": 0.25,              // OPTIONAL float>=0 | null (default 0.25; null disables)
      "forbidden_contacts": []             // OPTIONAL list of "<part_id>" or "group:<group_id>" (default [])
    }
  },
  "joints": {                              // REQUIRED map ("parent" FORBIDDEN on joint entries)
    "<joint_id>": {
      "child": "<part_id>",                // REQUIRED (unique across joints; parts[child].parent != null)
      "connectivity": 4,                   // REQUIRED enum: 4 | 8
      "min_contact_edges": 2,              // REQUIRED int >= 1
      "anchor_box": [0, 0, 1, 1] | null,   // OPTIONAL [x,y,w,h] in master space (default null)
      "allowed_contact": [0,0,1,1] | null, // OPTIONAL [x,y,w,h] in master space (default null)
      "pin_policy": {                      // OPTIONAL (default {"mode":"none","frames":"all","anchor_region":null,"coordinate_space":"world_master"})
        "mode": "none",                    // REQUIRED enum: "none" | "whole_unit" | "tip_contact"
        "frames": "all",                   // OPTIONAL "all" | ["<fid>", ...] (default "all")
        "anchor_region": [0,0,1,1] | null, // REQUIRED non-null if mode=="tip_contact"
        "coordinate_space": "world_master" // OPTIONAL exact literal "world_master" (default "world_master")
      }
    }
  },
  "overlaps": [                            // OPTIONAL (default [])
    {"id": "ov_1", "occluder": "<part_or_group>", "behind": "<part_id>", "region": [0,0,1,1],
     "coordinate_space": "behind_master", "frames": "all"} // frames optional default "all"
  ],
  "separations": [                         // OPTIONAL (default [])
    {"id": "sep_1", "child": "<part_id>", "frames": ["f1"], "min_gap_px": 2, "max_distance_px": 4}
    // frames REQUIRED ("all" or non-empty [fid,...]); min_gap_px REQUIRED int|float>=0; max_distance_px REQUIRED int|float|null
  ],
  "occlusions": [                          // OPTIONAL (default [])
    {"id": "occ_1", "part": "<part_id>", "occluded_by": "<part_id>", "frames": ["f2"],
     "region": [0,0,1,1], "coordinate_space": "occluder_master",
     "complete_occlusion": false, "bridges_parent_joint": false, "bridges_topology": false}
    // frames REQUIRED non-empty [fid,...] ("all" FORBIDDEN -> invalid-occlusion-or-cavity-frames)
  ],
  "cavities": [                            // OPTIONAL (default [])
    {"id": "cav_1", "part": "<part_id>", "frames": ["f2"], "region": [0,0,1,1],
     "coordinate_space": "part_master"}
    // frames REQUIRED non-empty [fid,...] ("all" FORBIDDEN -> invalid-occlusion-or-cavity-frames)
  ]
}
```
- Any key containing `"approved"` or matching `"approval*"` at any depth raises `AnatomyError("ai-approval-field-forbidden")`.

### 6.3 `layers.json` (`pixelsmith-layers/1`)
```jsonc
{
  "schema": "pixelsmith-layers/1",         // REQUIRED exact literal
  "anatomy": "anatomy.json",               // REQUIRED relative path
  "segments_grid": "master.segments" | null, // REQUIRED non-null whenever any part has K(u) > 1
  "layers": [                              // REQUIRED non-empty list
    {"id": "body", "name": "Body", "z": 30, "visible": true, "opacity": 255}
    // id unique slug; z unique int; visible bool (default true); opacity MUST equal 255
  ],
  "segments": {                            // REQUIRED map covering every part in anatomy.parts
    "<seg_id>": {
      "part": "<part_id>",                 // REQUIRED
      "layer": "<layer_id>",               // REQUIRED; <=1 segment per (part, layer)
      "mirror_segment": "<seg_id>" | null  // OPTIONAL (default null; MUST be same layer & symmetric)
    }
  },
  "underpaint_contracts": [                // OPTIONAL (default []); "required_coverage" FORBIDDEN
    {
      "layer": "<layer_id>",               // REQUIRED
      "segment": "<seg_id>",               // REQUIRED; must belong to "layer"
      "underpaint_grid": "underpaint/body.pgrid",       // REQUIRED relative .pgrid
      "underpaint_segments": "underpaint/body.segments" | null, // REQUIRED non-null if layer has >=2 contracts
      "allowed_occluders": ["<seg_id>", "..."],         // REQUIRED non-empty list, all on layers with z > layer.z
      "candidate_regions": [[0,0,1,1]] | null,          // OPTIONAL scaffolding hints only
      "expected_coverage_mask": "underpaint/body_trunk_expected.mask" // REQUIRED pixelsmith-mask v1 (non-empty)
    }
  ]
}
```

### 6.4 `spec.json` M1/M2 Extensions (Backward-Compatible)
Existing `spec.json` keys are untouched. Optional new keys:
- Top-level `"anatomy": "<rel_path_to_anatomy.json>"` (optional string, default `null`).
- Top-level `"layers": "<rel_path_to_layers.json>"` (optional string, default `null`; requires `"anatomy"`).
- Per-frame `"parts": "<rel_path_to_frame.parts>"` (optional string, required when `fs.grid` is used in an anatomy-enabled spec, else `WARN [missing-frame-parts]`).
- `checks`: optional numeric overrides (e.g., `"min_socket_retain": 0.50`) strictly ignored in Legacy Mode.

### 6.5 `manifest.json` (`pixelsmith-layer-manifest/1` — M3-A Output)
```jsonc
{
  "schema": "pixelsmith-layer-manifest/1",
  "app": "pixelsmith",
  "version": "0.3.0",
  "name": "claw_reach_layered",
  "size": {"w": 128, "h": 128},
  "ppu": 16,
  "pivot": [0.5, 0.0],
  "loop": true,
  "direction": "forward",
  "palette": ["#1a1c2c", "..."],
  "layers": [                              // ordered ascending by z (bottom -> top)
    {"id": "back_roots", "name": "Back Roots", "z": 10, "visible": true, "opacity": 255}
  ],
  "frames": [
    {
      "index": 0,
      "id": "f0",
      "kind": "key",
      "duration_ms": 220,
      "events": [],
      "flattened_png": "frames/claw_reach_layered_00.png",
      "layer_pngs": {
        "back_roots": "layers/back_roots/frame_000.png",
        "body": "layers/body/frame_000.png"
      }
    }
  ]
}
```

### 6.6 `anatomy.lock.json` (`pixelsmith-rig-lock/1` — Policy B Integrity Lock)
```jsonc
{
  "schema": "pixelsmith-rig-lock/1",
  "mode": "m1" | "m2",                     // "m2" required when spec.layers is present
  "canonicalization": {
    "text": "utf8-lf",
    "json": "utf8-sorted-keys-compact"
  },
  "files": {                               // POSIX paths relative to lock dir -> lowercase 64-hex SHA-256
    "master.pgrid": "<sha256>",
    "anatomy.json": "<sha256>",
    "master.parts": "<sha256>"
    // When mode == "m2", ALSO includes layers.json, optional master.segments,
    // all expected_coverage_mask files, and all underpaint_grid / underpaint_segments files.
  }
}
```
- **Honest scope**: Verifies canonical byte integrity of static rig/layer/coverage/underpaint files only; does **not** prove human identity and does **not** cover or approve animation `spec.json` or `*.patch` files.

### 6.7 Text Grid Formats (`.parts`, `.segments`, `.mask`)
1. **`pixelsmith-parts v1` (`.parts`)**:
   ```text
   pixelsmith-parts v1
   size WxH
   parts
   . none
   ? unknown
   <char> <part_id>
   ---
   <H rows of exactly W characters>
   ```
   - Header comments (`# ...`) allowed **only before `---`**. Body rows after `---` are parsed **verbatim** (no `#` stripping, trailing blank lines at EOF ignored). Allowed legend chars: `CHARSET` (`0-9a-zA-Z`, excluding `.` and `?`). Every `<part_id>` must exist in `anatomy.parts` (`AnatomyError("unknown-part-in-parts-grid")`).
2. **`pixelsmith-segments v1` (`.segments`)**:
   ```text
   pixelsmith-segments v1
   size WxH
   segments
   . none
   ? unknown
   <char> <segment_id>
   ---
   <H rows of exactly W characters>
   ```
   - Same verbatim post-`---` parser rules. Every `<segment_id>` must exist in `layers.segments` (`LayerError("unknown-segment-in-segments-grid")`).
3. **`pixelsmith-mask v1` (`.mask`, `B6`)**:
   ```text
   pixelsmith-mask v1
   size WxH
   ---
   <H rows of exactly W characters using ONLY '.' (0) and '1' (1)>
   ```
   - `#` is **forbidden** in mask body rows (`LayerError("invalid-mask-character")`); header comments `#` are permitted **only before `---`**. Rows after `---` are parsed verbatim so an active `'1'` at column `x = 0` can never be dropped.

### 6.8 `evals/corpus/anatomy_held_out/` Freeze Manifest & Baseline Schema
- `evals/corpus/anatomy_held_out/expected.json`: list of 8 clip entries `{"id", "sprite", "category": "clean_deformation"|"defect", "expect_warn": bool, "expect_codes": [str,...], "notes": str}`.
- `evals/corpus/anatomy_held_out/freeze_manifest.json`: `{"schema": "pixelsmith-corpus-freeze/1", "canonicalization": {"text": "utf8-lf", "json": "utf8-sorted-keys-compact"}, "files": {"<rel_posix>": "<sha256>"}}` covering `expected.json` and every clip's `master.pgrid`, `anatomy.json`, `master.parts`, `spec.json`, and `*.patch`.
- `evals/corpus/baseline_anatomy_v0_2_0.json`: `{"version": "0.2.0", "clips": [{"id", "v0_2_0_codes": [str,...], "matched_expected": bool}], "summary": {"total": 8, "exact_matches": int, "clean_false_positives": int, "defect_recall": int}}`.

---

## 7. Complete Canonical Error & Lint Code Registry (`82` Audited Codes)

Every error and warning code referenced anywhere in Revision 5 is registered below with a single unambiguous kind and trigger:

| Code | Kind / Stage | Trigger Condition |
|---|---|---|
| `layers-requires-anatomy` | `SpecError` (`load_spec`) | `spec.json` declares `"layers"` without `"anatomy"` |
| `unknown-frame-in-anatomy-rule` | `SpecError` (`load_spec`) | `overlaps`, `separations`, `occlusions`, `cavities`, or `pin_policy` names a frame ID absent from `spec.frames` |
| `ai-approval-field-forbidden` | `AnatomyError` / `LayerError` | `anatomy.json` or `layers.json` contains `"approved"` or `"approval*"` key |
| `invalid-handedness` / `asymmetric-mirror-of` | `AnatomyError` (load) | `handedness` not in `{"character","viewer","none"}`, or `mirror_of` non-symmetric / self-referential |
| `duplicate-relationship-field` / `part-in-multiple-groups` / `root-part-cannot-have-parent-joint` / `duplicate-child-joint` / `missing-joint-or-separation` / `empty-joint-anchor` | `AnatomyError` (load) | Forbidden `"group"` in `parts` or `"parent"` in `joints`, multi-group part, invalid joint hierarchy, or Frame-0 `anchor_box` containing `0` parent pixels |
| `invalid-pin-policy` / `pin-policy-requires-attachment-unit` | `AnatomyError` (load) | Bad `pin_policy.mode`, `tip_contact` with `anchor_region: null`, non-`world_master` space, or non-`"none"` `pin_policy` on `is_attachment_unit: false` |
| `invalid-separation-bounds` / `duplicate-separation-rule` / `conflicting-overlap-and-separation` | `AnatomyError` (load) | `min_gap_px < 0` or `max_distance_px < min_gap_px`, duplicate `(child, frame)` separation, or explicit non-`"all"` overlap conflicting with `min_gap_px > 0` separation (`group:` expanded) |
| `invalid-occlusion-or-cavity-frames` | `AnatomyError` (load) | `occlusions` or `cavities` uses `"frames": "all"` or empty `frames` list |
| `unknown-part-in-parts-grid` / `frame0-ownership-mismatch` | `AnatomyError` (`anatomy check`) | `.parts` legend references unknown part, `(master.data >= 0) != (parts.data >= 0)`, or `UNKNOWN` at Frame 0 |
| `invalid-patch-syntax` | `PatchError` | Malformed command flags (e.g., `--reown` on `set`/`fill`/`at`, missing `move_part` mode, inline `as` on `shift`) |
| `layer-directive-in-flat-mode` / `move-segment-in-flat-mode` | `PatchError` | `layer <L>` or `move_segment` used in M1 Flat Mode |
| `unknown-part-in-patch` / `unknown-layer-in-patch` / `unknown-segment-in-patch` | `PatchError` | Patch command names an unknown part, layer, or segment ID |
| `unscoped-coord-op-in-multilayer` / `part-not-on-layer` | `PatchError` (M2) | Raw coord op (`at`/`set`/`fill`/`move`/`copy`/`replace`) executed without active `layer <L>`, or `own <part>` has no segment on `<L>` |
| `ownership-reassignment-conflict` | `PatchError` | `own <B>` (`B != A`) writes over already-owned pixel of `A` without `--reown` on `own` |
| `copy-collision` / `move-collision` / `move-part-collision` / `move-segment-collision` | `PatchError` | Cross-part destination overwrite without `--over` (or `--under` on `move_part`/`move_segment`) |
| `duplicate-attachment-copy` / `ambiguous-multipart-copy` | `PatchError` | `copy` duplicates an existing `is_attachment_unit: true` part, or copies multi-part/`UNKNOWN` source without `as`/`own` |
| `restore-source-not-owner` / `restore-stale` | `PatchError` | `restore U from S` where `P_S[p-d] != U`, or `U` flipped, non-rigidly deformed, or edited at `p-d` since `S` |
| `flip-missing-mirror-segment` | `PatchError` (M2) | `flip x` runs on occupied `mirror_of != null` segment lacking same-layer `mirror_segment` |
| `duplicate-layer-z` / `unsupported-layer-opacity` | `LayerError` (M2 load) | Duplicate `z` or `opacity != 255` in `pixelsmith-layers/1` |
| `unmapped-part-in-layers` / `missing-segments-grid-for-split-part` / `segment-multi-layer` / `duplicate-part-segment-on-layer` / `unknown-segment-in-segments-grid` / `segment-part-mismatch` | `LayerError` (M2 load) | Missing part mapping, split part ($K(u) > 1$) missing `segments_grid`, duplicate `(part, layer)` segment, unknown `.segments` ID, or $\pi(S) \ne P$ |
| `cross-layer-mirror-segment-forbidden` | `LayerError` (M2 load) | `mirror_segment` links two segments on different layers or is asymmetric |
| `rect-coverage-not-ground-truth` / `missing-expected-coverage-mask` / `invalid-mask-character` / `empty-expected-coverage-mask` / `overlapping-expected-coverage-masks` | `LayerError` (M2 check) | Legacy `required_coverage` rects supplied, missing `.mask`, non-`'.'`/`'1'` char in `.mask` body (including `#`), all-empty `E_cov == ∅`, or overlapping `E_cov` masks on same layer |
| `missing-underpaint-segments-for-multi-contract` / `expected-coverage-outside-occluder` / `underpaint-outside-occluder` / `underpaint-overwrites-visible` / `invalid-underpaint-occluder` / `underpaint-incomplete` / `underpaint-exceeds-expected-coverage` / `composite-mismatch-f0` | `LayerError` (M2 check) | Multi-contract layer missing `underpaint_segments`, `E_cov`/`M_up` outside `allowed_occluders`, overwriting visible `L`, occluder `z <= L.z`, $M_{\text{up}, c} \ne E_{\text{cov}, c}$, or `composite(visible, f0) != master` |
| `segment-seam-gap` | `LayerError` / `WARN` (M2) | Split-part segments separate at their declared seam across frames |
| `missing-frame-parts` | `WARN` (resolve/lint) | Full-grid frame (`fs.grid`) in anatomy-enabled spec lacks `"parts"` |
| `unowned-pixels` / `unowned-segments` | `WARN` (frame lint) | Opaque pixel has `PartGrid == UNKNOWN (-2)` or `SegmentGrid == UNKNOWN (-2)` |
| `missing-attachment-unit` / `missing-separated-part` | `WARN` (frame lint) | Attachment unit or separated child/parent has `0` pixels without active `complete_occlusion: true` |
| `part-area-drift` | `WARN` (frame lint, heuristic) | Part area changes beyond `area_tolerance` vs `master` outside active `occlusions` |
| `new-part-hole` | `WARN` (frame lint) | Unmatched/split Frame-$F$ hole or post-matching merged Frame-0 hole under `(c_fg, c_bg)` duality (`B1`) |
| `joint-gap` / `wrong-contact-zone` | `WARN` (frame lint) | Valid edges in transformed `allowed_contact` `< min_contact_edges` (without / with out-of-zone contact) |
| `separation-gap-too-small` / `separation-distance-exceeded` | `WARN` (frame lint) | Closed-cell distance $d_{\text{cell}} < \text{min\_gap\_px}$ or $d_{\text{cell}} > \text{max\_distance\_px}$ (`B5`) |
| `wrong-parent` / `forbidden-contact` | `WARN` (frame lint) | Detached child touches non-parent, or unexempted contact with `forbidden_contacts` |
| `left-behind` / `partial-left-behind` | `WARN` (frame lint) | Unpinned `R^*_F(u)` fails Hard Invariant 1 (`socket_moved == True`) or Hard Invariant 2 (component disconnected from `K_eff` or `D_F`) (`B2`, `B3`) |
| `topology-change` / `invalid-occlusion` | `WARN` (frame lint) | Component count exceeds policy, or declared `occlusions` has `0` `occluded_by` px in $R_{\text{eff}}$ |
| `unrestored-vacated` / `restore-ambiguous` / `split-part-move` | `WARN` (frame lint) | Vacated pixel needs restore (`|E(p)|==1`), is ambiguous (`|E(p)|>1`), or raw `move` sliced an attachment unit |
| `lock-invalidated` | `WARN` (`--require-lock`) | Missing `anatomy.lock.json`, M1 lock on M2 spec, or canonical SHA-256 mismatch |
| `hidden-layer-body-mismatch` | `WARN` (M2 `--hide-layer`) | Hidden-layer build differs by `>= 1px` in mask or color from isolated-layer replay `C^{iso}_{L,k}` |

---

## 8. Tree Enemy Canonical Example (`B4`, `N-B4.1`, `N-B4.2`)

### 8.1 Direct Coordinate Evidence on `examples/tree_enemy/master.pgrid` (`128x128`, `6,655` opaque px, `bbox=(15, 11, 112, 121)`)
All coordinates below were measured directly via `pixelsmith.grid.load_grid()` (NOT visually estimated):

| Feature / Box | Exact Coords (`[x,y,w,h]`) | Observed Opaque Pixels & BBox | Direct Verification Evidence |
|---|---|---|---|
| `right_claw_inner` -> `trunk` | `ov_right_claw_inner_trunk`: `[45, 93, 6, 4]` | `18px`, `(45,93)-(50,96)` | `(48,94)='3'` 4-connects to `(49,94)='0'`; `(48,95)='2'` to `(49,95)='0'`; `(47..48,95)` to `(47..48,96)='00'`. |
| `right_claw_middle` -> `root_right` | `ov_right_claw_mid_root`: `[36, 100, 7, 7]` | `32px`, `(36,100)-(42,106)` | `(38..40,104..105)` contacts lower dark flange `(32..44,105..106)` assigned to `root_right` (seam with `trunk` at `x=44|45`). |
| `right_claw_outer` -> `root_right` | `ov_right_claw_outer_root`: `[30, 103, 5, 4]` | `12px`, `(30,103)-(34,106)` | `(31..33,104)='000'` 4-connects directly to `(32..33,105)='00'` of `root_right`. |
| `j_root_right.anchor_region` *(char right = viewer left)* | `[22, 110, 14, 6]` | `26px`, `(23,110)-(35,114)` | Exact outer viewer-left root tendrils (`comp 0` `17px` + `comp 1` `9px`). `flip_x=[92,110,14,6]`. |
| `j_root_center.anchor_region` | `[36, 114, 30, 8]` | `97px`, `(37,114)-(64,121)` | Covers middle-left lobe (`x=37..48`) + central foot (`x=48..64, y=114..121`); `0px` overlap with `root_right`/`root_left`; `0` opaque px in gap `x=66..72, y=114..121`. |
| `j_root_left.anchor_region` *(char left = viewer right)* | `[73, 110, 32, 10]` | `120px`, `(73,110)-(104,119)` | Covers viewer-right foot (`x=74..92, y=114..119`) + outer tendrils (`x=92..104, y=110..113`). `flip_x=[23,110,32,10]`. |
| `j_right_shoulder` / `j_left_shoulder` | `[42,62,10,14]` / `[76,72,10,14]` | `109px` / `118px` | Asymmetric heights (`y=62..75` vs `y=72..85`): on `flip x`, `left_forearm` inherits mirrored `j_right_shoulder` `[76,62,10,14]` via `mirror_of` swap (`N-B4.2`). |
| `j_right_wrist` / `j_left_wrist` | `[32,81,14,6]` / `[90,84,14,6]` | `62px` / `75px` | Asymmetric heights (`y=81..86` vs `y=84..89`): on `flip x`, `left_hand` inherits mirrored `j_right_wrist` `[82,81,14,6]`. |
| `cand_right_arm_trunk` / `cand_right_claw_inner` / `cand_hanging_vines_upper` / `cand_right_claw_mid_outer` | `[42,64,12,20]` / `[45,91,6,6]` / `[40,40,24,19]` / `[30,100,13,7]` | `156px` / `28px` / `424px` / `55px` | Covers **every** segment listed in `allowed_occluders` (`seg_right_forearm`, `seg_right_hand`, `seg_right_claw_inner`, `seg_hanging_vines`, `seg_right_claw_middle`, `seg_right_claw_outer`). |

### 8.2 Canonical Tree Enemy `anatomy.json` (`pixelsmith-anatomy/1`)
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

### 8.3 Canonical Tree Enemy `layers.json` (Multi-Contract `body` Demonstrating `B6`)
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
    "seg_root_right":        {"part": "root_right",        "layer": "body", "mirror_segment": "seg_root_left"},
    "seg_root_center":       {"part": "root_center",       "layer": "body"},
    "seg_root_left":         {"part": "root_left",         "layer": "body", "mirror_segment": "seg_root_right"},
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
      "underpaint_segments": "underpaint/body.segments",
      "allowed_occluders": ["seg_right_forearm", "seg_right_hand", "seg_right_claw_inner", "seg_hanging_vines"],
      "candidate_regions": [[42, 64, 12, 20], [45, 91, 6, 6], [40, 40, 24, 19]],
      "expected_coverage_mask": "underpaint/body_trunk_expected.mask"
    },
    {
      "layer": "body",
      "segment": "seg_root_right",
      "underpaint_grid": "underpaint/body.pgrid",
      "underpaint_segments": "underpaint/body.segments",
      "allowed_occluders": ["seg_right_claw_middle", "seg_right_claw_outer"],
      "candidate_regions": [[30, 100, 13, 7]],
      "expected_coverage_mask": "underpaint/body_root_right_expected.mask"
    }
  ]
}
```

---

## 9. Expected Coverage and Human Review Workflow (`B6`)

### 9.1 Safe Mask Parsing & Verified Frame-0 Invariants [HARD INVARIANTS]
1. **Safe Parser**: `pixelsmith-mask v1` accepts ONLY `'.'` (`0`) and `'1'` (`1`) after `---`, parsed verbatim without `#` stripping (eliminating the [grid.py](file:///d:/pixelsmith/src/pixelsmith/grid.py#L168) column-`0` collision; any `#` or other char in body rows raises `LayerError("invalid-mask-character")`).
2. **Non-Empty Contract Guard**: Every declared contract MUST have $|E_{\text{cov}, c}| \ge 1$ (`LayerError("empty-expected-coverage-mask")`; layers needing no underpaint simply omit `underpaint_contracts`).
3. **Multi-Contract Segment Scoping**: Whenever a layer $L$ has `>= 2` contracts, `underpaint_segments` is mandatory (`LayerError("missing-underpaint-segments-for-multi-contract")`), `E_cov` masks on layer $L$ must be pairwise disjoint (`LayerError("overlapping-expected-coverage-masks")`), and each contract checks:
   - $E_{\text{cov}, c} \subseteq M_0(c.\text{allowed\_occluders}) \setminus M^{\text{vis}}_{L,0}$ (`expected-coverage-outside-occluder`).
   - $M_{\text{up}, c} = (\text{underpaint\_grid}.\text{data} \ge 0) \land (\text{underpaint\_segments} == c.\text{segment})$ (or whole `underpaint_grid >= 0` when $L$ has `1` contract and `underpaint_segments` is `null`).
   - $E_{\text{cov}, c} \setminus M_{\text{up}, c} = \emptyset$ (`underpaint-incomplete`) and $M_{\text{up}, c} \setminus E_{\text{cov}, c} = \emptyset$ (`underpaint-exceeds-expected-coverage`).
   - Every opaque pixel in `underpaint_grid` belongs to the union of declared contracts on layer $L$, and `composite(visible, f0) == master.pgrid` (`composite-mismatch-f0`).

### 9.2 Moving Occluders & Why Automated Cutout Heuristics Are Not Used
As proven in [VERIFICATION-anatomy-attachments-R4.md](file:///d:/pixelsmith/docs/plans/VERIFICATION-anatomy-attachments-R4.md#L141), when a moving foreground occluder exposes previously occluded coordinates on frame $k$, neither an opposite-neighbor (`N&S`/`E&W`) nor a `>= 2`-neighbor pixel test can reliably separate an unpainted side cutout on a trunk from a legitimate concave waist/armpit silhouette. Revision 5 therefore **does not** ship a heuristic revealed-cutout check. Instead, moving-occluder integrity is guarded by:
1. Automated Frame-0 exact equality $M_{\text{up}, c} \equiv E_{\text{cov}, c}$ + `empty-expected-coverage-mask`.
2. Automated all-frame isolated-replay equivalence ($C_{L,k} \equiv C^{\text{iso}}_{L,k}$, proving foreground motions never corrupt locked layer $L$ pixels).
3. **Mandatory 5-Panel Human Visual Review Gate** before locking `anatomy.lock.json`:
   - `pixelsmith layers preview <layers.json> -o <dir>` emits 5 separate PNGs + composite sheet: **Panel 1** Approved `master.pgrid`, **Panel 2** Expected Coverage Silhouette (`E_cov` ONLY, separate from paint), **Panel 3** Actual Underpaint + `E_cov Δ M_up` diff, **Panel 4** Complete Layer `L` (foregrounds hidden — directly shows any missing side cutout!), and **Panel 5** Frame-0 Composite (`0px` diff vs `master.pgrid`).
   - **Limitation**: Unkeyed SHA-256 `anatomy.lock.json` (`Policy B`) verifies static rig drift only; it cannot cryptographically prevent an autonomous shell agent from copying `E_cov` from `underpaint_grid` or running `anatomy lock --layers` without showing Panels 2 & 4 to a human. Human sign-off on Panels 2 & 4 is an operational workflow gate, not a cryptographic one.

---

## 10. M1 / M2 / M3 Milestones (`B8`)

> **Direct-`main` Git Workflow Rule (Explicit User-Authorized Override)**:
> By explicit user directive, Phase 3 implementation works **directly on `main`** with sequential milestone commits (`M1`, `M2`, `M3`) and zero feature branches or worktrees, pausing for human review of `claw_reach.gif` after M1 and 5-panel `layers preview` + `claw_reach_layered.gif` after M2. This explicitly overrides the default feature-branch step (`git checkout -b feat/<topic>`) in [3-implement.md](file:///d:/pixelsmith/prompts/3-implement.md#L14) and [context.md](file:///d:/pixelsmith/prompts/context.md#L92) and must be logged in `docs/plans/PROGRESS-anatomy-attachments.md` upon Phase 3 entry (without modifying `prompts/3-implement.md` during planning).

### Exact CLI Additions (Verified Against `tests/test_prompts.py` Budget `<= 110` lines)
- **M1**:
  - `pixelsmith anatomy check <anatomy.json> [--json] [--strict]`
  - `pixelsmith anatomy preview <anatomy.json> -o <out_dir> [--scale N]`
  - `pixelsmith anatomy lock <anatomy.json> [--layers <layers.json>] [-o <lock_path>]`
  - `pixelsmith anim lint <spec.json> [--require-lock]`
  - `pixelsmith anim build <spec.json> [--require-lock]`
- **M2**:
  - `pixelsmith layers propose <layers.json> -o <out_dir>`
  - `pixelsmith layers check <layers.json> [--strict] [--json]`
  - `pixelsmith layers preview <layers.json> -o <out_dir> [--scale N]`
  - `pixelsmith anim lint|build <spec.json> [--hide-layer <layer_id>]...`
- **M3**:
  - `pixelsmith anim build <spec.json> [--aseprite-experimental]` (M3-A `layers/` + `manifest.json` emitted automatically on Multi-Layer builds).

### Milestone 1: Semantic Anatomy & Flat Animation Mode (~1,050 src LOC / ~780 test LOC)
- **Files**: `[NEW] src/pixelsmith/anatomy.py`, `[MODIFY] src/pixelsmith/{patch,anim,animlint,cli}.py`, `[MODIFY] tests/test_evals.py`, `[NEW] tests/test_anatomy_m1.py`, `[NEW] tests/fixtures/syn_3claw/*`, `[NEW] evals/corpus/anatomy_held_out/*`, `[NEW] evals/corpus/baseline_anatomy_v0_2_0.json`, `[TRACK] examples/tree_enemy/{brief.json,master.pgrid,anims/idle/spec.json,anims/idle/*.patch}`, `[NEW] examples/tree_enemy/{anatomy.json,master.parts,anatomy.lock.json,anims/claw_reach/*}`. *(Note: `examples/tree_enemy/anims/idle/out/**` stays gitignored; `examples/player/` untouched.)*
- **Sub-tasks & Non-Vacuous Gates**:
  - **M1.0 (Blind Frozen Corpus, Calibration Harness & `tree_enemy` Spike)**: (a) In a fresh zero-context session, author and freeze `evals/corpus/anatomy_held_out/` (`8` clips across `>=3` sprites: `4` clean including `>=2` squash/stretch & rotational deformations + `4` defects) with `freeze_manifest.json` and `baseline_anatomy_v0_2_0.json`. (b) Modify `tests/test_evals.py` to assert `anatomy_held_out` existence, SHA-256 freeze integrity, and `baseline_anatomy_v0_2_0.json` (verified failing before files exist, passing after!). (c) Stage tracked `examples/tree_enemy/` base files (excluding `out/`), author `master.parts`, prototype `claw_reach` + 1 squash/stretch key frame, and run the `M1.0` calibration log (`Section 5.3.4`). *Check*: `python -m pytest tests/test_evals.py -k anatomy -q` -> fails before M1.0 files, exits `0` after.
  - **M1.1 (Canonical Schemas `B7`, `.parts`, Policy-B `anatomy.lock.json` & `syn_3claw`)**: Implement `AnatomySpec`, `.parts`, canonical LF/JSON SHA-256 lock, `anatomy check|preview|lock`, and `--require-lock`. *Check*: `python -m pytest tests/test_anatomy_m1.py -k "schema or lock or tree_enemy_f0" -q && pixelsmith anatomy check examples/tree_enemy/anatomy.json` -> exits `0`.
  - **M1.2a (Patch Ownership, `origin_F` + `prov`, `move_part` & Asymmetric `flip x`)**: Implement `own [--reown]`, `origin_F`/`prov`, `move_part`, and full `mirror_of` metadata swapping on `flip x` (`N-B4.2`). *Check*: `python -m pytest tests/test_anatomy_m1.py -k "patch_core or origin or flip or move_part" -q` -> exits `0`.
  - **M1.2b (5-Case `copy`, 4-State `VacatedLedger` & Rigid-Translated `restore`)**: Implement `copy`, `VacatedLedger`, `expose`, and `restore`. *Check*: `python -m pytest tests/test_anatomy_m1.py -k "copy or restore or vacated" -q` -> exits `0`.
  - **M1.3a (Socket Movement `B2`, Remnant Hard Invariants `B3`, `pin_policy` & Guarded `separations` `B5`)**: Wire origin-aware `socket_moved`, Hard Invariants 1 & 2, `tip_contact` component pinning, and guarded `d_cell` separations. *Check*: `python -m pytest tests/test_anatomy_m1.py -k "b2 or b3 or b5 or joint" -q` -> exits `0`.
  - **M1.3b (Exact-Thin Hole Matching `B1`, `part-area-drift` & 4x–8x Crops)**: Wire `(c_fg, c_bg)` holes + exact-thin theorem + post-matching merge check + `out/anatomy/` failure crops. *Check*: `python -m pytest tests/test_anatomy_m1.py -q` -> exits `0`.
  - **M1.4 (`claw_reach` Prototype, One-Shot Held-Out Eval & Non-Goodhart Fallback)**: Build `claw_reach`, run **one-shot untuned evaluation** on `evals/corpus/anatomy_held_out/` (target: `>= 7/8` exact, `<= 1/4` clean FPs). **Non-Goodhart Fallback**: if targets miss, **NEVER tune numeric thresholds against `anatomy_held_out`** — diagnose any structural bug on synthetic unit fixtures, fix the root cause, and evaluate on a fresh blind split (or escalate to the human). Present `claw_reach.gif` for human review before M2. *Check*: `pixelsmith anim build examples/tree_enemy/anims/claw_reach/spec.json -o $env:TEMP\m1_out --strict --require-lock && python -m pytest -q` -> exits `0`.

### Milestone 2: Render Layers & Underpainting (~760 src LOC / ~620 test LOC)
- **Files**: `[NEW] src/pixelsmith/layers.py`, `[MODIFY] src/pixelsmith/{anatomy,patch,anim,cli}.py`, `[NEW] tests/test_layers_m2.py`, `[NEW] examples/tree_enemy/{layers.json,underpaint/body.pgrid,underpaint/body.segments,underpaint/body_trunk_expected.mask,underpaint/body_root_right_expected.mask,anims/claw_reach_layered/*}`.
- **Sub-tasks**:
  - **M2.1 (`layers.json`, `.segments`, Safe `.mask` `B6`, Multi-Contract Ownership, 5-Panel Preview & `anatomy lock --layers`)**: Implement M2 load checks, `'1'`/`.`, verbatim `.mask` parser, `empty-expected-coverage-mask`, multi-contract `underpaint_segments` scoping, 5-panel `layers preview`, and M2 lock. *Check*: `pixelsmith layers check examples/tree_enemy/layers.json --strict && python -m pytest tests/test_layers_m2.py -k "f0 or b6 or segments" -q` -> exits `0`.
  - **M2.2 (Per-Layer Patch Inheritance, In-Place `flip x`, M2 Contacts & Isolated-Replay `--hide-layer`)**: Implement per-layer `(C_L, P_L, S_L, prov_L, origin_L)`, `layer <L>`, `move_segment`, in-place `flip x`, and all-frame `hidden-layer-body-mismatch`. *Check*: `python -m pytest tests/test_layers_m2.py -q` -> exits `0`.
  - **M2.3 (Layered Prototype & Human 5-Panel Gate)**: Render 5-panel `layers preview` for human visual sign-off prior to `anatomy lock --layers`, build `claw_reach_layered` (0 `restore` commands), and verify `0px` diff vs isolated replay across `f0..f7` under `--hide-layer front_arms`. *Check*: `pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o $env:TEMP\m2_out --strict --require-lock && pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o $env:TEMP\m2_out --hide-layer front_arms --strict` -> exits `0`.

### Milestone 3: Layered Export & Experimental `.aseprite` Delivery (~640 src LOC / ~460 test LOC)
- **Files**: `[NEW] src/pixelsmith/export_layers.py`, `[NEW] src/pixelsmith/aseprite.py`, `[MODIFY] src/pixelsmith/{anim,cli}.py`, `[NEW] tests/{aseprite_verify.py,test_export_m3.py}`, `[MODIFY] {README.md,CHANGELOG.md,skills/pixelsmith/SKILL.md}`, `[NEW] skills/pixelsmith/references/{anatomy-and-layers.md,import_aseprite.lua}` *(static optional template, explicitly labelled untested; not emitted into build dirs)*.
- **Sub-tasks**:
  - **M3.1 (Standalone `layers/` PNGs + `manifest.json` `pixelsmith-layer-manifest/1` & Equivalence Verifier)**: Emit layered PNGs + validated `manifest.json`; assert `0` RGBA diff between `composite(visible_layers, k)` and `frames/NAME_kk.png` for all frames. *Check*: `python -m pytest tests/test_export_m3.py -k "manifest or png_layers" -q` -> exits `0`.
  - **M3.2 (`--aseprite-experimental` Writer & Separate-Session Spec Parser)**: Author `tests/aseprite_verify.py` in a separate zero-context session from `ase-file-specs.md`, run MIT-clean byte vectors + Tree Enemy round-trip + `@pytest.mark.skipif(shutil.which("aseprite") is None)` CLI test. *Check*: `pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o $env:TEMP\m3_out --aseprite-experimental --strict && python -m pytest tests/test_export_m3.py -q` -> exits `0`.
  - **M3.3 (Lean Docs, Honesty Audit & Clean `git archive` Fresh-Venv Gate)**: Keep `SKILL.md <= 110` lines (`tests/test_prompts.py` green), verify clean `git archive HEAD` zip -> fresh virtualenv -> `pip install ".[dev]"` -> full `pytest -q` + Tree Enemy `anatomy check` & `layers check --strict`. *Check*: fresh-venv `pytest -q` exits `0` (`>= 340 passed, 0 failed`).

---

## 11. Regression and Held-Out Test Matrix

### 11.1 Mandatory Paired Fixture Matrix (`61` Paired Cases)
Preserves all **31 core** (`M1.1–M1.13`, `M2.1–M2.10`, `M3.1–M3.8`), **6 Round-1** (`N1–N6`), **8 Revision-3** (`R3.1–R3.8`), and **8 Revision-4** (`R4.1–R4.4`) cases (updated to R5 rules), **PLUS 8 dedicated Revision 5 blocker regression suites**:
- **`R5.B1` (Hole Matching)**: `3A` greedy trap, `3B` shifted 2x2 eyes, `3C` `1x3` slit wobble, diagonal & L-shaped `1px`-thin shifts, `ATTACK-B1-3` diag close+shift, exterior-opening hole (all PASS); vs `3E` corner kiss, `3F` split/merge, `2x2`/`2x4`/`1x3`/`1x1` `2px` teleports (all FAIL `new-part-hole`).
- **`R5.B2` (Origin-Aware Socket)**: `1A` (`+1/-1`), `1B` (identical redraw), `1D` (upper stretch), `3px` socket `1px` edge trim (all PASS); vs `1C-i`/`1C-ii` partial shifts, rigid `+1,0` on `6px`, `0,+1` on `6x3`, `+2,0` on `8px`, manual shifted `+1,0` redraw (all FAIL `left-behind`/`partial-left-behind`).
- **`R5.B3` (All 9 Adversarial Geometry Categories)**: (1) claw curl `2C`, (2) Y-claw prong `2D`, (3) `3x5` 25° & `2x5` 30° rotations, (4) `3x6` flexible bend, (5) foreshortening + knuckle edit, (6) knuckle edit `E_F=0`, plus `2F` `tip_contact` squat (all PASS); vs (7) moved-socket 1–2px recolored remnant, (8) `2E-1` bridged distal remnant & `ATTACK-B3-2` `d_sock==0` detached remnant (all FAIL `partial-left-behind`); (9) `2A`/`2E-2` stationary-socket connected stubs explicitly tested in `M1.0` calibration suite (`not` hard-error asserted).
- **`R5.B4` (Tree Enemy & Asymmetric `flip x`)**: Real `master.pgrid` Frame-0 contacts, character-handed root boxes, `flip x` asymmetric `mirror_of` joint/overlap/cavity swap.
- **`R5.B5` (Separations)**: Empty child/parent -> `missing-separated-part` (never `ValueError`), `complete_occlusion: true` skip, `min_gap_px == 0` detached remnant still caught, duplicate separation & group-expanded overlap conflicts rejected.
- **`R5.B6` (Coverage Masks)**: `'1'` at column `x = 0` parsed verbatim, `#` rejected (`invalid-mask-character`), `0px` mask rejected (`empty-expected-coverage-mask`), multi-contract `body` with `underpaint_segments` passing & overlapping masks failing.
- **`R5.B7` (Schemas & Codes)**: CRLF vs LF parity on `anatomy.lock.json`, `manifest.json` schema validation, canonical `own --reown`, all 82 registered error codes triggered in negative tests.
- **`R5.B8` (Archive & Evals)**: `tests/test_evals.py` SHA-256 freeze check + `git archive` clean-venv Tree Enemy execution.

### 11.2 Three Independent Measurement Signals
1. **Signal 1 — Blind Frozen Corpus (`evals/corpus/anatomy_held_out/`)**: Authored in a separate session before `M1.3a`/`M1.3b`, SHA-256-frozen, evaluated one-shot in `M1.4` (`>= 7/8` exact, `<= 1/4` clean FPs; strict non-Goodhart fallback).
2. **Signal 2 — Deterministic Composite, Coverage-Mask & Isolated-Replay Consistency**: Automated check only (`M_up,c == E_cov,c`, `0` RGBA diff across flattened/layered/decoded `.aseprite`, `0px` diff vs isolated replay) — explicitly NOT visual ground truth.
3. **Signal 3 — Human Visual Review (Sole Ground Truth)**: Live GIF review (`claw_reach.gif`, `claw_reach_layered.gif`), 5-panel `layers preview` Panels 2 & 4 review before `anatomy lock --layers`, and live reopen in commercial Aseprite before removing `--aseprite-experimental`.

---

## 12. Risks and Unresolved Decisions

### 12.1 Top Architectural & Execution Risks
1. **Stationary-socket connected stubs (`B3` Case 2b-ii)**: Small `1–2px` old stubs connected to both the stationary root and `D_F` are intentionally not flagged by hard invariants to prevent breaking rotations/bends; relies on `part-area-drift`, diff sheets, and `M1.0` calibration research.
2. **Uncalibrated numeric thresholds (`B1`, `B2`, `area_tolerance`)**: `min_retain = 0.50`, hole ratios (`0.50`, `0.25x..max(+2,2x)`), and `area_tolerance = 0.25` could still under- or over-fire on unforeseen pixel-art styles; mitigated by `M1.0` calibration logging and opt-in `spec.checks`.
3. **Manual redraw inside `dilate_8(K_B)` (`B2`)**: Hand-redrawing a parent socket while also tweaking an unrelated adjacent pixel inside `dilate_8(K_B)` conservatively sets `socket_moved = True`.
4. **Shifted asymmetric hole merge (`ATTACK-B1-4`)**: Combining a non-rigid `1px` shift with an asymmetric merge (`<= 2x` larger hole, `0` exact overlap with smaller hole) can evade post-matching merge detection.
5. **Mutual omission in `expected_coverage_mask` + `underpaint_grid` or autonomous self-locking (`B6`)**: Unkeyed Policy B cannot cryptographically enforce human review; mitigated by mandatory 5-panel preview workflow and honest labeling.
6. **Untested commercial `.aseprite` reopen (`A6`)**: `aseprite` is not installed on this host; mitigated by keeping `.aseprite` opt-in behind `--aseprite-experimental` + separate-session parser.

### 12.2 Unresolved Decisions for Human Confirmation (Before Phase 3)
1. **Tracking `examples/tree_enemy/master_x4.png`**: Confirm whether `M1.0` should track only `examples/tree_enemy/{brief.json,master.pgrid,anims/idle/spec.json,anims/idle/*.patch}` (recommended — rebuilds PNGs, matches `prompts/3-implement.md:36`) or also track `master_x4.png`.
2. **Stationary-socket connected stubs (`B3` Case 2b-ii)**: Confirm accepting the clean hard-invariant scope (`Case 1` + detached `R*_F` components) with `M1.0` calibration research, rather than blocking Revision 5 on a separate pre-R5 skeleton/medial-axis geometry spike.

---

## 13. Backward Compatibility

- **Legacy specs (`"anatomy"` absent)**: Zero `PartGrid`/`OriginGrid`/`Layers` allocation; `test_backward_compat_legacy_suite` verifies identical outputs and lint codes across all **29 git-tracked legacy specs** (`3` in `examples/slime/` + `26` in `evals/corpus/`).
- **Standalone `pixelsmith patch` & `pixelsmith anim retime` (`NB3`)**:
  - `pixelsmith anim retime` calls `resolve_frames(spec)` ([retime.py](file:///d:/pixelsmith/src/pixelsmith/retime.py#L66)) and rewrites only `duration_ms`, working transparently on M1 and M2 specs once `resolve_frames()` handles anatomy/layers.
  - Standalone `pixelsmith patch <grid> <patch> -o <out>` ([cli.py](file:///d:/pixelsmith/src/pixelsmith/cli.py#L249)) operates on raw `.pgrid` files without `anatomy.json`; if given an M1/M2 directive (`own`, `move_part`, `move_segment`, `layer`, `restore`, `expose`), it emits an actionable `PatchError` pointing the user to `pixelsmith anim build` / `pixelsmith anim lint` (or an optional `--anatomy` flag if added later).
- **Cross-version downgrade**: M1/M2 specs require `pixelsmith >= 0.3.0`; opening an M1/M2 patch in `v0.2.0` fails cleanly with `PatchError` on unknown directives.

---

## 14. Verification and Acceptance Criteria

### 14.1 Verification Command Suite (Phase 3 Exit Gate)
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

### 14.2 Definition of Done Checklist
- [ ] All 217 pre-existing tests pass unmodified in intent (`0` regressions), and all 29 tracked legacy specs match `v0.2.0` outputs in `test_backward_compat_legacy_suite`.
- [ ] Sequential milestone commits (`M1`, `M2`, `M3`) land directly on `main` ONLY after a fresh Phase 2 approval of Revision 5 and explicit human `APPROVED:` reply (with human review pauses on `claw_reach.gif` after M1 and 5-panel `layers preview` + `claw_reach_layered.gif` after M2).
- [ ] `M1.0` `tests/test_evals.py` check verified failing before `anatomy_held_out` exists and passing after; `M1.4` one-shot held-out evaluation logged without threshold tuning on `held_out`.
- [ ] All 61 paired negative + positive regression fixtures verified failing before wiring and passing after; all 82 registered error codes covered by negative tests.
- [ ] `SKILL.md <= 110` lines (`tests/test_prompts.py` green), clean `git archive HEAD` fresh-venv test passes including Tree Enemy M1/M2/M3 checks, and all Section 15 honest labels appear verbatim in docs and final report.

---

## 15. Explicit Limitations and Guarantees

| Category | Exact Scope & Mandatory Honest Labeling |
|---|---|
| **Mathematically Guaranteed Hard Invariants** | (1) Frame-0 `(master >= 0) == (parts >= 0)` & $\pi(S) \equiv P$; (2) Single-source schema consistency (`groups`, `parts`, `joints`); (3) In-place M2 `flip x` identity $\operatorname{Composite}(\operatorname{Flip}(\text{layers})) \equiv \operatorname{Flip}(\operatorname{Composite}(\text{layers}))$; (4) Exact Jordan dual `(8,4)/(4,8)` exterior floodfill; (5) Exact `1px`-thin shift theorem (`(H+v) ∩ H = ∅` blocks `>=2px` teleports of `>=2px`-thick holes); (6) Exact origin-tracking on rigid moves (`+1/-1` round-trips, horizontal/inward rigid parent moves); (7) Hard Invariant 1 (`socket_moved == True` catches `100%` of unpinned stationary remnants) & Hard Invariant 2 (detached `R*_F` components not contacting both `K_eff` and `D_F`); (8) Exact closed-cell $d_{\text{cell}}$ on non-empty masks + crash-free empty-mask guards; (9) Exact Frame-0 $M_{\text{up}, c} \equiv E_{\text{cov}, c}$ + `0px` composite diff + `0px` M3-A layered PNG composite diff + all-frame isolated-replay consistency. |
| **Uncalibrated Heuristics (Never Hard Errors; Calibrated in `M1.0`)** | `B1` hole forward/reciprocal coverage (`0.50`), resize bounds (`0.25x..max(+2,2x)`), post-merge absorption (`0.50`); `B2` partial-socket retention (`min_retain = 0.50`); `part-area-drift` default `area_tolerance` (`0.25`, `0.20` on claws). |
| **Explicitly Unresolved Problems** | (1) Stationary-socket connected distal stubs (`2A`, `2E-2`) within `area_tolerance`; (2) Non-rigid `1px`-shifted asymmetric hole merge (`ATTACK-B1-4`); (3) Automated detection of unpainted side cutouts exposed by moving occluders without false-positiving on concave body silhouettes (`B6`); (4) Cryptographic enforcement of human review before `anatomy lock` (unkeyed Policy B). |
| **Unverifiable on This Host (Mandatory Labels)** | (1) Live GIF motion appeal (*"Structural checks passed; motion quality requires human GIF inspection."*); (2) Visual artistic truth of hidden underpaint (*"Automated checks verify `M_up == E_cov` and isolated-replay consistency; visual accuracy requires human review of `layers preview` Panels 2 & 4."*); (3) Commercial Aseprite reopen & `import_aseprite.lua` (*"Experimental (`--aseprite-experimental`): verified via separate-session parser; not yet reopened in commercial Aseprite."* / *"Untested convenience script."*); (4) `anatomy.lock.json` (*"Verifies canonical SHA-256 integrity of static rig files only; does not prove human identity or approve patches."*); (5) Unity C# compilation & macOS/Linux local execution (*"Not compiled in Unity; verified locally on Windows Python 3.14."*). |
