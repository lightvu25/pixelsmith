# Plan: Semantic Anatomy, Render Layers, Underpainting, and Layered Asset Delivery (`anatomy-attachments` — Revision 5.5)

> **Phase 1 Planning Document — Revision 5.5 (Final Bounded Specification Revision: Addressing Independent Review Findings `R54-1`–`R54-5`)**
> - **Status**: **`DRAFT — NOT APPROVED FOR PHASE 3 IMPLEMENTATION`** (final bounded planning draft returned for human review; no planning decision below is marked `HUMAN APPROVED`).
> - **Preservation Guarantee**: Retains the existing 3-level architecture (`M1` Semantic Anatomy -> `M2` Render Layers & Underpainting -> `M3` Layered PNG & Manifest Export; `.aseprite` M3-B remains deferred to a separate future plan), the five-commit direct-`main` rollout (`M1a` -> `M1b` -> `M1c` -> `M2` -> `M3`; zero branches, worktrees, or pushes), all 10 frozen Tier-3 parameters, and untracked `examples/tree_enemy/master_x4.png`. Leaves [PLAN-anatomy-attachments-R5.4.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.4.md) and all prior plans, assessments, and verification reports untouched.
> - **Evidence Discipline**: Every verification claim below explicitly distinguishes **direct fixture inspection**, **mathematical derivation**, **scratch Python simulation** (`verify_r5_5_math.py`), and **automated document audit** (`audit_r5_5_doc.py`). No repository `pytest` run was executed during this specification-only revision; prior `v0.2.0` test counts (`217` tests / `29` tracked specs / `70`-line `SKILL.md`) are historical baseline context only, not newly re-verified results.

---

## 1. Revision 5.5 Targeted Resolutions (`R54-1`–`R54-5`) & Locked Baseline

### 1.1 `R54-1` — Cross-Layer Contact, Defective Remnants (`R_def`) & Endpoint-Aware Overlaps (BLOCKER)

- **Direct Tree Enemy Fixture Verification (`examples/tree_enemy/master.pgrid`, `128x128`, `6,655` opaque px)**:
  1. **`right_claw_inner` around `[45, 91, 6, 2]` vs `[45, 93, 6, 4]`**: Direct pixel inspection of `master.pgrid` shows `y=91`: `2120.0`, `y=92`: `0110.0`, `y=93`: `0123.0` (`x=45..50`) — column `x=49` is **`.` (transparent)** across ALL THREE rows `y=91..93`, leaving a `2px` horizontal gap between `right_claw_inner` (`x=45..48`) and `trunk` (`x=50`). Thus in Flat Mode, `right_claw_inner` has **ZERO** contact with `trunk` in `[45, 91, 6, 2]`; actual contact occurs exclusively at `(48,93)` (8-adjacent to `(49,94)`) and `(47..48,94..95)` (4-adjacent to `(49,94..95)` and `(47..48,96)`), all inside `ov_right_claw_inner_trunk = [45, 93, 6, 4]` (`18` opaque px). In M2 `layers.json`, `candidate_regions` includes `[45, 91, 6, 6]` only as an underpaint candidate envelope; under `R54-1.2` below, any valid M2 underpaint beneath an attached un-sheared claw at Frame 0 or held frames produces `0` warnings (`R_def == ∅`).
  2. **`root_right` around `y=107` & `ov_right_claw_mid_root` `[36, 100, 7, 7]` (`x=36..42, y=100..106`, `32` opaque px)**: Direct inspection shows bright claw tip `'2'` at `(40, 105)`, dark pixel `'0'` at `(40, 106)`, and `root_right` continuing through `y=107` (`x=30..44`). If `(40, 106)` is assigned to `right_claw_middle` (occluder inside `y=100..106`) and `(40, 107)` to `root_right` (behind at `y=107` outside `y=100..106`), R5.4's one-sided pixel subtraction (`q ∈ R_eff`) exempted `right_claw_middle` while **falsely flagging `root_right`** at `(40, 107)` under role reversal. Under the endpoint-aware rule below, edge `((40, 106), (40, 107))` tests the **occluder endpoint** `(40, 106) ∈ R_eff`, exempting BOTH directions symmetrically without bloating `[36, 100, 7, 7]` into `y=107`, while any stray claw pixel at `(40, 107)` (`p_occ ∉ R_eff`) fails in BOTH directions!
  3. **`ov_right_claw_outer_root` `[30, 103, 5, 4]` (`x=30..34, y=103..106`, `12` opaque px)**: Direct inspection shows `right_claw_outer` (`(30..32,103)`, `(31..33,104)`) contacting `root_right` (`(32..34,105..106)`); all contact endpoints lie cleanly inside `[30, 103, 5, 4]`.

- **Root causes in R5.4**:
  1. `X_stack` required boundary visibility $N_{c_u}(C_i^{\text{vis}}) \cap M^{\text{vis}}_{L_v,F}(v) \ne \emptyset$, allowing an unauthorized stranded claw that completely covered a smaller underlying part to escape stacked-overlap detection.
  2. M2 cross-layer contact checks tested raw unexcused stationary pixels $C_i \cap R^*_{L_u,F}(u) \ne \emptyset$, falsely flagging valid held M2 poses and unmoved claws whose parent socket never moved (`socket_moved == False`, $D_F = \emptyset$).
  3. `overlaps[]` subtracted `R_eff` solely from `q` (the queried side), breaking symmetry when `occluder` and `behind` roles were reversed across a box boundary (`(40,106)` vs `(40,107)`).

- **Normative behavior** (full equations in Sections 5.3–5.4):
  1. **Endpoint-aware `overlaps[]` exemption (symmetric under role reversal)**: For an adjacency edge $(q \in u,\; r \in v)$ with $r \in N_{c_u}(q)$, define `edge_exempt(u, q, v, r)` as `True` iff there exists an active $(\sigma^{(F)})^{-1}$-resolved `overlaps[]` rule `ov` on Frame $F$ such that:
     - `(u ∈ occluders_F(ov) ∧ v == behind_F(ov) ∧ q ∈ R_eff(ov))` **OR**
     - `(u == behind_F(ov) ∧ v ∈ occluders_F(ov) ∧ r ∈ R_eff(ov))`
     *(i.e., the **occluder endpoint** $p_{\text{occ}}$ must lie inside $R_{\text{eff}}(\text{ov})$, identically regardless of which part is evaluated as `u` vs `v`!)*.
     For stacked overlap at shared pixel $q$ ($z_{L_u} > z_{L_v}$), define `stack_exempt(u, v, q)` as `True` iff an active rule has `u ∈ occluders_F(ov) ∧ v == behind_F(ov) ∧ q ∈ R_eff(ov)`.
  2. **Strictly visible adjacency & unshielded stacked overlap (NO boundary-visibility gate on `X_stack`)**:
     - **Visible Adjacency** *(M1 & M2, same-layer and cross-layer)*:
       $$X^{\text{adj}}(C_i, L_v, v) = \big\{q \in C_i^{\text{vis}} \;\big|\; \exists r \in N_{c_u}(q) \cap M^{\text{vis}}_{L_v,F}(v):\; \neg\operatorname{edge\_exempt}(u, q, v, r)\big\}$$
     - **Unshielded Direct Stacked Overlap** *(M2 cross-layer $z_{L_u} > z_{L_v}$ ONLY; $\emptyset$ in M1 and whenever $z_{L_u} \le z_{L_v}$)*:
       $$X^{\text{stack}}(C_i, L_v, v) = \big\{q \in C_i^{\text{vis}} \;\big|\; \text{NextBelow}_F(q) = (L_v, v) \;\land\; \neg\operatorname{stack\_exempt}(u, v, q)\big\}$$
     - Total visible contact footprint: $X^{\text{vis}}(C_i, L_v, v) = X^{\text{adj}}(C_i, L_v, v) \cup X^{\text{stack}}(C_i, L_v, v)$.
     - Intermediate opaque layers still shield lower layers cleanly because `NextBelow_F(q)` returns ONLY the immediate next opaque visible layer directly below `(L_u, u)` in $\text{Stack}_F(q)$.
  3. **Defective Remnants $R^{\text{def}}_{L,F}(u)$ vs All Stationary Pixels $R^*_{L,F}(u)$**:
     For `is_attachment_unit: true` on frame $F \ge 1$ outside active `separations`:
     - **If `socket_moved(J) == True`**: $R^{\text{def}}_{L,F}(u) = R^*_{L,F}(u)$ (every unexcused stationary pixel is a defective left-behind remnant).
     - **Else if $|D_F(u)| \ge 1 \land |R^*_F(u)| \ge 1 \land |E_F(u)| \ge 1$** (Structural Invariant 2): $R^{\text{def}}_{L,F}(u) = R^*_{L,F}(u) \cap \bigcup \{K \in \operatorname{components}(R^*_F(u), c_u) \mid K \text{ does NOT directly contact both } \widetilde{K}^{\text{eff}}_F(J) \text{ and } D_F(u)\}$.
     - **Otherwise** (Frame 0, valid held poses where `socket_moved == False` and $D_F = \emptyset$, unmoved claws while unrelated parts move, active `separations`, or `is_attachment_unit: false`): **$R^{\text{def}}_{L,F}(u) = \emptyset$**.
     - Cross-layer contact rule ($L_u \ne L_v$) triggers ONLY when $X^{\text{vis}} \ne \emptyset$ AND ($C_i \cap R^{\text{def}}_{L_u,F}(u) \ne \emptyset$ OR ($C_i$ lacks valid parent contact AND `parent != null` AND no active `separations` covers $u$)).
  4. **Expected Behavior Matrix (all 6 required scenarios)**:
     - *Fully covered underlying part*: $X^{\text{adj}} = \emptyset$, $X^{\text{stack}} \ne \emptyset$ -> flagged when $C_i \cap R^{\text{def}}_{L_u,F} \ne \emptyset$ or $C_i$ is detached from parent.
     - *Partially covered underlying part*: $X^{\text{adj}} \ne \emptyset$ and $X^{\text{stack}} \ne \emptyset$ -> flagged under same condition.
     - *Valid held M2 pose*: `socket_moved == False`, $D_F = \emptyset$, valid parent contact -> $R^{\text{def}} = \emptyset$ -> **`0` warnings**.
     - *Unmoved claw while another part moves*: claw's own parent `socket_moved == False`, $D_F = \emptyset$, valid parent contact -> $R^{\text{def}} = \emptyset$ -> **`0` warnings**.
     - *Intermediate layer shielding*: `NextBelow_F(q)` hits the intermediate opaque layer (`body`), never `back_roots`, and `M^vis(back_roots)` is absent -> $X^{\text{adj}} = X^{\text{stack}} = \emptyset$ -> **`0` warnings against shielded layer**.
     - *Frame-0 Tree Enemy contact matrix*: `anatomy check --strict` runs Frame-0 same-layer visible checks (`X_adj` with endpoint-aware `edge_exempt` + audited `allowed_contacts` in Section 8.2) -> **`0` errors, `0` warnings**; M2 Frame-0 has $R^{\text{def}} = \emptyset$ and valid parent contacts -> **`0` false warnings**.
- **Minimal counterexamples & scratch verification**: Verified in `verify_r5_5_math.py`: (a) `4x4` stranded claw fully covering `2x2` `root_right` (`0` adj, `4` stack -> `wrong-parent` + `forbidden-contact`); (b) identical geometry on valid held pose (`R_def == ∅` -> `0` warnings); (c) `body` shielding `back_roots` (`0` warnings); (d) `(40,106)` vs `(40,107)` symmetric exemption in both directions while stray `(41,107)` fails in both directions.
- **Backward compatibility**: Zero impact on legacy `v0.2.0` specs.
- **Remaining uncertainty**: If a **still-connected** partial remnant occurs on `f1` (`f1` fails lint with `partial-left-behind` + `wrong-parent`/`forbidden-contact`), a subsequent pure held frame `f2` (`base: f1`) has `R_def == ∅` and connected parent contact so only `f1` flags the stranding (whereas any *detached* island continues flagging `wrong-parent` on `f2` via missing parent contact).

---

### 1.2 `R54-2` — Fail-Closed Trusted Workspace Root & OS-Safe Containment (MAJOR)

