# Final Bounded Review Amendment — Pixelsmith Anatomy & Attachments (`R5.5-final`)

> **Target Document (Preserved Untouched)**: [PLAN-anatomy-attachments-R5.5-final.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.5-final.md) (`SHA256: FD159169BA9DBD2B400177342BB405E609388D610A75AD2D2AF0E5D75378809A`)
> - **Scope**: Bounded specification-only amendment resolving independent review **Findings A, B (`B1` & `B2`), C, and D**. Does not create an R5.6 redesign and leaves [PLAN-anatomy-attachments-R5.5.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.5.md) (`SHA256: 6247C6BEA20F4EF25AEF66B27A04724EB21B6368E57BB67AD7ED8AFB70E2CA97`), [PLAN-anatomy-attachments-R5.5-final.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.5-final.md), and all source code, tests, CLI, `SKILL.md`, and fixtures untouched.
> - **Locked Decisions Preserved Unchanged**: `M1 -> M2 -> M3-A` 3-level architecture; M3-B `.aseprite` deferred to a separate future plan; five sequential commits directly on `main` (`M1a` -> `M1b` -> `M1c` -> `M2` -> `M3`, zero branches/worktrees/pushes); `examples/tree_enemy/master_x4.png` untracked; all **10** frozen Tier-3 parameters unchanged verbatim; **`111`** audited error/lint codes unchanged (`0` new codes required); total paired regression count accurately updated from `103` -> **`107`** (`88` R5.4 + `19` `R55-01`–`R55-19`).
> - **Evidence Discipline**: Distinguishes **mathematical derivation**, **static document audit** (`audit_r5_5_amendment_doc.py`), **scratch simulation** (`verify_r5_5_amendment_math.py`), and **direct fixture/schema inspection**. No repository source code or `pytest` test suite was executed during this specification-only amendment.

---

## 1. Finding A (BLOCKER) — M2 Displaced-Part Ownership & `rigid` Invariant

### 1.1 Exact Answers to All Eight Normative Questions
1. **Canonical pixel representation after M2 overwrite**: In M2 Multi-Layer Mode there is no `history_under` stack and no `restore` command (`restore-in-multilayer-forbidden`). Overwriting `(C_L[p], P_L[p], S_L[p])` owned by displaced part $V$ on declared layer $L$ permanently removes $V$'s pixel at $(L, p)$ without performing any automatic cross-layer transfer. Under `rigid_pre[V] == True`, the displaced canonical coordinate is $q_0 = (T_V^{(F)})^{-1}(p) \in M_0(\sigma_V^{(F)})$.
2. **Preservation via another declared layer (canonical-coordinate test, NEVER raw pixel counts)**: Canonical pixel $q_0$ remains represented for $V$ at $p = T_V^{(F)}(q_0)$ **if and only if** another declared layer $L' \ne L$ already genuinely owns $V$ at the exact coordinate $p$ on the post-operation grid ($P_{L',\text{post}}[p] = V$, respecting $\pi(S_{L',\text{post}}[p]) = V$). No automatic cross-layer copy or transfer ever occurs.
3. **Visible vs invisible layer treatment**:
   - Let $D_{\text{disp}}(V) = \{(L, p) \mid L \in \mathcal{L}_{\text{all}},\; P_{L,\text{pre}}[p] = V \land P_{L,\text{post}}[p] \ne V\}$ be every pixel displaced from part $V$ by an overwrite operation.
   - Define the exact canonical-coordinate preservation predicate:
     $$\operatorname{PreservesCanonicalOwnership}_{M2}(V) \iff \forall (L, p) \in D_{\text{disp}}(V):\; \begin{cases} \exists L' \in \mathcal{L}_{\text{vis}}:\; P_{L',\text{post}}[p] = V & \text{if } L \in \mathcal{L}_{\text{vis}} \\ \exists L' \in \mathcal{L}_{\text{all}}:\; P_{L',\text{post}}[p] = V & \text{if } L \notin \mathcal{L}_{\text{vis}} \end{cases}$$
   - *Rationale*: Destroying a visible pixel $(L \in \mathcal{L}_{\text{vis}})$ breaks visible bijection $M^{\text{union}}_F(V) = T_V^{(F)}(M_0(\sigma_V^{(F)}))$ unless another **visible** layer $L' \in \mathcal{L}_{\text{vis}}$ still owns $V$ at $p$ (an invisible layer `visible: false` CANNOT rescue a destroyed visible pixel!). Destroying a pixel on an **invisible** layer ($L \notin \mathcal{L}_{\text{vis}}$) breaks $\mathcal{L}_{\text{all}}$ bijection unless another declared layer $L' \in \mathcal{L}_{\text{all}}$ still owns $V$ at $p$.
4. **When `rigid_F[V]` MUST become `False`**:
   - On any M2 `--over` overwrite (`move --over`, `copy --over`, `move_part --over`, `move_segment --over`) displacing `V != U`: if `not rigid_pre[V]` OR `not PreservesCanonicalOwnership_M2(V)`, set **`rigid_F[V] = False`**.
   - On any direct shape/ownership edit (`set .`, `fill .`, `replace A .`, `own B --reown` onto `V`, partial `move` of `V`, `V == U` collision, or segment invalidation/change): **unconditionally set `rigid_F[V] = False`**.
5. **`T_V` preservation**: When `V` is displaced by another part `U`'s overwrite, **`T_V^{(F)}` remains UNCHANGED** even when `rigid_F[V]` transitions to `False` (`V` did not translate; keeping `T_V^{(F)}` preserves its Tier-2 bulk reference for surviving pixels while `rigid_F[V] = False` blocks rigid-only consumers).
6. **M1 `history_under` vs M2 multi-layer underpainting**:
   - In **M1 Flat Mode**, `--over` by `U != V` pushes canonical $\sigma_V^{(F)}$ onto LIFO `history_under_F[p]` and preserves `color_rev[σ_V^(F)][q_0]` + `rigid_F[V]` (so `restore <V>` can recover $p$).
   - In **M2 Multi-Layer Mode**, cross-layer underpainting belongs on separate layers (zero same-layer collision); same-layer `--over` destructively overwrites layer $L$, has NO `history_under`, and preserves `rigid_F[V]` ONLY via $\operatorname{PreservesCanonicalOwnership}_{M2}(V)$.
