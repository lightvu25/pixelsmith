# Plan: Semantic Anatomy, Render Layers, Underpainting, and Editable Asset Delivery (`anatomy-attachments` — Revision 5.2)

> **Phase 1 Planning Document — Revision 5.2 (Resolution of Phase 2 R5.1 Blocking Findings `B1`–`B7`)**
> - **Status**: **DRAFT — NOT YET APPROVED FOR PHASE 3 IMPLEMENTATION.** Revision 5.2 retains the existing 3-level architecture (`M1` Semantic Anatomy -> `M2` Render Layers & Underpainting -> `M3` Layered PNGs + `--aseprite-experimental`) and resolves all seven blocking findings (`B1`–`B7`) and applicable non-blocking suggestions (`NB1`–`NB6`) documented in [ASSESSMENT-anatomy-attachments-R5.1.md](file:///d:/pixelsmith/docs/plans/ASSESSMENT-anatomy-attachments-R5.1.md). All earlier plan, assessment, and verification documents remain intact and untouched.
> - **Repository State (verified)**: `D:/pixelsmith` (`d:\pixelsmith`), branch `main`, `HEAD 6d8ff80`, `git diff` empty, `git diff --cached` empty, `217 passed` (`tests/test_evals.py`: `7 passed`), `29` git-tracked legacy specs, Windows Python `3.14.2`.

---

## 1. Revision 5.2 Change Log & `B1`–`B7` Resolution Ledger

Every blocking fix below includes its defect, root cause, revised design, rejected candidate fixes (we did not blindly accept reviewer proposals), minimal counterexample, positive & negative tests, and remaining uncertainties.

### `B1` — Transform-Aware Socket & Remnant Detection (Fixes `CE-1`, `CE-2`, `CE-3`)
- **Defect**: On `flip x` frames, comparing `origin_F[c] == c` created fixed-point false positives on odd widths (`W=31`, `x*=15`) and `flip x + shift +1,0` on even widths (`W=32`, `x*=16`) (`CE-1`), missed stranded children after `flip x` + `move_part parent --self-only` (`R_F == ∅`, `CE-2`), and intersected flipped `J_0.anchor_box` with unflipped `M_B(u)` giving `K_B(J) == ∅` on asymmetric rigs like Tree Enemy (`CE-3`).
- **Root cause**: Comparing target frame $F$ coordinates directly against unaligned base frame $B$ coordinates without aligning $B$ into $F$'s canvas orientation and evaluating relative parent-child displacement from $B \to F$.
- **Revised design** (full definitions in Section 3.3 & Section 5.2):
  1. Define the **base-to-target canvas alignment map** $\Phi_{B \to F}$ from $s_{\text{step}} = s_{\text{canvas}}^{(F)} \cdot s_{\text{canvas}}^{(B)} \in \{+1, -1\}$: $\Phi_{B \to F}(x, y) = (x, y)$ with base part $u_B = u$ when $s_{\text{step}} = +1$, and $\Phi_{B \to F}(x, y) = (W - 1 - x, y)$ with base part $u_B = \mu(u)$ when $s_{\text{step}} = -1$.
  2. Align base masks and base joint anchor box into $F$'s canvas orientation: $\widetilde{M}_B(u) = \Phi_{B \to F}(M_B(u_B))$, $\widetilde{M}_B(p) = \Phi_{B \to F}(M_B(p_B))$, $\widetilde{T}_p^{(B)} = \Phi_{B \to F} \circ T_{p_B}^{(B)}$, and compute $\widetilde{K}_B(J) \subseteq \widetilde{M}_B(p) \cap \widetilde{T}_p^{(B)}(J_0.\text{anchor\_box})$ contacting $\widetilde{M}_B(u)$ (where $J_0 = \text{joint}(\sigma_u^{(F)}) \equiv \text{joint}(\sigma_{u_B}^{(B)})$).
  3. Define **per-pixel relative displacement** from aligned base $\widetilde{B}$ to $F$: $\Delta_{\text{rel}}[q] = q - \Phi_{B \to F}(\text{origin\_coord}_F[q])$ (for pixels with `origin_coord_F[q] != None`). A pixel is stationary relative to $\widetilde{B}$ **iff** $\Delta_{\text{rel}}[q] = (0, 0)$!
  4. Define the **relative rigid parent-child transform** $T_{p, \widetilde{B} \to F} = T_p^{(F)} \circ (\widetilde{T}_p^{(B)})^{-1}$ and $T_{u, \widetilde{B} \to F} = T_u^{(F)} \circ (\widetilde{T}_u^{(B)})^{-1}$: on pure `flip x`, $T_{p, \widetilde{B} \to F} = (+1,0,0)$ and $\Delta_{\text{rel}} = (0,0)$ identically on odd & even widths (`socket_moved = False`, `0` warnings); on `flip x + shift +1,0` (`W=32`), $\Delta_{\text{rel}}[(16, y)] = (16, y) - (15, y) = (+1, 0) \ne (0,0)$ (`R_F = ∅`, `0` warnings); on `flip x + move_part parent +8,0 --self-only`, parent has $\Delta_{\text{rel}} = (+8,0)$ (`socket_moved = True`) while stranded child has $\Delta_{\text{rel}} = (0,0)$ (`R_F = M_F` -> `WARN [left-behind]`).
- **Rejected fixes**: (a) Relying solely on `origin_F[c] == c` or a standalone per-pixel `origin_flipped` boolean (breaks on `flip x + shift +1,0` fixed column `x*=16` and misses `CE-2` when pixels flipped then parent moved); (b) Skipping remnant checks whenever `s_step == -1` (completely blinds validator on `CE-2` and `CE-2-partial`).
- **Minimal counterexamples**: `CE-1a` (`W=31` odd pure `flip x` including 1px centered unit), `CE-1b` (`W=32` `flip x + shift +1,0`), `CE-2` (`W=128` `flip x + move_part +8,0 --self-only`), `CE-2-partial` (`2px` remnant after `flip x + move_part`), `CE-3` (Tree Enemy asymmetric `j_right_shoulder` `anchor_box` on `flip x + trunk move`).
- **Acceptance tests**:
  - *Positive*: `test_m1_b1_r52_odd_even_clean_flip_flip_shift_and_net_flip_pass` (`CE-1a`, `CE-1a-1px`, `CE-1b`, `move(+2)->flip->move(+2)` -> `0` warnings).
  - *Negative*: `test_m1_b1_r52_post_flip_stranded_child_2px_remnant_and_asymmetric_anchor_fail` (`CE-2`, `CE-2-partial`, `CE-3` -> `WARN [left-behind]` / `WARN [partial-left-behind]`).
- **Remaining uncertainties**: Lateral full-redraw shifts across a wide uniform parent (`CE-10a`) where `band_unchanged == True`, and incremental erase-left/paint-right socket creep remain known non-rigid redraw limits (documented in Section 15).

### `B2` — Hole Matching Displacement Bound & Honest Theorem Scope (Fixes `CE-4`)
- **Defect**: R5.1 Section 15 claimed Tier 1 *"reject[s] every rigid `>= 2px` hole teleport"*, but $d_H^\infty = 1$ ran only in `Branch B` (`O_exact == 0`); rigid teleports `1x3 +(2,0)`, `1x4 +(3,0)`, `1x10 +(6,0)`, `3x3 +(2,0)`, and `4x4 +(2,2)` all retained `O_exact >= 1`, entered `Branch A`, and passed with `0` warnings (`CE-4`).
- **Root cause**: `Branch A` (`O_exact >= 1`) lacked any displacement cap, while Section 15 overstated a `Branch B`-only theorem as applying to the entire matcher.
- **Revised design** (full proof in Section 5.1):
  1. Add a universal **centroid displacement bound** to **BOTH `Branch A` and `Branch B`**:
     $$\|\bar{c}(H_j) - \bar{c}(\widehat{H}_{0,i})\|_\infty \le \text{hole\_max\_centroid\_shift}$$
     with frozen parameter domain **`0.0 < hole_max_centroid_shift < 2.0`** (provisional calibrated default **`1.75`**, frozen in `anatomy_params_frozen.json`).
  2. **Deterministic Algorithmic Theorem (Complete Matcher — Both Branches)**: Because for any finite non-empty set $H \subset \mathbb{Z}^2$ and any rigid integer translation $H_j = H + \Delta$ with $\|\Delta\|_\infty \ge 2$, $\bar{c}(H + \Delta) = \bar{c}(H) + \Delta \implies \|\bar{c}(H_j) - \bar{c}(H)\|_\infty = \|\Delta\|_\infty \ge 2.0 > \text{hole\_max\_centroid\_shift}$, **both Branch A and Branch B deterministically reject every rigid integer translation $\|\Delta\|_\infty \ge 2$ of any shape** (including all five `CE-4` cases: `1x3 +(2,0)`, `1x4 +(3,0)`, `1x10 +(6,0)`, `3x3 +(2,0)`, `4x4 +(2,2)`!).
  3. Preserve Branch B's $d_H^\infty = 1$ + thin-axis $v$ + $H_j \subseteq \operatorname{dilate}_8(\widehat{H}_{0,i}+v, 1)$ rule to also block non-rigid `O_exact == 0` collar wraps (such as `2x2` U-wrap) while passing `1x3` slit wobbles, diagonal lines, L-shapes, and genuine `(1,-1)` Z-wobbles.
  4. Clearly state that **non-rigid** deformations (`2x2 -> 4x2` growth, `4x2 -> 2x2` shrink, `3x3` L-bend, `3x3 -> 4x3` shift+grow, splits, merges) remain **Tier-3 empirically tested heuristics**, NOT mathematical guarantees.
- **Rejected fixes**: (a) Enforcing strict $d_H^\infty \le 1$ in `Branch A` (rejects legitimate `2x2 -> 4x2` asymmetric growth where the far edge moves `2px` while centroid shifts only `1.0px`); (b) Setting `hole_max_centroid_shift = 1.50` (failed our `3A` greedy-trap case whose valid `(0,0)` match has centroid shift `1.600`, whereas `1.75 < 2.0` passes `3A` and all `2px` growths/shrinks while still provably rejecting every integer `>= 2px` rigid teleport!).
- **Minimal counterexamples**: `CE-4a..e` (`1x3 +(2,0)`, `1x4 +(3,0)`, `1x10 +(6,0)`, `3x3 +(2,0)`, `4x4 +(2,2)`), Z-tetromino `+(2,0)`, `2x2` U-wrap.
- **Acceptance tests**:
  - *Positive*: `test_m1_b2_r52_growth_shrink_lbend_3a_3b_thin_slits_and_z_diag_wobble_pass`.
  - *Negative*: `test_m1_b2_r52_all_branch_a_and_branch_b_rigid_2px_teleports_splits_and_merges_fail`.
- **Remaining uncertainties**: Legitimate extreme asymmetric hole expansion shifting centroid by `> 1.75px` in one frame (exceeds cap; must use `cavities`), `1px` tip-bend / `2px` shrink in `Branch B`, C-hook wraps, and `3x3 + 1x3` shrinking merges (`NB2`) are calibrated on `anatomy_calibration/`.

### `B3` — Patch State Machine, Affine vs Restore Separation & `whole_unit` Pinning (Fixes `CE-5`)
- **Defect**: `move_segment` failed to update $T_u$ when `K(u) == 2` with 1 occupied + 1 empty reserve segment and lacked empty-segment / `(0,0)` no-op rules; `set`/`fill`/`at` onto empty omitted `rigid = False`; R5.1 L34 contradicted L238 on $T_u$ updates after `rigid = False`; M2 `shift` scope and `restore` (`rigid_S`, per-pixel edit tracking, M2 rules) were incomplete; `whole_unit` with non-null `anchor_region` pinned only `R_F ∩ R_anchor` while `move_part --with-children` skipped the entire unit, causing `C4` to fire false `partial-left-behind` (`CE-5`).
- **Root cause**: Conflating bulk-frame affine reference $T_u$ with strict pixel-restoration eligibility `rigid[u]`, omitting `recolored_mask` state, and misaligning `whole_unit` skip vs pin masks.
- **Revised design** (full definitions in Sections 4.1–4.2 & 5.3):
  1. **Strict `(0, 0)` & empty-source no-ops**: `shift 0,0`, `move ... by 0,0`, `move_part ... by 0,0` (or empty part), and `move_segment ... by 0,0` (or `0px` empty segment) are strict no-ops (zero mutation to `prov`, `origin`, $T_u$, `rigid`, or `VacatedLedger`).
  2. **`move_segment`**: When `|S_L == seg_id| > 0` and `seg_id` owns **100% of `part`'s currently occupied pixels across all layers**, left-compose `+(DX, DY)` onto $T_{\text{part}}$ and preserve `rigid[part]`; otherwise leave $T_{\text{part}}$ unchanged and set `rigid[part] = False`.
  3. **New pixel painting**: `set`/`fill`/`at` writing onto `P in {-1, -2}` with `own <A>`, erasing (`C == '.'`), `copy`, `replace B=.`, or `own B --reown` ALL set `rigid = False`.
  4. **Explicit separation of `T_u` (bulk reference) vs `rigid[u]` (restore eligibility) + per-pixel `recolored_mask`**:
     - `T_u` is ALWAYS updated by whole-part rigid ops (`shift`, `flip x`, `move_part`, whole-part `move`, 100%-occupied `move_segment`), even when `rigid[u] == False`.
     - Track per-pixel `recolored_mask[y, x]: bool` (initialized `False` at Frame 0, set `True` on in-place `set`/`fill`/`at`/`replace` color edits, carried along by `move`/`shift`/`move_part`/`flip x`).
     - **Consumer Contract Table when `rigid[u] == False`** (Section 4.1): `restore` is **FORBIDDEN** (`rigid_F[U] == True` AND `rigid_S[U] == True` AND `not recolored_between(S, F, p_src)` required, else `restore-stale`); `new-part-hole`, `joints.anchor_box`/`allowed_contact`, `overlaps`, `occlusions`, and `cavities` MAY use $T_u$ as an **approximate Tier-2 frame reference** (with `anchor_box` falling back to full $\widetilde{M}_B(p)$ + info diagnostic if $\widetilde{T}_p^{(B)}(\text{anchor\_box}) \cap \widetilde{M}_B(p) = \emptyset$ on chained non-rigid frames, resolving `NB1`).
  5. **M2 `shift` & `restore`**: `shift DX,DY` in M2 is **canvas-wide across all layers** (like `flip x`, ignoring `layer <L>`, preserving $\operatorname{Composite}(\operatorname{Shift}(L)) \equiv \operatorname{Shift}(\operatorname{Composite}(L))$). `restore` in M2 is **explicitly forbidden** (`PatchError("restore-in-multilayer-forbidden")`, since M2 uses underpaint layers instead of flat restoration).
  6. **`whole_unit` `pin_policy` (`CE-5`)**: When `mode == "whole_unit"` on active frame $F$ and `joint-gap` passes: if `anchor_region == null` OR $R_F(u) \cap R_{\text{anchor}} \ne \emptyset$, pin **100% of $R_F(u)$** ($P_{\text{pin},F}(u) = R_F(u)$); else $P_{\text{pin},F}(u) = \emptyset$. Aligns 1-to-1 with `move_part --with-children` skipping the whole unit via $J_0 = \text{joint}(\sigma_c)$.
- **Rejected fixes**: (a) Freezing $T_u$ permanently after `rigid = False` (lags every box behind `move_part` on squashed frames); (b) Making in-place recoloring set `rigid = False` globally (would needlessly break `restore` on untouched parts of `trunk` when an unrelated corner pixel was shaded — `recolored_mask[p_src]` tracks exact pixel staleness without over-invalidating); (c) Implementing M2 `restore` across layers (adds dead complexity when M2 already maintains complete underpaint layers).
- **Minimal counterexamples**: `CE-5` (`whole_unit` foot with sole `anchor_region` + `move_part --with-children`), `move_segment` on 1-occupied/1-reserve Tree Enemy arm, `set` onto empty space leaving `rigid=True`, `restore` from non-rigid `S` or recolored `p_src`.
- **Acceptance tests**:
  - *Positive*: `test_m1_m2_b3_r52_move_segment_tu_whole_unit_pin_m2_shift_and_clean_restore_pass`.
  - *Negative*: `test_m1_m2_b3_r52_empty_reserve_noop_recolored_restore_stale_and_m2_restore_forbidden_fail`.
- **Remaining uncertainties**: After severe non-rigid bending (`rigid == False`), $T_u$ is only an approximate bulk reference for `overlaps`/`cavities`/`allowed_contact` (documented as Tier-2 conditional).

### `B4` — Multi-Layer (`M1`-in-`M2`) Source Masks & Flip-Reserve Guard (Fixes `CE-6`)
- **Defect**: R5.1 never defined whether M1 validators running inside M2 read composited visible masks or per-layer union masks (with underpaint); `own <part>` allowed writing into an inactive `0px` flip-reserve segment (`layer front_arms; own left_forearm; set ...`, leaking a back limb onto `z=40` with `segment-seam-gap` skipped, `CE-6`); `mirror_segment` on `mirror_of: null` parts, `segments[contract.segment].layer != contract.layer`, and `layers[].visible == false` occluders were unguarded.
- **Root cause**: Missing M1-in-M2 mask specification table and missing active-parity / reserve-segment guard on `own <part>`.
- **Revised design** (full table in Section 4.4):
  1. **Explicit M1-in-M2 Mask Source Table**: `topology-change`, `new-part-hole`, `part-area-drift`, `B1`/`B2`/`B3`/`C4` attachment/socket checks, and `joint-gap`/`wrong-contact-zone` ALL evaluate on **per-part unoccluded union masks** $M^{\text{union}}_k(u) = \bigcup_L M_{L,k}(u)$ (including hidden underpaint, with cross-layer socket/joint contacts counting both $J_0$-edge adjacency AND stacked `(x, y)` overlap $M^{\text{union}}_k(u) \cap M^{\text{union}}_k(p)$). `forbidden-contact` and `wrong-parent` evaluate on **same-layer** masks $M_{L,k}(u)$ vs $M_{L,k}(v)$ (plus unexempted visible contacts excluding higher-`z` over lower-`z` pass-overs and active `overlaps`).
  2. **Inactive Flip-Reserve Guard + Explicit Intentional Depth-Change Policy**: Segments carry optional `"flip_reserve": bool` (default `false`; under `flip_x_policy: "in_place_same_layer"`, every segment holding `0px` at Frame 0 whose same-layer `mirror_segment` holds `> 0px` at Frame 0 is marked a flip-reserve active ONLY at $s_{\text{canvas}} = -1$, while its Frame-0 occupied counterpart is active at $s_{\text{canvas}} = +1$). By default, `own <part>` targeting an inactive flip-reserve segment raises `PatchError("inactive-flip-reserve-segment")` (`CE-6` blocked!). **Intentional depth-layer override policy**: an artist who intentionally moves/paints a limb onto the opposite depth plane on a specific frame must pass explicit **`own <part> --allow-reserve`** (and `move_part` / `move_segment` do not cross layers without explicit `layer` + `own --allow-reserve`), making depth-plane crossing auditable rather than accidental.
  3. **Load Guards**: Reject `mirror_segment != null` when `parts[seg.part].mirror_of == null` (`invalid-mirror-segment-for-unmirrored-part`), reject `segments[contract.segment].layer != contract.layer` (`underpaint-contract-layer-mismatch`), and reject `allowed_occluders` on a layer with `visible == false` at Frame 0 (`invisible-underpaint-occluder`).
- **Rejected fixes**: (a) Running M1 `topology-change`/`new-part-hole`/`part-area-drift` on the composited visible `PartGrid` (breaks whenever `front_arms` sweeps over `body`, creating fake torso splits, fake holes, and fake area jumps); (b) Permanently forbidding writing to reserve segments even intentionally (prevents valid attack poses where a back arm crosses in front of the torso).
- **Minimal counterexamples**: `CE-6` (`layer front_arms; own left_forearm; set 80,75 1` on unflipped `f1`), `front_arms` sweeping over `body` under composite-only M1 checks, `mirror_segment` between `mirror_of: null` parts.
- **Acceptance tests**:
  - *Positive*: `test_m2_b4_r52_occluder_sweep_over_body_and_explicit_allow_reserve_depth_change_pass`.
  - *Negative*: `test_m2_b4_r52_inactive_reserve_leak_unmirrored_mirror_seg_and_bad_contract_layer_fail`.
- **Remaining uncertainties**: If an artist uses `--allow-reserve` to intentionally split one part across two layers mid-animation, `topology-change` still validates on $M^{\text{union}}_k(u)$ while `segment-seam-gap` checks only Frame-0 simultaneously occupied seams (intentional mid-clip depth hops remain artist-verified via `layers preview` / GIF).

### `B5` — Consistent Mirrored Structural Metadata Policy (Fixes `CE-7`)
- **Defect**: R5.1 enforced symmetry only on `mirror_of` and `parts.parent`, omitting `is_attachment_unit`, `connectivity`, `topology`, `forbidden_contacts`, and joint existence — allowing a load-valid asymmetric mirror rig (`CE-7`) to crash (`joint(sigma_u) == None`), break Jordan duality (`c_fg = 4` vs `8`), and bypass `conflicting-overlap-and-separation` after `flip x`; `move_part` pin-skip lookup (`joint(sigma_c)` vs `joint(c)`) was unspecified.
- **Root cause**: Mixing load-time structural invariants with pose-dependent geometry without a principled partition.
- **Revised design** (full table in Section 3.4):
  - **Group A — Mandatory Load-Time Mirror Symmetry (`AnatomyError("asymmetric-mirror-contract")`)**: Structural fields whose asymmetry breaks runtime algorithms across `flip x`: `parts.parent` (`asymmetric-mirror-hierarchy`), `parts.is_attachment_unit`, `parts.connectivity`, `parts.topology`, `parts.forbidden_contacts` (under $\mu$, expanding `group:`), joint existence (`(u in joints) == (μ(u) in joints)`), `joints.connectivity`, and `joints.min_contact_edges`.
  - **Group B — Intentionally Asymmetric Fields (NOT Forced Identical; Resolved Deterministically via $\sigma_u$ & $T_u$)**: Pose/cosmetic fields that legitimately differ on 3/4 rigs: `joints.anchor_box`, `joints.allowed_contact`, `joints.pin_policy` (resolved via `J_0 = joint(σ_u)` in BOTH `B3` validation AND `move_part --with-children` pin-skipping!), `parts.area_tolerance` (resolved via `parts[σ_u].area_tolerance` matching `|M_0(σ_u)|`), `overlaps`, `occlusions`, and `cavities`.
  - **Post-Flip Runtime Conflict Check**: Evaluate `conflicting-overlap-and-separation` on **resolved frame-$F$ bindings** (after resolving Frame-0 `overlaps` via $\sigma$ against frame-$F$ `separations`), catching `CE-7`'s post-flip bypass even for intentionally asymmetric Frame-0 overlaps!
- **Rejected fixes**: (a) Forcing `area_tolerance`, `anchor_box`, `allowed_contact`, `pin_policy`, and `overlaps` to be identical across `mirror_of` pairs (breaks real 3/4 asymmetric sprites like Tree Enemy where only the viewer-left claws overlap the trunk and the shoulders sit at different heights); (b) Leaving `is_attachment_unit`, `connectivity`, `topology`, and joint existence unchecked at load (allows `CE-7` crashes and broken Jordan duality).
- **Minimal counterexamples**: `CE-7` (`arm_r` has `j_arm_r` + `conn=4` + `overlaps(f1)`; `arm_l` has no joint + `conn=8` + `separations(f1, min_gap=2)`).
- **Acceptance tests**:
  - *Positive*: `test_m1_b5_r52_asymmetric_area_tol_pin_policy_and_move_part_skip_after_flip_pass`.
  - *Negative*: `test_m1_b5_r52_ce7_asymmetric_structural_fields_and_post_flip_overlap_sep_conflict_fail`.
- **Remaining uncertainties**: None on structural lookup; authoring `separations.child` in frame-$F$ post-flip IDs requires author awareness when authoring flipped frames.

### `B6` — Trusted-Root Path Containment, Symlink Validation & `manifest.json` Alignment (Fixes `CE-8`)
- **Defect**: Section 6.1 allowed `../../../outside_secret.txt` (`CE-8`) and symlink escape outside the project root; Section 6.5 `manifest.json` specified `pivot: [float, float]` and `direction: "reverse"`, contradicting [anim.py](file:///d:/pixelsmith/src/pixelsmith/anim.py#L80) (`pivot: "bottom" | "center"`, `direction: "forward" | "pingpong"`); duplicate array IDs, self-references, `bool`-as-`int`, rect bounds, and `62`-char legend capacity were unspecified.
- **Root cause**: Checking only syntactic string prefixes instead of lexical `..` limits + realpath containment, and drafting `manifest.json` without matching `AnimSpec` fields directly.
- **Revised design** (full contracts in Section 6):
  1. **Per-Artifact Trusted-Root Containment**:
     - `anatomy.json`, `layers.json`, `manifest.json`, `anatomy.lock.json`, `freeze_manifest.json`: `trusted_root = artifact_path.parent.resolve()`. **Zero `..` segments allowed** (`invalid-relative-path`) AND `resolved.is_relative_to(trusted_root)` MUST be `True` (blocks both `..` and symlinks escaping `trusted_root` -> `path-escapes-trusted-root`).
     - `spec.json`: allows at most `2` leading `..` segments on `master` (supporting `anims/<clip>/spec.json -> ../../master.pgrid`); `sprite_root = master_path.parent.resolve()` (rejecting symlinks escaping `master`'s lexical parent or detected workspace root); every other path in `spec.json` (`anatomy`, `layers`, `frames[].{grid,patch,parts}`) MUST satisfy `resolved.is_relative_to(sprite_root)` (`path-escapes-trusted-root`).
  2. **Lossless `manifest.json` Alignment with `anim.py`**: Match `AnimSpec` verbatim with `"pivot": "bottom" | "center"` and `"direction": "forward" | "pingpong"` (removing unsupported `"reverse"`), plus optional explicit `"pivot_norm_unity": [0.5, 0.0] | [0.5, 0.5]` (lossless Unity Y-up conversion: `"bottom" -> [0.5, 0.0]`, `"center" -> [0.5, 0.5]`).
  3. **Strict Schema Hygiene**: Unique IDs on `overlaps[]`, `separations[]`, `occlusions[]`, `cavities[]`, and `(layer, segment)` in `underpaint_contracts[]` (`duplicate-rule-id`); no self-references (`invalid-self-reference`); reject `isinstance(v, bool)` on numeric fields (`invalid-field-type`); Frame-0 `[x,y,w,h]` within `[0..W, 0..H]` (`rect-out-of-bounds`); non-empty `frames` lists (`empty-frame-list`); `MAX_PARTS = MAX_SEGMENTS = 62` (`legend-capacity-exceeded`); single optional trailing EOF `\n` in Section 6.7 text grids.
- **Rejected fixes**: (a) Banning `..` globally on `spec.json` (breaks `examples/tree_enemy/anims/idle/spec.json`'s `"../../master.pgrid"`); (b) Emitting unlabeled float `pivot` in `manifest.json` without `anim.py`'s canonical string enum (breaks Unity/JSON round-trip ambiguity).
- **Minimal counterexamples**: `CE-8` (`../../../outside_secret.txt` passing R5.1), symlink pointing outside sprite root, `direction: "reverse"` rejected by `anim.py:load_spec()`, `{"min_contact_edges": true}` accepted by Python `isinstance(True, int)`.
- **Acceptance tests**:
  - *Positive*: `test_m1_m2_m3_b6_r52_spec_two_hop_master_and_manifest_animspec_roundtrip_pass`.
  - *Negative*: `test_m1_m2_b6_r52_dotdot_escape_symlink_escape_dup_id_self_ref_and_bool_int_fail`.
- **Remaining uncertainties**: Unprivileged Windows environments may skip OS symlink-creation tests via `pytest.skip` if `os.symlink` raises `OSError`, so path containment tests MUST also mock `Path.resolve()` to verify `path-escapes-trusted-root` deterministically on Windows CI.

### `B7` — Complete Frozen Schema, Runtime Parity & Non-Ignorable `--require-lock` (Fixes `CE-9`)
- **Defect**: Closed `anatomy_params_frozen.json` omitted `hole_thin_shift_overlap` and `hole_resize_abs_pad`; `tests/test_evals.py` did not check runtime-constant parity, held-out `spec.json` overrides, or 100%-file `freeze_manifest.json` coverage; single `M1` commit lacked git-history freeze proof; `lock-invalidated` as a regular `WARN` was stripped by `--ignore lock-invalidated` via [cli.py](file:///d:/pixelsmith/src/pixelsmith/cli.py#L72-L76) (`CE-9`).
- **Root cause**: Incomplete parameter inventory in the closed freeze schema and routing `--require-lock` through the ignorable warning pipeline.
- **Revised design** (Sections 6.8, 7, 10):
  1. **Complete `anatomy_params_frozen.json`** (all **10** Tier-3 runtime constants): `min_socket_retain`, `hole_fwd_cov`, `hole_recip_cov`, `hole_thin_shift_overlap`, `hole_resize_min`, `hole_resize_max`, `hole_resize_abs_pad`, `hole_max_centroid_shift` (constrained `< 2.0`), `hole_merge_absorb`, `default_area_tolerance`, plus `calibration_log_sha256`.
  2. **Strict `tests/test_evals.py` Gates**: Assert (a) 100% file coverage in `anatomy_held_out/freeze_manifest.json` (every file in `anatomy_held_out/` except `freeze_manifest.json` itself, including `expected.json`, rejecting any extra unhashed file), (b) exact equality between every runtime default constant exported by `pixelsmith.anatomy` and `anatomy_params_frozen.json`, and (c) zero `checks.*` anatomy threshold overrides or `--ignore` flags in `anatomy_held_out/` evaluation.
  3. **Non-Ignorable `--require-lock` (`LockError`)**: When `--require-lock` is active, any missing, wrong-mode, or mismatched `anatomy.lock.json` raises a **hard `LockError` (`SpecError` subclass, code `lock-invalidated`, exit code `2`)** BEFORE `_drop_ignored()` runs; `--ignore lock-invalidated` has zero effect under `--require-lock` (`CE-9` closed!).
  4. **Direct-`main` Auditable Freeze Commits**: Preserve the direct-on-`main` workflow (zero branches/worktrees) while landing `M1` as 3 sequential auditable commits on `main` (`M1a`: freeze `anatomy_held_out/` + `freeze_manifest.json` + `tests/test_evals.py` before validator code -> `M1b`: `M1.1`–`M1.3b` + `anatomy_calibration/` + `anatomy_params_frozen.json` + parity tests -> `M1c`: one-shot `M1.4` eval report + `claw_reach` prototype + human GIF pause), preserving cryptographic commit-order proof directly on `main`.
- **Rejected fixes**: (a) Switching Phase 3 off `main` to feature branches without human reversal of the direct-`main` mandate; (b) Allowing `--ignore lock-invalidated` as a "convenience escape hatch" (defeats `--require-lock` CI enforcement).
- **Minimal counterexamples**: `CE-9` (`_drop_ignored` stripping `lock-invalidated`), drifting a runtime constant in `anatomy.py` from `anatomy_params_frozen.json`, adding an unhashed clip to `anatomy_held_out/`.
- **Acceptance tests**:
  - *Positive*: `test_m1_b7_r52_frozen_params_parity_full_manifest_coverage_and_valid_lock_pass`.
  - *Negative*: `test_m1_b7_r52_require_lock_ignores_ignore_flag_and_evals_catch_drift_or_override_fail`.
- **Remaining uncertainties**: Operational discipline is still required so the implementer does not inspect `anatomy_held_out/` clips manually before `M1c`.

---

## 2. Updated Architecture Overview

### 2.1 Verified `v0.2.0` Failure Baseline
`pixelsmith` (`v0.2.0`) stores sprite frames as flat indexed `Grid`s (`(H, W)` `int16`, `-1` transparent) checked only by whole-sprite heuristics (`animlint.py`). Because palette indices are shared across anatomy (on `examples/tree_enemy/master.pgrid`: indices `0, 1, 2` span canopy, trunk, claws, and roots, and index `3` spans lower canopy, trunk, claws, and roots) and global 8-connectivity stays `1` whenever any limb touches the trunk, `v0.2.0` emits `findings = []` on `E3` (25px severed forearm), `S1` (stranded inner claw), `S2` (wrong-parent claw), `S3` (1-frame wrist sever), and `S4` (punched `4x2` trunk hole), while rectangular `move` tears foliage tips (`E5`, `new-orphans` `24` vs `10`).

### 2.2 Three Retained Levels, Four Separated Concepts & Operating Modes
Lower levels never depend on higher levels; legacy specs without `"anatomy"` stay on the untouched `v0.2.0` codepath.

```mermaid
flowchart TD
    subgraph L1["LEVEL 1 — Semantic Anatomy (M1)"]
        A1["anatomy.json (pixelsmith-anatomy/1)<br/>Groups, Parts, Joints, Separations, Overlaps, Occlusions, Cavities"]
        A2["master.parts (pixelsmith-parts v1)<br/>Visible-only (H, W) int16 PartGrid"]
        A3["Affine State (T_u, sigma_u) + Base Alignment Phi_{B->F}<br/>OriginGrid + RecoloredMask + Frozen Tier-3 Heuristics"]
        A1 --> A3
        A2 --> A3
    end

    subgraph L2["LEVEL 2 — Render Layers & Underpainting (M2)"]
        B1["layers.json (pixelsmith-layers/1, unique z, opacity=255)<br/>flip_x_policy + Layers + N->1 Segments + flip_reserve"]
        B2["master.segments (if K>1) + underpaint/<layer>.{pgrid,segments}<br/>+ expected_coverage_mask (pixelsmith-mask v1, '1'/'.')"]
        B3["Per-Layer Stack: (C_L, P_L, S_L, Prov_L, Origin_L)<br/>M1-in-M2 Union Masks + 5-Panel Manual Preview + Isolated Replay"]
        B1 --> B3
        B2 --> B3
    end

    subgraph L3["LEVEL 3 — Editable Asset Delivery (M3)"]
        C1["Flattened Outputs (Preserved)<br/>NAME.png, NAME.json, NAME.gif, contact, diff"]
        C2["M3-A: Layered PNGs + manifest.json<br/>pixelsmith-layer-manifest/1 (AnimSpec-Aligned)"]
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
| **1. Anatomical Group** | L1 | `anatomy.json` `groups.<gid>.members` (`"group"` forbidden on `parts`) | Logical assembly (`right_arm`, `roots`); owns no pixels; part in `<= 1` group; may span multiple layers/segments. |
| **2. Anatomical Part** | L1 | `anatomy.json` `parts.<pid>` + `.parts` legend | Semantic ownership (`PartGrid`), hierarchy (`parent`), topology, holes, area conservation, Attachment Units (`is_attachment_unit: true`). Never inferred from palette colors. |
| **3. Anatomical Joint** | L1 | `anatomy.json` `joints.<jid>` (`child` only; `"parent"` forbidden) | Contact contract between `child` and `parts[child].parent`. `<= 1` parent joint per child. **Render-segment splits NEVER imply an anatomical joint.** |
| **4. Render Segment** | L2 | `layers.json` `segments.<sid>` + `.segments` grid | Depth-routing unit mapping one `part_id` to one `layer_id`. `N -> 1 layer`, `1 part -> 1..K segments`, `<= 1` segment per `(part, layer)`, $\pi(S_{L,k}) \equiv P_{L,k}$. |

- **Operating Modes**: (1) Legacy Mode (`anatomy` & `layers` absent -> untouched `v0.2.0`, `0` allocation); (2) M1 Flat Anatomy Mode (`anatomy` only); (3) M2/M3 Multi-Layer Mode (`anatomy` + `layers`); (4) Invalid (`layers` without `anatomy` -> `SpecError("layers-requires-anatomy")`).

---

## 3. Semantic Anatomy, Affine Algebra & Mirrored Metadata (`B1`, `B5`)

### 3.1 Single-Source Hierarchy & Strict `PartGrid` Role
- Group membership lives ONLY in `groups.<gid>.members`; parent links live ONLY in `parts.<pid>.parent` (`duplicate-relationship-field`). Non-root parts need either a parent joint or full-coverage `separations` (`missing-joint-or-separation`); roots cannot have a parent joint (`root-part-cannot-have-parent-joint`).
- `PartGrid` stores **only** visible `int16` `part_id` (`-1 = NONE`, `-2 = UNKNOWN`), never hidden colors. Frame 0 enforces `(master >= 0) == (parts >= 0)` with zero `UNKNOWN` (`frame0-ownership-mismatch`).

### 3.2 `handedness` & Structural Mirror Symmetry (`B5`)
- `handedness`: `"character" | "viewer" | "none"` (`invalid-handedness`).
- For every mirrored pair $(u, v = \text{parts}[u].\text{mirror\_of})$ (`u != v`, symmetric `parts[v].mirror_of == u`, `asymmetric-mirror-of`):
  - **Group A (Load-Time Structural Symmetry — Mandatory)**: `parts[v].parent == μ(parts[u].parent)` (`asymmetric-mirror-hierarchy`), AND `is_attachment_unit`, `connectivity`, `topology`, `forbidden_contacts` (under $\mu$, expanding `group:`), joint existence (`(u in joints) == (v in joints)`), `joints.connectivity`, and `joints.min_contact_edges` MUST match (`asymmetric-mirror-contract`).
  - **Group B (Intentionally Asymmetric — Resolved via $\sigma_u$ & $T_u$)**: `joints.anchor_box`, `joints.allowed_contact`, `joints.pin_policy`, `parts.area_tolerance`, `overlaps`, `occlusions`, and `cavities` are NOT forced identical and resolve through Frame-0 source part $\sigma_u$.

### 3.3 Discrete Affine State $(T_u, \sigma_u)$ & Base-to-Target Alignment $\Phi_{B \to F}$ (`B1`, `C1`)
Each part $u$ carries $(T_u, \sigma_u, \text{rigid}_u)$ initialized at Frame 0 to $T_u^{(0)} = (+1, 0, 0)$, $\sigma_u^{(0)} = u$, $\text{rigid}_u^{(0)} = \text{True}$, plus canvas parity $s_{\text{canvas}} \in \{+1, -1\}$ (`+1` at Frame 0).
- **Point & Rect Maps**: $T_u(x, y) = (s_x x + t_x,\; y + t_y)$; for Frame-0 box $[x, y, w, h]$, $T_u(R) = [x + t_x, y + t_y, w, h]$ if $s_x = +1$, else $[t_x - (x + w - 1), y + t_y, w, h]$. Inverse: $T_u^{-1} = (s_x, -s_x t_x, -t_y)$.
- **Composition**:
  - Whole-part translation `+(dx, dy)`: $T_u \leftarrow (s_x,\; t_x + dx,\; t_y + dy)$.
  - `flip x` (width $W$): simultaneously for every part $u$, $T_u^{\text{new}} = (-s_x^{\text{old}}(\mu(u)),\; W - 1 - t_x^{\text{old}}(\mu(u)),\; t_y^{\text{old}}(\mu(u)))$, $\sigma_u^{\text{new}} = \sigma_{\mu(u)}^{\text{old}}$, $\text{rigid}_u^{\text{new}} = \text{rigid}_{\mu(u)}^{\text{old}}$, and $s_{\text{canvas}} \leftarrow -s_{\text{canvas}}$.
- **Base-to-Target Canvas Alignment $\Phi_{B \to F}$ (`B1`)**: Let $s_{\text{step}} = s_{\text{canvas}}^{(F)} \cdot s_{\text{canvas}}^{(B)}$.
  - If $s_{\text{step}} = +1$: $\Phi_{B \to F}(x, y) = (x, y)$, base part $u_B = u$, base parent $p_B = p$.
  - If $s_{\text{step}} = -1$: $\Phi_{B \to F}(x, y) = (W - 1 - x,\; y)$, base part $u_B = \mu(u)$, base parent $p_B = \mu(p)$.
  - Aligned base transform $\widetilde{T}_p^{(B)} = \Phi_{B \to F} \circ T_{p_B}^{(B)}$; relative parent transform $T_{p, \widetilde{B} \to F} = T_p^{(F)} \circ (\widetilde{T}_p^{(B)})^{-1}$; aligned per-pixel displacement $\Delta_{\text{rel}}[q] = q - \Phi_{B \to F}(\text{origin\_coord}_F[q])$.

### 3.4 Complete `flip x` Metadata Mapping Table (`B5`, `C5`)

| Field / Entity | Policy Category | Exact Runtime Behavior Under `flip x` |
|---|---|---|
| `parts.parent`, `is_attachment_unit`, `connectivity`, `topology`, `forbidden_contacts` | **Group A (Load-Symmetric)** | Preserved & structurally symmetric under $\mu$; evaluated on post-flip `PartGrid` IDs (`group:` expanded). |
| `joints` existence, `connectivity`, `min_contact_edges` | **Group A (Load-Symmetric)** | Identical across `joint(u)` and `joint(μ(u))`; eliminates `None`-joint crashes (`CE-7`). |
| `parts.area_tolerance` | **Group B (Source-Part $\sigma_u$)** | Looked up from `parts[σ_u].area_tolerance`, matching Frame-0 reference area `|M_0(σ_u)|`. |
| `joints.anchor_box`, `allowed_contact` | **Group B (Source-Part $\sigma_u$ + $T_{\text{parent}}$)** | Looked up from $J_0 = \text{joint}(\sigma_u)$ and transformed by $\widetilde{T}_p^{(B)}$ (base socket) or $T_p^{(F)}$ (contact zone). |
| `joints.pin_policy` (`mode`, `frames`, `anchor_region`) | **Group B (Source-Part $\sigma_u$ + $s_{\text{canvas}}$)** | Resolved via $J_0 = \text{joint}(\sigma_u)$ in **both** `B3` validation and `move_part --with-children` pin-skipping; `anchor_region` mirrors $[W-(x+w), y, w, h]$ iff $s_{\text{canvas}} = -1$. |
| `groups` & `group:<gid>` | **Preserved / Expanded before $\sigma_u$** | Expanded to member part IDs before matching against Frame-0 source IDs $\sigma_u$ in `overlaps`/`occlusions`. |
| `overlaps`, `occlusions`, `cavities` | **Group B (Source-Part $\sigma$ + $T_{\text{anchor}}$)** | Matched against Frame-0 source IDs $(\sigma_{\text{occ}}, \sigma_{\text{beh}})$ / $\sigma_u$; `region` transformed via $T_{\text{behind}}$ / $T_{\text{occluded\_by}}$ / $T_u$. |
| `separations.child` | **Frame-$F$ Post-Flip ID** | Authored directly in frame-$F$ semantic IDs; runtime conflict check against resolved frame-$F$ `overlaps` catches `CE-7` conflicts. |
| `underpaint_contracts.{allowed_occluders, candidate_regions}` | **Frame-0 Only (Preserved)** | Validated strictly at Frame 0 before patches run; never transformed at runtime. |
| `segments` & `mirror_segment` | **In-Place Same-Layer Swap or Rejected** | Under `in_place_same_layer`, swaps `segment_id` in place on the same layer (`0` cross-layer transfer); under `forbidden`, `flip x` raises `flip-x-forbidden-by-layers`. |

---

## 4. Flat Mode, Multi-Layer Mode & Patch State Machine (`B3`, `B4`)

### 4.1 Per-Frame State, `T_u` vs `rigid[u]` Separation & Consumer Contract
At the start of patching frame $F$ from base frame $B$:
- `prov[y, x]`: `BASE_STATIONARY` where $C_B \ge 0$, else `EMPTY`.
- `origin_coord[y, x]`: `(x, y)` where $C_B \ge 0$, else `None`.
- `recolored_mask[y, x]`: `bool` copied from $B$ (`False` at Frame 0; set `True` on in-place color edits, carried along by `move`/`shift`/`move_part`/`move_segment`/`flip x`).
- `(T_u, σ_u, rigid_u)` and $s_{\text{canvas}}$ copied from $B$.
- **Explicit Consumer Contract When `rigid[u] == False`**:
  - **`restore <U> from <S>`**: **NEVER** uses $T_u$ when `rigid_F[U] == False` or `rigid_S[U] == False` (`PatchError("restore-stale")`).
  - **`new-part-hole`, `joints.{anchor_box, allowed_contact}`, `overlaps`, `occlusions`, `cavities`**: MAY use $T_u$ as a **Tier-2 approximate bulk reference** (always updated by whole-part rigid ops even after `rigid[u] == False`). On chained non-rigid base frames $B$ where `rigid_B[p] == False`, if $\widetilde{T}_p^{(B)}(J_0.\text{anchor\_box}) \cap \widetilde{M}_B(p) = \emptyset$, fall back to full $\widetilde{M}_B(p)$ contact with an `info` note (`NB1`).

### 4.2 Exhaustive Patch Operation Table (M1 & M2, `B3`)
> Canonical `--reown` and `--allow-reserve` flags are valid **solely** on `own <part> [--reown] [--allow-reserve]` (`invalid-patch-syntax` elsewhere).

| Command / Directive | `ColorGrid` | `PartGrid`, `SegmentGrid`, `prov`, `origin_coord`, `recolored_mask`, `(T_u, σ_u, rigid)` | Errors & Warnings |
|---|---|---|---|
| `layer <L>` / `layer -` | No change | *(M2 only)* Sets/clears active layer `<L>` for `at`/`set`/`fill`/`move`/`copy`/`replace`. | M1 -> `layer-directive-in-flat-mode`; unknown -> `unknown-layer-in-patch`. |
| `own <part> [--reown] [--allow-reserve]` / `own -` | No change | Sets/clears active `<part>` ownership and opt-in flags. Ignored by `move`, `move_part`, `move_segment`, `shift`, `flip x`. | Unknown `<part>` -> `unknown-part-in-patch`; M2 `<part>` absent on `<L>` -> `part-not-on-layer`; inactive flip-reserve without `--allow-reserve` -> `inactive-flip-reserve-segment`. |
| `set X,Y .` / `fill X,Y,W,H .` | `C = -1` | `P = -1, S = -1, prov = EMPTY, origin = None, recolored = False`; sets **`rigid = False`** on affected part(s). | M2 unscoped -> `unscoped-coord-op-in-multilayer`. |
| `set X,Y C` / `fill X,Y,W,H C` (`C != '.'`) | `C = color` | On `P in {-1, -2}`: uses `own <A>` (`P = A, S = seg(A,L), prov = NEWLY_PAINTED, origin = None`, sets **`rigid[A] = False`**), else `P = -2`. On `P == A >= 0`: with `own -`/`own A`, **preserves `(P, S, prov, origin, T_A, rigid_A)`** and sets **`recolored[y,x] = True`**; with `own B` (`B != A`), requires `--reown` (`P = B, prov = NEWLY_PAINTED, origin = None`, sets **`rigid[A] = rigid[B] = False`**). | `P == -2` -> `WARN [unowned-pixels]`; missing `--reown` -> `ownership-reassignment-conflict`. |
| `at X,Y` + rows | `.` no-op, `~` keep, `C` write | `.` and `~` preserve all state; `C` follows `set`/`fill` rules identically. | Same as `set`/`fill`. |
| `replace A B` | `C[C==A] = B` | `B != '.'`: preserves `(P, S, prov, origin, T, rigid)`, sets `recolored = True` where `C == A`. `B == '.'`: clears `(P, S)` to `-1`, `prov = EMPTY, origin = None`, sets **`rigid = False`**. | `A == '.'` -> `PatchError`; M2 unscoped -> `unscoped-coord-op-in-multilayer`. |
| `shift DX,DY` | Shifts opaque by `(DX,DY)` | **`(0,0)` is strict no-op**. Else *(canvas-wide across ALL layers in M2, ignoring `layer <L>`)* shifts `(P, S, origin, recolored)` identically, sets `prov = DISPLACED`, left-composes `+(DX,DY)` onto $T_u$ for every shifted part. | Off-canvas -> `PatchError`; inline `as` -> `invalid-patch-syntax`. |
| `flip x` | `C[:, ::-1]` | Mirrors `(P, S, origin, recolored)` in place per layer (**zero cross-layer transfer**), swaps `mirror_of` / same-layer `mirror_segment`, sets `prov = DISPLACED`, left-composes $\text{Flip}_W$ onto $(T_u, \sigma_u, \text{rigid}_u)$ and negates $s_{\text{canvas}}$. | M2 `flip_x_policy == "forbidden"` -> `flip-x-forbidden-by-layers`. |
| `move X,Y,W,H by DX,DY [--over]` | Clears `R_src`, pastes `C_buf >= 0` | **`(0,0)` is strict no-op**. Clears `R_src` (`P=-1, prov=EMPTY, origin=None`, logs `VacatedLedger`), carries `(P_buf, S_buf, origin_buf, recolored_buf)` (`prov = DISPLACED`). Whole-part selection left-composes `+(DX,DY)` onto $T_u$; partial selection sets **`rigid = False`** (`WARN [split-part-move]` if attachment unit). | `move-collision`; M2 unscoped -> `unscoped-coord-op-in-multilayer`. |
| `copy X,Y,W,H to X2,Y2 [as <T>] [--over]` | Pastes `C_buf >= 0` | 5-case contract (single non-attachment keeps ID; multi-part/`UNKNOWN` needs `as`/`own`; occupied dest needs `--over`; forbids duplicating existing `is_attachment_unit: true`); sets `prov = NEWLY_PAINTED, origin = None`, **`rigid = False`**. | `duplicate-attachment-copy`, `ambiguous-multipart-copy`, `copy-collision`, `unknown-part-in-patch`. |
| `move_part <id> by DX,DY (--with-children \| --self-only) [--over \| --under]` | Lifts mask `M`, writes at `M+(DX,DY)` | **`(0,0)` or `0px` part is strict no-op**. Simultaneous lift (recursive descendants on `--with-children`, resolving child `pin_policy` via $J_0 = \text{joint}(\sigma_c)$: skips `whole_unit`-pinned children and keeps `tip_contact` roots unlifted unless targeted directly); carries `(P, S, origin, recolored)` (`prov = DISPLACED`), logs `VacatedLedger`, left-composes `+(DX,DY)` onto $T_u$. | `invalid-patch-syntax`, `unknown-part-in-patch`, `move-part-collision`. |
| `move_segment <seg_id> by DX,DY [--over \| --under]` | *(M2 only)* Lifts `S_L == seg_id` | **`(0,0)` or `0px` segment is strict no-op**. Moves `(C_L, P_L, S_L, origin_L, recolored_L)` on `L` (`prov = DISPLACED`). If `seg_id` holds **100% of `part`'s occupied pixels across all layers**, left-composes `+(DX,DY)` onto $T_{\text{part}}$ and preserves `rigid[part]`; else leaves $T_{\text{part}}$ unchanged and sets **`rigid[part] = False`**. | `move-segment-in-flat-mode`, `unknown-segment-in-patch`, `move-segment-collision`. |
| `restore <U> from <S> [in X,Y,W,H]` & `expose X,Y,W,H` | *(M1 Flat Mode ONLY)* `restore` fills `-1` vacated cells from `C_S[p_src]` | Computes $p_{\text{src}} = (T_U^{(S)} \circ (T_U^{(F)})^{-1})(p)$; requires **`rigid_F[U] == True` AND `rigid_S[U] == True`**, $s_x^{(F)} == s_x^{(S)}$, $\sigma_U^{(F)} == \sigma_U^{(S)}$, and `not recolored_between(S, F, p_src)` (`restore-stale`); requires `P_S[p_src] == U` (`restore-source-not-owner`). Sets `P = U, prov = DISPLACED, origin = None`. `expose` marks `VALID_TRANSPARENT`. | In M2 -> **`restore-in-multilayer-forbidden`**; `restore-source-not-owner`, `restore-stale`, `unknown-part-in-patch`. |

### 4.3 Flat Mode 4-State `VacatedLedger`
Classifies every vacated pixel $p$ via $E(p)$ (`history_under[p]` + active $T_{\text{behind}}$-transformed `overlaps`): `OCCUPIED` ($C_F[p] \ge 0$), `VALID_TRANSPARENT` ($E(p) = \emptyset$ or `expose`), `NEEDS_RESTORATION` ($|E(p)| = 1 \implies$ `WARN [unrestored-vacated]`), or `STALE_OR_AMBIGUOUS` ($|E(p)| > 1 \implies$ `WARN [restore-ambiguous]`).

### 4.4 Multi-Layer (`M2`) Source Masks, Flip-Reserve Policy & Invariants (`B4`)

| M1 Validator Running in M2 | Mask Source Used | Underpaint & Depth Handling |
|---|---|---|
| `topology-change`, `new-part-hole`, `part-area-drift` | **Per-part unoccluded union** $M^{\text{union}}_k(u) = \bigcup_L M_{L,k}(u)$ | Hidden underpaint completes occluded `body` so moving `front_arms` never causes fake splits, holes, or area jumps. |
| Attachment & socket (`B1`/`B2`/`B3`/`C4`) | $M^{\text{union}}_k(u)$ & $M^{\text{union}}_k(p)$ (base aligned via $\Phi_{B \to F}$) | Socket contacts include both $J_0$-edge adjacency AND stacked cross-layer overlap $M^{\text{union}}_k(u) \cap M^{\text{union}}_k(p)$. |
| `joint-gap` / `wrong-contact-zone` | $M^{\text{union}}_k(u)$ vs $M^{\text{union}}_k(p)$ inside $T_p^{(F)}(J_0.\text{allowed\_contact})$ | Counts both $J_0$-edge adjacency AND stacked cross-layer `(x, y)` overlap with underpaint. |
| `forbidden-contact` & `wrong-parent` | **Same-layer** $M_{L,k}(u)$ vs $M_{L,k}(v)$ (+ unexempted visible contact excluding higher-`z` pass-overs & active `overlaps`) | Higher-`z` `front_arms` passing over lower-`z` `body` underpaint is depth-separated (not a forbidden contact); same-layer contact stays enforced. |

- **Flip-reserve guard**: Under `flip_x_policy: "in_place_same_layer"`, any segment with `"flip_reserve": true` (or `0px` at Frame 0 paired with a `> 0px` same-layer `mirror_segment`) is active ONLY at $s_{\text{canvas}} = -1$ (its counterpart at $s_{\text{canvas}} = +1$). Writing to an inactive reserve requires explicit `own <part> --allow-reserve`, else `PatchError("inactive-flip-reserve-segment")`.
- **Load & runtime invariants**: Unique `z`, `opacity == 255`, `segments_grid` mandatory when $K(u) > 1$, $\pi(S_{L,k}) \equiv P_{L,k}$, `mirror_segment == null` when `mirror_of == null` (`invalid-mirror-segment-for-unmirrored-part`), `segments[contract.segment].layer == contract.layer` (`underpaint-contract-layer-mismatch`), `allowed_occluders` must lie on `visible == true` higher-`z` layers (`invisible-underpaint-occluder`), `segment-seam-gap` checks only Frame-0 simultaneously occupied segment pairs, and `--hide-layer` verifies all-frame isolated replay $C_{L,k} \equiv C^{\text{iso}}_{L,k}$ (`hidden-layer-body-mismatch`).

---

## 5. Animation and Geometry Validation

Every check is explicitly classified under the **4-Tier Epistemic Taxonomy**: **[TIER 1 — DETERMINISTIC ALGORITHMIC]**, **[TIER 2 — CONDITIONAL STRUCTURAL INVARIANT]**, **[TIER 3 — EMPIRICALLY TESTED HEURISTIC]**, or **[TIER 4 — HUMAN VISUAL JUDGMENT]**.

### 5.1 `B2` + `C3` — Hole Matching with Universal Centroid Displacement Bound
1. **Jordan Dual Extraction [TIER 1]**: Exterior floodfill on 1px-padded `~M_F(u)` from `(0,0)` and enclosed-hole extraction use $c_{\text{bg}} = 4$ when $c_{\text{fg}} = 8$ and $c_{\text{bg}} = 8$ when $c_{\text{fg}} = 4$, ordered canonically by `(min_y, min_x)`.
2. **Affine Transform & Cavity Exemption [TIER 1 / TIER 2]**: Transform Frame-0 holes $H_{0,i}(\sigma_u)$ via $T_u$ to $\widehat{H}_{0,i}$; discard $H_j$ completely inside active $T_u(\text{cavity.region})$. Never delete ambiguous $H_j$ prior to matching.
3. **Candidate Edge Eligibility $(i, j) \in E_{\text{valid}}$ [TIER 1 UNIVERSAL RIGID-TELEPORT REJECTION + TIER 3 HEURISTICS]**:
   Let $O^{\text{exact}}_{i,j} = |\widehat{H}_{0,i} \cap H_j|$, $O^{\text{dil}}_{i,j} = |\operatorname{dilate}_8(\widehat{H}_{0,i}, 1) \cap H_j|$, $R^{\text{dil}}_{i,j} = |\widehat{H}_{0,i} \cap \operatorname{dilate}_8(H_j, 1)|$. Edge $(i, j) \in E_{\text{valid}}$ iff ALL four hold:
   - **Forward coverage** *(Tier 3, frozen `hole_fwd_cov = 0.50`)*: $O^{\text{dil}}_{i,j} / |H_j| \ge \text{hole\_fwd\_cov}$.
   - **Universal centroid displacement bound** *(Tier 1 proof when `< 2.0`; frozen `hole_max_centroid_shift = 1.75` in `(0.0, 2.0)`)*:
     $$\|\bar{c}(H_j) - \bar{c}(\widehat{H}_{0,i})\|_\infty \le \text{hole\_max\_centroid\_shift}$$
     *Proof*: For any finite non-empty $H \subset \mathbb{Z}^2$ and any rigid integer translation $H_j = H + \Delta$ with $\|\Delta\|_\infty \ge 2$, $\bar{c}(H + \Delta) = \bar{c}(H) + \Delta \implies \|\bar{c}(H_j) - \bar{c}(H)\|_\infty = \|\Delta\|_\infty \ge 2.0 > \text{hole\_max\_centroid\_shift}$. Therefore **both Branch A and Branch B deterministically reject every rigid integer translation $\|\Delta\|_\infty \ge 2$ of any shape**.
   - **Branch A (`O_exact >= 1`) vs Branch B (`O_exact == 0`)**:
     - *Branch A*: $R^{\text{dil}}_{i,j} / |\widehat{H}_{0,i}| \ge \text{hole\_recip\_cov}$ *(Tier 3, `0.50`)*.
     - *Branch B*: $\widehat{H}_{0,i} \subseteq M_F(u)$ AND $d_H^\infty(\widehat{H}_{0,i}, H_j) = 1$ ($O^{\text{dil}}_{i,j} = |H_j| \land R^{\text{dil}}_{i,j} = |\widehat{H}_{0,i}|$) AND $\exists v \in \{-1, 0, 1\}^2 \setminus \{(0,0)\}$ such that $(\widehat{H}_{0,i} + v) \cap \widehat{H}_{0,i} = \emptyset$, $|(\widehat{H}_{0,i} + v) \cap H_j| / \max(|\widehat{H}_{0,i}|, |H_j|) \ge \text{hole\_thin\_shift\_overlap}$ *(Tier 3, `0.50`)*, and $H_j \subseteq \operatorname{dilate}_8(\widehat{H}_{0,i} + v, 1)$.
   - **Resize bound** *(Tier 3, `hole_resize_min = 0.25`, `hole_resize_max = 2.0`, `hole_resize_abs_pad = 2`)*: $\text{min} \cdot |\widehat{H}_{0,i}| \le |H_j| \le \max(|\widehat{H}_{0,i}| + \text{pad},\; \text{max} \cdot |\widehat{H}_{0,i}|)$.
4. **Deterministic Exact Matching & Post-Matching Rules [TIER 1 / TIER 2 / TIER 3]**: Exact max-cardinality matching maximizing lexicographic $\sum (O^{\text{exact}}_{i,j}, O^{\text{dil}}_{i,j})$ then smallest edge list. Unmatched $H_j \implies$ `WARN [new-part-hole]` (`unmatched-or-split`); unmatched $\widehat{H}_{0,u}$ closing to foreground OR opening to exterior passes; unmatched $\widehat{H}_{0,u}$ with $|\widehat{H}_{0,u} \cap H_j| / |\widehat{H}_{0,u}| \ge \text{hole\_merge\_absorb}$ (`0.50`, Tier 3) $\implies$ `WARN [new-part-hole]` (`merged-holes`).

### 5.2 `B1` — Transform-Aware Socket Movement Evaluation
1. **Aligned Base Socket $\widetilde{K}_B(J)$ [TIER 2]**: Using $\Phi_{B \to F}$ (Section 3.3), compute $\widetilde{M}_B(u)$, $\widetilde{M}_B(p)$, and $\widetilde{T}_p^{(B)}(J_0.\text{anchor\_box})$ (falling back to $\widetilde{M}_B(p)$ if `rigid_B[p] == False` and anchor intersection is empty, `NB1`). $\widetilde{K}_B(J)$ is the set of pixels in $\widetilde{M}_B(p) \cap \widetilde{T}_p^{(B)}(J_0.\text{anchor\_box})$ contacting/overlapping $\widetilde{M}_B(u)$ under $J_0.\text{connectivity}$.
2. **Unmoved Socket Set $\widetilde{K}^{\text{eff}}_F(J)$ [TIER 1 RELATIVE ORIGIN + TIER 2 LOCAL BAND]**:
   - $\widetilde{K}^{\text{orig}}_F(J) = \{q \in \widetilde{K}_B(J) \mid P_F[q] = p \land \Delta_{\text{rel}}[q] = (0, 0)\}$.
   - `band_unchanged(J)` $\iff (M_F(p) \cap \operatorname{dilate}_8(\widetilde{K}_B(J), 1)) \equiv (\widetilde{M}_B(p) \cap \operatorname{dilate}_8(\widetilde{K}_B(J), 1))$.
   - If `band_unchanged(J)`: $\widetilde{K}^{\text{eff}}_F(J) = \{q \in \widetilde{K}_B(J) \mid P_F[q] = p \land (\Delta_{\text{rel}}[q] = (0,0) \lor \text{prov}_F[q] = \text{NEWLY\_PAINTED})\}$, else $\widetilde{K}^{\text{orig}}_F(J)$.
3. **Predicate**:
   $$\operatorname{socket\_moved}(J) \iff \big(\widetilde{K}_B(J) \ne \emptyset\big) \land \left(\operatorname{socket\_contacts}_{J_0}(\widetilde{M}_B(u), \widetilde{K}^{\text{eff}}_F(J)) < J_0.\text{min\_contact\_edges} \;\lor\; \frac{|\widetilde{K}^{\text{eff}}_F(J)|}{|\widetilde{K}_B(J)|} < \text{min\_socket\_retain}\right)$$
   - `min_socket_retain` **[TIER 3]**: Provisional default `0.50`, calibrated on `anatomy_calibration/` and frozen in `anatomy_params_frozen.json`.

### 5.3 `B1` + `B3` + `C4` — Attachment Remnant Detection, `pin_policy` & Calibration Protocol
Applies strictly to `is_attachment_unit: true`. Define aligned stationary child pixels:
$$R_F(u) = \{q \in M_F(u) \mid \Delta_{\text{rel}}[q] = (0, 0)\}, \qquad D_F(u) = M_F(u) \setminus R_F(u), \qquad E_F(u) = \widetilde{M}_B(u) \setminus M_F(u)$$
- **`pin_policy` [TIER 2]**: Requires `is_attachment_unit: true` when `mode != "none"` (`pin-policy-requires-attachment-unit`); resolved via $J_0 = \text{joint}(\sigma_u)$ with `anchor_region` mirrored across $W$ iff $s_{\text{canvas}} = -1$:
  - `whole_unit` (`B3` / `CE-5` fix): if `joint-gap` passes AND (`anchor_region == null` OR $R_F(u) \cap R_{\text{anchor}} \ne \emptyset$), $P_{\text{pin},F}(u) = R_F(u)$; else $\emptyset$.
  - `tip_contact`: $P_{\text{pin},F}(u) = \bigcup \{C \in \operatorname{components}(R_F(u), c_u) \mid C \cap R_{\text{anchor}} \ne \emptyset\}$.
  - Unexcused stationary pixels: $R^*_F(u) = R_F(u) \setminus P_{\text{pin},F}(u)$.
- **Structural Invariant 1 (`socket_moved(J) == True`, outside active `separations`) [TIER 1 PARTITION / TIER 2 CONDITIONAL]**: Whenever $|R^*_F(u)| \ge 1$: if $|R^*_F(u)| = |M_F(u)| \implies$ `WARN [left-behind]`; else ($1 \le |R^*_F(u)| < |M_F(u)|$) $\implies$ `WARN [partial-left-behind]`.
- **Structural Invariant 2 (`socket_moved(J) == False`, $|D_F| \ge 1, |R^*_F| \ge 1, |E_F| \ge 1$) [TIER 2]**: Every component $C \subseteq R^*_F(u)$ MUST directly contact **both** $\widetilde{K}^{\text{eff}}_F(J)$ and $D_F(u)$, else `WARN [partial-left-behind]`. *(Observed passing on synthetic curls, Y-claws, 25°/30° rotations, flexible bends, foreshortening, and partial-knuckle edits preserving `>= 1` base contact pixel; full-row knuckle shifts `CE-10b` remain a documented Tier-2 boundary, `NB3`.)*
- **Stationary-socket connected distal stubs (`2A`/`2E-2`)**: Explicitly outside default structural invariants; tracked via `part-area-drift`, human crops/diff sheets, and `anatomy_calibration/` research.

### 5.4 `B5` — Guarded Closed-Cell Separations & Level 1 Checks
- $d_{\text{cell}}$ **[TIER 1]** with empty-mask guards (`complete_occlusion: true` -> pass; else `WARN [missing-separated-part]`).
- Active `separations` exempts `joint-gap` and `left-behind`, never suppressing Structural Invariant 2 when `min_gap_px == 0`. Runtime conflict check verifies resolved frame-$F$ `overlaps` vs `separations` (`conflicting-overlap-and-separation`).
- `part-area-drift` **[TIER 3]** (`default_area_tolerance = 0.25`, resolved via `parts[σ_u].area_tolerance`); 4x–8x failure crops to `<out>/anatomy/<frame_id>_<code>.png` **[TIER 1]**.

---

## 6. Complete Formal Artifact Schemas (`B6`, `B7`)

### 6.1 Global Path Containment, Canonicalization & Strict Type Contracts
1. **Canonical serialization**: Text grids emit UTF-8 LF (`\n`), accept CRLF/LF on read, and normalize `\r\n`/`\r` -> `\n` before SHA-256 hashing. JSON hashes via `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")`.
2. **Trusted-Root Path Containment (`B6`)**:
   - Every path string MUST be non-empty POSIX (`/` only; `\` rejected), contain no NUL bytes, no leading `/`, no drive letter, no empty segments (`//`), and no `.` segments (`invalid-relative-path`).
   - **Strict artifact set** (`anatomy.json`, `layers.json`, `manifest.json`, `anatomy.lock.json`, `freeze_manifest.json`): `trusted_root = artifact_path.parent.resolve()`. **Zero `..` segments permitted** (`invalid-relative-path`), target MUST exist (`missing-referenced-file`), and `target.resolve().is_relative_to(trusted_root)` MUST be `True` (blocks symlink escapes -> `path-escapes-trusted-root`).
   - **`spec.json`**: `spec.master` allows at most **`2` leading `..` segments** (`../../master.pgrid`); `sprite_root = master_path.parent.resolve()` (rejecting symlinks escaping `master`'s lexical parent or detected repo root); all other paths in `spec.json` (`anatomy`, `layers`, `frames[].{grid,patch,parts}`) MUST satisfy `target.resolve().is_relative_to(sprite_root)` (`path-escapes-trusted-root`).
   - All referenced pixel/mask grids must match `master.pgrid`'s `(W, H)` (`grid-dimension-mismatch`).
3. **Closed vs Open Unknown-Field Policy & Strict JSON Types**:
   - Closed schemas (`anatomy.json`, `layers.json`, `manifest.json`, `anatomy.lock.json`, `freeze_manifest.json`, `anatomy_params_frozen.json`): unknown keys raise `unknown-schema-field`; `"approved"`/`"approval*"` raises `ai-approval-field-forbidden`.
   - Open schema (`spec.json`): unknown top-level keys ignored (`v0.2.0` compatibility); known M1/M2 keys strictly validated when `"anatomy"` is present (`invalid-spec-field`; ignored in Legacy Mode).
   - **Numeric types**: Every `int`/`float` field explicitly rejects Python `bool` (`isinstance(v, bool)` -> `invalid-field-type`). Every Frame-0 `[x,y,w,h]` box requires `w >= 1, h >= 1, 0 <= x, 0 <= y, x + w <= W, y + h <= H` (`rect-out-of-bounds`).
4. **Canonical `coordinate_space` Enums** (`invalid-coordinate-space`): `joints.pin_policy`: `"world_master"`; `overlaps[]`: `"behind_master"`; `occlusions[]`: `"occluder_master"`; `cavities[]`: `"part_master"`.

### 6.2 `anatomy.json` (`pixelsmith-anatomy/1`, Closed Schema)
Required: `schema`, `master`, `parts_grid`, `handedness` (`"character"|"viewer"|"none"`), `parts` (1..62 entries, `legend-capacity-exceeded`), `joints`. Optional: `groups` (`{}`), `overlaps` (`[]`), `separations` (`[]`), `occlusions` (`[]`), `cavities` (`[]`).
- **Part fields**: `parent` (req, acyclic DAG; `"group"` forbidden), `mirror_of` (`null`, symmetric & Group-A compliant), `is_attachment_unit` (`false`), `topology` (req, `"single"` or `{"mode":"multi","max_components":int>=2}`), `connectivity` (req, `4|8`), `area_tolerance` (`0.25`, `float>=0|null`), `forbidden_contacts` (`[]`, no self or `parent` -> `invalid-self-reference`).
- **Joint fields** (`"parent"` forbidden): `child` (req, unique, non-root), `connectivity` (req, `4|8`), `min_contact_edges` (req, `int>=1`), `anchor_box` (`null`), `allowed_contact` (`null`), `pin_policy` (`{"mode":"none"|"whole_unit"|"tip_contact","frames":"all"|non-empty[fid,...],"anchor_region":rect|null,"coordinate_space":"world_master"}`; `mode!="none"` requires `is_attachment_unit: true`; `tip_contact` requires non-null `anchor_region`; `frames: []` -> `empty-frame-list`).
- **Array uniqueness & self-reference guards**: Unique `id` across each of `overlaps[]`, `separations[]`, `occlusions[]`, `cavities[]` (`duplicate-rule-id`); `overlaps[].behind` cannot be in `expand_group(occluder)` and `occlusions[].part != occluded_by` (`invalid-self-reference`); `occlusions[].frames` and `cavities[].frames` forbid `"all"` and `[]` (`invalid-occlusion-or-cavity-frames`); `overlaps[].frames` forbids `[]` (`empty-frame-list`).

### 6.3 `layers.json` (`pixelsmith-layers/1`, Closed Schema)
Required: `schema`, `anatomy`, `flip_x_policy` (`"forbidden"|"in_place_same_layer"`), `segments_grid` (non-null whenever any part has $K(u) > 1$), `layers[]` (unique `id`, unique `z`, `visible: bool`, `opacity: 255`), `segments` (1..62 entries covering all `anatomy.parts`, `<= 1` per `(part, layer)`, `mirror_segment: seg_id|null`, optional `flip_reserve: bool` default `false`). Optional: `underpaint_contracts[]` (`[]`, unique `(layer, segment)` pairs -> `duplicate-rule-id`, `segments[segment].layer == layer` -> `underpaint-contract-layer-mismatch`, `allowed_occluders` non-empty on `visible == true` higher-`z` layers -> `invisible-underpaint-occluder`, `"required_coverage"` forbidden).

### 6.4 `spec.json` M1/M2 Extensions (Open Legacy-Compatible Schema)
Optional: `anatomy` (`path|null`), `layers` (`path|null`, requires `anatomy`), `frames[i].parts` (`path|null`), `checks.min_socket_retain` (`float` in `(0.0, 1.0]`, validated only in M1/M2 mode and forbidden inside `anatomy_held_out/`).

### 6.5 `manifest.json` (`pixelsmith-layer-manifest/1`, Closed Schema — Aligned with `anim.py`, `B6`)
| Field | Req? | Exact Contract (Aligned with [anim.py](file:///d:/pixelsmith/src/pixelsmith/anim.py#L80-L81)) |
|---|---|---|
| `schema` | Yes | `"pixelsmith-layer-manifest/1"` |
| `app` / `version` / `name` | Yes | `"pixelsmith"`, `__version__`, non-empty `spec.name` |
| `size` | Yes | `{"w": int >= 1, "h": int >= 1}` |
| `ppu` / `loop` | Yes | `int >= 1`, `bool` |
| `pivot` | Yes | Exact enum `"bottom" \| "center"` (matches `AnimSpec.pivot` & `sheet_json`!) |
| `pivot_norm_unity` | No | Lossless Unity Y-up conversion: `"bottom" -> [0.5, 0.0]`, `"center" -> [0.5, 0.5]` |
| `direction` | Yes | Exact enum `"forward" \| "pingpong"` (matches `AnimSpec.direction`; `"reverse"` removed!) |
| `palette` | Yes | Non-empty list of `"#rrggbb"` hex strings |
| `layers[]` | Yes | Ordered ascending by `z`: `{"id", "name", "z", "visible", "opacity": 255}` |
| `frames[]` | Yes | Ordered `0..N-1`: `{"index", "id", "kind": "key"\|"inbetween", "duration_ms": int>=1, "events": [str,...], "flattened_png": path, "layer_pngs": {layer_id: path}}` (all relative paths within build dir, `0` `..` segments, exact `(w, h)`) |

### 6.6 `anatomy.lock.json`, Text Grids & Frozen Corpus Schemas (`B7`)
- **`anatomy.lock.json` (`pixelsmith-rig-lock/1`, Closed)**: `schema`, `mode` (`"m1"|"m2"`), `canonicalization: {"text":"utf8-lf","json":"utf8-sorted-keys-compact"}`, `files: {rel_posix_path: sha256}` (no `..`, exact required file set for `mode`).
- **Text grids (`.parts`, `.segments`, `.mask`)**: Verbatim body rows after `---` strip ONLY a single optional trailing EOF `\n` (never blank body lines or `#`); `.mask` allows ONLY `'.'` and `'1'` (`invalid-mask-character`); `MAX_PARTS = MAX_SEGMENTS = 62` (`legend-capacity-exceeded`).
- **`anatomy_params_frozen.json` (`pixelsmith-anatomy-params/1`, Closed — ALL 10 Tier-3 Constants)**:
  - `schema`, `min_socket_retain` (`0.50`), `hole_fwd_cov` (`0.50`), `hole_recip_cov` (`0.50`), `hole_thin_shift_overlap` (`0.50`), `hole_resize_min` (`0.25`), `hole_resize_max` (`2.0`), `hole_resize_abs_pad` (`2`), `hole_max_centroid_shift` (`1.75`, strict schema constraint `0.0 < v < 2.0`), `hole_merge_absorb` (`0.50`), `default_area_tolerance` (`0.25`), `calibration_log_sha256` (64-hex).
- **`anatomy_held_out/freeze_manifest.json` (`pixelsmith-corpus-freeze/1`, Closed)**: Must hash **100%** of files inside `anatomy_held_out/` (including `expected.json`, excluding only `freeze_manifest.json` itself; any extra unhashed file fails `tests/test_evals.py`).

---

## 7. Complete Canonical Error & Lint Code Registry (`104` Audited Codes)

| Code | Kind / Stage | Trigger Condition |
|---|---|---|
| `layers-requires-anatomy` / `invalid-spec-field` / `unknown-frame-in-anatomy-rule` | `SpecError` (`load_spec`) | `layers` without `anatomy`, invalid M1/M2 field in `spec.json`, or anatomy rule naming nonexistent frame ID |
| `lock-invalidated` | **`LockError` (`SpecError` subclass, exit `2`, non-ignorable under `--require-lock`)** | Missing `anatomy.lock.json`, M1 lock on M2 spec, extra/missing entries, or canonical SHA-256 mismatch (`B7`, `CE-9`) |
| `unknown-schema-field` / `invalid-field-type` / `invalid-relative-path` / `path-escapes-trusted-root` / `missing-referenced-file` / `grid-dimension-mismatch` / `rect-out-of-bounds` / `legend-capacity-exceeded` | `AnatomyError` / `LayerError` / `SpecError` | Closed-schema unknown key, bad type (incl. `bool`-as-`int`), invalid POSIX/`..` path, symlink/path escape outside trusted root, missing file, `(W, H)` mismatch, out-of-bounds rect, or `> 62` parts/segments |
| `ai-approval-field-forbidden` | `AnatomyError` / `LayerError` | `"approved"` or `"approval*"` key present at any depth |
| `invalid-handedness` / `asymmetric-mirror-of` / `asymmetric-mirror-hierarchy` / `asymmetric-mirror-contract` / `invalid-coordinate-space` | `AnatomyError` (load) | Bad `handedness`, non-symmetric `mirror_of`, broken mirror `parent` or Group-A mirror fields (`B5`), or invalid `coordinate_space` enum |
| `duplicate-relationship-field` / `part-in-multiple-groups` / `root-part-cannot-have-parent-joint` / `duplicate-child-joint` / `missing-joint-or-separation` / `empty-joint-anchor` / `duplicate-rule-id` / `invalid-self-reference` / `empty-frame-list` | `AnatomyError` / `LayerError` (load) | Duplicate `"group"`/`"parent"`, multi-group part, bad joint hierarchy, empty Frame-0 `anchor_box`, duplicate rule `id`/contract pair, self-reference, or empty `frames: []` |
| `invalid-pin-policy` / `pin-policy-requires-attachment-unit` / `invalid-separation-bounds` / `duplicate-separation-rule` / `conflicting-overlap-and-separation` / `invalid-occlusion-or-cavity-frames` | `AnatomyError` (load / runtime) | Invalid `pin_policy`, `pin_policy` on non-attachment, bad separation bounds, duplicate separation, overlap-vs-separation conflict (checked both at load and post-flip runtime), or `"all"`/`[]` on `occlusions`/`cavities` |
| `unknown-part-in-parts-grid` / `frame0-ownership-mismatch` | `AnatomyError` (`anatomy check`) | Unknown part in `.parts`, `(master >= 0) != (parts >= 0)`, or `UNKNOWN` at Frame 0 |
| `invalid-patch-syntax` / `layer-directive-in-flat-mode` / `move-segment-in-flat-mode` / `restore-in-multilayer-forbidden` / `unknown-part-in-patch` / `unknown-layer-in-patch` / `unknown-segment-in-patch` | `PatchError` | Malformed flags, M2 ops in M1, `restore` in M2 (`B3`), or unknown part/layer/segment ID |
| `unscoped-coord-op-in-multilayer` / `part-not-on-layer` / `inactive-flip-reserve-segment` / `ownership-reassignment-conflict` | `PatchError` | M2 coord op without `layer <L>`, part absent on `<L>`, writing inactive flip-reserve without `--allow-reserve` (`B4`), or cross-part write without `own --reown` |
| `copy-collision` / `move-collision` / `move-part-collision` / `move-segment-collision` / `duplicate-attachment-copy` / `ambiguous-multipart-copy` / `restore-source-not-owner` / `restore-stale` / `flip-x-forbidden-by-layers` | `PatchError` | Unflagged cross-part overwrite, duplicate/ambiguous `copy`, bad/stale `restore` (`rigid_F`, `rigid_S`, or `recolored_mask`), or `flip x` under `flip_x_policy: "forbidden"` |
| `invalid-flip-x-policy` / `duplicate-layer-z` / `unsupported-layer-opacity` / `unmapped-part-in-layers` / `missing-segments-grid-for-split-part` / `segment-multi-layer` / `duplicate-part-segment-on-layer` / `unknown-segment-in-segments-grid` / `segment-part-mismatch` | `LayerError` (M2 load) | Bad `flip_x_policy`, duplicate `z`, `opacity != 255`, unmapped part, split part missing `segments_grid`, duplicate `(part, layer)` segment, unknown `.segments` ID, or $\pi(S) \ne P$ |
| `cross-layer-mirror-segment-forbidden` / `missing-same-layer-mirror-segment` / `invalid-mirror-segment-for-unmirrored-part` / `underpaint-contract-layer-mismatch` / `invisible-underpaint-occluder` | `LayerError` (M2 load/check) | Cross-layer/asymmetric `mirror_segment`, missing same-layer reserve, `mirror_segment` on `mirror_of: null` part, contract segment on wrong layer, or occluder on `visible: false` layer (`B4`) |
| `rect-coverage-not-ground-truth` / `missing-expected-coverage-mask` / `invalid-mask-character` / `empty-expected-coverage-mask` / `overlapping-expected-coverage-masks` / `missing-underpaint-segments-for-multi-contract` / `expected-coverage-outside-occluder` / `underpaint-outside-occluder` / `underpaint-overwrites-visible` / `invalid-underpaint-occluder` / `underpaint-incomplete` / `underpaint-exceeds-expected-coverage` / `composite-mismatch-f0` | `LayerError` (M2 check) | Legacy `required_coverage`, bad/empty/overlapping `.mask`, missing `underpaint_segments`, occluder bounds, $M_{\text{up}, c} \ne E_{\text{cov}, c}$, or `composite(visible, f0) != master` |
| `segment-seam-gap` | `LayerError` / `WARN` (M2) | Frame-0 simultaneously occupied split-part segments separate across frames |
| `missing-frame-parts` / `unowned-pixels` / `unowned-segments` / `missing-attachment-unit` / `missing-separated-part` | `WARN` (frame lint) | Full-grid frame lacks `.parts`, `UNKNOWN` pixels/segments, or vanished attachment/separated part without `complete_occlusion: true` |
| `part-area-drift` / `new-part-hole` / `joint-gap` / `wrong-contact-zone` / `separation-gap-too-small` / `separation-distance-exceeded` / `wrong-parent` / `forbidden-contact` | `WARN` (frame lint) | Area drift (`Tier 3`), hole failure (`B2`), joint contact gap, separation bounds, wrong parent, or unexempted forbidden contact |
| `left-behind` / `partial-left-behind` / `topology-change` / `invalid-occlusion` / `unrestored-vacated` / `restore-ambiguous` / `split-part-move` / `hidden-layer-body-mismatch` | `WARN` (frame lint / `--hide-layer`) | Unpinned stationary remnants (`B1`/`B3`/`C4`), topology breach, empty occlusion, vacated ledger warnings, partial raw `move` on attachment unit, or `--hide-layer` isolated-replay diff |

---

## 8. Tree Enemy Canonical Example (Pixel-Verified & `flip_reserve`-Tagged)

- **Verified coordinates on `examples/tree_enemy/master.pgrid` (`128x128`, `6,655` px)**: `ov_right_claw_inner_trunk` `[45,93,6,4]` (`18px`), `ov_right_claw_mid_root` `[36,100,7,7]` (`32px`), `ov_right_claw_outer_root` `[30,103,5,4]` (`12px`), `j_root_right` `[22,110,14,6]` (`26px`), `j_root_center` `[36,114,30,8]` (`97px`), `j_root_left` `[73,110,32,10]` (`120px`, `0px` overlap, `0px` in `x=66..72` gap), `j_right_shoulder` `[42,62,10,14]` (`109px`), `j_left_shoulder` `[76,72,10,14]` (`118px`), `j_right_wrist` `[32,81,14,6]` (`62px`), `j_left_wrist` `[90,84,14,6]` (`75px`).
- **Canonical `anatomy.json`**: Identical to [PLAN-anatomy-attachments-R5.1.md Section 8.2](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.1.md#L452-L509) (passes 100% of Group-A `B5` load symmetry checks: all 6 bilateral pairs match on `parent`, `is_attachment_unit`, `connectivity`, `topology`, `forbidden_contacts`, joint existence, `joints.connectivity`, and `joints.min_contact_edges`!).
- **Canonical `layers.json` (`28` segments, explicit `"flip_reserve": true` on the 10 inactive Frame-0 reserve segments, `B4`)**:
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
    "seg_right_forearm_back":     {"part": "right_forearm",     "layer": "back_limbs",    "mirror_segment": "seg_left_forearm_back",     "flip_reserve": true},
    "seg_left_hand_back":         {"part": "left_hand",         "layer": "back_limbs",    "mirror_segment": "seg_right_hand_back"},
    "seg_right_hand_back":        {"part": "right_hand",        "layer": "back_limbs",    "mirror_segment": "seg_left_hand_back",        "flip_reserve": true},
    "seg_left_claw_inner_back":   {"part": "left_claw_inner",   "layer": "back_limbs",    "mirror_segment": "seg_right_claw_inner_back"},
    "seg_right_claw_inner_back":  {"part": "right_claw_inner",  "layer": "back_limbs",    "mirror_segment": "seg_left_claw_inner_back",  "flip_reserve": true},
    "seg_left_claw_middle_back":  {"part": "left_claw_middle",  "layer": "back_limbs",    "mirror_segment": "seg_right_claw_middle_back"},
    "seg_right_claw_middle_back": {"part": "right_claw_middle", "layer": "back_limbs",    "mirror_segment": "seg_left_claw_middle_back", "flip_reserve": true},
    "seg_left_claw_outer_back":   {"part": "left_claw_outer",   "layer": "back_limbs",    "mirror_segment": "seg_right_claw_outer_back"},
    "seg_right_claw_outer_back":  {"part": "right_claw_outer",  "layer": "back_limbs",    "mirror_segment": "seg_left_claw_outer_back",  "flip_reserve": true},
    "seg_trunk":                  {"part": "trunk",             "layer": "body",          "mirror_segment": null},
    "seg_head_face":              {"part": "head_face",         "layer": "body",          "mirror_segment": null},
    "seg_canopy":                 {"part": "canopy",            "layer": "body",          "mirror_segment": null},
    "seg_root_right":             {"part": "root_right",        "layer": "body",          "mirror_segment": "seg_root_left"},
    "seg_root_center":            {"part": "root_center",       "layer": "body",          "mirror_segment": null},
    "seg_root_left":              {"part": "root_left",         "layer": "body",          "mirror_segment": "seg_root_right"},
    "seg_right_forearm_front":    {"part": "right_forearm",     "layer": "front_arms",    "mirror_segment": "seg_left_forearm_front"},
    "seg_left_forearm_front":     {"part": "left_forearm",      "layer": "front_arms",    "mirror_segment": "seg_right_forearm_front",   "flip_reserve": true},
    "seg_right_hand_front":       {"part": "right_hand",        "layer": "front_arms",    "mirror_segment": "seg_left_hand_front"},
    "seg_left_hand_front":        {"part": "left_hand",         "layer": "front_arms",    "mirror_segment": "seg_right_hand_front",      "flip_reserve": true},
    "seg_right_claw_outer_front": {"part": "right_claw_outer",  "layer": "front_arms",    "mirror_segment": "seg_left_claw_outer_front"},
    "seg_left_claw_outer_front":  {"part": "left_claw_outer",   "layer": "front_arms",    "mirror_segment": "seg_right_claw_outer_front","flip_reserve": true},
    "seg_right_claw_middle_front":{"part": "right_claw_middle", "layer": "front_arms",    "mirror_segment": "seg_left_claw_middle_front"},
    "seg_left_claw_middle_front": {"part": "left_claw_middle",  "layer": "front_arms",    "mirror_segment": "seg_right_claw_middle_front","flip_reserve": true},
    "seg_right_claw_inner_front": {"part": "right_claw_inner",  "layer": "front_arms",    "mirror_segment": "seg_left_claw_inner_front"},
    "seg_left_claw_inner_front":  {"part": "left_claw_inner",   "layer": "front_arms",    "mirror_segment": "seg_right_claw_inner_front","flip_reserve": true},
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

## 9. Expected Coverage, Milestones, Test Matrix & Rollback (`B7`, `NB6`)

- **Expected Coverage & 5-Panel Manual Review Gate**: Unchanged from R5.1 (`'1'`/`.`, verbatim `.mask`, `empty-expected-coverage-mask`, multi-contract `underpaint_segments`, 5-panel `layers preview` manual sign-off prior to `anatomy lock --layers`, isolated-replay `--hide-layer`, zero revealed-cutout neighbor heuristics).
- **Direct-`main` Milestone Sequence (`B7`)**: Preserves the user-mandated direct-on-`main` workflow (zero branches/worktrees, logged override of `prompts/3-implement.md:14`), structured into **5 auditable commits on `main`**:
  1. **Commit `M1a` (Freeze Corpus & Track Base Tree Enemy)**: Track `examples/tree_enemy/{brief.json,master.pgrid,anims/idle/spec.json,anims/idle/*.patch}` (excl. `out/`), create `evals/corpus/anatomy_calibration/` (incl. `NB2` cases), author blind `evals/corpus/anatomy_held_out/` + `freeze_manifest.json` (100% file coverage) + `baseline_anatomy_v0_2_0.json` in a separate zero-context session, and `[MODIFY] tests/test_evals.py` to enforce the freeze gate (fails before files exist, passes after).
  2. **Commit `M1b` (M1 Engine, Validators & Frozen Params Gate)**: Implement `M1.1`–`M1.3b` (`anatomy.py`, `patch.py`, `anim.py`, `animlint.py`, `cli.py`, non-ignorable `LockError`), calibrate on `anatomy_calibration/` ONLY, commit `evals/corpus/anatomy_params_frozen.json` (all 10 Tier-3 params) + `tests/test_evals.py` runtime-parity & zero-held-out-override assertions.
  3. **Commit `M1c` (One-Shot `M1.4` Evaluation & `claw_reach` Human Review)**: Run single untuned `M1.4` evaluation on `anatomy_held_out/` (non-Goodhart fallback: structural fix + `anatomy_held_out_v2`, never tuning on `anatomy_held_out/`), commit eval report + `claw_reach`, pause for human GIF review (`claw_reach.gif`).
  4. **Commit `M2` (Render Layers, Underpainting & 5-Panel Human Review)**: `layers.py`, M1-in-M2 union masks, `flip_reserve`, 5-panel `layers preview`, `claw_reach_layered`, all-frame `--hide-layer` replay; pause for human 5-panel + GIF review.
  5. **Commit `M3` (Layered PNGs, `manifest.json`, Opt-In `--aseprite-experimental`, Docs & Clean `git archive` Gate)**: `export_layers.py`, AnimSpec-aligned `manifest.json`, opt-in `--aseprite-experimental` + separate-session `tests/aseprite_verify.py`, `import_aseprite.lua` in `references/` (labelled untested), `SKILL.md <= 110` lines (`tests/test_prompts.py`), clean `git archive HEAD` fresh-venv `pytest -q`.
- **Per-Milestone Rollback (`NB6`)**: Each commit (`M1a`..`M3`) is strictly additive on top of untouched `v0.2.0` legacy specs (`29` tracked specs + `217` tests) and rolls back cleanly via `git revert <commit>`.
- **Paired Regression Matrix (`74` Paired Cases)**: All `67` R5.1 cases + `7` dedicated R5.2 blocker suites (`R5_2.B1`–`R5_2.B7`, explicitly covering `CE-1`–`CE-9` and `NB1`–`NB4`).

---

## 10. Explicit Guarantees, Heuristics, Remaining Uncertainties & Backward Compatibility

- **Backward Compatibility**: All 29 tracked legacy specs + 217 baseline tests remain on the untouched `v0.2.0` codepath; `retime` works transparently via `resolve_frames()`; standalone `pixelsmith patch` emits an actionable `PatchError` on M1/M2 directives; M1/M2 specs require `pixelsmith >= 0.3.0`.
- **4-Tier Epistemic Guarantee Table**:

| Tier | Exact Scope & Honest Boundaries |
|---|---|
| **Tier 1 — Deterministic Algorithmic Behavior** | (1) Affine group $(T_u, \sigma_u)$ & base-alignment $\Phi_{B \to F}$ exactness across arbitrary `move`/`shift`/`flip x` on odd & even widths (`B1`, `C1`); (2) Universal centroid non-teleport theorem $\|\bar{c}(H+\Delta)-\bar{c}(H)\|_\infty = \|\Delta\|_\infty \ge 2 > \text{hole\_max\_centroid\_shift}$ rejecting **every** rigid integer translation $\|\Delta\|_\infty \ge 2$ across BOTH Branch A and Branch B (`B2`), plus Branch B $d_H^\infty = 1$; (3) Jordan dual `(8,4)/(4,8)` floodfill & deterministic bipartite tie-breaking; (4) Exact in-place M2 `flip x` & `shift` composite equivalence; (5) Exhaustive Hard Invariant 1 partition (`C4`); (6) Crash-free empty-mask `d_cell` guards; (7) Non-ignorable `LockError` under `--require-lock` (`B7`); (8) Exact `'1'`/`.`, verbatim `.mask`, trusted-root path containment (`B6`), LF/canonical-JSON SHA-256 parity, `0px` M3-A composite diff, and all-frame isolated-replay check. |
| **Tier 2 — Conditional Structural Invariants** *(assuming accurately authored anatomy/layers/masks; finite fixtures never prove zero global FPs)* | Frame-0 ownership & $\pi(S) \equiv P$; Group-A mirror symmetry (`B5`); M1-in-M2 union-mask topology/holes/area/sockets (`B4`); `joint-gap`, `forbidden-contact`, `wrong-parent`, `separations`, `left-behind`, `partial-left-behind` (Invariants 1 & 2, noting full-row knuckle shift `CE-10b` boundary), `VacatedLedger`, and Frame-0 $M_{\text{up}, c} \equiv E_{\text{cov}, c}$. |
| **Tier 3 — Empirically Tested Heuristics** *(all 10 constants frozen in `anatomy_params_frozen.json` from `anatomy_calibration/` before one-shot `M1c`)* | `min_socket_retain` (`0.50`), `hole_fwd_cov` (`0.50`), `hole_recip_cov` (`0.50`), `hole_thin_shift_overlap` (`0.50`), `hole_resize_min` (`0.25`), `hole_resize_max` (`2.0`), `hole_resize_abs_pad` (`2`), `hole_max_centroid_shift` (`1.75` in `(0, 2)`), `hole_merge_absorb` (`0.50`), `default_area_tolerance` (`0.25`). |
| **Tier 4 — Human Visual Judgment & Unverifiable Host Items** | Live GIF motion appeal; hidden silhouette artistic truth & moving-occluder cutouts (5-panel `layers preview` Panels 2 & 4); commercial Aseprite reopen & `import_aseprite.lua` (`--aseprite-experimental`); unkeyed Policy B lock limits (drift only, not human identity); Unity C# compilation & macOS/Linux execution. |

- **Remaining Uncertainties**: (1) Stationary-socket connected distal stubs (`2A`/`2E-2`) within `area_tolerance`; (2) Lateral full-redraw parent shifts along wide flat edges (`CE-10a`) & full-row knuckle shifts (`CE-10b`); (3) Non-rigid `1px`-shifted asymmetric hole merges & extreme `> 1.75px` single-frame hole expansions; (4) `T_u` approximation drift after severe non-rigid bends (`rigid == False`); (5) Operational discipline keeping `anatomy_held_out/` unread prior to `M1c`; (6) Human choices on tracking `examples/tree_enemy/master_x4.png` and whether M3-B (`--aseprite-experimental`) ships in this pass or a follow-up plan.

---

## 11. Complete Revision 5.1 -> Revision 5.2 Change Map

| Revision 5.1 ([PLAN-anatomy-attachments-R5.1.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.1.md)) | Revision 5.2 ([PLAN-anatomy-attachments-R5.2.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.2.md)) | Exact Correction Applied |
|---|---|---|
| Sec 5.2–5.3 (`origin_F[c] == c`, unaligned `M_B`, `CE-1`–`CE-3`) | Sec 1 (`B1`), Sec 3.3, Sec 5.2–5.3 | Added base-to-target alignment $\Phi_{B \to F}$, relative displacement $\Delta_{\text{rel}}[q] = q - \Phi_{B \to F}(\text{origin\_coord}[q])$, aligned $\widetilde{K}_B(J)$, and relative affine $T_{p,\widetilde{B} \to F}$. |
| Sec 5.1 & 15 (`Branch A` unbounded; falsified Tier-1 theorem, `CE-4`) | Sec 1 (`B2`), Sec 5.1, Sec 10 | Added universal centroid bound `hole_max_centroid_shift = 1.75 < 2.0` across BOTH branches with exact rigid-teleport proof; kept Branch B $d_H^\infty = 1$ + thin-axis. |
| Sec 1 L34, Sec 4.2, Sec 5.3 (`move_segment`, `set`, `T_u`, `shift`, `restore`, `whole_unit`, `CE-5`) | Sec 1 (`B3`), Sec 4.1–4.2, Sec 5.3 | Fixed `move_segment` 100%-occupied $T_u$ & `0px` no-op; added `(0,0)` no-ops; `set`/`fill`/`at` onto empty sets `rigid=False`; separated $T_u$ from `rigid` with consumer table + `recolored_mask`; defined canvas-wide M2 `shift`, forbidden M2 `restore`, and full-$R_F$ `whole_unit` pinning. |
| Sec 4.4 & 8.3 (unspecified M1-in-M2 masks; reserve leak `CE-6`) | Sec 1 (`B4`), Sec 4.4, Sec 8 | Added M1-in-M2 union-vs-same-layer source mask table, `"flip_reserve": true` + `inactive-flip-reserve-segment` + `--allow-reserve` override, and 3 M2 load guards. |
| Sec 3.2 & 3.4 (incomplete mirror symmetry `CE-7`) | Sec 1 (`B5`), Sec 3.2 & 3.4 | Partitioned mirrored metadata into Group A (load-symmetric, `asymmetric-mirror-contract`) vs Group B (resolved via $\sigma_u$, incl. `move_part` pin-skip & runtime overlap/separation conflict). |
| Sec 6.1 & 6.5 (`..`/symlink escape `CE-8`; `manifest.json` `pivot`/`direction` mismatch) | Sec 1 (`B6`), Sec 6 | Added per-artifact `trusted_root` + symlink containment (`path-escapes-trusted-root`), aligned `manifest.json` `pivot`/`direction` with `anim.py`, added uniqueness/self-ref/`bool`-int/bounds/62-capacity checks. |
| Sec 6.8, 7, 10 (`91` codes; missing 2 frozen params; `--ignore lock-invalidated` `CE-9`; single `M1` commit) | Sec 1 (`B7`), Sec 6.6, Sec 7 (`104` codes), Sec 9 | Added all 10 Tier-3 params to `anatomy_params_frozen.json`, strict `tests/test_evals.py` parity/coverage/no-override checks, non-ignorable `LockError`, and 3 auditable direct-`main` `M1a`/`M1b`/`M1c` commits + rollback notes. |