- **Root causes in R5.4**:
  1. Non-repo Priority 3 fell back to `lexical_entry.parent.resolve()`, allowing a symlinked leaf directory (`/work/evil_link/anatomy.json -> /etc/anatomy.json`) to adopt `/etc` as the trusted root.
  2. Walking up 2 parents from `/tmp/spec.json` escalated the trusted root to filesystem root `/`.
  3. Direct lexical string comparison between unresolved `entry_path` and resolved `trusted_workspace_root` caused false rejections under OS-level prefix aliases (macOS `/tmp -> /private/tmp`, `/var -> /private/var`; Windows drive-letter case `d:\` vs `D:\` and 8.3 short paths `RUNNER~1`).

- **Normative behavior — Single Fail-Closed Policy (Section 6.1)**:
  1. **Establishing `trusted_workspace_root` (STRICT 2-Priority + FAIL-CLOSED — ZERO permissive fallback)**:
     - **Priority 1 (Explicit `--workspace-root <dir>` / API `workspace_root`)**: Must exist and be a directory; resolve `W = Path(workspace_root).resolve(strict=True)`. Reject if `W == W.parent` (filesystem root `/` or `C:\` -> **`untrusted-workspace-root`**).
     - **Priority 2 (Enclosing repository root marker)**: Starting from `entry_abs = Path(os.path.abspath(entry_path))`, walk lexical ancestors `d = entry_abs.parent, ...` stopping **strictly BEFORE filesystem root** (`d != d.parent`). At the nearest ancestor `d` containing `.git` (dir/file) or `pyproject.toml` (file): reject if `d.is_symlink()` (`path-escapes-trusted-root`), else resolve `W = d.resolve(strict=True)` and reject if `W == W.parent` (`untrusted-workspace-root`).
     - **Priority 3 (FAIL CLOSED)**: If neither Priority 1 nor Priority 2 yields `W` (including `/tmp/spec.json`, `/tmp/anatomy.json`, symlinked non-repo leaf directories, or `pytest` `tmp_path` without explicit `workspace_root`): **FAIL CLOSED** raising `SpecError` / `AnatomyError` / `LayerError("untrusted-workspace-root")` (*"cannot establish trusted workspace root; pass `--workspace-root <dir>` explicitly"*).
  2. **Unified OS-Safe Pre-Parse Lexical + Resolved Containment (BEFORE opening or parsing ANY file)**:
     - Resolve `resolved_entry = entry_abs.resolve(strict=True)` (regular file, else `missing-referenced-file`) and `resolved_entry_dir = entry_abs.parent.resolve(strict=True)` (directory). Enforce `resolved_entry.is_relative_to(W)`, `resolved_entry_dir.is_relative_to(W)`, and `resolved_entry.is_relative_to(resolved_entry_dir)` (else **`path-escapes-trusted-root`**).
     - **OS-alias-safe `P_0` prefix anchor**: Walk lexical prefixes of `entry_abs.parent` to find the longest prefix `P_0` satisfying `P_0.resolve(strict=True) == W` **AND `not P_0.is_symlink()`**. *(OS-level aliases strictly above `P_0` — such as macOS `/tmp -> /private/tmp`, `/var -> /private/var`, Windows drive case, and Windows 8.3 `RUNNER~1` — match cleanly because `P_0` itself is a real directory inside the OS alias, whereas an attacker symlink `/outside/link_to_repo -> /repo` fails `not P_0.is_symlink()` -> **`path-escapes-trusted-root`**!)* If no such `P_0` exists -> **`path-escapes-trusted-root`**.
     - **Intermediate-directory walk inside `P_0`**: For every intermediate directory component `D_i` strictly between `P_0` and `entry_abs.parent`, verify `D_i.resolve(strict=True).is_relative_to(W)` (blocking escaping directory symlinks like `examples/tree_enemy -> /outside_dir`).
     - **Referenced-file containment (post-parse)**: `spec.json` allows `<= 2` leading `..`, zero embedded `..`; strict artifacts allow **zero `..`** (`invalid-relative-path`). Every referenced file walks intermediate directories and resolves inside BOTH `resolved_sprite_root` (or `resolved_entry_dir` for strict artifacts) AND `W` (`path-escapes-trusted-root`).
  3. **Legacy `v0.2.0` boundary (verified by direct inspection of `tests/conftest.py:35` & `tests/test_cli.py:43`)**: Pure legacy `spec.json` files (NO `"anatomy"`, NO `"layers"`, and NO `--workspace-root` flag) remain on the untouched `v0.2.0` loader so existing legacy tests using `tmp_path` absolute paths continue working unaltered. Every anatomy/layers-enabled `spec.json`, every direct strict-artifact CLI command (`anatomy`, `layers`, `lock`, `manifest`, `freeze_manifest`), and every `--workspace-root` invocation enforces the strict fail-closed policy above.
- **Minimal counterexample & scratch verification**: Verified in `verify_r5_5_math.py`: `/tmp/spec.json` -> `untrusted-workspace-root`; `--workspace-root /` -> `untrusted-workspace-root`; `/work/evil_link/anatomy.json -> /etc` -> `untrusted-workspace-root` (without `--workspace-root`) and `path-escapes-trusted-root` (with `--workspace-root /work`); `/outside/link_to_repo/anatomy.json` -> `path-escapes-trusted-root`; macOS `/tmp/proj/sub/anatomy.json` (with `/tmp -> /private/tmp`) & Windows `d:/...` / `RUNNER~1` with valid root -> `OK`.
- **Remaining uncertainty**: On unprivileged Windows CI where `os.symlink` raises `OSError`, real symlink tests must be paired with mocked `Path.resolve()`/`is_symlink()` tests across all containment stages.

---

### 1.3 `R54-3` — Nested LIFO History Preservation, Deep Canonical Checks & Complete `--under` Semantics (MAJOR)

- **Root causes in R5.4**:
  1. Manual repaint onto a vacated cell cleared the entire `history_under[p]` stack, silently destroying deeper buried entries (`trunk` beneath repainted `right_hand`).
  2. Buried-part checks did not explicitly require full-stack depth scanning with canonical $\sigma_u^{(F)}$ IDs.
  3. Declared CLI option `--under` on `move_part` and `move_segment` lacked complete normative state-transition semantics.

- **Normative behavior (complete stack & option state machine — Section 4.2)**:
  1. **Exact `history_under[y, x]` LIFO Operations (M1 Flat Mode ONLY; canonical Frame-0 `u_0` IDs)**:
     - **PUSH one entry (`σ_V`)**: `move --over`, `move_part --over`, `copy --over` ONLY, when overwriting an opaque owned pixel $p$ ($V = P[p] \ge 0$) with a different part $W \ne V$. Never push `-1` or `-2`.
     - **POP one entry**:
       - (a) `restore <U> from <S> [in R]` on every restored pixel $p \in V_U$ where `history_under[p]` is non-empty (top equals $\sigma_U^{(F)}$).
       - (b) Manual repaint (`own <A>` + `set`/`fill`/`at`) onto a **vacated transparent pixel** ($C[p] = -1$) **ONLY when `history_under[p]` is non-empty AND `history_under[p][-1] == σ_A^{(F)}`** (pops ONLY that top entry, preserving every deeper buried entry underneath `A`!). If `history_under[p][-1] != σ_A^{(F)}`, **do NOT pop or clear `history_under[p]`** — preserve the entire stack intact beneath `A`!
     - **CLEAR entire stack (`history_under[p] = []`)**: **EXCLUSIVELY `expose X,Y,W,H`** on transparent pixels $p \in R$ ($C_F[p] = -1$), transitioning `VacatedLedger_F[p] = VALID_TRANSPARENT`. **No other command clears the full stack.**
  2. **Canonical Post-Flip Resolution & Full-Depth Buried Check**:
     - On `flip x`: reverse `history_under = history_under[:, ::-1]` and mirror `VacatedLedger` keys `(x, y) -> (W - 1 - x, y)` keeping all stored canonical Frame-0 IDs `u_0` **immutable**; resolve any stack entry `u_0` to current Frame-$F$ part ID via $(\sigma^{(F)})^{-1}(u_0)$.
     - Full-depth buried/unrestored predicate for any part $u$ in M1:
       $$\operatorname{has\_buried\_or\_unrestored}(u) \iff \exists p:\; \Big(\sigma_u^{(F)} \in \text{history\_under}_F[p]\Big) \;\lor\; \Big(C_F[p] = -1 \land \text{VacatedLedger}_F[p] \in \{\text{NEEDS\_RESTORATION}, \text{STALE\_OR\_AMBIGUOUS}\} \land \sigma_u^{(F)} \in E_0(p)\Big)$$
       inspects **EVERY stack depth** (`0 .. len-1`), NEVER top-only! Moving `u` independently via `move_part` or `move` when `has_buried_or_unrestored(u)` is `True` sets **`rigid[u] = False`**.
  3. **Complete Normative Semantics for `--under` on `move_part` and `move_segment`**:
     - `--over` and `--under` are mutually exclusive (`invalid-patch-syntax` if both supplied).
     - **Off-canvas bounds check FIRST** (see `R54-5`): if ANY lifted pixel's destination falls outside `[0..W-1, 0..H-1]`, raise `PatchError("move-out-of-bounds")` before any mutation.
     - After simultaneously lifting $M$ from its source cells (clearing source cells and classifying M1 `VacatedLedger`), for each lifted pixel $p \in M$ targeting $p' = p + (DX, DY)$:
       - If $C_L[p'] = -1$ (empty destination): write lifted `(C, P, S, origin)` into $p'$, set `prov_L[p'] = DISPLACED`, mark M1 `VacatedLedger_F[p'] = OCCUPIED` (preserving any existing `history_under[p']` underneath!).
       - If $C_L[p'] \ge 0$ (occupied by foreground non-lifted part `V`): **skip writing $p'$** (`--under` tucks behind `V` without modifying `C_L[p']`, `P_L[p']`, `S_L[p']`, `prov_L[p']`, `origin_L[p']`, `rigid[V]`, `color_rev`, or `history_under[p']`!). Increment `skipped_count(u) += 1`.
     - **Transform & `rigid` update for each moved part `u`**:
       - Left-compose `+(DX, DY)` onto $T_u$ (as Tier-2 reference for surviving pixels).
       - If **`skipped_count(u) == 0`**: preserve `rigid[u]` (subject to `has_buried_or_unrestored(u)` in M1, 100%-part-ownership for `move_segment` in M2, and full-component lift for `tip_contact` children).
       - If **`skipped_count(u) > 0`** (clipped/partially applied `--under` -> non-bijective pixel loss!): **mandatorily set `rigid[u] = False`**! Any subsequent `restore <u> from <S>` MUST raise `PatchError("restore-stale")`.
  4. **Exhaustive `PatchError("restore-stale")` Trigger Checklist** (`restore <U> from <S> [in R]`):
     1. `not rigid_F[U]` (shape edit, partial `move`, clipped `--under`, partial `tip_contact` lift, move while buried/unrestored, or direct full-grid frame).
     2. `not rigid_S[u_S]` where $u_S = (\sigma^{(S)})^{-1}(\sigma_U^{(F)})$ (includes any non-Frame-0 direct full-grid source frame `S`).
     3. Any $p \in V_U$ has $q_0 = (T_U^{(F)})^{-1}(p) \notin M_0(\sigma_U^{(F)})$ (geometrically stale buried entry).
     4. Any $p \in V_U$ has $\text{color\_rev}_F[\sigma_U^{(F)}][q_0] \ne \text{color\_rev}_S[\sigma_U^{(F)}][q_0]$ (recolor revision mismatch).
     5. Any $p \in V_U$ has empty `history_under[p]` AND $|E_{\text{ov}}(p)| > 1$ (ambiguous multi-overlap target `STALE_OR_AMBIGUOUS`).
- **Minimal counterexample & scratch verification**: Verified in `verify_r5_5_math.py`: 3-level stack `['trunk', 'right_hand']` repainted with `own right_hand` pops ONLY `'right_hand'` leaving `['trunk']`; repaint with `own vine` leaves `['trunk', 'right_hand']`; post-flip `left_hand` (`σ='right_hand'`) buried at depth `0` beneath `'vine'` detected by deep scan; `--under` with `skipped_count=2` sets `rigid=False`.
- **Backward compatibility**: Zero impact on `v0.2.0` (which has no `--over`, `--under`, `move_part`, `move_segment`, or `restore`).
- **Remaining uncertainty**: Flat Mode `--under` clips occluded pixels rather than maintaining hidden z-ordered buffers; animations requiring non-destructive tuck-behind and reveal should use M2 Multi-Layer Mode.

---

### 1.4 `R54-4` — Unified Open `spec.json` Schema Policy Across `M1a` Preflight and Runtime `load_spec()` (MINOR)

- **Root cause in R5.4**: Section 1.5 (`M1a` preflight) required *"closed top-level keys ... on `spec.json`"*, directly contradicting Section 6.1 (*"`spec.json` keeps open top-level legacy compatibility"*).
- **Normative behavior — One Consistent Policy (BOTH `M1a` Preflight AND Runtime `load_spec()`)**:
  1. **`spec.json` is OPEN at the top level and on `frames[i]` objects** for arbitrary custom/legacy metadata keys (e.g., `"author"`, `"tags"`, `"engine_meta"`, `"custom_tag"`).
  2. All **known** legacy and M1/M2 keys (`name`, `master`, `frames`, `loop`, `direction`, `anchor`, `root_motion`, `ppu`, `pivot`, `checks`, `style`, `duration_ms`, `anatomy`, `layers`, `frames[].{id, base, patch, grid, parts, duration_ms, events, note, kind, between}`) are strictly type- and value-validated (`invalid-spec-field` / `invalid-field-type`).
  3. **Prohibited AI approval fields**: Whenever `spec.json` enables `"anatomy"` or `"layers"` (including ALL `M1a` anatomy corpus cases!), any key at **any nesting depth** whose lowercase name equals `"approved"` or starts with `"approval"` is rejected with **`SpecError("ai-approval-field-forbidden")`** in BOTH `M1a` preflight and runtime `load_spec()`.
  4. **Closed strict artifacts remain strictly CLOSED** in BOTH `M1a` preflight and runtime loaders: `anatomy.json`, `layers.json`, `manifest.json`, `anatomy.lock.json`, `freeze_manifest.json`, `anatomy_params_frozen.json`, and corpus `expected.json` reject all unknown keys (`unknown-schema-field`) AND all `"approved"`/`"approval*"` keys (`ai-approval-field-forbidden`).
- **Minimal counterexample & scratch verification**: Verified in `verify_r5_5_math.py`: anatomy-enabled `spec.json` with `"author": "alice"` and `frames[0].custom_tag` passes; nested `frames[0].meta.approval_status` fails `ai-approval-field-forbidden`.
- **Backward compatibility**: Pure legacy `v0.2.0` specs (no `"anatomy"`/`"layers"`) preserve 100% open compatibility untouched.
- **Remaining uncertainty**: Typos in optional unknown keys on `spec.json` (e.g., `"anatmoy"`) are intentionally treated as open metadata unless spelled as a recognized key; `anatomy.lock.json` / `--require-lock` catches accidentally omitted `"anatomy"`.

---

### 1.5 `R54-5` — Strict `rigid=True` Bijection Invariant, Off-Canvas Rejection & Direct Full-Grid Frames (MINOR)

- **Mathematical Conclusion Retained**: Under the Frame-0 pixel bijection invariant (`rigid_F[u] == True`), an out-of-bounds `p_B` cannot hide a stationary remnant: even hypothetically, an out-of-bounds $p_B \notin [0..W-1]\times[0..H-1]$ maps under horizontal reflection $\Phi_{B \to F}$ to an out-of-bounds coordinate, so $p \ne \Phi_{B \to F}(p_B)$ and $\Delta_{\text{rel}}[p] \ne (0, 0)$ for every in-bounds restored pixel $p$. Moreover, once silent off-canvas clipping is eliminated (below), `rigid_F[u] == True` guarantees every $q_0 \in M_0(\sigma_u^{(F)})$ maps to an **in-bounds** $p_B = T_{u_B}^{(B)}(q_0)$ in $B$ and an **in-bounds** $p = T_u^{(F)}(q_0)$ in $F$, so `p_B` is **never `None`** whenever `restore` is permitted!
- **Root causes in R5.4**:
  1. Off-canvas destination rejection was enforced in `src/pixelsmith/patch.py` for `move` (`_check_rect`) and `shift` (line 159), but omitted for `move_part` and `move_segment`, and partial `tip_contact` lifts did not explicitly clear `rigid[c]`.
  2. Non-Frame-0 direct full-grid frames (`frames[i].grid` + optional `frames[i].parts`, existing in `src/pixelsmith/anim.py:185-197`) had no normative initialization for `rigid`, `T_u`, `origin_coord`, `history_under`, or M2 rejection.
- **Normative behavior**:
  1. **Precise, Enforceable Meaning of `rigid_F[u] == True`**: Every canonical pixel $q_0 \in M_0(\sigma_u^{(F)})$ maps via $T_u^{(F)}(q_0)$ to an in-bounds coordinate $p$ that is either currently visibly owned by $u$ or (in M1) transiently tracked in `history_under`/`VacatedLedger` with exact `color_rev[σ_u][q_0]`, and no pixel outside $T_u^{(F)}(M_0(\sigma_u^{(F)}))$ belongs to $u$.
  2. **Off-Canvas Rejection (Zero Silent Clipping — `PatchError("move-out-of-bounds")`)**:
     - `move`, `shift`, `move_part` (all lifted pixels across part + lifted children/components + layers), and `move_segment` (all lifted pixels on layer $L$) validate ALL destinations against `[0..W-1, 0..H-1]` **before mutating state**; any out-of-bounds pixel raises **`PatchError("move-out-of-bounds")`**. In M1 Flat Mode, `shift` also rejects if any unresolved `VacatedLedger` cell (`NEEDS_RESTORATION`/`STALE_OR_AMBIGUOUS`) would shift off-canvas (`VALID_TRANSPARENT` cells drop cleanly).
  3. **Exhaustive `rigid[u] = False` Invalidation Triggers** (non-bijective edits):
     - Pixel addition/erasure (`set`, `fill`, `at`, `replace A .`, `own --reown`, `copy`);
     - Partial raw `move` of part `u`;
     - Clipped `--under` (`skipped_count(u) > 0` on `move_part`/`move_segment`);
     - Partial `tip_contact` lift on `move_part --with-children` (when some components of `c` lift and other components stay anchored -> `rigid[c] = False`, $T_c$ unchanged);
     - M2 `move_segment` moving a proper subset of a split part's occupied pixels across visible layers;
     - M1 independent `move_part`/`move` while `has_buried_or_unrestored(u)` is `True`;
     - Non-Frame-0 direct full-grid frames (`frames[i].grid`).
  4. **Non-Frame-0 Direct Full-Grid Frame Initialization (`frames[i].grid` + optional `frames[i].parts`)**:
     - **M2 Multi-Layer Mode**: Non-Frame-0 flat `frames[i].grid` is **forbidden** (`SpecError("invalid-spec-field")`: cannot reconstruct per-layer stack/underpaint from a single flat `.pgrid`).
     - **M1 Flat Mode**: Load $C_F = \text{fs.grid}$ (validated `(W, H)` and palette), $P_F = \text{fs.parts}$ (else `UNKNOWN (-2)` on all opaque pixels + `WARN [missing-frame-parts]`), and initialize:
       - **`rigid_F[u] = False` for ALL parts $u$** (cannot target or source `restore`, and inherited as `False` by all downstream frames patched from $F$ -> `PatchError("restore-stale")`);
       - $T_u^{(F)} = (+1, 0, 0)$, $\sigma_u^{(F)} = u$, $s_{\text{canvas}}^{(F)} = +1$;
       - `origin_coord_F[y, x] = None` everywhere, `prov_F[y, x] = NEWLY_PAINTED` where $C_F[y, x] \ge 0$ else `EMPTY` (step provenance `B1`/`B3` logs `full-grid frame: no patch provenance`; all single-frame geometry/contact/topology/hole/joint/area validators still execute in full);
       - `history_under_F[y, x] = []`, `VacatedLedger_F = {}`, `color_rev_F` copied from `master` (unused while `rigid == False`).
     - When a subsequent patched frame $F'$ chains from $F$ (`base: F`), $F'$ initializes fresh `origin_{F'}[y, x] = (x, y)` and `prov_{F'} = BASE_STATIONARY` for $F \to F'$ step provenance while inheriting `rigid_{F'}[*] = False` (blocking invalid Frame-0 restoration).
- **Minimal counterexample & scratch verification**: Verified in `verify_r5_5_math.py`: `move_part` pushing `(0,1)` by `(-1,0)` triggers `move-out-of-bounds` before mutation; direct full-grid frame sets `rigid[*] = False` and blocks `restore` both directly and on chained frames (`restore-stale`).
- **Backward compatibility**: Matches existing `src/pixelsmith/patch.py` off-canvas errors (`move`, `shift`) and `src/pixelsmith/anim.py` direct full-grid loading for legacy `v0.2.0` specs.
- **Remaining uncertainty**: On a direct full-grid frame in M1 Flat Mode, because no patch provenance exists, left-behind remnants that retain valid parent contact and do not touch forbidden parts cannot be distinguished from intentional redraws without switching to patched frames.

### 1.6 Locked Planning Baseline (Pending Human Sign-Off — NOT Marked `HUMAN APPROVED`)
- **Five direct-on-`main` commits** (3 architecture milestones `M1`/`M2`/`M3`, `M1` split into `M1a`/`M1b`/`M1c`; zero branches, worktrees, or pushes): `M1a` -> `M1b` -> `M1c` -> `M2` -> `M3`.
- **M3 strictly restricted to M3-A**: Layered PNG package (`layers/<layer_id>/frame_NNN.png`), AnimSpec-aligned `manifest.json` (`pixelsmith-layer-manifest/1`), and `0px` RGBA composite equivalence. **M3-B (`.aseprite` binary writer, `--aseprite-experimental`, `src/pixelsmith/aseprite.py`, `tests/aseprite_verify.py`, `import_aseprite.lua`) remains deferred to a separate future plan.**
- **`examples/tree_enemy/master_x4.png`**: Explicitly kept **untracked**.

---

## 2. Updated Architecture Overview

### 2.1 Historical `v0.2.0` Problem Statement
`pixelsmith` (`v0.2.0`) stores sprite frames as flat indexed `Grid`s (`(H, W)` `int16`, `-1` transparent) checked only by whole-sprite heuristics (`animlint.py`). On `examples/tree_enemy/master.pgrid`, palette indices `0, 1, 2` span canopy, trunk, claws, and roots (index `3` spans lower canopy, trunk, claws, and roots), and global 8-connectivity stays `1` whenever any limb touches the trunk — missing severed limbs (`E3`, `S3`), stranded/wrong-parent claws (`S1`, `S2`), and punched body holes (`S4`).

### 2.2 Three Retained Levels, Four Separated Concepts & Operating Modes
Lower levels never depend on higher levels; pure legacy specs without `"anatomy"` or `"layers"` (and without `--workspace-root`) stay on the untouched `v0.2.0` codepath.

```mermaid
flowchart TD
    subgraph L1["LEVEL 1 — Semantic Anatomy (M1)"]
        A1["anatomy.json (pixelsmith-anatomy/1)<br/>Groups, Parts, Joints, Separations, Overlaps, Occlusions, Cavities"]
        A2["master.parts (pixelsmith-parts v1)<br/>Visible-only (H, W) int16 PartGrid"]
        A3["Affine Bijection (T_u, sigma_u, rigid) + Phi_{B->F} + Canonical color_rev<br/>Inherited LIFO history_under + Endpoint Overlaps + Fail-Closed Workspace Root"]
        A1 --> A3
        A2 --> A3
    end

    subgraph L2["LEVEL 2 — Render Layers & Underpainting (M2)"]
        B1["layers.json (pixelsmith-layers/1, unique z, opacity=255)<br/>flip_x_policy + Layers + N->1 Segments + Validated flip_reserve"]
        B2["master.segments (if K>1) + underpaint/<layer>.{pgrid,segments}<br/>+ expected_coverage_mask (pixelsmith-mask v1, '1'/'.')"]
        B3["Per-Layer Stack: (C_L, P_L, S_L, prov_L, origin_L)<br/>Union Masks vs Composite Stack (Top_F, NextBelow_F) + R_def Contacts + Isolated Replay"]
        B1 --> B3
        B2 --> B3
    end

    subgraph L3["LEVEL 3 — Layered Asset Delivery (M3 — M3-A Only)"]
        C1["Flattened Outputs (Preserved)<br/>NAME.png, NAME.json, NAME.gif, contact, diff"]
        C2["M3-A: Layered PNGs + manifest.json<br/>pixelsmith-layer-manifest/1 + 0px RGBA Composite Equivalence"]
    end

    A3 -->|"Flat Mode (no layers.json)"| C1
    A3 -->|"pi(S_L) == P_L"| B3
    B3 -->|"Composite == Flattened"| C1
    B3 --> C2
```

| Concept | Level | Canonical Owner | Role & Invariants |
|---|---|---|---|
| **1. Anatomical Group** | L1 | `anatomy.json` `groups.<gid>.members` (`"group"` forbidden on `parts`) | Logical assembly (`right_arm`, `roots`); owns no pixels; part in `<= 1` group; may span multiple layers/segments. |
| **2. Anatomical Part** | L1 | `anatomy.json` `parts.<pid>` + `.parts` legend | Semantic ownership (`PartGrid`), hierarchy (`parent`), topology, holes, area conservation, Attachment Units (`is_attachment_unit: true`). Never inferred from palette colors. |
| **3. Anatomical Joint** | L1 | `anatomy.json` `joints.<jid>` (`child` only; `"parent"` forbidden) | Contact contract between `child` and `parts[child].parent`. `<= 1` parent joint per child. **Render-segment splits NEVER imply an anatomical joint.** |
| **4. Render Segment** | L2 | `layers.json` `segments.<sid>` + `.segments` grid | Depth-routing unit mapping one `part_id` to one `layer_id`. `N -> 1 layer`, `1 part -> 1..K segments`, `<= 1` segment per `(part, layer)`, $\pi(S_{L,k}) \equiv P_{L,k}$. |

- **Operating Modes**: (1) Legacy Mode (`anatomy` & `layers` absent and no `--workspace-root` -> untouched `v0.2.0`, `0` allocation); (2) M1 Flat Anatomy Mode (`anatomy` only); (3) M2/M3 Multi-Layer Mode (`anatomy` + `layers`); (4) Invalid (`layers` without `anatomy` -> `SpecError("layers-requires-anatomy")`).

---

## 3. Semantic Anatomy, Affine Algebra & Mirrored Metadata (`F4`, `F5`)

### 3.1 Single-Source Hierarchy & Strict `PartGrid` Role
- Group membership lives ONLY in `groups.<gid>.members`; parent links live ONLY in `parts.<pid>.parent` (`duplicate-relationship-field`). Unknown cross-references raise `unknown-reference-id`. Non-root parts need either a parent joint or full-coverage `separations` (`missing-joint-or-separation`); roots cannot have a parent joint (`root-part-cannot-have-parent-joint`).
- `PartGrid` stores **only** visible `int16` `part_id` (`-1 = NONE`, `-2 = UNKNOWN`), never hidden colors. Frame 0 enforces `(master >= 0) == (parts >= 0)` with zero `UNKNOWN` (`frame0-ownership-mismatch`).

### 3.2 `handedness` & Structural Mirror Symmetry
- `handedness`: `"character" | "viewer" | "none"` (`invalid-handedness`).
- For every mirrored pair $(u, v = \text{parts}[u].\text{mirror\_of})$ (`u != v`, symmetric `parts[v].mirror_of == u`, `asymmetric-mirror-of`):
  - **Group A (Mandatory Load-Time Symmetry)**: `parts[v].parent == μ(parts[u].parent)` (`asymmetric-mirror-hierarchy`), AND `is_attachment_unit`, `connectivity`, `topology`, `forbidden_contacts` (under $\mu$, expanding `group:`), `allowed_contacts` (under $\mu$, expanding `group:`), joint existence (`(u in joints) == (v in joints)`), `joints.connectivity`, and `joints.min_contact_edges` MUST match (`asymmetric-mirror-contract`).
  - **Group B (Intentionally Asymmetric — Resolved via $\sigma_u$ & $T_u$)**: `joints.anchor_box`, `joints.allowed_contact`, `joints.pin_policy`, `parts.area_tolerance`, `overlaps`, `occlusions`, and `cavities`.

### 3.3 Discrete Affine State $(T_u, \sigma_u, \text{rigid}_u)$ & Base Alignment $\Phi_{B \to F}$
Each part $u$ carries $(T_u, \sigma_u, \text{rigid}_u)$ initialized at Frame 0 to $T_u^{(0)} = (+1, 0, 0)$, $\sigma_u^{(0)} = u$, $\text{rigid}_u^{(0)} = \text{True}$, plus canvas parity $s_{\text{canvas}} \in \{+1, -1\}$ (`+1` at Frame 0). $\sigma^{(F)}$ is a bijection (`(σ_F)^-1(u_0) = u_0` if $s_{\text{canvas}}^{(F)} = +1$, else $\mu(u_0)$).
- **Point & Rect Maps**: $T_u(x, y) = (s_x x + t_x,\; y + t_y)$; for Frame-0 box $[x, y, w, h]$, $T_u(R) = [x + t_x, y + t_y, w, h]$ if $s_x = +1$, else $[t_x - (x + w - 1), y + t_y, w, h]$. Inverse: $T_u^{-1} = (s_x, -s_x t_x, -t_y)$.
- **Composition**: Whole-part translation `+(dx, dy)` updates $T_u \leftarrow (s_x, t_x + dx, t_y + dy)$. `flip x` (width $W$) simultaneously updates for all $u$: $T_u^{\text{new}} = (-s_x^{\text{old}}(\mu(u)),\; W - 1 - t_x^{\text{old}}(\mu(u)),\; t_y^{\text{old}}(\mu(u)))$, $\sigma_u^{\text{new}} = \sigma_{\mu(u)}^{\text{old}}$, $\text{rigid}_u^{\text{new}} = \text{rigid}_{\mu(u)}^{\text{old}}$, and $s_{\text{canvas}} \leftarrow -s_{\text{canvas}}$.
- **Base Alignment $\Phi_{B \to F}$**: Let $s_{\text{step}} = s_{\text{canvas}}^{(F)} \cdot s_{\text{canvas}}^{(B)}$. If $s_{\text{step}} = +1$: $\Phi_{B \to F}(x, y) = (x, y)$, $u_B = u$, $p_B = p$. If $s_{\text{step}} = -1$: $\Phi_{B \to F}(x, y) = (W - 1 - x, y)$, $u_B = \mu(u)$, $p_B = \mu(p)$. Aligned base transform $\widetilde{T}_p^{(B)} = \Phi_{B \to F} \circ T_{p_B}^{(B)}$; on any layer $L$, aligned displacement $\Delta_{\text{rel},L}[q] = q - \Phi_{B \to F}(\text{origin}_{L,F}[q])$ (defined strictly when `origin_{L,F}[q] != None`, with stored `(ox, oy)` tuples remaining **immutable** across `flip x`).

### 3.4 Complete `flip x` Metadata & State Mapping Table

| Field / State Entity | Policy Category | Exact Runtime Behavior Under `flip x` |
|---|---|---|
| `parts.{parent, is_attachment_unit, connectivity, topology, forbidden_contacts, allowed_contacts}` | **Group A (Load-Symmetric)** | Preserved & symmetric under $\mu$; evaluated on post-flip `PartGrid` IDs (`group:` expanded). |
| `joints` existence, `connectivity`, `min_contact_edges` | **Group A (Load-Symmetric)** | Identical across `joint(u)` and `joint(μ(u))`. |
| `parts.area_tolerance` | **Group B ($\sigma_u$)** | Resolved from `parts[σ_u].area_tolerance`, matching Frame-0 `|M_0(σ_u)|`. |
| `joints.{anchor_box, allowed_contact}` | **Group B ($\sigma_u$ + $T_{\text{parent}}$)** | Resolved from $J_0 = \text{joint}(\sigma_u)$, transformed via $\widetilde{T}_p^{(B)}$ / $T_p^{(F)}$. |
| `joints.pin_policy` | **Group B ($\sigma_u$ + $s_{\text{canvas}}$)** | Resolved via $J_0 = \text{joint}(\sigma_u)$ in `B3` & component-aware `move_part --with-children`; `anchor_region` mirrors $[W-(x+w), y, w, h]$ iff $s_{\text{canvas}} = -1$. |
| `overlaps`, `occlusions`, `cavities` | **Group B ($(\sigma^{(F)})^{-1}$ + $T_{\text{anchor}}$)** | Part IDs resolve to Frame-$F$ IDs via $(\sigma^{(F)})^{-1}$ (`group:` expanded before mapping); `region` transforms via $T_{\text{anchor}}^{(F)}$ or canvas mirror (`world_master`). |
| `history_under[y, x]` & `VacatedLedger_F` | **Canonical `u_0` + Array Reversal** | Reverses pixel slots horizontally (`[:, ::-1]` / `(x,y) -> (W-1-x, y)`) keeping stored Frame-0 canonical IDs `u_0` immutable; active targets & deep buried lookups resolve via $(\sigma^{(F)})^{-1}$ / $\sigma_u^{(F)}$. |
| `origin_{L,F}[y, x]` | **Array Reversal + Immutable Tuples** | Reverses pixel slots horizontally (`origin_L = origin_L[:, ::-1]`) keeping every stored base-frame `(ox, oy)` tuple **strictly immutable**; single mirror alignment runs in $\Phi_{B \to F}$. |
| `separations.child` | **Frame-$F$ Post-Flip ID** | Authored in frame-$F$ IDs; post-flip runtime check verifies `conflicting-overlap-and-separation` against $(\sigma^{(F)})^{-1}$-resolved `overlaps`. |
| `underpaint_contracts.{allowed_occluders, candidate_regions}` | **Frame-0 Only (Preserved)** | Validated strictly at Frame 0 before patches run; never transformed at runtime. |
| `segments` & `mirror_segment` | **In-Place Same-Layer Swap or Rejected** | Under `in_place_same_layer`, swaps `segment_id` in place (`0` cross-layer transfer); under `forbidden`, raises `flip-x-forbidden-by-layers`. |

---

## 4. Flat Mode, Multi-Layer Mode & Patch State Machine (`R54-3`, `R54-5`)

### 4.1 Per-Frame Inherited State, Direct Full-Grid Initialization & `rigid` Bijection Contract
- **Patched frame $F$ starting from `fs.base = B`**:
  - Per-layer arrays (1 layer $L_0$ in M1; all $L \in \mathcal{L}$ in M2): $C_{L,F} = C_{L,B}.\text{copy}()$, $P_{L,F} = P_{L,B}.\text{copy}()$, $S_{L,F} = S_{L,B}.\text{copy}()$ (M2); $\text{prov}_{L,F}[y, x] = \text{BASE\_STATIONARY}$ where $C_{L,B}[y, x] \ge 0$ else `EMPTY`; $\text{origin}_{L,F}[y, x] = (x, y)$ where $C_{L,B}[y, x] \ge 0$ else `None`.
  - M1 Flat Mode occlusion history: `history_under_F = deepcopy(history_under_B)` (per-pixel LIFO stack of canonical Frame-0 IDs `u_0`); `VacatedLedger_F` deep-copies every unresolved entry (`NEEDS_RESTORATION` / `STALE_OR_AMBIGUOUS` where $C_B[p] = -1$).
  - M1 canonical `color_rev[part_0_id][y_0, x_0]` (`uint32`): deep-copied from $B$ (`0` at Frame 0); incremented by `+1` ONLY on in-place same-part color writes (`C_new != C_old`, `P[q] == u`, `rigid[u] == True`).
  - Transforms: $(T_u, \sigma_u, \text{rigid}_u)$ and $s_{\text{canvas}}$ deep-copied from $B$.
- **Non-Frame-0 direct full-grid frame (`frames[i].grid`, `R54-5`)**:
  - Forbidden in M2 (`SpecError("invalid-spec-field")`).
  - In M1 Flat Mode: $C_F$ = loaded grid, $P_F$ = loaded `fs.parts` (else `UNKNOWN (-2)` + `WARN [missing-frame-parts]`), **`rigid_F[*] = False`** (propagated to all downstream frames), $T_u^{(F)} = (+1, 0, 0)$, $\sigma_u^{(F)} = u$, $s_{\text{canvas}}^{(F)} = +1$, `origin_coord_F = None`, `prov_F = NEWLY_PAINTED` on opaque pixels, `history_under_F = []`, `VacatedLedger_F = {}`.
- **Consumer Contract when `rigid[u] == False`**: `restore <U> from <S>` is **FORBIDDEN** (`PatchError("restore-stale")`); `new-part-hole`, `joints.{anchor_box, allowed_contact}`, `overlaps`, `occlusions`, and `cavities` MAY use $T_u$ as a Tier-2 bulk reference (with `anchor_box` falling back to $\widetilde{M}^{\text{union}}_B(p)$ + info note if `rigid_B[p] == False` and anchor intersection is empty).

### 4.2 Exhaustive Patch Operation Semantics Table (M1 & M2 — Zero Unspecified Options)
> Canonical `--reown` and `--allow-reserve` flags are valid **solely** on `own <part> [--reown] [--allow-reserve]` (`invalid-patch-syntax` elsewhere). `--over` and `--under` are mutually exclusive (`invalid-patch-syntax` if both given).

| Command / Directive | `ColorGrid` | `PartGrid`, `SegmentGrid`, `prov`, `origin_L`, `history_under`, `color_rev`, `(T_u, σ_u, rigid)` | Errors & Warnings |
|---|---|---|---|
| `layer <L>` / `layer -` | No change | *(M2 only)* Sets/clears active layer `<L>` for `at`/`set`/`fill`/`move`/`copy`/`replace`. | M1 -> `layer-directive-in-flat-mode`; unknown -> `unknown-layer-in-patch`. |
| `own <part> [--reown] [--allow-reserve]` / `own -` | No change | Sets/clears active `<part>` ownership and opt-in flags. Ignored by `move`, `move_part`, `move_segment`, `shift`, `flip x`. | `unknown-part-in-patch`; `part-not-on-layer`; `inactive-flip-reserve-segment`. |
| `set X,Y .` / `fill X,Y,W,H .` | `C_L = -1` | `P_L = -1, S_L = -1, prov_L = EMPTY, origin_L = None`; sets **`rigid = False`** on affected part(s); in M1 classifies vacated cell in `VacatedLedger_F` (preserving `history_under[p]`!). | M2 unscoped -> `unscoped-coord-op-in-multilayer`. |
| `set X,Y C` / `fill X,Y,W,H C` (`C != '.'`) | `C_L = color` | On `P_L in {-1, -2}`: uses `own <A>` (`P_L = A, S_L = seg(A,L), prov_L = NEWLY_PAINTED, origin_L = None`, sets **`rigid[A] = False`**), else `P_L = -2`. In M1 on vacated cell (`C_old == -1`): marks `VacatedLedger[p] = OCCUPIED`, and **pops ONE entry from `history_under[p]` iff `history_under[p]` is non-empty AND `history_under[p][-1] == σ_A^{(F)}`** (preserving all deeper buried entries; if top != $\sigma_A^{(F)}$, leaves full stack intact beneath `A` — `R54-3`!). On `P_L == A >= 0`: with `own -`/`own A`, **preserves `(P_L, S_L, prov_L, origin_L, history_under, T_A, rigid_A)`** and if `C_new != C_old && rigid[A]` increments **`color_rev[σ_A][T_A^-1(q)] += 1`**; with `own B` (`B != A`), requires `--reown` (`P_L = B, prov_L = NEWLY_PAINTED, origin_L = None`, sets **`rigid[A] = rigid[B] = False`**, preserves `history_under[p]`). | `P_L == -2` -> `WARN [unowned-pixels]`; missing `--reown` -> `ownership-reassignment-conflict`. |
| `at X,Y` + rows | `.` no-op, `~` keep, `C` write | `.` and `~` preserve all state; `C` follows `set`/`fill` rules identically. | Same as `set`/`fill`. |
| `replace A B` | `C_L[C_L==A] = B` | `B != '.'`: preserves `(P_L, S_L, prov_L, origin_L, history_under, T, rigid)`; where `C_L == A && B != A && rigid[P_L[q]]`, increments **`color_rev[σ_P][T_P^-1(q)] += 1`**. `B == '.'`: clears `(P_L, S_L)` to `-1`, `prov_L = EMPTY, origin_L = None`, sets **`rigid = False`**, classifies M1 `VacatedLedger_F`. | `A == '.'` -> `PatchError`; M2 unscoped -> `unscoped-coord-op-in-multilayer`. |
| `shift DX,DY` | Shifts opaque by `(DX,DY)` | **`(0,0)` strict no-op**. Pre-validates ALL opaque pixels across all layers (and M1 unresolved `VacatedLedger` cells) stay in `[0..W-1, 0..H-1]` (`move-out-of-bounds`). Shifts `(P_L, S_L, origin_L)` (and M1 `history_under` / `VacatedLedger` keys) without mutating stored tuples or `u_0`, sets `prov_L = DISPLACED`, left-composes `+(DX,DY)` onto $T_u$. `color_rev` untouched. | `move-out-of-bounds`; inline `as` -> `invalid-patch-syntax`. |
| `flip x` | `C_L[:, ::-1]` | Reverses `(P_L, S_L, origin_L)` (and M1 `history_under` / `VacatedLedger` keys) horizontally per layer (**zero cross-layer transfer**; stored `origin_L` `(ox, oy)` tuples & `history_under` Frame-0 `u_0` IDs stay **strictly immutable**), swaps `mirror_of` / same-layer `mirror_segment` in `(P_L, S_L)`, sets `prov_L = DISPLACED`, left-composes $\text{Flip}_W$ onto $(T_u, \sigma_u, \text{rigid}_u)$, negates $s_{\text{canvas}}$. `color_rev` untouched. | M2 `flip_x_policy == "forbidden"` -> `flip-x-forbidden-by-layers`. |
| `move X,Y,W,H by DX,DY [--over]` | Clears `R_src`, pastes `C_buf >= 0` | **`(0,0)` strict no-op**. Pre-validates source & destination rects in `[0..W, 0..H]` (`move-out-of-bounds`). Clears `R_src` (`P_L=-1, prov_L=EMPTY, origin_L=None`, classifies M1 `VacatedLedger`), carries `(P_buf, S_buf, origin_buf)` (`prov_L = DISPLACED`). `--over` onto owned `V != U` **pushes `σ_V`** onto M1 LIFO `history_under[p]` without clearing `rigid[V]` or `color_rev`. Whole-part selection left-composes `+(DX,DY)` onto $T_u$ (setting `rigid[u] = False` if `has_buried_or_unrestored(u)` in M1); partial selection sets **`rigid = False`** (`WARN [split-part-move]` if attachment unit). | `move-out-of-bounds`, `move-collision`; M2 unscoped -> `unscoped-coord-op-in-multilayer`. |
| `copy X,Y,W,H to X2,Y2 [as <T>] [--over]` | Pastes `C_buf >= 0` | 5-case contract; pre-validates bounds (`move-out-of-bounds`); `--over` **pushes `σ_V`** onto M1 LIFO `history_under[p]` without clearing `rigid[V]` or `color_rev`; sets `prov_L = NEWLY_PAINTED, origin_L = None`, **`rigid[T] = False`**. | `move-out-of-bounds`, `duplicate-attachment-copy`, `ambiguous-multipart-copy`, `copy-collision`, `unknown-part-in-patch`. |
| `move_part <id> by DX,DY (--with-children \| --self-only) [--over \| --under]` | Lifts mask `M`, writes at `M+(DX,DY)` | **`(0,0)` or `0px` part strict no-op**. Pre-validates ALL lifted pixels (part + lifted children/components) stay in `[0..W-1, 0..H-1]` (`move-out-of-bounds`). Simultaneous lift (`--with-children` resolves child `pin_policy` via $J_0 = \text{joint}(\sigma_c)$: skips `whole_unit`-pinned children; for `tip_contact`, keeps components hitting `R_anchor` unlifted and lifts unanchored components — if partial lift of `c`, sets **`rigid[c] = False`** and leaves $T_c$ unchanged). Default rejects occupied destination (`move-part-collision`). **`--over`**: overwrites occupied `V != U`, **pushes `σ_V`** onto M1 LIFO `history_under[p]`, preserves `rigid[V]`/`color_rev`. **`--under`** (`R54-3`): writes empty cells (`VacatedLedger = OCCUPIED`, preserves existing `history_under`), **skips occupied cells** without altering foreground `V` or `history_under[p']`; if `skipped_count(u) > 0`, sets **`rigid[u] = False`**. Left-composes `+(DX,DY)` onto $T_u$ (setting `rigid[u] = False` if `has_buried_or_unrestored(u)` in M1). | `invalid-patch-syntax`, `unknown-part-in-patch`, `move-out-of-bounds`, `move-part-collision`. |
| `move_segment <seg_id> by DX,DY [--over \| --under]` | *(M2 only)* Lifts `S_L == seg_id` | **`(0,0)` or `0px` segment strict no-op**. Pre-validates all lifted pixels stay in `[0..W-1, 0..H-1]` (`move-out-of-bounds`). Default rejects occupied destination (`move-segment-collision`); `--over` overwrites on layer `L`; **`--under`** (`R54-3`) writes empty cells and **skips occupied cells** without altering foreground `V`. Left-composes `+(DX,DY)` onto $T_{\text{part}}$ and preserves `rigid[part]` **iff** `seg_id` owns 100% of `part`'s occupied pixels across all visible layers **AND** `skipped_count(part) == 0`; else sets **`rigid[part] = False`** (leaving $T_{\text{part}}$ unchanged on partial-segment split). | `move-segment-in-flat-mode`, `unknown-segment-in-patch`, `move-out-of-bounds`, `move-segment-collision`, `invalid-patch-syntax`. |
| `restore <U> from <S> [in R]` & `expose X,Y,W,H` | *(M1 Flat Mode ONLY)* Fills `-1` cells in $V_U$ from `C_S[p_src]` | Resolves $u_0 = \sigma_U^{(F)}$, $u_S = (\sigma^{(S)})^{-1}(u_0)$, $u_B = U$ (if $s_{\text{step}}=+1$) else $\mu(U)$; computes $V_U$ from LIFO top (or fallback `overlaps[]` if stack empty; `restore-empty-target` if $\emptyset$); enforces all 5 `restore-stale` checks (Sec 1.3 #4) + $P_S[T_{u_S}^{(S)}(q_0)] == u_S$ (`restore-source-not-owner`). Atomically writes $C_F[p] = C_S[p_{\text{src}}]$, $P_F[p] = U$, **`origin_coord_F[p] = T_{u_B}^{(B)}(q_0)`** (guaranteed in-bounds under `rigid == True`!), `prov_F[p] = BASE_STATIONARY` if ($p_B = p \land s_{\text{step}}=+1$) else `DISPLACED`, **pops ONE entry** from `history_under[p]` (if non-empty), marks `OCCUPIED`. **`expose`** is the **ONLY** op that clears entire `history_under[p] = []` (on transparent $p \in R$) and sets `VALID_TRANSPARENT`. | In M2 -> `restore-in-multilayer-forbidden`; `unknown-part-in-patch`, `unknown-restore-source`, `restore-empty-target`, `restore-source-not-owner`, `restore-stale`. |

### 4.3 Flat Mode 4-State `VacatedLedger`
Every vacated pixel $p$ (`C_F[p] == -1`) evaluates via its inherited LIFO stack `history_under[p]` (canonical `u_0` IDs; fallback to active Frame-0 `overlaps[]` `behind_0` only when `history_under[p]` is empty):
- `OCCUPIED`: $C_F[p] \ge 0$.
- `VALID_TRANSPARENT`: `expose`d OR (`history_under[p] == []` and $E_{\text{ov}}(p) = \emptyset$).
- `NEEDS_RESTORATION`: live LIFO top `u_top` (`rigid_F[u_top]` and $(T_{u_{\text{top}}}^{(F)})^{-1}(p) \in M_0(\text{top}_0)$), OR empty stack with $|E_{\text{ov}}(p)| = 1$ -> `WARN [unrestored-vacated]`.
- `STALE_OR_AMBIGUOUS`: stale LIFO top (`not rigid_F[u_top]` or $q_0 \notin M_0(\text{top}_0)$), OR empty stack with $|E_{\text{ov}}(p)| > 1$ -> `WARN [restore-ambiguous]`.

### 4.4 Multi-Layer (`M2`) Representation, Source Masks & Invariants (`R54-1`)

| M1 Validator Running in M2 | Explicit Layer-Subscripted Source | Underpaint & Depth Handling |
|---|---|---|
| `topology-change`, `part-area-drift` | **Per-part unoccluded union** $M^{\text{union}}_k(u) = \bigcup_{L \in \mathcal{L}_{\text{vis}}} M_{L,k}(u)$ | Hidden underpaint completes occluded `body`; **never** uses `ValidInteriorSupport`. |
| `new-part-hole` (`C3`, `F4`) | $M^{\text{hole}}_k(u) = M^{\text{union}}_k(u) \cup \bigcup_{L \in \mathcal{L}_{\text{vis}}(u)} \text{ValidInteriorSupport}_{L,k}(u)$ | Underpaint fills cross-layer occlusions; $\text{ValidInteriorSupport}_{L,k}(u)$ requires strictly $C_{L,k}[q] \ge 0 \land P_{L,k}[q] \ge 0$ on layer $L$. |
| Socket (`B1`) & Defective Remnants (`B3`, `R54-1`) | Union masks $M^{\text{union}}_k$ + per-layer `origin_{L,F}`, `prov_{L,F}`, $R_{L,F}(u)$, $R^*_{L,F}(u)$, **$R^{\text{def}}_{L,F}(u)$** | Socket checks $\exists L \in \mathcal{L}_{\text{vis}}$ with $P_{L,F}[q] = p$ and $\Delta_{\text{rel},L}[q] = (0,0)$; $R^{\text{def}}_{L,F}(u)$ isolates true defective remnants from valid held poses. |
| `joint-gap` / `wrong-contact-zone` | $M^{\text{union}}_k(u)$ vs $M^{\text{union}}_k(p)$ inside $T_p^{(F)}(J_0.\text{allowed\_contact})$ | Counts $J_0$-adjacency AND cross-layer same-`(x, y)` overlap with underpaint. |
| `forbidden-contact` & `wrong-parent` (`R54-1`) | **Per-layer components** $C_i \subseteq M_{L_u,F}(u)$ with **endpoint-aware** $X^{\text{adj}}(C_i, L_v, v)$ & **unshielded** $X^{\text{stack}}(C_i, L_v, v)$ via $(\text{Top}_F, \text{NextBelow}_F)$, and **$R^{\text{def}}_{L_u,F}(u)$** | Detects fully covered underlying parts; intermediate opaque layers shield cleanly; valid held poses & unmoved claws produce `0` warnings; `wrong-parent` strictly on `is_attachment_unit: true`; `forbidden-contact` on all parts with `forbidden_contacts`. |

- **Frame-0 `flip_reserve` 4-part guard (`LayerError("invalid-flip-reserve")`)**: For every `"flip_reserve": true`, `layers check` enforces: (1) `mirror_segment` exists; (2) same layer, symmetric, `flip_reserve == false`; (3) $|S_{L,0} = s| = 0$; (4) $|S_{L,0} = s.\text{mirror\_segment}| \ge 1$.
- **Other M2 invariants**: Unique `z`, `opacity == 255`, `segments_grid` mandatory when $K(u) > 1$, $\pi(S_{L,k}) \equiv P_{L,k}$, `mirror_segment == null` when `mirror_of == null` (`invalid-mirror-segment-for-unmirrored-part`), `segments[contract.segment].layer == contract.layer` (`underpaint-contract-layer-mismatch`), `allowed_occluders` on `visible == true` higher-`z` layers (`invisible-underpaint-occluder`), `segment-seam-gap` on Frame-0 simultaneously occupied split pairs only, and `--hide-layer` isolated-replay check $C_{L,k} \equiv C^{\text{iso}}_{L,k}$ (`hidden-layer-body-mismatch`).

---

## 5. Animation and Geometry Validation (`R54-1`)

Every rule is tagged under the **4-Tier Epistemic Taxonomy**: **[TIER 1 — DETERMINISTIC ALGORITHMIC]**, **[TIER 2 — CONDITIONAL STRUCTURAL INVARIANT]**, **[TIER 3 — EMPIRICALLY TESTED HEURISTIC]**, or **[TIER 4 — HUMAN VISUAL JUDGMENT]**.

### 5.1 `new-part-hole` (`B2` + `C3` + `F4` Per-Layer `ValidInteriorSupport` + Universal Centroid Bound)
1. **Effective Hole Foreground [TIER 1 / TIER 2]**: Symmetrically at Frame 0 and Frame F, build $M^{\text{hole}}_k(u) = M^{\text{union}}_k(u) \cup \bigcup_{L \in \mathcal{L}_{\text{vis}}(u)} \text{ValidInteriorSupport}_{L,k}(u)$ (strictly $C_{L,k}[q] \ge 0 \land P_{L,k}[q] \ge 0$; non-forbidden strict descendants or active same-layer `overlaps[]`/`occlusions[]`; **used ONLY by `new-part-hole`**). Extract enclosed holes using Jordan dual connectivity `(c_fg, c_bg) in {(8,4), (4,8)}` ordered by `(min_y, min_x)`.
2. **Affine Transform & Cavity Exemption [TIER 1 / TIER 2]**: Transform Frame-0 holes $H_{0,i}(\sigma_u)$ via $T_u$ to $\widehat{H}_{0,i}$; discard $H_j$ completely inside active $(\sigma^{(F)})^{-1}$-resolved $T_u(\text{cavity.region})$. Never delete ambiguous $H_j$ before matching.
3. **Candidate Edge Eligibility $(i, j) \in E_{\text{valid}}$ [TIER 1 UNIVERSAL RIGID-TELEPORT PROOF + TIER 3 HEURISTICS]**:
   - **Forward coverage** *(Tier 3, `hole_fwd_cov = 0.50`)*: $O^{\text{dil}}_{i,j} / |H_j| \ge \text{hole\_fwd\_cov}$.
   - **Universal centroid displacement bound** *(Tier 1 proof when `< 2.0`; frozen `hole_max_centroid_shift = 1.75` in `(0.0, 2.0)`)*: $\|\bar{c}(H_j) - \bar{c}(\widehat{H}_{0,i})\|_\infty \le \text{hole\_max\_centroid\_shift}$ — deterministically rejects **every** rigid integer translation $\|\Delta\|_\infty \ge 2$ across BOTH Branch A and Branch B.
   - **Branch A (`O_exact >= 1`)**: $R^{\text{dil}}_{i,j} / |\widehat{H}_{0,i}| \ge \text{hole\_recip\_cov}$ *(Tier 3, `0.50`)*.
   - **Branch B (`O_exact == 0`)**: $\widehat{H}_{0,i} \subseteq M^{\text{hole}}_F(u)$ AND $d_H^\infty(\widehat{H}_{0,i}, H_j) = 1$ AND $\exists v \in \{-1,0,1\}^2 \setminus \{(0,0)\}$ with $(\widehat{H}_{0,i}+v) \cap \widehat{H}_{0,i} = \emptyset$, $|(\widehat{H}_{0,i}+v) \cap H_j| / \max(|\widehat{H}_{0,i}|, |H_j|) \ge \text{hole\_thin\_shift\_overlap}$ (`0.50`), and $H_j \subseteq \operatorname{dilate}_8(\widehat{H}_{0,i}+v, 1)$.
   - **Resize bound** *(Tier 3, `0.25`, `2.0`, `pad = 2`)*: $\text{min} \cdot |\widehat{H}_{0,i}| \le |H_j| \le \max(|\widehat{H}_{0,i}| + \text{pad},\; \text{max} \cdot |\widehat{H}_{0,i}|)$.
4. **Exact Matching & Post-Matching Rules [TIER 1 / TIER 2 / TIER 3]**: Max-cardinality matching maximizing lexicographic $\sum(O^{\text{exact}}, O^{\text{dil}})$, then smallest edge list. Unmatched $H_j \implies$ `WARN [new-part-hole]` (`unmatched-or-split`); unmatched $\widehat{H}_{0,u}$ closing to foreground OR opening to exterior passes; unmatched $\widehat{H}_{0,u}$ with $|\widehat{H}_{0,u} \cap H_j| / |\widehat{H}_{0,u}| \ge \text{hole\_merge\_absorb}$ (`0.50`, Tier 3) $\implies$ `WARN [new-part-hole]` (`merged-holes`).

### 5.2 Transform-Aware Layer-Subscripted Socket Movement Evaluation (`B1`)
Using $\Phi_{B \to F}$ (Section 3.3), align base union masks $\widetilde{M}^{\text{union}}_B(u)$, $\widetilde{M}^{\text{union}}_B(p)$, and $\widetilde{T}_p^{(B)}(J_0.\text{anchor\_box})$ (fallback to $\widetilde{M}^{\text{union}}_B(p)$ + info note if `rigid_B[p] == False` and empty) to obtain $\widetilde{K}_B(J)$.
- $\widetilde{K}^{\text{orig}}_F(J) = \big\{q \in \widetilde{K}_B(J) \;\big|\; \exists L \in \mathcal{L}_{\text{vis}}:\; P_{L,F}[q] = p \land \text{origin}_{L,F}[q] \ne \text{None} \land \Delta_{\text{rel},L}[q] = (0, 0)\big\}$.
- `band_unchanged(J)` $\iff (M^{\text{union}}_F(p) \cap \operatorname{dilate}_8(\widetilde{K}_B(J), 1)) \equiv (\widetilde{M}^{\text{union}}_B(p) \cap \operatorname{dilate}_8(\widetilde{K}_B(J), 1))$.
- $\widetilde{K}^{\text{eff}}_F(J)$ adds $\{q \in \widetilde{K}_B(J) \mid \exists L \in \mathcal{L}_{\text{vis}}:\; P_{L,F}[q] = p \land \text{prov}_{L,F}[q] = \text{NEWLY\_PAINTED}\}$ iff `band_unchanged(J)` is `True`; else $\widetilde{K}^{\text{orig}}_F(J)$.
- $\operatorname{socket\_moved}(J) \iff (\widetilde{K}_B(J) \ne \emptyset) \land (\operatorname{socket\_contacts}_{J_0}(\widetilde{M}^{\text{union}}_B(u), \widetilde{K}^{\text{eff}}_F(J)) < J_0.\text{min\_contact\_edges} \lor |\widetilde{K}^{\text{eff}}_F(J)| / |\widetilde{K}_B(J)| < \text{min\_socket\_retain})$.

### 5.3 Layer-Subscripted Attachment Remnant & Defective Remnant (`R_def`) Detection (`B3`, `R54-1`)
Applies strictly to `is_attachment_unit: true` on frames $F \ge 1$. On every visible layer $L \in \mathcal{L}_{\text{vis}}$:
$$R_{L,F}(u) = \big\{q \in M_{L,F}(u) \;\big|\; \text{origin}_{L,F}[q] \ne \text{None} \land \Delta_{\text{rel},L}[q] = (0, 0)\big\}$$
$$R_F(u) = \bigcup_{L \in \mathcal{L}_{\text{vis}}} R_{L,F}(u), \qquad D_F(u) = M^{\text{union}}_F(u) \setminus R_F(u), \qquad E_F(u) = \widetilde{M}^{\text{union}}_B(u) \setminus M^{\text{union}}_F(u)$$
- **`pin_policy` [TIER 2]** (resolved via $J_0 = \text{joint}(\sigma_u)$, mirrored across $W$ iff $s_{\text{canvas}} = -1$):
  - `whole_unit`: if `joint-gap` passes AND (`anchor_region == null` OR $R_F(u) \cap R_{\text{anchor}} \ne \emptyset$), $P_{\text{pin},F}(u) = R_F(u)$; else $\emptyset$.
  - `tip_contact`: $P_{\text{pin},F}(u) = \bigcup \{C \in \operatorname{components}(R_F(u), c_u) \mid C \cap R_{\text{anchor}} \ne \emptyset\}$.
  - Unexcused stationary pixels: $R^*_F(u) = R_F(u) \setminus P_{\text{pin},F}(u)$ and $R^*_{L,F}(u) = R_{L,F}(u) \setminus P_{\text{pin},F}(u)$.
- **Defective Remnants $R^{\text{def}}_{L,F}(u)$ (`R54-1.2`) [TIER 1 PARTITION / TIER 2]**:
  - **Invariant 1 (`socket_moved == True`, outside active `separations`)**: $R^{\text{def}}_{L,F}(u) = R^*_{L,F}(u)$. Whenever $|R^*_F(u)| \ge 1$: if $|R^*_F(u)| = |M^{\text{union}}_F(u)| \implies$ `WARN [left-behind]`; else $\implies$ `WARN [partial-left-behind]`.
  - **Invariant 2 (`socket_moved == False`, $|D_F| \ge 1, |R^*_F| \ge 1, |E_F| \ge 1$, outside active `separations`)**: Every component $K \subseteq R^*_F(u)$ MUST directly contact **both** $\widetilde{K}^{\text{eff}}_F(J)$ and $D_F(u)$; the union of failing components intersected with $R^*_{L,F}(u)$ forms $R^{\text{def}}_{L,F}(u)$ and emits `WARN [partial-left-behind]`.
  - **Otherwise** (Frame 0, valid held poses, unmoved parts, active `separations`, or `is_attachment_unit: false`): **$R^{\text{def}}_{L,F}(u) = \emptyset$**.
- **Stationary-socket connected distal stubs (`2A`/`2E-2`)**: Intentionally excluded from default structural invariants; tracked via `part-area-drift`, crops/diff sheets, and `anatomy_calibration/` research.

### 5.4 Endpoint-Aware Visible Same-Layer & Cross-Layer Contacts (`R54-1`), `anatomy check` & Level 1 Checks
- **Unified Visible Contact Model (M1 & M2) [TIER 2]**: For every visible layer $L_u \in \mathcal{L}_{\text{vis}}$, every part $u$, each component $C_i \subseteq M_{L_u,F}(u)$ (`parts[u].connectivity`), and every non-allowed part $v \notin \{u, p\} \cup \text{children}(u) \cup \text{expand}(\text{allowed\_contacts}(u))$ on visible layer $L_v \in \mathcal{L}_{\text{vis}}$:
  - Compute endpoint-aware visible adjacency $X^{\text{adj}}(C_i, L_v, v)$ and unshielded direct stacked overlap $X^{\text{stack}}(C_i, L_v, v)$ (Section 1.1), with $X^{\text{vis}} = X^{\text{adj}} \cup X^{\text{stack}}$.
  - Skip if $C_i^{\text{vis}} = \emptyset$ OR active `complete_occlusion: true` on $u$ OR $X^{\text{vis}} = \emptyset$.
  - **Same layer ($L_u = L_v$, including all of M1 Flat Mode)**: Never excused as depth crossing; emit `WARN [wrong-parent]` (iff `is_attachment_unit: true`) and/or `WARN [forbidden-contact]` (iff $v \in \text{expand}(\text{forbidden\_contacts}(u))$) on every frame (including Frame 0 in `anatomy check`).
  - **Cross layer ($L_u \ne L_v$)**: Clean depth crossing ($z_{L_u} > z_{L_v}$ pass-over or $z_{L_u} < z_{L_v}$ pass-behind) iff **$C_i \cap R^{\text{def}}_{L_u,F}(u) = \emptyset$** AND ($C_i$ contacts parent $p$ on $M^{\text{union}}_F(p)$ via $J_0$-adjacency or cross-layer overlap OR `parent == null` OR active `separations` covers $u$); otherwise emit `WARN [wrong-parent]` (iff `is_attachment_unit: true`) and/or `WARN [forbidden-contact]` (iff $v \in \text{expand}(\text{forbidden\_contacts}(u))$) attributed strictly to $(L_u, C_i)$, $X^{\text{adj}}$, $X^{\text{stack}}$, and $C_i \cap R^{\text{def}}_{L_u,F}(u)$.
- **Explicit `pixelsmith anatomy check <anatomy.json> [--strict] [--workspace-root <dir>]` Frame-0 Scope**: Runs F3/`R54-2` pre-parse containment, closed-schema & static graph checks (`unknown-reference-id`, Group-A symmetry), `(W, H)` parity, `unknown-part-in-parts-grid`, `frame0-ownership-mismatch`, `empty-joint-anchor` (`AnatomyError`, exit `2`), PLUS Frame-0 `WARN` checks: `topology-change`, `joint-gap`/`wrong-contact-zone`, Frame-0 `separations`, and Frame-0 Contact Matrix (`forbidden-contact` + `wrong-parent` with endpoint-aware `overlaps[]` + `allowed_contacts`). Does NOT run multi-frame animation checks (`left-behind`, `partial-left-behind`, `part-area-drift`, `new-part-hole`, `unrestored-vacated`, `restore-ambiguous`, `split-part-move`, `unknown-frame-in-anatomy-rule`).
- **Separations [TIER 1 / TIER 2]**: $d_{\text{cell}}$ on $M^{\text{union}}_F$ with empty-mask guard (`complete_occlusion: true` -> pass; else `WARN [missing-separated-part]`); exempts `joint-gap` and `left-behind`, never suppressing Invariant 2 when `min_gap_px == 0`; post-flip runtime check enforces `conflicting-overlap-and-separation`.
- **`part-area-drift` [TIER 3]** (`default_area_tolerance = 0.25`, resolved via `parts[σ_u].area_tolerance` on $M^{\text{union}}_F$) & 4x–8x failure crops to `<out>/anatomy/<frame_id>_<code>.png` **[TIER 1]**.

---

## 6. Complete Formal Artifact Schemas (`R54-2`, `R54-4`)

### 6.1 Fail-Closed Trusted Workspace Root & Unified 6-Stage Containment (`R54-2`)
1. **Canonical serialization**: Text grids emit UTF-8 LF (`\n`), accept CRLF/LF on read, normalize `\r\n`/`\r` -> `\n` before SHA-256 hashing. JSON hashes via `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")`.
2. **Fail-Closed `trusted_workspace_root` (BEFORE opening ANY file — applies to ALL anatomy/layers `spec.json`, ALL direct strict-artifact CLI commands, and ALL `--workspace-root` calls)**:
   - Priority 1: Explicit `--workspace-root <dir>` / API `workspace_root` -> existing dir `W = resolve(strict=True)`, reject if `W == W.parent` (`untrusted-workspace-root`).
   - Priority 2: Walk lexical ancestors of `Path(os.path.abspath(entry_path)).parent` strictly before filesystem root (`d != d.parent`) to nearest `.git` / `pyproject.toml`; reject if `d.is_symlink()` (`path-escapes-trusted-root`), else `W = d.resolve(strict=True)`, reject if `W == W.parent` (`untrusted-workspace-root`).
   - Priority 3: **Fail closed** (`untrusted-workspace-root`) — zero `cwd`, leaf-dir, or parent-hop fallbacks!
3. **6-Stage Path Syntax & Containment**:
   - **Stage 1 (Lexical syntax -> `invalid-relative-path`)**: Reject empty, NUL, `\`, leading `/`, `:`, `//`, `.`, embedded `..`; `spec.json` allows `<= 2` leading `..`; strict artifacts allow **zero `..`**.
   - **Stage 2 (Pre-parse `P_0` prefix & entry containment -> `path-escapes-trusted-root`)**: Verify `resolved_entry` (regular file) & `resolved_entry_dir` inside `W` with `resolved_entry.is_relative_to(resolved_entry_dir)`; find longest lexical prefix `P_0` of `entry_abs.parent` with `P_0.resolve(strict=True) == W` AND `not P_0.is_symlink()` (handles macOS `/tmp`/`/var` & Windows drive-case/8.3 aliases above `W`); walk every intermediate directory strictly below `P_0` verifying each resolves inside `W`.
   - **Stage 3 (Lexical `sprite_root` — `spec.json`)**: `lexical_master = normpath(resolved_entry_dir / spec.master)` and `lexical_sprite_root = lexical_master.parent` inside `W`. *(Direct strict artifacts use `resolved_artifact_root = resolved_entry_dir`.)*
   - **Stage 4 (Resolved `sprite_root` — `spec.json`)**: `resolved_sprite_root = lexical_sprite_root.resolve(strict=True)` is an existing dir inside `W` (walking intermediate dirs from `W`).
   - **Stage 5 (Resolved `master` — `spec.json`)**: `resolved_master = lexical_master.resolve(strict=True)` is a regular file inside BOTH `resolved_sprite_root` AND `W`.
   - **Stage 6 (All other referenced files)**: Every referenced file walks intermediate dirs and resolves to a regular file inside BOTH `resolved_sprite_root` (or `resolved_artifact_root`) AND `W` (`path-escapes-trusted-root`, `missing-referenced-file`). All grids match `master.pgrid`'s `(W, H)` (`grid-dimension-mismatch`).
4. **Unified Open vs Closed Schema Policy (`R54-4` — identical in `M1a` preflight & runtime)**:
   - **`spec.json`**: **OPEN** at top level and on `frames[i]` objects for custom/legacy metadata; strict typing on all known legacy & M1/M2 keys (`invalid-spec-field`, `invalid-field-type`); recursive ban on `"approved"` / `"approval*"` (case-insensitive) at any depth whenever `"anatomy"` or `"layers"` is enabled (`SpecError("ai-approval-field-forbidden")`).
   - **Closed strict artifacts** (`anatomy.json`, `layers.json`, `manifest.json`, `anatomy.lock.json`, `freeze_manifest.json`, `anatomy_params_frozen.json`, corpus `expected.json`): **CLOSED** (reject unknown keys -> `unknown-schema-field`; reject `"approved"` / `"approval*"` -> `ai-approval-field-forbidden`).
   - All numeric fields reject `isinstance(v, bool)` (`invalid-field-type`). Frame-0 boxes fit `[0..W, 0..H]` (`rect-out-of-bounds`). `coordinate_space` enums (`invalid-coordinate-space`): `"world_master"`, `"behind_master"`, `"occluder_master"`, `"part_master"`.

### 6.2 `anatomy.json` (`pixelsmith-anatomy/1`, Closed Schema)
Required: `schema`, `master`, `parts_grid`, `handedness`, `parts` (`1..62` entries, `legend-capacity-exceeded`), `joints`. Optional: `groups` (`{}`), `overlaps` (`[]`), `separations` (`[]`), `occlusions` (`[]`), `cavities` (`[]`).
- **Part fields**: `parent` (req; `"group"` forbidden), `mirror_of` (`null`), `is_attachment_unit` (`false`), `topology` (req), `connectivity` (req, `4|8`), `area_tolerance` (`0.25`, `float>=0|null`), `forbidden_contacts` (`[]`, no self/parent), `allowed_contacts` (`[]`, no self, disjoint from `forbidden_contacts` -> `conflicting-allowed-and-forbidden-contact`, Group-A mirror-symmetric). All cross-references validated (`unknown-reference-id`).
- **Joint & array rules**: Unique `id` (`duplicate-rule-id`), no self-ref (`invalid-self-reference`), non-empty `frames` (`empty-frame-list`), `"all"` forbidden on `occlusions`/`cavities`.

### 6.3 `layers.json` (`pixelsmith-layers/1`, Closed Schema)
Required: `schema`, `anatomy`, `flip_x_policy` (`"forbidden"|"in_place_same_layer"`), `segments_grid` (non-null if any $K(u) > 1$), `layers[]` (unique `id`, unique `z`, `visible`, `opacity: 255`), `segments` (`1..62` entries, `<= 1` per `(part, layer)`, `mirror_segment`, optional `flip_reserve: bool` default `false` subject to 4-part `invalid-flip-reserve` check). Optional: `underpaint_contracts[]` (unique `(layer, segment)`, segment on layer, `visible: true` higher-`z` `allowed_occluders`, `"required_coverage"` forbidden). All cross-references validated (`unknown-reference-id`).

### 6.4 `spec.json`, `manifest.json` (`M3-A`), `anatomy.lock.json`, Text Grids & Frozen Corpus
- **`spec.json` extensions**: Optional `anatomy`, `layers` (requires `anatomy`), `frames[i].parts`, `checks.min_socket_retain` (`(0.0, 1.0]`, forbidden in `anatomy_held_out/`); non-Frame-0 flat `frames[i].grid` forbidden in M2 (`invalid-spec-field`).
- **`manifest.json` (`pixelsmith-layer-manifest/1`, Closed — M3-A)**: `schema`, `app`, `version`, `name`, `size`, `ppu`, `loop`, `pivot` (`"bottom"|"center"`), optional `pivot_norm_unity` (`[0.5,0.0]|[0.5,0.5]`), `direction` (`"forward"|"pingpong"`), `palette`, ascending `layers[]`, `frames[]` (`flattened_png`, `layer_pngs` all `0` `..` within build dir).
- **`anatomy.lock.json` (`pixelsmith-rig-lock/1`, Closed — Policy B)**: `schema`, `mode` (`"m1"|"m2"`), `canonicalization: {"text":"utf8-lf","json":"utf8-sorted-keys-compact"}`, `files` (exact required file set, `0` `..`).
- **Text grids (`.parts`, `.segments`, `.mask`)**: Verbatim post-`---` rows stripping only a single optional EOF `\n`; `.mask` allows ONLY `'.'` and `'1'` (`invalid-mask-character`); `MAX_PARTS = MAX_SEGMENTS = 62`.
- **`anatomy_params_frozen.json` (`pixelsmith-anatomy-params/1`, Closed)**: All **10** frozen Tier-3 constants (`min_socket_retain`, `hole_fwd_cov`, `hole_recip_cov`, `hole_thin_shift_overlap`, `hole_resize_min`, `hole_resize_max`, `hole_resize_abs_pad`, `hole_max_centroid_shift` in `(0, 2)`, `hole_merge_absorb`, `default_area_tolerance`) + `calibration_log_sha256`.
- **`anatomy_held_out/freeze_manifest.json` (`pixelsmith-corpus-freeze/1`, Closed)**: Hashes 100% of files inside `anatomy_held_out/` (verified by standalone validator-independent `M1a` preflight before `anatomy.py` exists).

---

## 7. Complete Canonical Error & Lint Code Registry (`111` Audited Codes)

| Code | Kind / Stage | Trigger Condition |
|---|---|---|
| `layers-requires-anatomy` / `invalid-spec-field` / `unknown-frame-in-anatomy-rule` | `SpecError` (`load_spec`) | `layers` without `anatomy`, invalid M1/M2 field or M2 flat `frames[i].grid`, or anatomy rule naming nonexistent frame ID |
| `lock-invalidated` | **`LockError` (`SpecError` subclass, exit `2`, non-ignorable under `--require-lock`)** | Missing `anatomy.lock.json`, M1 lock on M2 spec, extra/missing entries, or canonical SHA-256 mismatch |
| `untrusted-workspace-root` | `SpecError` / `AnatomyError` / `LayerError` (pre-parse) | Fail-closed rejection when no `--workspace-root` and no enclosing `.git`/`pyproject.toml` exist, or root resolves to filesystem root (`R54-2`) |
| `unknown-schema-field` / `invalid-field-type` / `invalid-relative-path` / `path-escapes-trusted-root` / `missing-referenced-file` / `grid-dimension-mismatch` / `rect-out-of-bounds` / `legend-capacity-exceeded` | `AnatomyError` / `LayerError` / `SpecError` | Closed-schema unknown key, bad type (`bool`-as-`int`), bad syntax/embedded or excessive `..`, symlink or path escape outside trusted root (`R54-2`), missing file, `(W, H)` mismatch, out-of-bounds rect, or `> 62` parts/segments |
| `ai-approval-field-forbidden` | `AnatomyError` / `LayerError` / `SpecError` | `"approved"` or `"approval*"` key present at any depth in closed artifacts or anatomy/layers-enabled `spec.json` (`R54-4`) |
| `unknown-reference-id` | `AnatomyError` (`load_anatomy`) / `LayerError` (`load_layers`) | Unknown part or `group:<gid>` cross-reference in `anatomy.json`, or unknown part/layer/segment cross-reference in `layers.json` |
| `invalid-handedness` / `asymmetric-mirror-of` / `asymmetric-mirror-hierarchy` / `asymmetric-mirror-contract` / `invalid-coordinate-space` / `conflicting-allowed-and-forbidden-contact` | `AnatomyError` (load) | Bad `handedness`, non-symmetric `mirror_of`, broken Group-A mirror symmetry, bad `coordinate_space` enum, or part listed in both `allowed_contacts` and `forbidden_contacts` |
| `duplicate-relationship-field` / `part-in-multiple-groups` / `root-part-cannot-have-parent-joint` / `duplicate-child-joint` / `missing-joint-or-separation` / `empty-joint-anchor` / `duplicate-rule-id` / `invalid-self-reference` / `empty-frame-list` | `AnatomyError` / `LayerError` (load) | Duplicate `"group"`/`"parent"`, multi-group part, bad joint hierarchy, empty Frame-0 `anchor_box`, duplicate rule `id`/contract pair, self-reference, or empty `frames: []` |
| `invalid-pin-policy` / `pin-policy-requires-attachment-unit` / `invalid-separation-bounds` / `duplicate-separation-rule` / `conflicting-overlap-and-separation` / `invalid-occlusion-or-cavity-frames` | `AnatomyError` (load / runtime) | Invalid `pin_policy`, `pin_policy` on non-attachment, bad separation bounds, duplicate separation, overlap-vs-separation conflict (load + post-flip runtime), or `"all"`/`[]` on `occlusions`/`cavities` |
| `unknown-part-in-parts-grid` / `frame0-ownership-mismatch` | `AnatomyError` (`anatomy check`) | Unknown part in `.parts`, `(master >= 0) != (parts >= 0)`, or `UNKNOWN` at Frame 0 |
| `invalid-patch-syntax` / `layer-directive-in-flat-mode` / `move-segment-in-flat-mode` / `restore-in-multilayer-forbidden` / `unknown-part-in-patch` / `unknown-layer-in-patch` / `unknown-segment-in-patch` / `unknown-restore-source` | `PatchError` | Malformed flags (incl. `--over --under`), M2 ops in M1, `restore` in M2, or unknown part/layer/segment/source-frame ID |
| `unscoped-coord-op-in-multilayer` / `part-not-on-layer` / `inactive-flip-reserve-segment` / `ownership-reassignment-conflict` | `PatchError` | M2 coord op without `layer <L>`, part absent on `<L>`, writing inactive flip-reserve without `--allow-reserve`, or cross-part write without `own --reown` |
| `move-out-of-bounds` / `copy-collision` / `move-collision` / `move-part-collision` / `move-segment-collision` / `duplicate-attachment-copy` / `ambiguous-multipart-copy` / `restore-empty-target` / `restore-source-not-owner` / `restore-stale` / `flip-x-forbidden-by-layers` | `PatchError` | Off-canvas destination in `move`/`move_part`/`move_segment`/`shift`/`copy` (`R54-5`), unflagged cross-part overwrite, duplicate/ambiguous `copy`, empty `V_U` / out-of-order LIFO target, bad restore owner, stale `rigid`/buried/`color_rev`/direct-grid/ambiguous target (`R54-3`/`R54-5`), or `flip x` under `flip_x_policy: "forbidden"` |
| `invalid-flip-x-policy` / `invalid-flip-reserve` / `duplicate-layer-z` / `unsupported-layer-opacity` / `unmapped-part-in-layers` / `missing-segments-grid-for-split-part` / `segment-multi-layer` / `duplicate-part-segment-on-layer` / `unknown-segment-in-segments-grid` / `segment-part-mismatch` | `LayerError` (M2 load/check) | Bad `flip_x_policy`, failed Frame-0 4-part `flip_reserve` check, duplicate `z`, `opacity != 255`, unmapped part, split part missing `segments_grid`, duplicate `(part, layer)` segment, unknown `.segments` ID, or $\pi(S_L) \ne P_L$ |
| `cross-layer-mirror-segment-forbidden` / `missing-same-layer-mirror-segment` / `invalid-mirror-segment-for-unmirrored-part` / `underpaint-contract-layer-mismatch` / `invisible-underpaint-occluder` | `LayerError` (M2 load/check) | Cross-layer/asymmetric `mirror_segment`, missing same-layer reserve, `mirror_segment` on `mirror_of: null` part, contract segment on wrong layer, or occluder on `visible: false` layer |
| `rect-coverage-not-ground-truth` / `missing-expected-coverage-mask` / `invalid-mask-character` / `empty-expected-coverage-mask` / `overlapping-expected-coverage-masks` / `missing-underpaint-segments-for-multi-contract` / `expected-coverage-outside-occluder` / `underpaint-outside-occluder` / `underpaint-overwrites-visible` / `invalid-underpaint-occluder` / `underpaint-incomplete` / `underpaint-exceeds-expected-coverage` / `composite-mismatch-f0` | `LayerError` (M2 check) | Legacy `required_coverage`, bad/empty/overlapping `.mask`, missing `underpaint_segments`, occluder bounds, $M_{\text{up}, c} \ne E_{\text{cov}, c}$, or `composite(visible, f0) != master` |
| `segment-seam-gap` | `LayerError` / `WARN` (M2) | Frame-0 simultaneously occupied split-part segments separate across frames |
| `missing-frame-parts` / `unowned-pixels` / `unowned-segments` / `missing-attachment-unit` / `missing-separated-part` | `WARN` (frame lint) | Full-grid frame lacks `.parts`, `UNKNOWN` pixels/segments, or vanished attachment/separated part without `complete_occlusion: true` |
| `part-area-drift` / `new-part-hole` / `joint-gap` / `wrong-contact-zone` / `separation-gap-too-small` / `separation-distance-exceeded` / `wrong-parent` / `forbidden-contact` | `WARN` (frame lint / Frame-0 `anatomy check`) | Area drift (`Tier 3`), hole failure (`C3`), joint contact gap, separation bounds, or endpoint-aware visible unauthorized (`is_attachment_unit: true`) / forbidden contact (`R54-1`) |
| `left-behind` / `partial-left-behind` / `topology-change` / `invalid-occlusion` / `unrestored-vacated` / `restore-ambiguous` / `split-part-move` / `hidden-layer-body-mismatch` | `WARN` (frame lint / `--hide-layer`) | Unpinned defective remnants, topology breach, empty occlusion, vacated ledger / stale LIFO warnings, partial raw `move` on attachment unit, or `--hide-layer` isolated-replay diff |

---

## 8. Tree Enemy Canonical Example (Direct Fixture-Verified Baseline, `R54-1`)

### 8.1 Direct Pixel Verification (`examples/tree_enemy/master.pgrid`, `128x128`, `6,655` opaque px)
- **Localized claw overlaps (`overlaps[]`, endpoint-aware, zero blanket whitelisting)**:
  - `ov_right_claw_inner_trunk` `[45,93,6,4]` (`18` opaque px): `[45,91,6,2]` has transparent `x=49` across `y=91..93` (zero Flat Mode contact); all Flat Mode contact pixels lie inside `[45,93,6,4]`.
  - `ov_right_claw_mid_root` `[36,100,7,7]` (`32` opaque px): endpoint-aware `edge_exempt` symmetrically covers `(40,106) <-> (40,107)` in both directions without expanding into `y=107`.
  - `ov_right_claw_outer_root` `[30,103,5,4]` (`12` opaque px): encloses both claw tip (`y=103..104`) and root flange (`y=105..106`).
- **Audited minimal sibling `allowed_contacts`** (100% Group-A mirror-symmetric): `root_right`/`root_left` (`["root_center", "root_back"]`), `root_center` (`["root_right", "root_left", "root_back"]`), `right_claw_outer` <-> `right_claw_middle`, `left_claw_outer` <-> `left_claw_middle`. All 6 claws strictly retain `"forbidden_contacts": ["trunk", "group:roots"]`.
- **Anchors**: `j_root_right` `[22,110,14,6]` (`26px`), `j_root_center` `[36,114,30,8]` (`97px`), `j_root_left` `[73,110,32,10]` (`120px`; `0px` overlap, `0px` in `x=66..72` gap), `j_right_shoulder` `[42,62,10,14]` (`109px`), `j_left_shoulder` `[76,72,10,14]` (`118px`), `j_right_wrist` `[32,81,14,6]` (`62px`), `j_left_wrist` `[90,84,14,6]` (`75px`).
- **`examples/tree_enemy/master_x4.png`**: Explicitly kept **untracked**.

### 8.2 Canonical `anatomy.json` & `layers.json`
- **Canonical `anatomy.json`**: Inherited verbatim from [PLAN-anatomy-attachments-R5.4.md Section 8.2](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.4.md#L412-L469) (passes 100% of Group-A symmetry, zero `unknown-reference-id`, zero blanket whitelisting, and Frame-0 `anatomy check --strict`).
- **Canonical `layers.json`**: Inherited verbatim from [PLAN-anatomy-attachments-R5.2.md Section 8](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.2.md#L392-L454) (`28` segments, `flip_x_policy: "in_place_same_layer"`, `10` `"flip_reserve": true` entries, multi-contract `underpaint/body.segments`).

---

## 9. Milestones, Normative Regression Suite & Verification Gate (M3-A Only)

> **Planning Baseline (Pending Human Sign-Off — NOT `HUMAN APPROVED`)**: Three architecture milestones (`M1`, `M2`, `M3` = M3-A only; M3-B `.aseprite` deferred to a separate future plan) delivered as **five sequential commits directly on `main`** (`M1a`, `M1b`, `M1c`, `M2`, `M3`; zero branches, worktrees, or pushes; logged override of [3-implement.md](file:///d:/pixelsmith/prompts/3-implement.md#L14)).

### 9.1 Five Sequential Direct-`main` Commits & CLI Surface
- **CLI Surface**:
  - **M1**: `pixelsmith anatomy check|preview|lock [--workspace-root <dir>]`, `pixelsmith anim lint|build --require-lock [--workspace-root <dir>]` (non-ignorable `LockError`).
  - **M2**: `pixelsmith layers propose|check|preview [--workspace-root <dir>]`, `pixelsmith anim lint|build [--hide-layer <id>]...`.
  - **M3 (M3-A Only)**: Automatic `layers/<layer_id>/frame_NNN.png` + AnimSpec-aligned `manifest.json` (`pixelsmith-layer-manifest/1`) on Multi-Layer `anim build` with `0px` RGBA composite equivalence. *(No `--aseprite-experimental`, no `src/pixelsmith/aseprite.py`, no `tests/aseprite_verify.py`, no `import_aseprite.lua` in this plan.)*
- **Five Commits (Rollbackable via `git revert`)**:
  1. **`M1a` (Freeze Corpus & Validator-Independent Preflight)**: Track `examples/tree_enemy/{brief.json,master.pgrid,anims/idle/spec.json,anims/idle/*.patch}` (excl. `**/out/`, keeping `master_x4.png` untracked), create `evals/corpus/anatomy_calibration/`, author blind `evals/corpus/anatomy_held_out/` + 100%-coverage `freeze_manifest.json` + `baseline_anatomy_v0_2_0.json` in a separate zero-context session, and `[MODIFY] tests/test_evals.py` with standalone preflight (open `spec.json` + approval ban per `R54-4`, closed strict artifacts, `R54-2` paths, grid/parts parity, canonical SHA-256 — zero `anatomy.py` import).
  2. **`M1b` (M1 Engine, Validators & Frozen Params Gate)**: Implement `src/pixelsmith/anatomy.py`, `[MODIFY] src/pixelsmith/{patch,anim,animlint,cli}.py`, `tests/test_anatomy_m1.py`, `tests/fixtures/syn_3claw/*`; calibrate strictly on `anatomy_calibration/`; commit `evals/corpus/anatomy_params_frozen.json` (all 10 constants) + `tests/test_evals.py` runtime-parity & zero-held-out-override gates.
  3. **`M1c` (One-Shot `M1.4` Evaluation & Human Review)**: Run single untuned evaluation on `anatomy_held_out/` (non-Goodhart fallback: structural fix + `anatomy_held_out_v2`), commit eval report + `examples/tree_enemy/{anatomy.json,master.parts,anatomy.lock.json,anims/claw_reach/*}`, pause for human review of `claw_reach.gif`.
  4. **`M2` (Render Layers & Underpainting)**: Implement `src/pixelsmith/layers.py`, `[MODIFY] src/pixelsmith/{anatomy,patch,anim,cli}.py`, `tests/test_layers_m2.py`, `examples/tree_enemy/{layers.json,master.segments,underpaint/*,anims/claw_reach_layered/*}`; enforce per-layer & union masks, `R_def`-gated visible contacts (`R54-1`), `flip_reserve` 4-part check, 5-panel `layers preview`, and all-frame `--hide-layer` replay; pause for human 5-panel + GIF review.
  5. **`M3` (M3-A Layered PNG Export, `manifest.json` & Clean-Archive Gate)**: Implement `src/pixelsmith/export_layers.py`, `[MODIFY] src/pixelsmith/{anim,cli}.py`, `tests/test_export_m3.py`, `[MODIFY] {README.md,CHANGELOG.md,skills/pixelsmith/SKILL.md}`, `[NEW] skills/pixelsmith/references/anatomy-and-layers.md`; assert `0px` RGBA composite equivalence vs `frames/NAME_kk.png`, `SKILL.md <= 110` lines, and clean `git archive HEAD` fresh-venv `pytest -q`.

### 9.2 Mandatory R5.5 Normative Regression Cases (`101` Total Paired Cases: `88` R5.4 + `13` R5.5 Cases)

| ID | Setup | Operation | Expected Result | Expected Code(s) |
|---|---|---|---|---|
| `R55-01` | M2: `2x2` `root_right` (`body`, `z=30`) completely underneath `4x4` `right_claw` (`front_arms`, `z=40`), no intermediate layer | `right_hand` moves away (`socket_moved=True`), leaving `right_claw` stranded over `root_right` | Detected strictly via $X^{\text{stack}} \ne \emptyset$ ($X^{\text{adj}} = \emptyset$) | `WARN [left-behind]`, `WARN [wrong-parent]`, `WARN [forbidden-contact]` |
| `R55-02` | M2: `right_hand` + `right_claw_inner` (`front_arms`, `z=40`) validly positioned over `trunk` (`body`, `z=30`) | (a) Held pose `f2` (`base: f1`, no arm motion); (b) `canopy` moves `+1px` while right arm stays still | `socket_moved=False`, $D_F = \emptyset \implies R^{\text{def}} = \emptyset$; clean depth crossing | `0` warnings (PASS) |
| `R55-03` | Flat Mode: `right_claw_middle` (`(40,105..106)`) touches `root_right` (`(40,107..108)`), `ov_right_claw_mid_root` = `[36,100,7,7]` (`y=100..106`) | (a) Lint both roles (`claw -> root` and `root -> claw`); (b) add stray claw pixel at `(41,107)` outside box | (a) Both roles exempt via `edge_exempt` (`p_occ=(40,106) ∈ R_eff`); (b) BOTH roles flag stray `(41,107)` | (a) `0` warnings; (b) `WARN [wrong-parent]` (+ `WARN [forbidden-contact]` on claw) |
| `R55-04` | Canonical Tree Enemy `anatomy.json` (Sec 8.2) + `master.pgrid` + `master.parts` | (a) `pixelsmith anatomy check examples/tree_enemy/anatomy.json --strict`; (b) add 1 claw pixel touching `trunk` at `(50,92)` outside `[45,93,6,4]` | (a) Clean Frame-0 contact matrix; (b) Frame-0 strict check fails | (a) exit `0`, `0` warnings; (b) exit `1`, `WARN [wrong-parent]`, `WARN [forbidden-contact]` |
| `R55-05` | M2 3-layer stack: `back_roots` (`z=10`, `root_back`), `body` (`z=30`, `trunk`), `front_arms` (`z=40`, stranded `right_claw`) | Lint stranded `right_claw` against `back_roots` vs `body` | `NextBelow_F = (body, trunk)` shields `back_roots`: `0` warnings vs `back_roots`; flags ONLY `trunk` | `0` vs `root_back`; `WARN [wrong-parent]` + `WARN [forbidden-contact]` vs `trunk` |
| `R55-06` | M1 3-level stack: `trunk` <- `right_hand` (`--over`) <- `vine` (`--over`) (`history_under=['trunk','right_hand']`) | (a) `vine` leaves -> `restore trunk`; (b) `restore right_hand from f0` -> `right_hand` leaves -> `restore trunk from f0`; (c) `expose` on vacated cell | (a) Out-of-order rejected; (b) Sequential pops restore both; (c) `expose` clears full stack to `VALID_TRANSPARENT` | (a) `PatchError("restore-empty-target")`; (b) `OK`; (c) `OK` |
| `R55-07` | M1: `history_under[p] = ['trunk', 'right_hand']`, `vine` leaves `p`, `right_hand` is stale | (a) Manual repaint `own right_hand` + `set p C`; (b) Manual repaint `own canopy` + `set p C` | (a) Pops ONLY `'right_hand'`, keeping `['trunk']` intact beneath; (b) Preserves full `['trunk', 'right_hand']` beneath `canopy` | `0` lost buried entries (`rigid` of repainted part `= False`) |
| `R55-08` | M1: `right_hand` buried at depth `0` beneath `vine` (`history_under[p]=['right_hand','vine']`), followed by `flip x` | Move post-flip `left_hand` ($\sigma_{\text{left\_hand}}=\text{right\_hand}$), then uncover & `restore left_hand` | Full-depth canonical scan finds `'right_hand'` at depth `0` -> sets `rigid[left_hand]=False` -> `restore` fails | `PatchError("restore-stale")` |
| `R55-09` | M1 & M2: `move_part` / `move_segment` with `--under` | (a) Destination empty (`skipped=0`); (b) `2px` land on occupied `trunk` (`skipped=2`) then `restore`; (c) `--over --under` together | (a) Preserves `rigid=True`; (b) Leaves `trunk` untouched, sets `rigid[u]=False`, `restore` fails; (c) Syntax rejected | (a) `OK`; (b) `PatchError("restore-stale")`; (c) `PatchError("invalid-patch-syntax")` |
| `R55-10` | Non-repo `/tmp/spec.json` (`anatomy` enabled), `--workspace-root /`, symlinked leaf `/work/evil -> /etc`, external bounce `/outside/link -> /repo`, macOS `/tmp -> /private/tmp` & Windows `d:/` / `RUNNER~1` | Direct CLI `anatomy check` / `anim lint` pre-parse containment | Non-repo & `/` fail closed; symlink escapes blocked pre-parse; macOS/Windows OS aliases strictly above `P_0` succeed | `untrusted-workspace-root`, `path-escapes-trusted-root`, or `OK` |
| `R55-11` | `spec.json` with `"anatomy"`, custom top-level `"author": "alice"`, custom `frames[0].custom_tag`; vs `anatomy.json` with unknown `"extra": 1` | Run `M1a` preflight AND runtime `load_spec()` / `load_anatomy()` | Open `spec.json` metadata passes BOTH preflight and runtime; closed `anatomy.json` rejects unknown key | `OK` (`spec.json`); `AnatomyError("unknown-schema-field")` (`anatomy.json`) |
| `R55-12` | Anatomy-enabled `spec.json` with nested `frames[0].meta.approval_status: "yes"`; closed `anatomy.json` with `"approved": true` | Run `M1a` preflight AND runtime loaders | Rejected recursively at any depth in BOTH preflight and runtime | `SpecError("ai-approval-field-forbidden")`; `AnatomyError("ai-approval-field-forbidden")` |
| `R55-13` | (a) `move_part`/`move_segment`/`move`/`shift` pushing pixel to `x=-1`; (b) M1 non-Frame-0 `frames[1].grid` (+ chained `f2` `base: f1`) followed by `restore`; (c) M2 non-Frame-0 flat `frames[1].grid` | Execute patch / resolve frames | (a) Rejected before mutation; (b) `rigid[*]=False` on `f1` & `f2`, blocking `restore`; (c) M2 flat grid rejected | (a) `PatchError("move-out-of-bounds")`; (b) `PatchError("restore-stale")`; (c) `SpecError("invalid-spec-field")` |

### 9.3 Phase 3 Exit Gate Commands (M3-A Only — Zero `.aseprite` References)
```powershell
$env:PYTHONPATH="src"; python -m pytest -q
pixelsmith anim lint examples/slime/anims/idle/spec.json --strict
pixelsmith anatomy check examples/tree_enemy/anatomy.json --strict
pixelsmith layers check examples/tree_enemy/layers.json --strict
pixelsmith anim build examples/tree_enemy/anims/claw_reach/spec.json -o $env:TEMP\ps_m1 --strict --require-lock
pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o $env:TEMP\ps_m3 --strict --require-lock
pixelsmith anim build examples/tree_enemy/anims/claw_reach_layered/spec.json -o $env:TEMP\ps_m3 --hide-layer front_arms --strict
# Plus clean `git archive HEAD` zip -> fresh virtualenv `pip install ".[dev]"` -> `pytest -q`
```

---

## 10. Explicit Guarantees, Heuristics, Uncertainties & Backward Compatibility

- **Backward Compatibility**: Pure legacy `v0.2.0` specs (no `"anatomy"`, no `"layers"`, no `--workspace-root`) stay on the untouched `v0.2.0` codepath; `retime` works via `resolve_frames()`; standalone `pixelsmith patch` rejects M1/M2 directives with an actionable `PatchError`; M1/M2 specs require `pixelsmith >= 0.3.0`.
- **4-Tier Epistemic Guarantee Table**:

| Tier | Exact Scope & Honest Boundaries |
|---|---|
| **Tier 1 — Deterministic Algorithmic Behavior** | (1) Fail-closed `trusted_workspace_root` & OS-safe `P_0` 6-stage symlink containment (`R54-2`); (2) Inherited LIFO `history_under` (push/pop/expose/deep-canonical rules), `--under` clipping, canonical `color_rev[u_0][y_0,x_0]`, off-canvas `move-out-of-bounds` rejection, strict `rigid=True` bijection, and restored `origin_coord = T_{u_B}^{(B)}(q_0)` across all 8 $(s_S, s_B, s_F)$ parities (`R54-3`, `R54-5`); (3) Affine group $(T_u, \sigma_u)$, immutable `origin_L` tuples under `flip x`, and base alignment $\Phi_{B \to F}$; (4) Universal centroid non-teleport theorem rejecting rigid integer translations $\|\Delta\|_\infty \ge 2$ across BOTH Branch A & Branch B (when `hole_max_centroid_shift < 2.0`), plus Branch B $d_H^\infty = 1$ & Jordan dual `(8,4)/(4,8)` floodfill; (5) Exhaustive Hard Invariant 1 partition, non-ignorable `LockError`, and `M1a` validator-independent pre-freeze preflight (`R54-4`); (6) Exact in-place M2 `flip x` & `shift` composite equivalence, Frame-0 `flip_reserve` 4-part check, `'1'`/`.`, verbatim `.mask`, LF/canonical-JSON SHA-256 parity, `0px` M3-A RGBA composite diff, and all-frame isolated-replay check. |
| **Tier 2 — Conditional Structural Invariants** *(assuming accurately authored anatomy/layers/masks; finite fixtures never prove zero global FPs)* | Frame-0 ownership, `anatomy check` Frame-0 contact matrix, & $\pi(S_L) \equiv P_L$; Group-A mirror symmetry & canonical $(\sigma^{(F)})^{-1}$ resolution; per-layer `ValidInteriorSupport_{L,k}` for `new-part-hole`; endpoint-aware `X^adj` & unshielded `X^stack` contacts gated by `R_def` (`R54-1`); layer-subscripted `B1`/`B3`, `joint-gap`, `separations`, `left-behind`, `partial-left-behind` (Invariants 1 & 2, noting full-row knuckle shift `CE-10b`), `VacatedLedger`, and Frame-0 $M_{\text{up}, c} \equiv E_{\text{cov}, c}$. |
| **Tier 3 — Empirically Tested Heuristics** *(all 10 constants frozen in `anatomy_params_frozen.json` from `anatomy_calibration/` before one-shot `M1c`)* | `min_socket_retain` (`0.50`), `hole_fwd_cov` (`0.50`), `hole_recip_cov` (`0.50`), `hole_thin_shift_overlap` (`0.50`), `hole_resize_min` (`0.25`), `hole_resize_max` (`2.0`), `hole_resize_abs_pad` (`2`), `hole_max_centroid_shift` (`1.75` in `(0, 2)`), `hole_merge_absorb` (`0.50`), `default_area_tolerance` (`0.25`). |
| **Tier 4 — Human Visual Judgment & Unverifiable Host Items** | Live GIF motion appeal; hidden silhouette artistic truth & moving-occluder cutouts (5-panel `layers preview` Panels 2 & 4); unkeyed Policy B lock limits (static drift only, not human identity); Unity C# compilation & macOS/Linux execution. *(M3-B `.aseprite` deferred to a separate plan.)* |

- **Honest Remaining Uncertainties**: (1) Stationary-socket connected distal stubs (`2A`/`2E-2`) within `area_tolerance`; (2) Connected partial remnants carried into a subsequent pure held frame (`f2` after failing `f1`, noted in Sec 1.1); (3) Lateral full-redraw parent shifts (`CE-10a`) & full-row knuckle shifts (`CE-10b`); (4) Direct full-grid M1 frames lack patch provenance for connected left-behind detection (`R54-5`); (5) Non-rigid `1px`-shifted asymmetric hole merges & `> 1.75px` single-frame hole expansions; (6) `T_u` approximation drift after severe non-rigid bends (`rigid == False`); (7) Operational discipline keeping `anatomy_held_out/` unread prior to `M1c`; (8) Mocked symlink tests paired with OS symlink tests on unprivileged Windows hosts.

---

## 11. Revision 5.4 -> Revision 5.5 Change Map

| Revision 5.4 ([PLAN-anatomy-attachments-R5.4.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.4.md)) | Revision 5.5 ([PLAN-anatomy-attachments-R5.5.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.5.md)) | Exact Refinement Applied |
|---|---|---|
| Sec 1.2, 4.4, 5.4 (`X_stack` gated on boundary visibility; cross-layer used all `R*`; `overlaps[]` subtracted `R_eff` one-sidedly) | Sec 1.1 (`R54-1`), Sec 4.4, 5.3–5.4, 8.1, 9.2 | Removed `X_stack` boundary gate (detects fully covered parts while keeping `NextBelow_F` shielding); defined defective remnants $R^{\text{def}}_{L,F}$ (zero FPs on held poses/unmoved claws); defined symmetric endpoint-aware `edge_exempt` (`p_occ ∈ R_eff`); fixture-verified `[45,91,6,2]`, `[45,93,6,4]`, `y=107`, and outer/mid root boxes. |
| Sec 1.3, 6.1 (permissive Priority 3 adopted leaf dir or walked `../..` to `/`; raw lexical vs resolved comparison) | Sec 1.2 (`R54-2`), Sec 6.1, Sec 7 (`untrusted-workspace-root`), Sec 9.2 | Strict 2-priority + fail-closed `trusted_workspace_root` (rejects `/tmp/spec.json`, `/`, symlinked leaf dirs); OS-safe `P_0` prefix anchor for macOS `/tmp`/`/var` & Windows drive-case/8.3; untouched legacy `v0.2.0` boundary verified against `tests/`. |
| Sec 1.1, 4.2 (manual repaint wiped full `history_under`; top-only buried check; `--under` unspecified) | Sec 1.3 (`R54-3`), Sec 4.2–4.3, Sec 9.2 | Manual repaint pops only matching top (preserving deeper history); `expose` is exclusive full-stack clear; full-depth canonical `σ_u` buried check; complete `--under` semantics (`skipped > 0 => rigid = False`); 5-item `restore-stale` checklist. |
| Sec 1.5 vs Sec 6.1 (`M1a` preflight claimed closed `spec.json` vs Sec 6.1 open `spec.json`) | Sec 1.4 (`R54-4`), Sec 6.1, Sec 7 (`SpecError` on `ai-approval-field-forbidden`), Sec 9.1–9.2 | Unified open `spec.json` metadata policy across `M1a` preflight & runtime `load_spec()` with recursive `"approved"`/`"approval*"` ban; strict artifacts stay closed. |
| Sec 1.1, 4.1–4.2 (`move_part`/`move_segment` off-canvas & direct full-grid `rigid` state unspecified) | Sec 1.5 (`R54-5`), Sec 4.1–4.2, Sec 7 (`move-out-of-bounds`), Sec 9.2 | Enforced zero silent off-canvas clipping (`move-out-of-bounds`), precise `rigid=True` bijection invariant (incl. partial `tip_contact` lift & clipped `--under`), and non-Frame-0 direct full-grid `rigid[*] = False` initialization (forbidden in M2). |