7. **Same `PartGrid` owner `V` with changed/invalidated `SegmentGrid`**: Because `layers.json` enforces `<= 1` segment per `(part, layer)` (`duplicate-part-segment-on-layer`) and $\pi(S_{L,k}[p]) \equiv P_{L,k}[p]$ (`segment-part-mismatch`), any operation attempting $\pi(S_{L,\text{post}}[p]) \ne P_{L,\text{post}}[p]$ is rejected pre-commit (`LayerError("segment-part-mismatch")` / `PatchError("part-not-on-layer")`). Any operation that leaves `P_{L,\text{post}}[p] == V` while writing `S_{L,\text{post}}[p] = -2` (`UNKNOWN` -> `WARN [unowned-segments]`), activating an inactive `flip_reserve` segment via `own V --allow-reserve`, or otherwise mutating $S_{L,\text{post}}[p] \ne S_{L,\text{pre}}[p]$ **MUST set `rigid_F[V] = False`**.
8. **Atomic staging & commit across ALL affected parts (`U` and every displaced `V`)**: Every mutating command (`move`, `copy`, `move_part`, `move_segment`, `set`, `fill`, `at`, `replace`) executes in 5 atomic stages: (1) snapshot pre-op grids, histories, `T`, `sigma`, `rigid`; (2) run ALL syntax, guard (`--reown`, `--allow-reserve`), segment-mapping, bounds (`move-out-of-bounds`), and collision checks before mutating any state; (3) stage complete post-op grids `(C_L', P_L', S_L', prov_L', origin_L')` and M1 `(history_under', VacatedLedger', color_rev')`; (4) stage `(T', rigid')` for **every moving part `U` AND every displaced part `V`** (evaluating $\operatorname{PreservesCanonicalOwnership}_{M2}(V)$ on staged `P_L'` and segment-change checks); (5) commit all staged grids, histories, `T'`, and `rigid'` together atomically (any error at Step 2 aborts with zero mutation to either `U` or `V`).

### 1.2 Exact Replacement Normative Text (Amending `R5.5-final` Sections 4.1 & 4.2)

> **Replace the "Enforceable `rigid_F[u] == True` Bijection Contract" bullet in `R5.5-final` Section 4.1 ([L186](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.5-final.md#L186)) with:**
> - **Enforceable `rigid_F[u] == True` Bijection Contract & Displaced-Part Rule (Finding A)**: Every $q_0 \in M_0(\sigma_u^{(F)})$ maps via $T_u^{(F)}(q_0)$ to an in-bounds coordinate $p$ owned by $u$ (in M1: visibly owned $P_F[p] = u$ or transiently tracked in `history_under_F`/`VacatedLedger_F` with exact `color_rev[σ_u^(F)][q_0]`; in M2: owned on at least one declared layer $\exists L \in \mathcal{L}_{\text{all}}: P_{L,F}[p] = u$ and, for every Frame-0 visible pixel, owned on at least one visible layer $\exists L \in \mathcal{L}_{\text{vis}}: P_{L,F}[p] = u$), with no pixel outside $T_u^{(F)}(M_0(\sigma_u^{(F)}))$ belonging to $u$. On any M2 same-layer `--over` overwrite (`move --over`, `copy --over`, `move_part --over`, `move_segment --over`) displacing part `V != U`, let $D_{\text{disp}}(V) = \{(L, p) \mid P_{L,\text{pre}}[p] = V \land P_{L,\text{post}}[p] \ne V\}$: `rigid_F[V]` stays `True` **iff** `rigid_pre[V]` was `True` AND for every $(L, p) \in D_{\text{disp}}(V)$ another layer preserves $V$ at $p$ ($\exists L' \in \mathcal{L}_{\text{vis}}: P_{L',\text{post}}[p] = V$ if $L \in \mathcal{L}_{\text{vis}}$, else $\exists L' \in \mathcal{L}_{\text{all}}: P_{L',\text{post}}[p] = V$); otherwise **`rigid_F[V] = False`** while $T_V^{(F)}$ stays unchanged. Any direct erasure, `--reown`, `V == U` collision, or segment change/invalidation ($S_{L,\text{post}}[p] \ne S_{L,\text{pre}}[p]$ or $S_{L,\text{post}}[p] < 0$) unconditionally sets `rigid_F[V] = False`. Whenever `rigid_F[u] == False`, `restore` is forbidden (`PatchError("restore-stale")`), while `T_u^{(F)}` remains a Tier-2 bulk reference.
>
> **Append to the Section 4.2 introductory note ([L189](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.5-final.md#L189)) and apply across `move`, `copy`, `move_part`, `move_segment`, `set`/`fill`/`at`, and `replace` rows ([L195-L204](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.5-final.md#L195-L204)):**
> All mutating operations stage `(C_L', P_L', S_L', prov_L', origin_L', T', rigid')` for **every moving part `U` and every displaced part `V`** and commit atomically; any preflight error (`move-out-of-bounds`, collision, `--reown`, `--allow-reserve`, `segment-part-mismatch`) leaves all grids, `T`, and `rigid` unchanged for both `U` and `V`. In M2, `move --over`, `copy --over`, `move_part --over`, and `move_segment --over` NEVER push to `history_under` and ALWAYS evaluate $\operatorname{PreservesCanonicalOwnership}_{M2}(V)$ on every displaced part `V` (setting `rigid_F[V] = False` while leaving $T_V^{(F)}$ unchanged whenever any displaced pixel loses its canonical layer representation).

### 1.3 Positive & Negative Counterexamples (Verified in `verify_r5_5_amendment_math.py`)
- **Positive**: Split part `V` owns `(2, 2)` on both visible `body` and visible `back`; `move_segment --over` on `body` overwrites `(2, 2)` with `U` -> `(2, 2)` remains owned by `V` on visible `back` -> `rigid_F[V]` preserved (`True`).
- **Negative**: (a) `V` owns `(2, 2)` on visible `body` ONLY (or on visible `body` + invisible `ref_inv` only) -> `move_segment --over` overwrites `(2, 2)` on `body` -> visible canonical pixel lost -> `rigid_F[V] = False`, `T_V` unchanged; (b) `move_part --over` hits `move-out-of-bounds` on its second pixel -> atomic abort leaves BOTH `U` and displaced `V` (`C, P, S, T, rigid`) 100% unchanged.

---

## 2. Finding B (BLOCKER) — Authoritative Definitions of `R_eff(ov, F)` & Restore `p_src`

### 2.1 `B1` — Authoritative `R_eff(ov, F)` Formula (Zero Invented Schema Fields)
1. **Per-array accepted `coordinate_space` enums** (reconciling R5.2/R5.4/R5.5-final using ONLY existing enums; any other value raises `AnatomyError("invalid-coordinate-space")`):
   - `joints.pin_policy`: `{"world_master"}`
   - `overlaps[]`: `{"behind_master", "occluder_master", "world_master"}` *(where `"occluder_master"` requires `ov.occluder` to be a single part ID, NOT a `group:<gid>` -> else `AnatomyError("invalid-coordinate-space")`)*
   - `occlusions[]`: `{"occluder_master", "part_master", "world_master"}`
   - `cavities[]`: `{"part_master", "world_master"}`
2. **Exact `R_eff(ov, F)` evaluation**:
   - **Step 1 (Active selection)**: Overlap rule `ov` is active on frame $F$ (frame ID `fid`, where Frame 0 in `anatomy check` matches `{"f0", "master"}`) iff `ov.frames == "all"` OR `fid ∈ ov.frames`. If inactive, `ov` does not apply ($R_{\text{eff}}(\text{ov}, F) = \emptyset$).
   - **Step 2 (Canonical-to-current ID resolution)**:
     $$\text{behind}_F(\text{ov}) = (\sigma^{(F)})^{-1}(\text{ov}.\text{behind}), \qquad \text{occluders}_F(\text{ov}) = \big\{(\sigma^{(F)})^{-1}(u_0) \;\big|\; u_0 \in \operatorname{expand}(\text{ov}.\text{occluder})\big\}$$
   - **Step 3 (Coordinate-space transform)**: For Frame-0 rectangle `ov.region` $= [x, y, w, h]$ (validated inside `[0..W, 0..H]` at load time via `rect-out-of-bounds`) and affine map $T = (s_x, t_x, t_y)$ where $T([x,y,w,h]) = [x+t_x, y+t_y, w, h]$ if $s_x = +1$ else $[t_x-(x+w-1), y+t_y, w, h]$:
     $$R_{\text{raw}}(\text{ov}, F) = \begin{cases} T_{\text{behind}_F(\text{ov})}^{(F)}(\text{ov}.\text{region}) & \text{if } \text{coordinate\_space} = \text{"behind\_master"} \\ T_{\text{occ}_F}^{(F)}(\text{ov}.\text{region}) & \text{if } \text{coordinate\_space} = \text{"occluder\_master"} \;\;(\text{single } \text{occ}_F \in \text{occluders}_F) \\ [x, y, w, h] & \text{if } \text{coordinate\_space} = \text{"world\_master"} \land s_{\text{canvas}}^{(F)} = +1 \\ [W - (x + w),\; y,\; w,\; h] & \text{if } \text{coordinate\_space} = \text{"world\_master"} \land s_{\text{canvas}}^{(F)} = -1 \end{cases}$$
   - **Step 4 (Canvas bounds clipping — NEVER rejected at runtime)**: Writing $R_{\text{raw}}(\text{ov}, F) = [rx, ry, rw, rh]$, clip strictly to canvas pixel coordinates `[0..W-1] × [0..H-1]`:
     $$R_{\text{eff}}(\text{ov}, F) = \big\{(px, py) \in \mathbb{Z}^2 \;\big|\; \max(0, rx) \le px < \min(W, rx + rw) \;\land\; \max(0, ry) \le py < \min(H, ry + rh)\big\}$$
     *(Returns $\emptyset$ if shifted completely outside the canvas.)*
   - **Step 5 (Single shared consumer definition)**: This exact pixel set $R_{\text{eff}}(\text{ov}, F)$ is used identically by **`E_ov_0(p)`** (Section 4.3), **`edge_exempt(u, q, v, r)`** (Section 5.4), **`stack_exempt(u, v, q)`** (Section 5.4), and **`ValidInteriorSupport_{L,F}`** (Section 5.1). *(Identical clipped pixel-set conversion applies to `occlusions[]` and `cavities[]` under their respective declared `coordinate_space` anchors.)*

### 2.2 `B2` — Authoritative Restore `p_src` Derivation, Verification & Error Precedence
- **Mathematical verification against $T$, $\sigma$, and $\Phi$**:
  - For `restore <U> from <S> [in R]` on target Frame $F$ (with base frame $B = \text{fs.base}$ and source frame $S$), let $u_0 = \sigma_U^{(F)}$, $u_S = (\sigma^{(S)})^{-1}(u_0)$, and $u_B = (\sigma^{(B)})^{-1}(u_0)$.
  - Because `rigid_F[U] == True` ensures $T_U^{(F)}$ maps Frame-0 canonical pixels $q_0 \in M_0(u_0)$ bijectively to Frame-$F$ coordinates $p = T_U^{(F)}(q_0)$, and `rigid_S[u_S] == True` ensures $T_{u_S}^{(S)}$ maps the **same** $q_0 \in M_0(u_0)$ bijectively to Frame-$S$ coordinates $p_{\text{src}} = T_{u_S}^{(S)}(q_0)$:
    $$q_0 = \big(T_U^{(F)}\big)^{-1}(p) = \big(s_x^{(F)}(p_x - t_x^{(F)}),\; p_y - t_y^{(F)}\big), \qquad p_{\text{src}} = T_{u_S}^{(S)}(q_0) = \big(s_x^{(S)} q_{0,x} + t_x^{(S)},\; q_{0,y} + t_y^{(S)}\big)$$
    $$p_B = T_{u_B}^{(B)}(q_0) = \big(s_x^{(B)} q_{0,x} + t_x^{(B)},\; q_{0,y} + t_y^{(B)}\big)$$
  - *Consistency proof*: (1) When $s_x^{(F)} = s_x^{(S)} = +1$, $p_{\text{src}} = p - t^{(F)} + t^{(S)}$; (2) when $s_x^{(F)} = -1, s_x^{(S)} = +1$, $q_0$ un-mirrors $p$ to canonical Frame-0 space and $u_S = u_0$ addresses the unflipped source part; (3) when $s_x^{(F)} = s_x^{(S)} = -1$, the two reflections cancel cleanly yielding $p_{\text{src}} = (p_x + t_x^{(S)} - t_x^{(F)},\; p_y + t_y^{(S)} - t_y^{(F)})$; (4) $\Delta_{\text{rel}}[p] = p - \Phi_{B \to F}(p_B) = T_U^{(F)}(q_0) - \widetilde{T}_U^{(B)}(q_0)$, matching `B1`/`B3` identically across all 8 $(s_S, s_B, s_F)$ parities.
- **Exact Validation Order & Error Precedence (atomic before ANY write)**:
  1. Mode check: M2 Multi-Layer Mode -> **`PatchError("restore-in-multilayer-forbidden")`**.
  2. ID checks: unknown `<U>` -> **`PatchError("unknown-part-in-patch")`**; unknown `<S>` -> **`PatchError("unknown-restore-source")`**.
  3. Target set check: $V_U = \emptyset$ -> **`PatchError("restore-empty-target")`**.
  4. Rigidness check: `not rigid_F[U]` OR `not rigid_S[u_S]` -> **`PatchError("restore-stale")`**.
  5. Per-pixel validation for every $p \in V_U$:
     - (a) Ambiguous empty-stack overlap (`history_under_F[p] == [] ∧ |E_ov_0(p)| > 1`) -> **`PatchError("restore-stale")`**.
     - (b) Canonical membership: $q_0 = (T_U^{(F)})^{-1}(p) \notin M_0(u_0)$ -> **`PatchError("restore-stale")`**.
     - (c) Source bounds & ownership: $p_{\text{src}} = T_{u_S}^{(S)}(q_0)$; if $p_{\text{src}} \notin [0..W-1]\times[0..H-1]$ OR $C_S[p_{\text{src}}] < 0$ OR $P_S[p_{\text{src}}] \ne u_S$ -> **`PatchError("restore-source-not-owner")`**.
     - (d) Color revision parity: $\text{color\_rev}_F[u_0][q_0] \ne \text{color\_rev}_S[u_0][q_0]$ -> **`PatchError("restore-stale")`**.
     - (e) Base origin bounds: $p_B = T_{u_B}^{(B)}(q_0)$; if $p_B \notin [0..W-1]\times[0..H-1]$ -> **`PatchError("restore-stale")`** *(unreachable under valid `rigid` bijection, explicitly guarded)*.
  6. Atomic commit across all $p \in V_U$: $C_F[p] = C_S[p_{\text{src}}]$, $P_F[p] = U$, `origin_coord_F[p] = p_B`, `prov_F[p] = BASE_STATIONARY` if ($p_B = p \land s_{\text{step}} = +1$) else `DISPLACED`, pop one entry from `history_under_F[p]` if non-empty, mark `VacatedLedger_F[p] = OCCUPIED`.

### 2.3 Exact Replacement Normative Text (Amending `R5.5-final` Sections 4.2, 4.3, 5.4 & 6.1)
> - **Section 4.3 ([L209](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.5-final.md#L209))**: Replace the inline `R_eff(ov)` reference with the 4-step `R_eff(ov, F)` formula from Section 2.1 above (`E_ov_0(p) = {ov.behind_0 | ov active on F ∧ p ∈ R_eff(ov, F)}`), and explicitly bind `R_eff(ov, F)` as the sole shared region definition for `E_ov_0`, `edge_exempt`, `stack_exempt`, and `ValidInteriorSupport`.
> - **Section 4.2 Row 13 (`restore`, [L205](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.5-final.md#L205)) & Section 4.3 ([L224](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.5-final.md#L224))**: Insert the explicit $q_0 = (T_U^{(F)})^{-1}(p)$, $p_{\text{src}} = T_{u_S}^{(S)}(q_0)$, $p_B = T_{u_B}^{(B)}(q_0)$ equations and exact 6-step validation precedence from Section 2.2 above.
> - **Section 6.1 #5 ([L327](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.5-final.md#L327))**: Replace the single flat enum list with the per-array accepted `coordinate_space` sets from Section 2.1 #1 above.

### 2.4 Positive & Negative Counterexamples (Verified in `verify_r5_5_amendment_math.py`)
- **Positive**: `R_eff` on `[13,2,3,2]` translated `+(2,0)` on `16x12` clips cleanly to `{(15,2),(15,3)}`; `p_src` maps `q_0=(3,4)` accurately across (1) no flip with different shifts `+(2,1)` vs `+(5,-2)` -> `(8,2)`, (2) single flip -> `(3,4)`, and (3) double flip with different shifts `(-1,15,0)` vs `(-1,17,1)` -> `(14,5)`.
- **Negative**: `p_src = (-1, 4)` (out-of-bounds) or `P_S[3,4] = 99 != u_S` -> `PatchError("restore-source-not-owner")`; `"occluder_master"` paired with `"group:right_arm"` -> `AnatomyError("invalid-coordinate-space")`.

---

## 3. Finding C (MAJOR) — Two-Endpoint Pairwise Depth-Unshielded Parent/Joint Contact

### 3.1 Why Same-Part Continuity (`G_k`) Differs From Cross-Part Parent Contact
In same-part continuity $G_k(u, c_u)$ (`R55-F2`), a single anatomical ribbon (`wrap_vine`) may emerge from hidden underpaint behind an edge into open air (`endpoint-OR` on `BlockedBetween`). Between **two distinct anatomical parts** (child $u$ on layer $L_u$ at $q_u$ and parent $p$ on layer $L_p$ at $q_p$, $u \ne p$), blindly using `endpoint-OR` is **unsound**: when the **lower-$z$** part sits behind an opaque foreign intermediate layer $L_m$ ($z_{L_{\text{lo}}} < z_{L_m} < z_{L_{\text{hi}}}$) at $q_{\text{lo}}$, $L_m$ sits directly ON TOP of $(L_{\text{lo}}, q_{\text{lo}})$ and visibly separates it from $(L_{\text{hi}}, q_{\text{hi}})$ (the composite shows $L_m$ touching $L_{\text{hi}}$, NOT $L_{\text{lo}}$!). Conversely, requiring `endpoint-AND` would falsely reject a valid contact where the higher-$z$ part reaches over the edge of $L_m$ to touch an unshielded lower-$z$ part in open air at $q_{\text{lo}}$.

### 3.2 Authoritative Two-Endpoint Predicate `PairContactUnshielded_k`
For child node $(L_u, q_u) \in V_k(u)$ and parent node $(L_p, q_p) \in V_k(p)$ ($L_u, L_p \in \mathcal{L}_{\text{vis}}$, $u \ne p$, joint connectivity $c_J \in \{4, 8\}$):
1. Define the single-coordinate foreign intermediate blocker between layers $L_{\text{lo}}, L_{\text{hi}} \in \mathcal{L}_{\text{vis}}$ ($z_{L_{\text{lo}}} < z_{L_{\text{hi}}}$) for pair $\{u, p\}$:
   $$\operatorname{ForeignBetween}_k(q;\; L_{\text{lo}}, L_{\text{hi}},\; u, p) \iff \exists L_m \in \mathcal{L}_{\text{vis}}:\; z_{L_{\text{lo}}} < z_{L_m} < z_{L_{\text{hi}}} \;\land\; C_{L_m,k}[q] \ge 0 \;\land\; P_{L_m,k}[q] \notin \{u, p\}$$
2. Define the exact two-endpoint contact predicate **`PairContactUnshielded_k((L_u, q_u), (L_p, q_p); u, p, c_J)`**:
   - **Same layer ($L_u = L_p$)**: `True` iff $q_p \in N_{c_J}(q_u)$.
   - **Cross layer ($L_u \ne L_p$)**: Let $(L_{\text{lo}}, q_{\text{lo}})$ be the lower-$z$ endpoint and $(L_{\text{hi}}, q_{\text{hi}})$ be the higher-$z$ endpoint ($z_{L_{\text{lo}}} < z_{L_{\text{hi}}}$):
     - Require spatial contact: $q_u = q_p$ (stacked overlap) **OR** $q_p \in N_{c_J}(q_u)$ (adjacent contact).
     - Require the **lower-$z$ endpoint $q_{\text{lo}}$** to be unshielded between $L_{\text{lo}}$ and $L_{\text{hi}}$:
       $$\operatorname{PairContactUnshielded}_k\big((L_u, q_u), (L_p, q_p);\; u, p, c_J\big) \iff (q_u = q_p \lor q_p \in N_{c_J}(q_u)) \;\land\; \neg\operatorname{ForeignBetween}_k(q_{\text{lo}};\; L_{\text{lo}}, L_{\text{hi}},\; u, p)$$
   - *(Note: When $q_u = q_p = q$, $q_{\text{lo}} = q$, so both cases unify cleanly into inspecting intermediate visible layers $z_{L_{\text{lo}}} < z_{L_m} < z_{L_{\text{hi}}}$ strictly at $q_{\text{lo}}$!)*

### 3.3 Complete 9-Case (11-Row) Truth Table (Verified in `verify_r5_5_amendment_math.py`)

| Case | Contact Geometry & Blocker State | $z$-Order & $q_{\text{lo}}$ | `FB(q_u)` | `FB(q_p)` | Result | Exact Visual / Shielding Justification |
|---|---|---|---|---|---|---|
| **1** | Same-coord ($q_u = q_p$), no blocker | $z_u \ne z_p$, $q_{\text{lo}}=q$ | `False` | `False` | **`True`** | Direct stacked overlap with zero foreign intermediate layer (e.g., `front_arms` over `body` underpaint). |
| **2** | Same-coord ($q_u = q_p$), foreign opaque intermediate layer | $z_u \ne z_p$, $q_{\text{lo}}=q$ | `True` | `True` | **`False`** | Foreign opaque layer sits strictly between $L_{\text{lo}}$ and $L_{\text{hi}}$ at $q$, shielding them apart. |
| **3** | Adjacent ($q_p \in N_{c_J}(q_u)$), no blocker at either endpoint | $z_u \ne z_p$ | `False` | `False` | **`True`** | Both endpoints unshielded; genuine visible adjacency across seam. |
| **4a** | Adjacent, blocker ONLY at child $q_u$ (**child ABOVE parent**) | $z_u > z_p$, $q_{\text{lo}}=q_p$ | `True` | `False` | **`True`** | Foreign layer is BEHIND higher child at $q_u$ and ABSENT over lower parent at $q_p$: both are visibly adjacent! |
| **4b** | Adjacent, blocker ONLY at child $q_u$ (**child BELOW parent**) | $z_u < z_p$, $q_{\text{lo}}=q_u$ | `True` | `False` | **`False`** | Foreign layer sits ON TOP of lower child at $q_u$, burying it from higher parent at $q_p$ (shielded!). |
| **5a** | Adjacent, blocker ONLY at parent $q_p$ (**parent ABOVE child**) | $z_u < z_p$, $q_{\text{lo}}=q_u$ | `False` | `True` | **`True`** | Foreign layer is BEHIND higher parent at $q_p$ and ABSENT over lower child at $q_u$: both are visibly adjacent! |
| **5b** | Adjacent, blocker ONLY at parent $q_p$ (**parent BELOW child**) | $z_u > z_p$, $q_{\text{lo}}=q_p$ | `False` | `True` | **`False`** | Foreign layer sits ON TOP of lower parent at $q_p$, burying it from higher child at $q_u$ (shielded!). |
| **6** | Adjacent, blockers at BOTH endpoints | $z_u \ne z_p$ | `True` | `True` | **`False`** | Lower endpoint $q_{\text{lo}}$ is shielded by foreign opaque intermediate layer. |
| **7** | Intermediate layer owned by child $u$ OR parent $p$ | $z_u \ne z_p$ | `False` | `False` | **`True`** | $P_{L_m,k}[q_{\text{lo}}] \in \{u, p\}$ is not a foreign blocker -> contact allowed. |
| **8** | Intermediate layer owned by unrelated opaque part $w \notin \{u, p\}$ at $q_{\text{lo}}$ | $z_u \ne z_p$ | (`True` if $q_u=q_{\text{lo}}$) | (`True` if $q_p=q_{\text{lo}}$) | **`False`** | Foreign part $w$ physically shields lower endpoint $q_{\text{lo}}$. |
| **9** | Intermediate layer has `visible: false` | $z_u \ne z_p$ | `False` | `False` | **`True`** | Invisible layers ($L_m \notin \mathcal{L}_{\text{vis}}$) never render and never shield visible contact. |

### 3.4 Uniform Consumer Binding & Exact Replacement Text (Amending `R5.5-final` Sections 4.4 & 5.2–5.4)
> **Replace the `BlockedBetweenPair_k` sentence in `R5.5-final` Section 4.4 ([L236](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.5-final.md#L236)) and update consumer references in Sections 4.4 ([L242](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.5-final.md#L242)), 5.2 ([L268, L272](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.5-final.md#L268-L272)), 5.3 ([L284](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.5-final.md#L284)), and 5.4 ([L299](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.5-final.md#L299)):**
> Replace single-coordinate `BlockedBetweenPair_k` with the two-endpoint predicate **`PairContactUnshielded_k((L_u, q_u), (L_p, q_p); u, p, c_J)`** (Section 3.2 above) uniformly across **all five consumers**:
> 1. **`B1` (`socket_moved`)**: $\widetilde{\mathcal{K}}_B(J)$ and $\operatorname{socket\_contacts}_{J_0}(\widetilde{V}_B(u), \widetilde{\mathcal{K}}^{\text{eff}}_F(J))$ count edges satisfying `PairContactUnshielded`.
> 2. **`joint-gap`**: Counts edges between $V_F(u)$ and $V_F(p)$ satisfying `PairContactUnshielded_F(..., c_J)` against $J_0.\text{min\_contact\_edges}$.
> 3. **`wrong-contact-zone`**: Evaluates `PairContactUnshielded_F` edges whose parent endpoint $q_p \in T_p^{(F)}(J_0.\text{allowed\_contact})$.
> 4. **`C4` parent contact**: Cross-layer component $C_i \subseteq M_{L_u,F}(u)$ has valid parent contact iff $\exists q_u \in C_i, (L_p, q_p) \in V_F(p)$ satisfying `PairContactUnshielded_F((L_u, q_u), (L_p, q_p); u, p, c_J)`.
> 5. **`B3` Invariant 2 & `tip_contact` parent-contact checks**: Component $K \subseteq \mathcal{R}^*_F(u)$ directly contacts $\widetilde{\mathcal{K}}^{\text{eff}}_F(J)$ iff $\exists (L_u, q_u) \in K, (L_p, q_p) \in \widetilde{\mathcal{K}}^{\text{eff}}_F(J)$ satisfying `PairContactUnshielded_F((L_u, q_u), (L_p, q_p); u, p, c_J)`.

---

## 4. Finding D (MAJOR) — Ancestor-Path Symlink Protection for M3 `isolated_export_root`

### 4.1 Deterministic Ancestor-Path Policy & Narrow OS Alias Allowlist
1. **Normalize lexical path**: Compute `out_abs = Path(os.path.abspath(out_dir))` (never dereferences symlinks). Reject immediately if `out_abs == out_abs.parent` (`SpecError("untrusted-workspace-root")`).
2. **Narrow OS system-alias allowlist (ancestor components strictly above leaf ONLY)**:
   - **macOS (`sys.platform == "darwin"`)**: ONLY root-level system aliases `/tmp` (link target `private/tmp` or `/private/tmp`) and `/var` (link target `private/var` or `/private/var`). Every other symlink (including any user symlink under `/tmp/evil_link`) is **REJECTED**.
   - **Windows (`os.name == "nt"`)**: Drive-letter case differences (`c:\` vs `C:\`) and 8.3 short paths (`RUNNER~1`) are NOT symlinks (`is_symlink() == False` and `os.path.isjunction() == False`). **ZERO** symlink or NTFS-junction exemptions exist on Windows — **every** user symlink and NTFS junction (`is_symlink()` OR `os.path.isjunction()`) along the ancestor chain or leaf is **REJECTED**.
   - **Linux / other POSIX**: **ZERO** symlink exemptions (`/tmp` is a real directory).
3. **Full Ancestor-Chain Walk (Existing AND Newly Created Directories)**:
   - Enumerate all prefix components $P_1, P_2, \dots, P_k = \text{out\_abs}$ strictly below the filesystem root (`/` or `C:\`):
     - For every **existing** prefix $P_i$ ($1 \le i \le k$):
       - Test `is_link = P_i.is_symlink() or (os.name == "nt" and os.path.isjunction(P_i))`.
       - If `is_link` is `True`: reject with **`SpecError("path-escapes-trusted-root")`** UNLESS ($i < k$ AND $P_i$ is in the narrow OS allowlist above). *(The leaf $P_k = \text{out\_abs}$ is NEVER exempt!)*
       - Verify $P_i$ is a directory (`P_i.is_dir()`, else `SpecError("path-escapes-trusted-root")`).
     - For any **non-existing** suffix $P_j, \dots, P_k$: create directories **one component at a time** (`os.mkdir(P_m)` sequentially, NEVER blind `makedirs`), immediately verifying `P_m.is_dir() and not P_m.is_symlink()` (and `not os.path.isjunction(P_m)` on Windows) after each step.
4. **Resolve, Reject Filesystem Root & Verify All Descendants**:
   - Compute `isolated_export_root = out_abs.resolve(strict=True)`; reject if `isolated_export_root == isolated_export_root.parent` (`SpecError("untrusted-workspace-root")`).
   - Before writing any subdirectory (`layers/`, `layers/<id>/`, `frames/`) or file (`manifest.json`, `*.png`), walk every component strictly below `isolated_export_root` rejecting any symlink/junction (`SpecError("path-escapes-trusted-root")`) and confirming `resolved.is_relative_to(isolated_export_root)`.
   - Post-export internal verification validates `manifest.json` (`0` `..` relative paths, zero symlinked descendants, every resolved PNG inside `isolated_export_root`) and `0px` RGBA composite equivalence.
   - **Zero weakening of input trust**: `trusted_workspace_root` and standalone CLI `manifest.json` checks remain 100% governed by fail-closed `R54-2` (`untrusted-workspace-root` outside a repo without explicit `--workspace-root`).
5. **TOCTOU Operational Hardening & Documented Limitation**:
   - On POSIX: open output files with `os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW` (atomic kernel-level symlink rejection) or write to a same-directory temp file + re-verify `not target.is_symlink()` + atomic `os.replace()`.
   - On Windows: write to a same-directory temp file, verify the destination and parent path via `os.path.realpath` / `is_symlink()` / `isjunction()`, and commit via `os.replace()`.
   - *Documented Limitation*: Without kernel directory-fd pinning (`openat` + `O_NOFOLLOW`, unavailable in Python stdlib on Windows), a concurrent local attacker with write permission inside a shared temp directory (`$env:TEMP`) could theoretically win a sub-millisecond TOCTOU swap between verification and `os.replace()`; high-assurance builds should export to a private per-user directory (mode `0700` / user-only ACL).

### 4.2 Exact Replacement Normative Text (Amending `R5.5-final` Section 6.1 #4)
> **Replace Section 6.1 #4 ([L321-L323](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.5-final.md#L321-L323)) with:**
> 4. **Isolated Export-Output Trust & Ancestor-Symlink Protection (`isolated_export_root` — Finding D, `anim build -o <out_dir>` ONLY)**: Completely separate from `trusted_workspace_root` (never weakens input trust or standalone CLI `manifest.json` checks). Walk EVERY component $P_1, \dots, P_k = \text{Path}(\text{os.path.abspath}(\text{out\_dir}))$ strictly below filesystem root: reject any symlink or Windows NTFS junction (`SpecError("path-escapes-trusted-root")`) unless $i < k$ and $P_i$ is a fixed macOS root alias (`/tmp -> private/tmp`, `/var -> private/var`); create missing suffix directories step-by-step verifying each is a real directory; resolve `isolated_export_root` rejecting filesystem root (`SpecError("untrusted-workspace-root")`); reject any pre-existing symlink/junction on export subdirectories or target files (`path-escapes-trusted-root`); write files using `O_NOFOLLOW` (POSIX) / verified temp-file + `os.replace()` (Windows); and internally verify `manifest.json` (`0` `..` paths strictly inside `isolated_export_root`) and `0px` RGBA composite equivalence.

---

## 5. New Normative Regression Cases (`R55-16`–`R55-19` -> `107` Total Paired Cases)

Updated regression total: **`107` total paired cases** (`88` R5.4 + `15` `R55-01`–`R55-15` + **`4` new suites `R55-16`–`R55-19`**; replaces `103` in `R5.5-final` Section 9.2).

| ID | Finding | Setup | Operation | Expected Result | Expected Code(s) |
|---|---|---|---|---|---|
| **`R55-16`** | Finding A | M2 layers `back` (`vis=True`), `body` (`vis=True`), `front` (`vis=True`), `ref_inv` (`vis=False`), multi-segment part `V`, moving part `U`: (1) `V` only on `body`; (2) `V` at `(2,2)` on both `body` & `back`; (3a) `V` at `(2,2)` on `body` & `ref_inv` only; (3b) `V` at `(2,2)` on `ref_inv` only; (3c) `V` at `(2,2)` on `ref_inv` & `body`; (4) `P_post==V` with `S_post==-2` or `--allow-reserve` or `segment-part-mismatch`; (5) `move_segment --over` displacing multi-segment `V`; (6) `move_part --over` with later OOB pixel | Execute M2 `--over` / segment write / failing move | (1) `rigid[V]=False`, `T_V` unchanged; (2) `rigid[V]=True` preserved; (3a) `rigid[V]=False` (invisible cannot save visible); (3b) `rigid[V]=False`; (3c) `rigid[V]=True`; (4) `rigid[V]=False` (or pre-commit reject on mismatch); (5) `rigid[V]` evaluated via canonical test across remaining segments; (6) atomic abort leaves BOTH `U` & `V` (`C, P, S, T, rigid`) 100% unchanged | (4) `WARN [unowned-segments]` / `LayerError("segment-part-mismatch")`; (6) `PatchError("move-out-of-bounds")` |
| **`R55-17`** | Finding B | (a) `overlaps[]` in `"behind_master"` (edge-shifted `[13,2,3,2] + (2,0)` on `16x12`), `"occluder_master"` (single part vs `group:`), `"world_master"` (flipped); (b) M1 `restore <U> from <S>` with: (1) no flip, `T_F=+(2,1)` vs `T_S=+(5,-2)`; (2) single relative flip; (3) both `F` & `S` mirrored with `t_F != t_S`; (4) `p_src` out-of-bounds; (5) `P_S[p_src] != u_S` | Evaluate `R_eff(ov, F)` across `E_ov_0`/`edge_exempt`/`stack_exempt`, and execute `restore` | (a) Edge box clips to `{(15,2),(15,3)}`, all spaces transform cleanly, group + `occluder_master` rejected; (b) Cases (1)–(3) restore exact source color & `origin_coord=p_B`; Cases (4)–(5) rejected before write | (a) `AnatomyError("invalid-coordinate-space")` on group; (b) (1)–(3) `OK`; (4)–(5) `PatchError("restore-source-not-owner")` |
| **`R55-18`** | Finding C | M2 3-layer stack `(Lu, Lm, Lp)` covering all 9 truth-table cases (11 sub-rows incl. 4a `z_u>z_p`, 4b `z_u<z_p`, 5a `z_p>z_u`, 5b `z_p<z_u`, same-pair `Lm`, unrelated `Lm`, `Lm.visible=False`) | Evaluate `PairContactUnshielded_k` across `B1` (`socket_moved`), `joint-gap`, `wrong-contact-zone`, `C4` parent contact, and `B3` `tip_contact` Invariant 2 | Cases 1, 3, 4a, 5a, 7, 9 -> `True` (`0` gap / valid contact); Cases 2, 4b, 5b, 6, 8 -> `False` (`WARN [joint-gap]` / `socket_moved` / detached `C4` warning) | Consistent across all 5 validators (`0` warnings on positive rows; `WARN [joint-gap]` / `WARN [wrong-parent]` on shielded rows) |
| **`R55-19`** | Finding D | M3 export `-o` targets: (1) symlinked leaf `/work/ps_m3`; (2) symlinked parent `/work/evil_link/ps_m3`; (3) nested symlinked ancestor `/work/a/evil_link/b/ps_m3`; (4) OS aliases (macOS `/tmp/ps_m3`, `/var/folders/ab/ps_m3`, Windows `c:/Users/RUNNER~1/.../ps_m3`) vs macOS `/tmp/evil_link/ps_m3`; (5) symlinked layer subdir or PNG; (6) `/` and `C:\`; (7) normal `$env:TEMP\ps_m3`; (8) mocked `Path.resolve()`/`is_symlink()`/`isjunction()` for Windows CI | Run M3-A export & internal manifest verification + standalone CLI manifest check | (1),(2),(3),(4-neg),(5),(8-junction) rejected pre-write; (6) rejected; (4-pos),(7) export & verify `0px` RGBA composite diff; standalone CLI manifest outside repo still requires `--workspace-root` | (1–3,4-neg,5,8-junc) `SpecError("path-escapes-trusted-root")`; (6,standalone) `untrusted-workspace-root`; (4-pos,7) `OK` |

---

## 6. Cross-Section Consistency Table (Complete Audit of `R5.5-final`)

| `R5.5-final` Section | Amendment Applied | Cross-Section Consistency Check Result |
|---|---|---|
| **Sec 1 (`1.1`–`1.5`)** | Findings A–D appended as bounded amendment; locked baseline untouched | `PASS` — 5 direct-`main` commits, M3-A only, M3-B deferred, `master_x4.png` untracked preserved. |
| **Sec 3 (`3.3`–`3.4`)** | Confirmed canonical (`u_0`) vs current (`u_k`) namespaces & affine rect transform match Finding B1/B2 | `PASS` — `q_0 = (T_U^(F))^-1(p)`, `p_src = T_{u_S}^(S)(q_0)`, `p_B = T_{u_B}^(B)(q_0)` consistent with `T`, `sigma`, `Phi`. |
| **Sec 4.1 (`rigid` bijection)** | Amended by Finding A (exact canonical-coordinate test for displaced M2 part `V`; `T_V` unchanged) | `PASS` — Zero overwrite path leaves `rigid[V]` stale; visible vs invisible layer rules aligned with `R55-F3`. |
| **Sec 4.2 (Patch Table & Atomicity)** | Amended by Finding A (atomic staging of `U` + `V`, M2 `--over` displaced-part rule, segment-invalidation rule) & Finding B2 (`p_src` + 6-step precedence) | `PASS` — Every operation (`move`, `copy`, `move_part`, `move_segment`, `set`/`fill`/`at`, `replace`, `restore`) stages & commits `T` & `rigid` for all affected parts atomically. |
| **Sec 4.3 (`VacatedLedger` & `restore`)** | Amended by Finding B1 (`R_eff(ov, F)` single formula) & Finding B2 (`p_src` + validation order) | `PASS` — Zero undefined `R_eff` or `p_src` references; exact error precedence documented. |
| **Sec 4.4 (Composite Stack & Graph)** | Amended by Finding C (two-endpoint `PairContactUnshielded_k` replacing single-coord `BlockedBetweenPair_k`) | `PASS` — Distinct semantics for same-part `G_k` vs cross-part `PairContactUnshielded_k`; zero incompatible 2D union-component calls. |
| **Sec 5.1–5.4 (Validators)** | Amended by Finding B1 (`R_eff(ov, F)` shared by `ValidInteriorSupport`, `edge_exempt`, `stack_exempt`) & Finding C (`PairContactUnshielded_k` across all 5 consumers) | `PASS` — Uniform predicate across `B1`, `joint-gap`, `wrong-contact-zone`, `C4` parent contact, and `B3` `tip_contact` Invariant 2. |
| **Sec 6.1 (Schemas & Trust Roots)** | Amended by Finding B1 (per-array `coordinate_space` sets) & Finding D (full ancestor-chain walk + narrow OS aliases + TOCTOU hardening) | `PASS` — `trusted_workspace_root` & standalone CLI `manifest.json` trust completely unweakened. |
| **Sec 7 (Error Registry)** | Audited all error paths & precedence against existing `111` codes | `PASS` — Exact **`111`** audited codes unchanged (`0` new codes, `0` unregistered mentions). |
| **Sec 9 (`9.2` Regressions)** | Added `R55-16`–`R55-19`; updated paired total `103` -> **`107`** | `PASS` — Zero stale totals; every finding has positive & negative cases with exact IDs & codes. |
| **Sec 10 (Guarantees & Tier-3 Params)** | Added Windows export TOCTOU limitation; verified all 10 Tier-3 constants | `PASS` — All 10 frozen Tier-3 parameters unchanged verbatim. |

---

## 7. Explicit Unresolved Limitations

1. **Windows Export TOCTOU Window (Finding D)**: Python stdlib on Windows lacks POSIX `openat` + `O_NOFOLLOW` directory-fd pinning; while pre-check + step-by-step directory creation + temp-file `os.replace()` blocks static and pre-existing symlink/junction attacks, a concurrent local attacker with write access to a shared `$env:TEMP` directory could theoretically race between check and replace. High-assurance builds should target a private per-user output directory.
2. **Unprivileged Windows CI Symlink Creation**: Because unprivileged Windows raises `OSError` on `os.symlink()`, CI test suites must run both real OS symlink tests (Linux/macOS/elevated Windows) and deterministic mocked `Path.resolve()` / `is_symlink()` / `os.path.isjunction()` tests (`R55-19` Case 8).
3. **Retained R5.5-final Tier-2/Tier-4 Boundaries**: Stationary-socket connected distal stubs (`2A`/`2E-2`) within `area_tolerance`; connected partial remnants carried into a subsequent pure held frame; lateral full-redraw parent shifts (`CE-10a`) & full-row knuckle shifts (`CE-10b`); direct full-grid M1 frames lacking patch provenance; non-rigid `1px`-shifted asymmetric hole merges & `> 1.75px` single-frame hole expansions; `T_u` bulk drift after severe bends (`rigid == False`); and zero-context discipline keeping `anatomy_held_out/` unread prior to `M1c`.

---

`DRAFT — NOT APPROVED FOR PHASE 3 IMPLEMENTATION`
