# Plan: Semantic Anatomy, Render Layers, Underpainting, and Layered Asset Delivery (`anatomy-attachments` — Revision 5.3)

> **Phase 1 Planning Document — Revision 5.3 (Focused Hardening: Workspace Containment, Canonical `color_rev`, `ValidInteriorSupport`, Component-Scoped Contacts & Locked M3-A Scope)**
> - **Status**: **`DRAFT — NOT YET APPROVED FOR PHASE 3 IMPLEMENTATION.`** Ready for fresh independent Phase 2 review and subsequent human sign-off. No planning decision below is marked `HUMAN APPROVED`.
> - **Preservation Guarantee**: Retains the existing 3-level architecture (`M1` Semantic Anatomy -> `M2` Render Layers & Underpainting -> `M3` Layered PNG & Manifest Export; `.aseprite` M3-B deferred to a separate future plan). Leaves [PLAN-anatomy-attachments-R5.2.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.2.md) and all prior plans, assessments, and verification reports completely intact.
> - **Observed Repository Baseline**: `D:/pixelsmith` (`d:\pixelsmith`), branch `main`, `HEAD 6d8ff80`, `git diff` empty, `git diff --cached` empty, `217 passed` (`tests/test_evals.py`: `7 passed`), `29` git-tracked legacy specs, `SKILL.md` = `70` lines, Windows Python `3.14.2`.

---

## 1. Revision 5.3 Change Log: `C1`–`C4`, Three Minor Guards & Locked Planning Baseline

### 1.1 `C1` — Complete Path Resolution & Independent Trusted Workspace Containment
- **Root cause**: Revision 5.2 derived `sprite_root = master_path.parent.resolve()` directly from the untrusted `"master"` field in `spec.json` without validating `spec_path`, lexical `sprite_root`, or intermediate symlinks against an independently established `trusted_workspace_root`, allowing an attacker-controlled `"master"` file or directory symlink to shift the security boundary outside the workspace, and allowing embedded `..` segments (`a/../b.pgrid`).
- **Exact normative behavior** (full 6-stage algorithm in Section 6.1):
  1. **Independent `trusted_workspace_root`** (NEVER derived from any untrusted field inside `spec.json`): resolved once from explicit CLI `--workspace-root` / API `workspace_root` parameter if supplied; otherwise by walking upward from `spec_path` to the nearest ancestor containing `.git` or `pyproject.toml` (or in isolated non-repo test environments, caller `cwd` if it contains `spec_path.resolve()`, else at most 2 lexical parents above `spec_path.parent`).
  2. **Stage 1 — Strict syntax (`invalid-relative-path`)**: All `spec.json` path fields (`master`, `anatomy`, `layers`, `frames[].{grid,patch,parts}`) are strictly relative to `spec_path.parent`. Reject empty strings, NUL bytes, `\`, leading `/`, drive/colon `:`, empty segments `//`, `.` segments, any **non-leading/embedded `..`** (`a/../b`), and **`> 2` leading `..` segments**. Inside `anatomy.json`, `layers.json`, `manifest.json`, `anatomy.lock.json`, and `freeze_manifest.json`, allow **zero `..` segments**.
  3. **Stages 2–6 — Multi-stage containment (`path-escapes-trusted-root`)**:
     - **Stage 2 (`spec_path`)**: Resolve `resolved_spec_path = spec_path.resolve(strict=True)` and verify `resolved_spec_path.is_relative_to(trusted_workspace_root)`. Anchor lexical paths at `resolved_spec_dir = resolved_spec_path.parent`.
     - **Stage 3 (Lexical `sprite_root`)**: Compute pure lexical `lexical_master = normpath(resolved_spec_dir / spec.master)` and `lexical_sprite_root = lexical_master.parent`, and verify `lexical_sprite_root` stays lexically inside `trusted_workspace_root`.
     - **Stage 4 (Resolved `sprite_root`)**: Resolve `resolved_sprite_root = lexical_sprite_root.resolve(strict=True)` as an existing directory satisfying `resolved_sprite_root.is_relative_to(trusted_workspace_root)` (walking intermediate parents to reject directory symlink escapes).
     - **Stage 5 (Resolved `master`)**: Resolve `resolved_master = lexical_master.resolve(strict=True)` as a regular file satisfying BOTH `resolved_master.is_relative_to(resolved_sprite_root)` AND `resolved_master.is_relative_to(trusted_workspace_root)`.
     - **Stage 6 (All other referenced files)**: Validate every other referenced file in `spec.json` (`anatomy`, `layers`, `frames[].{grid,patch,parts}`) after resolution as a regular file inside BOTH `resolved_sprite_root` AND `trusted_workspace_root`.
- **Minimal counterexample**: A symlinked `examples/tree_enemy/master.pgrid -> /outside/secret.pgrid` or symlinked directory `examples/tree_enemy -> /outside_dir` escaped R5.2 when `sprite_root` was derived solely from `master_path.resolve()`; `a/../b.pgrid` passed R5.2's leading-only check.
- **Positive & negative tests** (verified in scratch simulation):
  - *Positive*: `test_m1_c1_r53_valid_two_hop_master_anatomy_layers_and_patch_pass` (`../../master.pgrid`, `../../anatomy.json`, `../../layers.json`, `f1.patch`).
  - *Negative*: `test_m1_c1_r53_master_symlink_dir_symlink_patch_symlink_and_embedded_or_excess_dotdot_fail` (master file symlink escaping workspace, sprite-root directory symlink escaping workspace, referenced patch/grid symlink escaping sprite root even inside workspace, `a/../b.pgrid`, `../a/../b.pgrid`, `../../../master.pgrid`).
- **M1/M2/M3 interaction**: Applies uniformly to `spec.json` (M1/M2), `anatomy.json`/`anatomy.lock.json` (M1), `layers.json`/underpaint `.pgrid`/`.segments`/`.mask` (M2), and `manifest.json` layer PNG validation (M3-A).
- **Legacy `v0.2.0` compatibility**: All 29 git-tracked legacy specs use `<= 2` leading `..` hops (`../../master.pgrid` or local `master.pgrid`) inside the repo root and remain 100% valid; legacy specs without `"anatomy"` incur zero new behavior beyond safe path resolution.
- **Remaining uncertainty**: On unprivileged Windows CI where `os.symlink` raises `OSError`, real symlink tests must be paired with mocked `Path.resolve()` tests so every containment stage runs unconditionally on Windows, macOS, and Linux.

### 1.2 `C2` — Canonical Per-Part `color_rev[part_0_id][y_0, x_0]` & `restore` State Machine
- **Root cause**: R5.2's spatial `recolored_mask[y, x]` lived on canvas pixels. When `f1` recolored a `trunk` pixel `(x, y)`, `f2` moved `right_hand` over `(x, y)` using `--over` (overwriting spatial `recolored_mask[y, x]` to `False`), and `f3` uncovered `(x, y)`, `restore trunk from master` silently restored stale Frame-0 color instead of raising `restore-stale`.
- **Exact normative behavior** (full state machine in Section 4.1–4.2):
  1. Replace spatial `recolored_mask[y, x]` with canonical Frame-0 per-part `uint32` revision arrays **`color_rev[part_0_id][y_0, x_0]`**, initialized to `0` at Frame 0 for all $(x_0, y_0) \in M_0(\text{part\_0\_id})$ and deep-copied down the `fs.base` inheritance chain.
  2. **Mapping & increment rule**: On an in-place same-part color edit (`set`, `fill`, `at`, or `replace A B` with `B != '.'`) writing `C_new != C_old` onto `P[q] == u` while `rigid[u] == True`: map $q$ to canonical Frame-0 source part $u_0 = \sigma_u$ and coordinate $q_0 = (T_u)^{-1}(q)$, and increment **`color_rev[u_0][q_0] += 1`**.
  3. **Preservation across rigid ops & `--over`**: `move_part`, `shift`, whole-part `move`, `flip x`, and `--over` writes by another part `V != U` **NEVER** erase, reset, or modify `color_rev[u_0]`. Transient `--over` occlusion by another part `V != U` records `history_under[p] = U` and **does NOT set `rigid[U] = False`** (only direct shape mutations of `U` — erasing `U`, painting new pixels onto `U`, `--reown`, `copy`, partial `move`, or moving `U` independently via `move_part`/`move` while `U` has occluded `history_under` or unrestored `VacatedLedger` pixels — set `rigid[U] = False`; canvas-wide `shift` and `flip x` transform `history_under` and `VacatedLedger` in lockstep with `(C, P)`, preserving `rigid[U]`).
  4. **Exact `restore <U> from <S> [in R]` algorithm** (Flat Mode M1 ONLY; M2 raises `restore-in-multilayer-forbidden`):
     - Compute eligible target set ($R = [0, 0, W, H]$ if `in` omitted):
       $$V_U = \text{VacatedLedger}_F \cap R \cap \{p \mid C_F[p] = -1 \land U \in E(p)\}$$
     - If $V_U = \emptyset$: raise **`PatchError("restore-empty-target")`**.
     - If `not rigid_F[U]` OR `not rigid_S[U]` OR $s_x(T_U^{(F)}) \ne s_x(T_U^{(S)})$ OR $\sigma_U^{(F)} \ne \sigma_U^{(S)}$: raise **`PatchError("restore-stale")`**.
     - For every $p \in V_U$, compute $q_0 = (T_U^{(F)})^{-1}(p)$ and $p_{\text{src}} = T_U^{(S)}(q_0)$:
       - If $p_{\text{src}}$ is out-of-bounds, $C_S[p_{\text{src}}] < 0$, or $P_S[p_{\text{src}}] \ne U$: raise **`PatchError("restore-source-not-owner")`**.
       - For $u_0 = \sigma_U^{(F)}$, if $\text{color\_rev}_F[u_0][q_0] \ne \text{color\_rev}_S[u_0][q_0]$: raise **`PatchError("restore-stale")`**.
     - Only after ALL $p \in V_U$ validate, atomically write $C_F[p] = C_S[p_{\text{src}}]$, $P_F[p] = U$, `prov = DISPLACED`, `origin_coord = None`, and mark $p$ `OCCUPIED` in `VacatedLedger_F`.
- **Minimal counterexample**: `f0 (master)` -> `f1` recolors `trunk` `(5,5)` (`1 -> 3`, `rev=1`) -> `f2` moves `right_hand` `--over` `(5,5)` -> `f3` uncovers `(5,5)`: R5.2 wiped `recolored_mask[5,5]` on `f2` and let `restore trunk from master` pass; R5.3 sees `color_rev_f3["trunk"][5,5] (1) != color_rev_master["trunk"][5,5] (0)` -> `restore-stale`, while `restore trunk from f1` (`1 == 1`) restores color `3`.
- **Positive & negative tests** (verified in scratch simulation):
  - *Positive*: `test_m1_c2_r53_restore_from_recolored_f1_after_over_and_mixed_bg_region_pass` (recolors on `f1`, `--over` on `f2`, uncovers on `f3`, restores from `f1` across a mixed region containing both trunk and transparent background -> restores ONLY trunk pixels, leaves background `-1`).
  - *Negative*: `test_m1_c2_r53_restore_from_master_stale_empty_target_and_source_not_owner_fail` (`restore trunk from master` -> `restore-stale`; empty `V_U` -> `restore-empty-target`; source pixel owned by another part -> `restore-source-not-owner`).
- **M1/M2/M3 interaction**: Active in M1 Flat Mode; explicitly forbidden in M2 (`restore-in-multilayer-forbidden`) where hidden layers already carry complete underpaint; zero impact on M3-A export.
- **Legacy `v0.2.0` compatibility**: `restore` does not exist in `v0.2.0`; legacy specs never allocate `color_rev`.
- **Remaining uncertainty**: If an artist intentionally recolors `trunk` on `f1` and wants to roll back strictly to `master` colors on `f3`, they must repaint explicitly with `own trunk` + `at`/`set` rather than `restore from master` (intentional safety against silent stale-color restoration).

### 1.3 `C3` — `ValidInteriorSupport_k(u)` Strictly for `new-part-hole`
- **Root cause**: In Flat Mode, moving an opaque interior child feature (e.g., `head_face` painted inside `trunk`) while cleanly restoring vacated `trunk` pixels shifted `trunk`'s visible cutout `~M_F(trunk)` and triggered false `new-part-hole` warnings. Conversely, naively masking out previous feature regions could hide a genuine transparent `-1` punch-through.
- **Exact normative behavior** (Section 5.1):
  1. Define $\text{ValidInteriorSupport}_k(u)$ **symmetrically at Frame 0 and Frame F**, containing pixel $q$ **iff ALL hold**:
     - Strictly opaque and owned: **`C_k[q] >= 0` AND `P_k[q] >= 0`** (NEVER transparent `-1`, NEVER `UNKNOWN (-2)`!).
     - Let $v = P_k[q] \ne u$. Either:
       - **(a) Non-forbidden strict descendant**: $u \in \text{ancestors}(v)$, neither $u$ nor $v$ lists the other in `forbidden_contacts` (expanding `group:`), AND in M2 $q$ lives on a layer $L$ that also owns a segment of $u$; **OR**
       - **(b) Active declared occluder**: active `overlaps[]` on frame $k$ (`behind == u`, $v \in \text{expand}(\text{occluder})$, $q \in R_{\text{eff}}$) OR active `occlusions[]` on frame $k$ (`part == u`, `occluded_by == v`, $q \in R_{\text{eff}}$).
  2. Compute hole-extraction foreground mask **$M^{\text{hole}}_k(u) = M_k(u) \cup \text{ValidInteriorSupport}_k(u)$** (where $M_k(u)$ is visible `PartGrid == u` in M1 and $M^{\text{union}}_k(u)$ in M2) and extract Jordan dual `(c_fg, c_bg)` holes from $\sim M^{\text{hole}}_0(\sigma_u)$ and $\sim M^{\text{hole}}_F(u)$.
  3. **Strict scope**: Applied **ONLY to `new-part-hole`** — NEVER used by `topology-change`, `part-area-drift`, `socket_moved`, `joint-gap`, or `forbidden-contact`. Support at a feature's previous location disappears the instant the feature vacates it, so any unrestored transparent `-1` pixel immediately exposes a real hole.
- **Minimal counterexample**: Solid `12x12` `trunk` containing `2x2` descendant `head_face` moving `+2px` right: without `ValidInteriorSupport`, `head_face` creates a `2px` teleported cutout in `trunk` even after `trunk` is restored (Case A false positive); leaving `-1` behind must still fire `new-part-hole` + `unrestored-vacated` (Case B).
- **Positive & negative tests** (all 4 cases `A`–`D` verified in scratch simulation):
  - *Case A (Positive)*: `head_face` moves `+2px` over `trunk`, vacated pixels restored to `trunk` -> `0` holes -> PASS.
  - *Case B (Negative)*: `head_face` moves `+2px` leaving enclosed transparent `-1` gap -> `WARN [new-part-hole]` AND `WARN [unrestored-vacated]`.
  - *Case C (Boundary)*: Transparent `-1` gap connected to exterior -> `0` enclosed holes (`new-part-hole` silent); validated cleanly by `VacatedLedger` (`WARN [unrestored-vacated]` unless `expose`).
  - *Case D (Cavity Suite)*: Pre-existing transparent cavity at Frame 0: rigid movement with `trunk` passes; feature splitting cavity into 2 fails `new-part-hole` (`unmatched-or-split`); unintended enlargement beyond `hole_resize_max` / `hole_max_centroid_shift` fails `new-part-hole`; active `cavities[]` exemptions preserved.
- **M1/M2/M3 interaction**: Essential in M1 Flat Mode for interior descendants (`head_face` on `trunk`) and declared `overlaps[]`; in M2, `M_union` already absorbs cross-layer underpaint while same-layer descendants (`head_face` + `trunk` both on layer `body`) receive symmetric support; zero impact on M3-A.
- **Legacy `v0.2.0` compatibility**: Bypassed completely when `"anatomy"` is absent.
- **Remaining uncertainty**: If an interior descendant is drawn over `trunk` with `UNKNOWN (-2)` pixels due to a missing `own` directive, it is intentionally excluded from `ValidInteriorSupport` (triggering `unowned-pixels` and potentially `new-part-hole` until properly owned).

### 1.4 `C4` — Same-Layer & Cross-Layer Contact Semantics (`forbidden-contact` & `wrong-parent`)
- **Root cause**: R5.2 gated `wrong-parent` behind `joint-gap` (missing an attachment unit that kept valid parent contact while simultaneously touching `trunk`), and evaluated M2 cross-layer pass-overs at whole-part granularity (allowing a separate stuck island to taint a healthy moving island, or missing a partially stranded island where $C_i \cap R^*_F \ne \emptyset$ yet $C_i \not\subseteq R^*_F$).
- **Exact normative behavior** (Section 5.4):
  1. **Allowed contact set (NEVER gated on `joint-gap`)**: For part $u$ with parent $p$: allowed contacts are $\{u, p\} \cup \text{children}(u) \cup \text{expand}(\text{parts}[u].\text{allowed\_contacts})$ (optional `allowed_contacts: []`, Group-A mirror-symmetric, disjoint from `forbidden_contacts` -> `conflicting-allowed-and-forbidden-contact`).
  2. **Same-layer contact checks (M1 Flat Mode AND M2 same-layer $L_u == L_v$)**: Run **both** `forbidden-contact` and `wrong-parent` on **every frame**, including when valid parent contact still holds:
     - Unexempted contact with $v \in \text{expand}(\text{forbidden\_contacts}(u))$ (outside active `overlaps[]` $R_{\text{eff}}$) -> **`WARN [forbidden-contact]`**.
     - For `is_attachment_unit: true`, unexempted same-layer contact with any $v \notin \text{AllowedContact}(u)$ (outside active `overlaps[]` $R_{\text{eff}}$) -> **`WARN [wrong-parent]`** (naming exact component and contact pixels).
  3. **M2 Cross-Layer Visible Contacts (Component-Level + Non-Empty $C_i \cap R^*_F$ Intersection)**:
     For part $u$ on $L_u$ against non-allowed part $v$ on $L_v$ ($L_u \ne L_v$), decompose $M_{L_u, F}(u)$ into connected components $\{C_1, \dots, C_r\}$ (`parts[u].connectivity`). Evaluate **each component $C_i$ independently**:
     - Local unexempted contact/overlap footprint $X(C_i, v) = \{q \in C_i \mid q \in M^{\text{union}}_F(v) \lor N_{c_u}(q) \cap M^{\text{vis}}_F(v) \ne \emptyset\} \setminus R_{\text{eff}}(\text{active overlaps/occlusions for }(u,v))$.
     - Visible pixels of component: $C_i^{\text{vis}} = C_i \cap M^{\text{vis}}_F(u)$ (pixels not covered by a layer $z > z_u$).
     - **Occluded / insufficient visibility**: If $C_i^{\text{vis}} = \emptyset$ (or active `complete_occlusion: true`), emit **no** cross-layer visible contact warning on $C_i$.
     - **Allowed depth crossing ($z_u \ne z_v$: pass-over $z_u > z_v$ or pass-behind $z_u < z_v$)**: If $X(C_i, v) \ne \emptyset$, $C_i^{\text{vis}} \ne \emptyset$, **$C_i \cap R^*_F(u) = \emptyset$** (zero unexcused stationary remnants in $C_i$; vacuously $\emptyset$ when `is_attachment_unit: false`), AND ($C_i$ has valid parent contact OR `parent == null` OR active `separations` covers $u$): clean cross-layer depth crossing -> **`0` warnings on $C_i$**!
     - **Unauthorized cross-layer contact / stranded or partially stranded component**: If $X(C_i, v) \ne \emptyset$, $C_i^{\text{vis}} \ne \emptyset$, AND (**$C_i \cap R^*_F(u) \ne \emptyset$** OR ($C_i$ lacks valid parent contact AND `parent != null` AND no active `separations` covers $u$)): emit **`WARN [wrong-parent]`** (when `is_attachment_unit: true`) and/or **`WARN [forbidden-contact]`** (when $v \in \text{expand}(\text{forbidden\_contacts}(u))$) **attributed strictly to component $C_i$, its contact pixels $X(C_i, v)$, and remnant pixels $C_i \cap R^*_F(u)$**!
- **Minimal counterexample**: Two-island fixture on `front_arms` (`z=40`) over `trunk` (`z=30`): Island $C_1$ (`6px`, $C_1 \cap R^*_F = \emptyset$) cleanly sweeps over `trunk`; Island $C_2$ (`4px`, `2px` in $R^*_F$, `2px` displaced -> $C_2 \cap R^*_F \ne \emptyset, C_2 \not\subseteq R^*_F$) stays partially stranded on `trunk`. Only $C_2$ receives `WARN [wrong-parent]` (+ `forbidden-contact`); $C_1$ stays clean!
- **Positive & negative tests** (verified in scratch simulation):
  - *Positive*: Healthy island $C_1$ crossing `body` (`0` warnings on $C_1$); fully occluded component (`C_i_vis == ∅` -> `0` visible cross-layer warnings); active `separations` hovering over `body` with $C_i \cap R^*_F = \emptyset$ (`0` warnings); intentional sibling contact declared in `allowed_contacts`.
  - *Negative*: Two-island fixture flags ONLY partially-stranded $C_2$ (never $C_1$); valid parent contact + simultaneous unauthorized same-layer trunk contact fires `wrong-parent` + `forbidden-contact` even when `joint-gap` does NOT fire.
- **M1/M2/M3 interaction**: M1 runs same-layer checks on every frame; M2 runs same-layer checks per layer + component-scoped cross-layer visible checks across layers; M3-A unchanged.
- **Legacy `v0.2.0` compatibility**: Bypassed completely when `"anatomy"` is absent.
- **Remaining uncertainty**: On a multi-component part where one component is legitimately detached under `topology: {"mode": "multi"}` (e.g., `hanging_vines` with `is_attachment_unit: false`), `wrong-parent` applies strictly to `is_attachment_unit: true` parts (while `forbidden-contact` applies to all parts with declared `forbidden_contacts`).

### 1.5 Three Minor Guards Added in R5.3
1. **Explicit `origin_coord_F[q] != None` guard**: $R_F(u) = \{q \in M_F(u) \mid \text{origin\_coord}_F[q] \ne \text{None} \land \Delta_{\text{rel}}[q] = (0, 0)\}$ (prevents `None` dereference on `NEWLY_PAINTED` pixels).
2. **Component-aware `tip_contact` in `move_part --with-children`**: Decompose `tip_contact`-pinned child `c` into connected components (`parts[c].connectivity`): components intersecting `R_anchor` (`C ∩ R_anchor != ∅`) stay unlifted; components NOT intersecting `R_anchor` (`C ∩ R_anchor == ∅`) ARE lifted with `move_part --with-children`!
3. **Frame-0 `flip_reserve` 4-part validation (`LayerError("invalid-flip-reserve")`)**: For every segment `s` with `"flip_reserve": true`, `layers check` enforces: (a) `s.mirror_segment` exists; (b) `mirror_segment` is on the same layer (symmetric, `flip_reserve == false`); (c) `|S_{L,0} == s| == 0`; (d) `|S_{L,0} == s.mirror_segment| >= 1`.

### 1.6 Locked Planning Baseline (Pending Human Sign-Off — NOT Marked `HUMAN APPROVED`)
- **Direct-on-`main` 5-commit rollout** (3 architecture milestones `M1`/`M2`/`M3`; `M1` split into 3 auditable commits to prove freeze-before-implementation; zero branches, worktrees, or pushes): `M1a` -> `M1b` -> `M1c` -> `M2` -> `M3`.
- **M3 strictly restricted to M3-A**: Layered PNG package (`layers/<layer_id>/frame_NNN.png`), AnimSpec-aligned `manifest.json` (`pixelsmith-layer-manifest/1`), and `0px` RGBA composite equivalence. **M3-B (`.aseprite` binary writer, `--aseprite-experimental`, `src/pixelsmith/aseprite.py`, `tests/aseprite_verify.py`, `import_aseprite.lua`) is explicitly deferred to a separate future plan.**
- **`examples/tree_enemy/master_x4.png`**: Explicitly kept **untracked**.

---

## 2. Updated Architecture Overview

### 2.1 Verified `v0.2.0` Failure Baseline
`pixelsmith` (`v0.2.0`) stores sprite frames as flat indexed `Grid`s (`(H, W)` `int16`, `-1` transparent) checked only by whole-sprite heuristics (`animlint.py`). On `examples/tree_enemy/master.pgrid`, palette indices `0, 1, 2` span canopy, trunk, claws, and roots (index `3` spans lower canopy, trunk, claws, and roots), and global 8-connectivity stays `1` whenever any limb touches the trunk — leaving `E3` (25px severed forearm), `S1` (stranded inner claw), `S2` (wrong-parent claw), `S3` (1-frame wrist sever), and `S4` (punched `4x2` trunk hole) with `findings = []`, while rectangular `move` tears foliage tips (`E5`, `new-orphans` `24` vs `10`).

### 2.2 Three Retained Levels, Four Separated Concepts & Operating Modes
Lower levels never depend on higher levels; legacy specs without `"anatomy"` stay on the untouched `v0.2.0` codepath.

```mermaid
flowchart TD
    subgraph L1["LEVEL 1 — Semantic Anatomy (M1)"]
        A1["anatomy.json (pixelsmith-anatomy/1)<br/>Groups, Parts, Joints, Separations, Overlaps, Occlusions, Cavities"]
        A2["master.parts (pixelsmith-parts v1)<br/>Visible-only (H, W) int16 PartGrid"]
        A3["Affine State (T_u, sigma_u) + Phi_{B->F} + Canonical color_rev<br/>ValidInteriorSupport (Holes Only) + Component Contacts + Frozen Tier-3"]
        A1 --> A3
        A2 --> A3
    end

    subgraph L2["LEVEL 2 — Render Layers & Underpainting (M2)"]
        B1["layers.json (pixelsmith-layers/1, unique z, opacity=255)<br/>flip_x_policy + Layers + N->1 Segments + Validated flip_reserve"]
        B2["master.segments (if K>1) + underpaint/<layer>.{pgrid,segments}<br/>+ expected_coverage_mask (pixelsmith-mask v1, '1'/'.')"]
        B3["Per-Layer Stack: (C_L, P_L, S_L, Prov_L, Origin_L)<br/>M1-in-M2 Union Masks + 5-Panel Manual Preview + Isolated Replay"]
        B1 --> B3
        B2 --> B3
    end

    subgraph L3["LEVEL 3 — Layered Asset Delivery (M3 — M3-A Only)"]
        C1["Flattened Outputs (Preserved)<br/>NAME.png, NAME.json, NAME.gif, contact, diff"]
        C2["M3-A: Layered PNGs + manifest.json<br/>pixelsmith-layer-manifest/1 + 0px RGBA Composite Equivalence"]
    end

    A3 -->|"Flat Mode (no layers.json)"| C1
    A3 -->|"pi(SegmentGrid) == PartGrid"| B3
    B3 -->|"Composite == Flattened"| C1
    B3 --> C2
```

| Concept | Level | Canonical Owner | Role & Invariants |
|---|---|---|---|
| **1. Anatomical Group** | L1 | `anatomy.json` `groups.<gid>.members` (`"group"` forbidden on `parts`) | Logical assembly (`right_arm`, `roots`); owns no pixels; part in `<= 1` group; may span multiple layers/segments. |
| **2. Anatomical Part** | L1 | `anatomy.json` `parts.<pid>` + `.parts` legend | Semantic ownership (`PartGrid`), hierarchy (`parent`), topology, holes, area conservation, Attachment Units (`is_attachment_unit: true`). Never inferred from palette colors. |
| **3. Anatomical Joint** | L1 | `anatomy.json` `joints.<jid>` (`child` only; `"parent"` forbidden) | Contact contract between `child` and `parts[child].parent`. `<= 1` parent joint per child. **Render-segment splits NEVER imply an anatomical joint.** |
| **4. Render Segment** | L2 | `layers.json` `segments.<sid>` + `.segments` grid | Depth-routing unit mapping one `part_id` to one `layer_id`. `N -> 1 layer`, `1 part -> 1..K segments`, `<= 1` segment per `(part, layer)`, $\pi(S_{L,k}) \equiv P_{L,k}$. |

- **Operating Modes**: (1) Legacy Mode (`anatomy` & `layers` absent -> untouched `v0.2.0`, `0` allocation); (2) M1 Flat Anatomy Mode (`anatomy` only); (3) M2/M3 Multi-Layer Mode (`anatomy` + `layers`); (4) Invalid (`layers` without `anatomy` -> `SpecError("layers-requires-anatomy")`).

---

## 3. Semantic Anatomy, Affine Algebra & Mirrored Metadata

### 3.1 Single-Source Hierarchy & Strict `PartGrid` Role
- Group membership lives ONLY in `groups.<gid>.members`; parent links live ONLY in `parts.<pid>.parent` (`duplicate-relationship-field`). Non-root parts need either a parent joint or full-coverage `separations` (`missing-joint-or-separation`); roots cannot have a parent joint (`root-part-cannot-have-parent-joint`).
- `PartGrid` stores **only** visible `int16` `part_id` (`-1 = NONE`, `-2 = UNKNOWN`), never hidden colors. Frame 0 enforces `(master >= 0) == (parts >= 0)` with zero `UNKNOWN` (`frame0-ownership-mismatch`).

### 3.2 `handedness` & Structural Mirror Symmetry
- `handedness`: `"character" | "viewer" | "none"` (`invalid-handedness`).
- For every mirrored pair $(u, v = \text{parts}[u].\text{mirror\_of})$ (`u != v`, symmetric `parts[v].mirror_of == u`, `asymmetric-mirror-of`):
  - **Group A (Mandatory Load-Time Symmetry)**: `parts[v].parent == μ(parts[u].parent)` (`asymmetric-mirror-hierarchy`), AND `is_attachment_unit`, `connectivity`, `topology`, `forbidden_contacts` (under $\mu$, expanding `group:`), `allowed_contacts` (under $\mu$, expanding `group:`), joint existence (`(u in joints) == (v in joints)`), `joints.connectivity`, and `joints.min_contact_edges` MUST match (`asymmetric-mirror-contract`).
  - **Group B (Intentionally Asymmetric — Resolved via $\sigma_u$ & $T_u$)**: `joints.anchor_box`, `joints.allowed_contact`, `joints.pin_policy`, `parts.area_tolerance`, `overlaps`, `occlusions`, and `cavities`.

### 3.3 Discrete Affine State $(T_u, \sigma_u)$ & Base-to-Target Alignment $\Phi_{B \to F}$
Each part $u$ carries $(T_u, \sigma_u, \text{rigid}_u)$ initialized at Frame 0 to $T_u^{(0)} = (+1, 0, 0)$, $\sigma_u^{(0)} = u$, $\text{rigid}_u^{(0)} = \text{True}$, plus canvas parity $s_{\text{canvas}} \in \{+1, -1\}$ (`+1` at Frame 0).
- **Point & Rect Maps**: $T_u(x, y) = (s_x x + t_x,\; y + t_y)$; for Frame-0 box $[x, y, w, h]$, $T_u(R) = [x + t_x, y + t_y, w, h]$ if $s_x = +1$, else $[t_x - (x + w - 1), y + t_y, w, h]$. Inverse: $T_u^{-1} = (s_x, -s_x t_x, -t_y)$.
- **Composition**: Whole-part translation `+(dx, dy)` updates $T_u \leftarrow (s_x, t_x + dx, t_y + dy)$. `flip x` (width $W$) simultaneously updates for all $u$: $T_u^{\text{new}} = (-s_x^{\text{old}}(\mu(u)),\; W - 1 - t_x^{\text{old}}(\mu(u)),\; t_y^{\text{old}}(\mu(u)))$, $\sigma_u^{\text{new}} = \sigma_{\mu(u)}^{\text{old}}$, $\text{rigid}_u^{\text{new}} = \text{rigid}_{\mu(u)}^{\text{old}}$, and $s_{\text{canvas}} \leftarrow -s_{\text{canvas}}$.
- **Base Alignment $\Phi_{B \to F}$**: Let $s_{\text{step}} = s_{\text{canvas}}^{(F)} \cdot s_{\text{canvas}}^{(B)}$. If $s_{\text{step}} = +1$: $\Phi_{B \to F}(x, y) = (x, y)$, $u_B = u$, $p_B = p$. If $s_{\text{step}} = -1$: $\Phi_{B \to F}(x, y) = (W - 1 - x, y)$, $u_B = \mu(u)$, $p_B = \mu(p)$. Aligned base transform $\widetilde{T}_p^{(B)} = \Phi_{B \to F} \circ T_{p_B}^{(B)}$; aligned displacement $\Delta_{\text{rel}}[q] = q - \Phi_{B \to F}(\text{origin\_coord}_F[q])$ (defined strictly when `origin_coord_F[q] != None`).

### 3.4 Complete `flip x` Metadata Mapping Table

| Field / Entity | Policy Category | Exact Runtime Behavior Under `flip x` |
|---|---|---|
| `parts.{parent, is_attachment_unit, connectivity, topology, forbidden_contacts, allowed_contacts}` | **Group A (Load-Symmetric)** | Preserved & symmetric under $\mu$; evaluated on post-flip `PartGrid` IDs (`group:` expanded). |
| `joints` existence, `connectivity`, `min_contact_edges` | **Group A (Load-Symmetric)** | Identical across `joint(u)` and `joint(μ(u))`. |
| `parts.area_tolerance` | **Group B ($\sigma_u$)** | Resolved from `parts[σ_u].area_tolerance`, matching Frame-0 `|M_0(σ_u)|`. |
| `joints.{anchor_box, allowed_contact}` | **Group B ($\sigma_u$ + $T_{\text{parent}}$)** | Resolved from $J_0 = \text{joint}(\sigma_u)$, transformed via $\widetilde{T}_p^{(B)}$ / $T_p^{(F)}$. |
| `joints.pin_policy` | **Group B ($\sigma_u$ + $s_{\text{canvas}}$)** | Resolved via $J_0 = \text{joint}(\sigma_u)$ in both `B3` validation and component-aware `move_part --with-children`; `anchor_region` mirrors $[W-(x+w), y, w, h]$ iff $s_{\text{canvas}} = -1$. |
| `groups` & `group:<gid>` | **Preserved / Expanded before $\sigma_u$** | Expanded to members before matching Frame-0 source IDs $\sigma_u$. |
| `overlaps`, `occlusions`, `cavities` | **Group B ($\sigma$ + $T_{\text{anchor}}$)** | Matched against Frame-0 source IDs; `region` transformed via $T_{\text{behind}}$ / $T_{\text{occluded\_by}}$ / $T_u$. |
| `separations.child` | **Frame-$F$ Post-Flip ID** | Authored in frame-$F$ IDs; post-flip runtime conflict check against resolved `overlaps` catches conflicts. |
| `underpaint_contracts.{allowed_occluders, candidate_regions}` | **Frame-0 Only (Preserved)** | Validated strictly at Frame 0 before patches run; never transformed at runtime. |
| `segments` & `mirror_segment` | **In-Place Same-Layer Swap or Rejected** | Under `in_place_same_layer`, swaps `segment_id` in place (`0` cross-layer transfer); under `forbidden`, `flip x` raises `flip-x-forbidden-by-layers`. |

---

## 4. Flat Mode, Multi-Layer Mode & Patch State Machine (`C2`, Minor Guards 1–3)

### 4.1 Per-Frame State, Canonical `color_rev` & `T_u` vs `rigid` Consumer Contract
At the start of patching frame $F$ from base frame $B$:
- `prov[y, x]`: `BASE_STATIONARY` where $C_B \ge 0$, else `EMPTY`.
- `origin_coord[y, x]`: `(x, y)` where $C_B \ge 0$, else `None`.
- **`color_rev[part_0_id][y_0, x_0]` (`uint32`) (`C2`)**: Deep-copied from $B$ (`0` at Frame 0 for all Frame-0 part pixels). Incremented by `+1` ONLY when an in-place same-part color write changes `C_new != C_old` on `P[q] == u` with `rigid[u] == True` (`u_0 = σ_u`, `q_0 = T_u^-1(q)`). Never wiped by rigid moves, flips, or `--over` occlusion by another part `V != U`.
- `(T_u, σ_u, rigid_u)` and $s_{\text{canvas}}$ copied from $B$.
- **Consumer Contract when `rigid[u] == False`**:
  - `restore <U> from <S>`: **FORBIDDEN** (`rigid_F[U] && rigid_S[U]` required -> `restore-stale`).
  - `new-part-hole`, `joints.{anchor_box, allowed_contact}`, `overlaps`, `occlusions`, `cavities`: MAY use $T_u$ (always updated by whole-part rigid ops even after `rigid[u] == False`) as a Tier-2 approximate bulk reference (with `anchor_box` falling back to full $\widetilde{M}_B(p)$ + info note when `rigid_B[p] == False` and anchor intersection is empty).

### 4.2 Exhaustive Patch Operation Semantics Table (M1 & M2)
> Canonical `--reown` and `--allow-reserve` flags are valid **solely** on `own <part> [--reown] [--allow-reserve]` (`invalid-patch-syntax` elsewhere).

| Command / Directive | `ColorGrid` | `PartGrid`, `SegmentGrid`, `prov`, `origin_coord`, `color_rev`, `(T_u, σ_u, rigid)` | Errors & Warnings |
|---|---|---|---|
| `layer <L>` / `layer -` | No change | *(M2 only)* Sets/clears active layer `<L>` for `at`/`set`/`fill`/`move`/`copy`/`replace`. | M1 -> `layer-directive-in-flat-mode`; unknown -> `unknown-layer-in-patch`. |
| `own <part> [--reown] [--allow-reserve]` / `own -` | No change | Sets/clears active `<part>` ownership and opt-in flags. Ignored by `move`, `move_part`, `move_segment`, `shift`, `flip x`. | Unknown `<part>` -> `unknown-part-in-patch`; absent on `<L>` -> `part-not-on-layer`; inactive flip-reserve without `--allow-reserve` -> `inactive-flip-reserve-segment`. |
| `set X,Y .` / `fill X,Y,W,H .` | `C = -1` | `P = -1, S = -1, prov = EMPTY, origin = None`; sets **`rigid = False`** on affected part(s). | M2 unscoped -> `unscoped-coord-op-in-multilayer`. |
| `set X,Y C` / `fill X,Y,W,H C` (`C != '.'`) | `C = color` | On `P in {-1, -2}`: uses `own <A>` (`P = A, S = seg(A,L), prov = NEWLY_PAINTED, origin = None`, sets **`rigid[A] = False`**), else `P = -2`. On `P == A >= 0`: with `own -`/`own A`, **preserves `(P, S, prov, origin, T_A, rigid_A)`** and if `C_new != C_old && rigid[A]` increments **`color_rev[σ_A][T_A^-1(q)] += 1`**; with `own B` (`B != A`), requires `--reown` (`P = B, prov = NEWLY_PAINTED, origin = None`, sets **`rigid[A] = rigid[B] = False`**). | `P == -2` -> `WARN [unowned-pixels]`; missing `--reown` -> `ownership-reassignment-conflict`. |
| `at X,Y` + rows | `.` no-op, `~` keep, `C` write | `.` and `~` preserve all state; `C` follows `set`/`fill` rules identically. | Same as `set`/`fill`. |
| `replace A B` | `C[C==A] = B` | `B != '.'`: preserves `(P, S, prov, origin, T, rigid)`; where `C == A && B != A && rigid[P[q]]`, increments **`color_rev[σ_P][T_P^-1(q)] += 1`**. `B == '.'`: clears `(P, S)` to `-1`, `prov = EMPTY, origin = None`, sets **`rigid = False`**. | `A == '.'` -> `PatchError`; M2 unscoped -> `unscoped-coord-op-in-multilayer`. |
| `shift DX,DY` | Shifts opaque by `(DX,DY)` | **`(0,0)` strict no-op**. Else *(canvas-wide across ALL layers in M2, ignoring `layer <L>`)* shifts `(P, S, origin)` (and Flat Mode `history_under`/`VacatedLedger`) identically, sets `prov = DISPLACED`, left-composes `+(DX,DY)` onto $T_u$ for every shifted part. `color_rev` untouched. | Off-canvas -> `PatchError`; inline `as` -> `invalid-patch-syntax`. |
| `flip x` | `C[:, ::-1]` | Mirrors `(P, S, origin)` (and Flat Mode `history_under`/`VacatedLedger` under $\mu$) in place per layer (**zero cross-layer transfer**), swaps `mirror_of` / same-layer `mirror_segment`, sets `prov = DISPLACED`, left-composes $\text{Flip}_W$ onto $(T_u, \sigma_u, \text{rigid}_u)$ and negates $s_{\text{canvas}}$. `color_rev` untouched. | M2 `flip_x_policy == "forbidden"` -> `flip-x-forbidden-by-layers`. |
| `move X,Y,W,H by DX,DY [--over]` | Clears `R_src`, pastes `C_buf >= 0` | **`(0,0)` strict no-op**. Clears `R_src` (`P=-1, prov=EMPTY, origin=None`, logs `VacatedLedger`), carries `(P_buf, S_buf, origin_buf)` (`prov = DISPLACED`). `--over` onto another part `V` logs `history_under[p] = V` without clearing `rigid[V]` or `color_rev`. Whole-part selection left-composes `+(DX,DY)` onto $T_u$ (setting `rigid[u] = False` if `u` currently has Flat Mode occluded `history_under` or unrestored `VacatedLedger` pixels); partial selection sets **`rigid = False`** (`WARN [split-part-move]` if attachment unit). | `move-collision`; M2 unscoped -> `unscoped-coord-op-in-multilayer`. |
| `copy X,Y,W,H to X2,Y2 [as <T>] [--over]` | Pastes `C_buf >= 0` | 5-case contract; `--over` logs `history_under` without clearing `rigid` of occluded part `V`; sets `prov = NEWLY_PAINTED, origin = None`, **`rigid[T] = False`**. | `duplicate-attachment-copy`, `ambiguous-multipart-copy`, `copy-collision`, `unknown-part-in-patch`. |
| `move_part <id> by DX,DY (--with-children \| --self-only) [--over \| --under]` | Lifts mask `M`, writes at `M+(DX,DY)` | **`(0,0)` or `0px` part strict no-op**. Simultaneous lift (on `--with-children`, resolves child `pin_policy` via $J_0 = \text{joint}(\sigma_c)$: skips `whole_unit`-pinned children; for **`tip_contact`**, decomposes `c` into connected components and keeps components hitting `R_anchor` unlifted while lifting unanchored components — **Minor Guard 2**). `--over` logs `history_under` without clearing `rigid` or `color_rev` of occluded parts. Carries `(P, S, origin)` (`prov = DISPLACED`), left-composes `+(DX,DY)` onto $T_u$ (setting `rigid[u] = False` if moved part `u` currently has Flat Mode occluded `history_under` or unrestored `VacatedLedger` pixels). | `invalid-patch-syntax`, `unknown-part-in-patch`, `move-part-collision`. |
| `move_segment <seg_id> by DX,DY [--over \| --under]` | *(M2 only)* Lifts `S_L == seg_id` | **`(0,0)` or `0px` segment strict no-op**. Moves `(C_L, P_L, S_L, origin_L)` on `L` (`prov = DISPLACED`). If `seg_id` owns **100% of `part`'s occupied pixels across all layers**, left-composes `+(DX,DY)` onto $T_{\text{part}}$ and preserves `rigid[part]`; else leaves $T_{\text{part}}$ unchanged and sets **`rigid[part] = False`**. | `move-segment-in-flat-mode`, `unknown-segment-in-patch`, `move-segment-collision`. |
| `restore <U> from <S> [in R]` & `expose X,Y,W,H` | *(M1 Flat Mode ONLY)* Fills `-1` cells in $V_U$ from `C_S[p_src]` | Computes $V_U = \text{VacatedLedger}_F \cap R \cap \{p \mid C_F[p]=-1 \land U \in E(p)\}$ (`restore-empty-target` if $\emptyset$); checks `rigid_F[U] && rigid_S[U]`, $s_x$, $\sigma_U$ (`restore-stale`); maps $p \to q_0 = (T_U^{(F)})^{-1}(p) \to p_{\text{src}} = T_U^{(S)}(q_0)$; checks $P_S[p_{\text{src}}] == U$ (`restore-source-not-owner`) and $\text{color\_rev}_F[\sigma_U][q_0] == \text{color\_rev}_S[\sigma_U][q_0]$ (`restore-stale`). Atomically writes `C_S[p_src]`, `P = U`, `prov = DISPLACED`, `origin = None`. `expose` marks `VALID_TRANSPARENT`. | In M2 -> `restore-in-multilayer-forbidden`; `unknown-part-in-patch`, `unknown-restore-source`, `restore-empty-target`, `restore-source-not-owner`, `restore-stale`. |

### 4.3 Flat Mode 4-State `VacatedLedger`
Every vacated pixel $p$ classifies via $E(p)$ (`history_under[p]` + active $T_{\text{behind}}$-transformed `overlaps`): `OCCUPIED` ($C_F[p] \ge 0$), `VALID_TRANSPARENT` ($E(p) = \emptyset$ or `expose`), `NEEDS_RESTORATION` ($|E(p)| = 1 \implies$ `WARN [unrestored-vacated]`), or `STALE_OR_AMBIGUOUS` ($|E(p)| > 1 \implies$ `WARN [restore-ambiguous]`).

### 4.4 Multi-Layer (`M2`) Source Masks, `flip_reserve` Validation & Invariants

| M1 Validator Running in M2 | Mask Source Used | Underpaint & Depth Handling |
|---|---|---|
| `topology-change`, `part-area-drift` | **Per-part unoccluded union** $M^{\text{union}}_k(u) = \bigcup_L M_{L,k}(u)$ | Hidden underpaint completes occluded `body`; **never** uses `ValidInteriorSupport`. |
| `new-part-hole` (`C3`) | $M^{\text{hole}}_k(u) = M^{\text{union}}_k(u) \cup \text{ValidInteriorSupport}_k(u)$ | Underpaint fills cross-layer occlusions; `ValidInteriorSupport` covers same-layer non-forbidden strict descendants & active same-layer occluders (`C >= 0` and `P >= 0` ONLY). |
| Attachment & socket (`B1`/`B2`/`B3`/`C4`) | $M^{\text{union}}_k(u)$ & $M^{\text{union}}_k(p)$ (base aligned via $\Phi_{B \to F}$) | Socket contacts include $J_0$-adjacency AND cross-layer overlap $M^{\text{union}}_k(u) \cap M^{\text{union}}_k(p)$. |
| `joint-gap` / `wrong-contact-zone` | $M^{\text{union}}_k(u)$ vs $M^{\text{union}}_k(p)$ inside $T_p^{(F)}(J_0.\text{allowed\_contact})$ | Counts $J_0$-adjacency AND cross-layer `(x, y)` overlap with underpaint. |
| `forbidden-contact` & `wrong-parent` (`C4`) | **Same-layer** $M_{L,k}(u)$ vs $M_{L,k}(v)$ on every frame + **Component-scoped cross-layer visible** $X(C_i, v)$ & $C_i^{\text{vis}}$ | Never gated on `joint-gap`; distinguishes clean moving depth pass-over ($C_i \cap R^*_F = \emptyset$) from stranded/partially-stranded components ($C_i \cap R^*_F \ne \emptyset$) and occluded components ($C_i^{\text{vis}} = \emptyset$). |

- **Frame-0 `flip_reserve` 4-part guard (Minor Guard 3, `LayerError("invalid-flip-reserve")`)**: Whenever `"flip_reserve": true`, `layers check` enforces: (1) `mirror_segment` exists; (2) `mirror_segment` is on the same layer (symmetric, `flip_reserve == false`); (3) `|S_{L,0} == s| == 0`; (4) `|S_{L,0} == s.mirror_segment| >= 1`. Writing to an inactive reserve requires explicit `own <part> --allow-reserve` (`inactive-flip-reserve-segment`).
- **Other M2 invariants**: Unique `z`, `opacity == 255`, `segments_grid` mandatory when $K(u) > 1$, $\pi(S_{L,k}) \equiv P_{L,k}$, `mirror_segment == null` when `mirror_of == null` (`invalid-mirror-segment-for-unmirrored-part`), `segments[contract.segment].layer == contract.layer` (`underpaint-contract-layer-mismatch`), `allowed_occluders` on `visible == true` higher-`z` layers (`invisible-underpaint-occluder`), `segment-seam-gap` on Frame-0 simultaneously occupied split pairs only, and `--hide-layer` isolated-replay check $C_{L,k} \equiv C^{\text{iso}}_{L,k}$ (`hidden-layer-body-mismatch`).

---

## 5. Animation and Geometry Validation

Every rule is tagged under the **4-Tier Epistemic Taxonomy**: **[TIER 1 — DETERMINISTIC ALGORITHMIC]**, **[TIER 2 — CONDITIONAL STRUCTURAL INVARIANT]**, **[TIER 3 — EMPIRICALLY TESTED HEURISTIC]**, or **[TIER 4 — HUMAN VISUAL JUDGMENT]**.

### 5.1 `new-part-hole` (`B2` + `C3` `ValidInteriorSupport` + Universal Centroid Bound)
1. **Effective Hole Foreground [TIER 1 / TIER 2] (`C3`)**: Symmetrically at Frame 0 and Frame F, build $M^{\text{hole}}_k(u) = M_k(u) \cup \text{ValidInteriorSupport}_k(u)$ (strictly `C_k[q] >= 0` AND `P_k[q] >= 0`; non-forbidden strict descendants [same-layer in M2] or active `overlaps[]`/`occlusions[]` occluders; **used ONLY by `new-part-hole`**). Extract enclosed holes using Jordan dual connectivity `(c_fg, c_bg) in {(8,4), (4,8)}` ordered by `(min_y, min_x)`.
2. **Affine Transform & Cavity Exemption [TIER 1 / TIER 2]**: Transform Frame-0 holes $H_{0,i}(\sigma_u)$ via $T_u$ to $\widehat{H}_{0,i}$; discard $H_j$ completely inside active $T_u(\text{cavity.region})$. Never delete ambiguous $H_j$ before matching.
3. **Candidate Edge Eligibility $(i, j) \in E_{\text{valid}}$ [TIER 1 UNIVERSAL RIGID-TELEPORT PROOF + TIER 3 HEURISTICS]**:
   - **Forward coverage** *(Tier 3, `hole_fwd_cov = 0.50`)*: $O^{\text{dil}}_{i,j} / |H_j| \ge \text{hole\_fwd\_cov}$.
   - **Universal centroid displacement bound** *(Tier 1 proof when `< 2.0`; frozen `hole_max_centroid_shift = 1.75` in `(0.0, 2.0)`)*: $\|\bar{c}(H_j) - \bar{c}(\widehat{H}_{0,i})\|_\infty \le \text{hole\_max\_centroid\_shift}$ — deterministically rejects **every** rigid integer translation $\|\Delta\|_\infty \ge 2$ across BOTH Branch A and Branch B.
   - **Branch A (`O_exact >= 1`)**: $R^{\text{dil}}_{i,j} / |\widehat{H}_{0,i}| \ge \text{hole\_recip\_cov}$ *(Tier 3, `0.50`)*.
   - **Branch B (`O_exact == 0`)**: $\widehat{H}_{0,i} \subseteq M^{\text{hole}}_F(u)$ AND $d_H^\infty(\widehat{H}_{0,i}, H_j) = 1$ ($O^{\text{dil}} = |H_j| \land R^{\text{dil}} = |\widehat{H}_{0,i}|$) AND $\exists v \in \{-1,0,1\}^2 \setminus \{(0,0)\}$ with $(\widehat{H}_{0,i}+v) \cap \widehat{H}_{0,i} = \emptyset$, $|(\widehat{H}_{0,i}+v) \cap H_j| / \max(|\widehat{H}_{0,i}|, |H_j|) \ge \text{hole\_thin\_shift\_overlap}$ (`0.50`), and $H_j \subseteq \operatorname{dilate}_8(\widehat{H}_{0,i}+v, 1)$.
   - **Resize bound** *(Tier 3, `0.25`, `2.0`, `pad = 2`)*: $\text{min} \cdot |\widehat{H}_{0,i}| \le |H_j| \le \max(|\widehat{H}_{0,i}| + \text{pad},\; \text{max} \cdot |\widehat{H}_{0,i}|)$.
4. **Exact Matching & Post-Matching Rules [TIER 1 / TIER 2 / TIER 3]**: Max-cardinality matching maximizing lexicographic $\sum(O^{\text{exact}}, O^{\text{dil}})$, then smallest edge list. Unmatched $H_j \implies$ `WARN [new-part-hole]` (`unmatched-or-split`); unmatched $\widehat{H}_{0,u}$ closing to foreground OR opening to exterior passes; unmatched $\widehat{H}_{0,u}$ with $|\widehat{H}_{0,u} \cap H_j| / |\widehat{H}_{0,u}| \ge \text{hole\_merge\_absorb}$ (`0.50`, Tier 3) $\implies$ `WARN [new-part-hole]` (`merged-holes`).

### 5.2 Transform-Aware Socket Movement Evaluation (`B1`)
Using $\Phi_{B \to F}$ (Section 3.3), align base masks $\widetilde{M}_B(u)$, $\widetilde{M}_B(p)$, and $\widetilde{T}_p^{(B)}(J_0.\text{anchor\_box})$ (fallback to $\widetilde{M}_B(p)$ + info note if `rigid_B[p] == False` and empty) to obtain $\widetilde{K}_B(J)$.
- $\widetilde{K}^{\text{orig}}_F(J) = \{q \in \widetilde{K}_B(J) \mid P_F[q] = p \land \text{origin\_coord}_F[q] \ne \text{None} \land \Delta_{\text{rel}}[q] = (0, 0)\}$.
- `band_unchanged(J)` $\iff (M_F(p) \cap \operatorname{dilate}_8(\widetilde{K}_B(J), 1)) \equiv (\widetilde{M}_B(p) \cap \operatorname{dilate}_8(\widetilde{K}_B(J), 1))$.
- $\widetilde{K}^{\text{eff}}_F(J)$ adds `NEWLY_PAINTED` pixels in $\widetilde{K}_B(J)$ iff `band_unchanged(J)` is `True`; else $\widetilde{K}^{\text{orig}}_F(J)$.
- $\operatorname{socket\_moved}(J) \iff (\widetilde{K}_B(J) \ne \emptyset) \land (\operatorname{socket\_contacts}_{J_0}(\widetilde{M}_B(u), \widetilde{K}^{\text{eff}}_F(J)) < J_0.\text{min\_contact\_edges} \lor |\widetilde{K}^{\text{eff}}_F(J)| / |\widetilde{K}_B(J)| < \text{min\_socket\_retain})$.

### 5.3 Attachment Remnant Detection & `pin_policy` (Minor Guard 1 + `C4`)
Applies strictly to `is_attachment_unit: true`. Define (**Minor Guard 1**):
$$R_F(u) = \big\{q \in M_F(u) \mid \text{origin\_coord}_F[q] \ne \text{None} \land \Delta_{\text{rel}}[q] = (0, 0)\big\}, \quad D_F(u) = M_F(u) \setminus R_F(u), \quad E_F(u) = \widetilde{M}_B(u) \setminus M_F(u)$$
- **`pin_policy` [TIER 2]** (resolved via $J_0 = \text{joint}(\sigma_u)$, mirrored across $W$ iff $s_{\text{canvas}} = -1$):
  - `whole_unit`: if `joint-gap` passes AND (`anchor_region == null` OR $R_F(u) \cap R_{\text{anchor}} \ne \emptyset$), $P_{\text{pin},F}(u) = R_F(u)$; else $\emptyset$.
  - `tip_contact`: $P_{\text{pin},F}(u) = \bigcup \{C \in \operatorname{components}(R_F(u), c_u) \mid C \cap R_{\text{anchor}} \ne \emptyset\}$.
  - Unexcused stationary remnants: $R^*_F(u) = R_F(u) \setminus P_{\text{pin},F}(u)$.
- **Structural Invariant 1 (`socket_moved == True`, outside active `separations`) [TIER 1 PARTITION / TIER 2]**: Whenever $|R^*_F(u)| \ge 1$: if $|R^*_F(u)| = |M_F(u)| \implies$ `WARN [left-behind]`; else ($1 \le |R^*_F(u)| < |M_F(u)|$) $\implies$ `WARN [partial-left-behind]`.
- **Structural Invariant 2 (`socket_moved == False`, $|D_F| \ge 1, |R^*_F| \ge 1, |E_F| \ge 1$) [TIER 2]**: Every component $C \subseteq R^*_F(u)$ MUST directly contact **both** $\widetilde{K}^{\text{eff}}_F(J)$ and $D_F(u)$, else `WARN [partial-left-behind]`.
- **Stationary-socket connected distal stubs (`2A`/`2E-2`)**: Intentionally excluded from default structural invariants; tracked via `part-area-drift`, crops/diff sheets, and `anatomy_calibration/` research.

### 5.4 Same-Layer & Cross-Layer Contacts (`C4`), Separations & Level 1 Checks
- **Same-layer (`M1` & `M2` $L_u == L_v$) [TIER 2]**: Run `forbidden-contact` and `wrong-parent` on **every frame** (NEVER gated on `joint-gap`!). Allowed contacts: $\{u, p\} \cup \text{children}(u) \cup \text{expand}(\text{allowed\_contacts}(u))$ plus active `overlaps[]` $R_{\text{eff}}$.
- **M2 Cross-Layer Visible Contacts [TIER 2]**: For each connected component $C_i$ of $M_{L_u,F}(u)$ independently against non-allowed $v$ on $L_v \ne L_u$ ($z_u > z_v$ pass-over or $z_u < z_v$ pass-behind): skip if $C_i^{\text{vis}} = \emptyset$ or active `complete_occlusion: true`; allow clean cross-layer depth crossing iff $C_i \cap R^*_F(u) = \emptyset$ (vacuously $\emptyset$ when `is_attachment_unit: false`) and ($C_i$ contacts $p$ OR `parent == null` OR active `separations`); otherwise if $X(C_i, v) \ne \emptyset$ and ($C_i \cap R^*_F(u) \ne \emptyset$ OR (detached from $p$ with `parent != null` and no active `separations`)), emit `WARN [wrong-parent]` (when `is_attachment_unit: true`) and/or `WARN [forbidden-contact]` (when $v \in \text{expand}(\text{forbidden\_contacts}(u))$) attributed strictly to $C_i$, $X(C_i, v)$, and $C_i \cap R^*_F(u)$!
- **Separations [TIER 1 / TIER 2]**: $d_{\text{cell}}$ with empty-mask guard (`complete_occlusion: true` -> pass; else `WARN [missing-separated-part]`); exempts `joint-gap` and `left-behind`, never suppressing Structural Invariant 2 when `min_gap_px == 0`; post-flip runtime check enforces `conflicting-overlap-and-separation`.
- **`part-area-drift` [TIER 3]** (`default_area_tolerance = 0.25`, resolved via `parts[σ_u].area_tolerance`) & 4x–8x failure crops to `<out>/anatomy/<frame_id>_<code>.png` **[TIER 1]**.

---

## 6. Complete Formal Artifact Schemas (`C1`, `B6`, `B7`)

### 6.1 Independent Trusted Workspace Root & 6-Stage Path Containment (`C1`)
1. **Canonical serialization**: Text grids emit UTF-8 LF (`\n`), accept CRLF/LF on read, and normalize `\r\n`/`\r` -> `\n` before SHA-256 hashing. JSON hashes via `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")`.
2. **`trusted_workspace_root` (independent of untrusted JSON)**: Explicit `--workspace-root` / API arg -> else nearest `.git` / `pyproject.toml` ancestor of `spec_path` -> else isolated test fallback (`cwd` if containing `spec_path.resolve()`, else at most 2 lexical parents above `spec_path.parent`).
3. **6-Stage Path Syntax & Containment (`C1`)**:
   - **Stage 1 (Lexical syntax -> `invalid-relative-path`)**: Reject empty, NUL, `\`, leading `/`, `:`, `//`, `.`, embedded `..`; `spec.json` fields (`master`, `anatomy`, `layers`, `frames[].{grid,patch,parts}`) allow `<= 2` leading `..` relative to `spec_path.parent`; strict artifacts (`anatomy.json`, `layers.json`, `manifest.json`, `anatomy.lock.json`, `freeze_manifest.json`) allow **zero `..`**.
   - **Stage 2 (`spec_path` containment)**: `resolved_spec_path = spec_path.resolve(strict=True)` must satisfy `resolved_spec_path.is_relative_to(trusted_workspace_root)`; set `resolved_spec_dir = resolved_spec_path.parent`.
   - **Stage 3 (Lexical `sprite_root`)**: `lexical_master = normpath(resolved_spec_dir / spec.master)` and `lexical_sprite_root = lexical_master.parent` must stay lexically inside `trusted_workspace_root`.
   - **Stage 4 (Resolved `sprite_root`)**: `resolved_sprite_root = lexical_sprite_root.resolve(strict=True)` must be an existing directory inside `trusted_workspace_root` (walking intermediate parents to reject directory symlink escapes).
   - **Stage 5 (Resolved `master`)**: `resolved_master = lexical_master.resolve(strict=True)` must be a regular file inside BOTH `resolved_sprite_root` AND `trusted_workspace_root`.
   - **Stage 6 (All other referenced files)**: Every other `spec.json` referenced path (`anatomy`, `layers`, `frames[].{grid,patch,parts}`) must resolve to a regular file inside BOTH `resolved_sprite_root` AND `trusted_workspace_root`. For strict artifacts, `artifact_root = artifact_path.parent.resolve(strict=True)` must be inside `trusted_workspace_root`, and every referenced file must resolve inside BOTH `artifact_root` AND `trusted_workspace_root` (`path-escapes-trusted-root`, `missing-referenced-file`). All referenced pixel/mask grids must match `master.pgrid`'s `(W, H)` (`grid-dimension-mismatch`).
4. **Closed vs Open Unknown-Field Policy & Strict JSON Types**: Closed schemas (`anatomy.json`, `layers.json`, `manifest.json`, `anatomy.lock.json`, `freeze_manifest.json`, `anatomy_params_frozen.json`) reject unknown keys (`unknown-schema-field`) and `"approved"`/`"approval*"` (`ai-approval-field-forbidden`). `spec.json` keeps open top-level legacy compatibility (`invalid-spec-field` on known M1/M2 keys). All numeric fields reject `isinstance(v, bool)` (`invalid-field-type`). Frame-0 boxes must fit `[0..W, 0..H]` (`rect-out-of-bounds`). `coordinate_space` enums (`invalid-coordinate-space`): `"world_master"`, `"behind_master"`, `"occluder_master"`, `"part_master"`.

### 6.2 `anatomy.json` (`pixelsmith-anatomy/1`, Closed Schema)
Required: `schema`, `master`, `parts_grid`, `handedness`, `parts` (`1..62` entries, `legend-capacity-exceeded`), `joints`. Optional: `groups` (`{}`), `overlaps` (`[]`), `separations` (`[]`), `occlusions` (`[]`), `cavities` (`[]`).
- **Part fields**: `parent` (req; `"group"` forbidden), `mirror_of` (`null`), `is_attachment_unit` (`false`), `topology` (req), `connectivity` (req, `4|8`), `area_tolerance` (`0.25`, `float>=0|null`), `forbidden_contacts` (`[]`, no self/parent), **`allowed_contacts`** (`[]`, no self, disjoint from `forbidden_contacts` -> `conflicting-allowed-and-forbidden-contact`, Group-A mirror-symmetric).
- **Joint & array rules**: Same as R5.2 (unique `id` via `duplicate-rule-id`, no self-ref via `invalid-self-reference`, non-empty `frames` via `empty-frame-list`, `"all"` forbidden on `occlusions`/`cavities`).

### 6.3 `layers.json` (`pixelsmith-layers/1`, Closed Schema)
Required: `schema`, `anatomy`, `flip_x_policy` (`"forbidden"|"in_place_same_layer"`), `segments_grid` (non-null if any $K(u) > 1$), `layers[]` (unique `id`, unique `z`, `visible`, `opacity: 255`), `segments` (`1..62` entries, `<= 1` per `(part, layer)`, `mirror_segment`, optional `flip_reserve: bool` default `false` subject to Frame-0 4-part `invalid-flip-reserve` check). Optional: `underpaint_contracts[]` (unique `(layer, segment)`, segment on layer, `visible: true` higher-`z` `allowed_occluders`, `"required_coverage"` forbidden).

### 6.4 `spec.json`, `manifest.json` (`M3-A`), `anatomy.lock.json`, Text Grids & Frozen Corpus
- **`spec.json` extensions**: Optional `anatomy`, `layers` (requires `anatomy`), `frames[i].parts`, `checks.min_socket_retain` (`(0.0, 1.0]`, forbidden in `anatomy_held_out/`).
- **`manifest.json` (`pixelsmith-layer-manifest/1`, Closed — M3-A)**: `schema`, `app`, `version`, `name`, `size`, `ppu`, `loop`, `pivot` (`"bottom"|"center"`), optional `pivot_norm_unity` (`[0.5,0.0]|[0.5,0.5]`), `direction` (`"forward"|"pingpong"`), `palette`, ascending `layers[]`, `frames[]` (`flattened_png`, `layer_pngs` all `0` `..` within build dir).
- **`anatomy.lock.json` (`pixelsmith-rig-lock/1`, Closed — Policy B)**: `schema`, `mode` (`"m1"|"m2"`), `canonicalization: {"text":"utf8-lf","json":"utf8-sorted-keys-compact"}`, `files` (exact required file set, `0` `..`).
- **Text grids (`.parts`, `.segments`, `.mask`)**: Verbatim post-`---` rows stripping only a single optional EOF `\n`; `.mask` allows ONLY `'.'` and `'1'` (`invalid-mask-character`); `MAX_PARTS = MAX_SEGMENTS = 62`.
- **`anatomy_params_frozen.json` (`pixelsmith-anatomy-params/1`, Closed)**: All **10** Tier-3 constants (`min_socket_retain`, `hole_fwd_cov`, `hole_recip_cov`, `hole_thin_shift_overlap`, `hole_resize_min`, `hole_resize_max`, `hole_resize_abs_pad`, `hole_max_centroid_shift` in `(0, 2)`, `hole_merge_absorb`, `default_area_tolerance`) + `calibration_log_sha256`.
- **`anatomy_held_out/freeze_manifest.json` (`pixelsmith-corpus-freeze/1`, Closed)**: Must hash 100% of files inside `anatomy_held_out/` (including `expected.json`, rejecting any extra unhashed file).

---

## 7. Complete Canonical Error & Lint Code Registry (`108` Audited Codes)

| Code | Kind / Stage | Trigger Condition |
|---|---|---|
| `layers-requires-anatomy` / `invalid-spec-field` / `unknown-frame-in-anatomy-rule` | `SpecError` (`load_spec`) | `layers` without `anatomy`, invalid M1/M2 field in `spec.json`, or anatomy rule naming nonexistent frame ID |
| `lock-invalidated` | **`LockError` (`SpecError` subclass, exit `2`, non-ignorable under `--require-lock`)** | Missing `anatomy.lock.json`, M1 lock on M2 spec, extra/missing entries, or canonical SHA-256 mismatch |
| `unknown-schema-field` / `invalid-field-type` / `invalid-relative-path` / `path-escapes-trusted-root` / `missing-referenced-file` / `grid-dimension-mismatch` / `rect-out-of-bounds` / `legend-capacity-exceeded` | `AnatomyError` / `LayerError` / `SpecError` | Closed-schema unknown key, bad type (`bool`-as-`int`), bad syntax/embedded or excessive `..`, symlink or path escape outside trusted root (`C1`), missing file, `(W, H)` mismatch, out-of-bounds rect, or `> 62` parts/segments |
| `ai-approval-field-forbidden` | `AnatomyError` / `LayerError` | `"approved"` or `"approval*"` key present at any depth |
| `invalid-handedness` / `asymmetric-mirror-of` / `asymmetric-mirror-hierarchy` / `asymmetric-mirror-contract` / `invalid-coordinate-space` / `conflicting-allowed-and-forbidden-contact` | `AnatomyError` (load) | Bad `handedness`, non-symmetric `mirror_of`, broken Group-A mirror symmetry, bad `coordinate_space` enum, or part listed in both `allowed_contacts` and `forbidden_contacts` |
| `duplicate-relationship-field` / `part-in-multiple-groups` / `root-part-cannot-have-parent-joint` / `duplicate-child-joint` / `missing-joint-or-separation` / `empty-joint-anchor` / `duplicate-rule-id` / `invalid-self-reference` / `empty-frame-list` | `AnatomyError` / `LayerError` (load) | Duplicate `"group"`/`"parent"`, multi-group part, bad joint hierarchy, empty Frame-0 `anchor_box`, duplicate rule `id`/contract pair, self-reference, or empty `frames: []` |
| `invalid-pin-policy` / `pin-policy-requires-attachment-unit` / `invalid-separation-bounds` / `duplicate-separation-rule` / `conflicting-overlap-and-separation` / `invalid-occlusion-or-cavity-frames` | `AnatomyError` (load / runtime) | Invalid `pin_policy`, `pin_policy` on non-attachment, bad separation bounds, duplicate separation, overlap-vs-separation conflict (load + post-flip runtime), or `"all"`/`[]` on `occlusions`/`cavities` |
| `unknown-part-in-parts-grid` / `frame0-ownership-mismatch` | `AnatomyError` (`anatomy check`) | Unknown part in `.parts`, `(master >= 0) != (parts >= 0)`, or `UNKNOWN` at Frame 0 |
| `invalid-patch-syntax` / `layer-directive-in-flat-mode` / `move-segment-in-flat-mode` / `restore-in-multilayer-forbidden` / `unknown-part-in-patch` / `unknown-layer-in-patch` / `unknown-segment-in-patch` / `unknown-restore-source` | `PatchError` | Malformed flags, M2 ops in M1, `restore` in M2, or unknown part/layer/segment/source-frame ID |
| `unscoped-coord-op-in-multilayer` / `part-not-on-layer` / `inactive-flip-reserve-segment` / `ownership-reassignment-conflict` | `PatchError` | M2 coord op without `layer <L>`, part absent on `<L>`, writing inactive flip-reserve without `--allow-reserve`, or cross-part write without `own --reown` |
| `copy-collision` / `move-collision` / `move-part-collision` / `move-segment-collision` / `duplicate-attachment-copy` / `ambiguous-multipart-copy` / `restore-empty-target` / `restore-source-not-owner` / `restore-stale` / `flip-x-forbidden-by-layers` | `PatchError` | Unflagged cross-part overwrite, duplicate/ambiguous `copy`, empty `V_U` (`C2`), bad restore owner, stale `rigid`/`mirror`/`color_rev` (`C2`), or `flip x` under `flip_x_policy: "forbidden"` |
| `invalid-flip-x-policy` / `invalid-flip-reserve` / `duplicate-layer-z` / `unsupported-layer-opacity` / `unmapped-part-in-layers` / `missing-segments-grid-for-split-part` / `segment-multi-layer` / `duplicate-part-segment-on-layer` / `unknown-segment-in-segments-grid` / `segment-part-mismatch` | `LayerError` (M2 load/check) | Bad `flip_x_policy`, failed Frame-0 4-part `flip_reserve` check (Minor Guard 3), duplicate `z`, `opacity != 255`, unmapped part, split part missing `segments_grid`, duplicate `(part, layer)` segment, unknown `.segments` ID, or $\pi(S) \ne P$ |
| `cross-layer-mirror-segment-forbidden` / `missing-same-layer-mirror-segment` / `invalid-mirror-segment-for-unmirrored-part` / `underpaint-contract-layer-mismatch` / `invisible-underpaint-occluder` | `LayerError` (M2 load/check) | Cross-layer/asymmetric `mirror_segment`, missing same-layer reserve, `mirror_segment` on `mirror_of: null` part, contract segment on wrong layer, or occluder on `visible: false` layer |
| `rect-coverage-not-ground-truth` / `missing-expected-coverage-mask` / `invalid-mask-character` / `empty-expected-coverage-mask` / `overlapping-expected-coverage-masks` / `missing-underpaint-segments-for-multi-contract` / `expected-coverage-outside-occluder` / `underpaint-outside-occluder` / `underpaint-overwrites-visible` / `invalid-underpaint-occluder` / `underpaint-incomplete` / `underpaint-exceeds-expected-coverage` / `composite-mismatch-f0` | `LayerError` (M2 check) | Legacy `required_coverage`, bad/empty/overlapping `.mask`, missing `underpaint_segments`, occluder bounds, $M_{\text{up}, c} \ne E_{\text{cov}, c}$, or `composite(visible, f0) != master` |
| `segment-seam-gap` | `LayerError` / `WARN` (M2) | Frame-0 simultaneously occupied split-part segments separate across frames |
| `missing-frame-parts` / `unowned-pixels` / `unowned-segments` / `missing-attachment-unit` / `missing-separated-part` | `WARN` (frame lint) | Full-grid frame lacks `.parts`, `UNKNOWN` pixels/segments, or vanished attachment/separated part without `complete_occlusion: true` |
| `part-area-drift` / `new-part-hole` / `joint-gap` / `wrong-contact-zone` / `separation-gap-too-small` / `separation-distance-exceeded` / `wrong-parent` / `forbidden-contact` | `WARN` (frame lint) | Area drift (`Tier 3`), hole failure (`C3`), joint contact gap, separation bounds, or component-scoped unauthorized/forbidden contact (`C4`) |
| `left-behind` / `partial-left-behind` / `topology-change` / `invalid-occlusion` / `unrestored-vacated` / `restore-ambiguous` / `split-part-move` / `hidden-layer-body-mismatch` | `WARN` (frame lint / `--hide-layer`) | Unpinned stationary remnants, topology breach, empty occlusion, vacated ledger warnings, partial raw `move` on attachment unit, or `--hide-layer` isolated-replay diff |

---

## 8. Tree Enemy Canonical Example (Pixel-Verified)

- **Direct `examples/tree_enemy/master.pgrid` (`128x128`, `6,655` px) verified boxes**: `ov_right_claw_inner_trunk` `[45,93,6,4]` (`18px`), `ov_right_claw_mid_root` `[36,100,7,7]` (`32px`), `ov_right_claw_outer_root` `[30,103,5,4]` (`12px`), `j_root_right` `[22,110,14,6]` (`26px`), `j_root_center` `[36,114,30,8]` (`97px`), `j_root_left` `[73,110,32,10]` (`120px`; `0px` overlap, `0px` in `x=66..72` gap), `j_right_shoulder` `[42,62,10,14]` (`109px`), `j_left_shoulder` `[76,72,10,14]` (`118px`), `j_right_wrist` `[32,81,14,6]` (`62px`), `j_left_wrist` `[90,84,14,6]` (`75px`).
- **Canonical `anatomy.json`**: Inherited verbatim from [PLAN-anatomy-attachments-R5.1.md Section 8.2](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.1.md#L452-L509) (`allowed_contacts` defaults to `[]`; all `6` bilateral pairs pass Group-A mirror symmetry; `head_face` is a non-forbidden strict child of `trunk`, receiving `C3` `ValidInteriorSupport` automatically in Flat Mode!).
- **Canonical `layers.json`**: Inherited verbatim from [PLAN-anatomy-attachments-R5.2.md Section 8](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.2.md#L392-L454) (`28` segments, `flip_x_policy: "in_place_same_layer"`, exact `10` `"flip_reserve": true` entries passing all 4 Frame-0 checks of Minor Guard 3, multi-contract `underpaint/body.segments`).
- **`examples/tree_enemy/master_x4.png`**: Explicitly kept **untracked**.

---

## 9. Milestones, Rollout Plan & Verification Gate (M3 Restricted to M3-A)

> **Planning Baseline (Pending Human Sign-Off — NOT `HUMAN APPROVED`)**: Three architecture milestones (`M1`, `M2`, `M3` = M3-A only; M3-B `.aseprite` deferred to a separate future plan) delivered as **five sequential commits directly on `main`** (`M1a`, `M1b`, `M1c`, `M2`, `M3`; zero branches, worktrees, or pushes; logged override of [3-implement.md](file:///d:/pixelsmith/prompts/3-implement.md#L14)).

- **CLI Surface**:
  - **M1**: `pixelsmith anatomy check|preview|lock`, `pixelsmith anim lint|build --require-lock` (non-ignorable `LockError`), optional `--workspace-root <dir>`.
  - **M2**: `pixelsmith layers propose|check|preview`, `pixelsmith anim lint|build [--hide-layer <id>]...`.
  - **M3 (M3-A Only)**: Automatic `layers/<layer_id>/frame_NNN.png` + AnimSpec-aligned `manifest.json` (`pixelsmith-layer-manifest/1`) on Multi-Layer `anim build` with `0px` RGBA composite equivalence. *(No `--aseprite-experimental`, no `src/pixelsmith/aseprite.py`, no `tests/aseprite_verify.py`, no `import_aseprite.lua` in this plan.)*
- **Five Sequential Direct-`main` Commits (Each Rollbackable via `git revert`)**:
  1. **`M1a` (Freeze Corpus & Evaluation Gates)**: Track `examples/tree_enemy/{brief.json,master.pgrid,anims/idle/spec.json,anims/idle/*.patch}` (excluding `**/out/` and keeping `master_x4.png` untracked), create `evals/corpus/anatomy_calibration/`, author blind `evals/corpus/anatomy_held_out/` + 100%-coverage `freeze_manifest.json` + `baseline_anatomy_v0_2_0.json` in a separate zero-context session, and `[MODIFY] tests/test_evals.py` to enforce the freeze gate.
  2. **`M1b` (M1 Engine, Validators & Frozen Params Gate)**: Implement `src/pixelsmith/anatomy.py`, `[MODIFY] src/pixelsmith/{patch,anim,animlint,cli}.py`, `tests/test_anatomy_m1.py`, `tests/fixtures/syn_3claw/*`; calibrate Tier-3 constants strictly on `anatomy_calibration/`; commit `evals/corpus/anatomy_params_frozen.json` (all 10 constants) + `tests/test_evals.py` runtime-parity & zero-held-out-override gates.
  3. **`M1c` (One-Shot `M1.4` Evaluation & Human Review)**: Run single untuned evaluation on `anatomy_held_out/` (non-Goodhart fallback: structural diagnosis + `anatomy_held_out_v2`, never tuning on `anatomy_held_out/`), commit eval report + `examples/tree_enemy/{anatomy.json,master.parts,anatomy.lock.json,anims/claw_reach/*}`, pause for human review of `claw_reach.gif`.
  4. **`M2` (Render Layers & Underpainting)**: Implement `src/pixelsmith/layers.py`, `[MODIFY] src/pixelsmith/{anatomy,patch,anim,cli}.py`, `tests/test_layers_m2.py`, `examples/tree_enemy/{layers.json,master.segments,underpaint/*,anims/claw_reach_layered/*}`; enforce M1-in-M2 union masks, `flip_reserve` 4-part check, 5-panel `layers preview`, and all-frame `--hide-layer` replay; pause for human 5-panel + GIF review.
  5. **`M3` (M3-A Layered PNG Export, `manifest.json` & Clean-Archive Gate)**: Implement `src/pixelsmith/export_layers.py`, `[MODIFY] src/pixelsmith/{anim,cli}.py`, `tests/test_export_m3.py`, `[MODIFY] {README.md,CHANGELOG.md,skills/pixelsmith/SKILL.md}`, `[NEW] skills/pixelsmith/references/anatomy-and-layers.md`; assert `0px` RGBA composite equivalence vs `frames/NAME_kk.png`, `SKILL.md <= 110` lines (`tests/test_prompts.py`), and clean `git archive HEAD` fresh-venv `pytest -q`.
- **Paired Regression Matrix (`81` Paired Cases)**: All `74` R5.2 cases + `7` R5.3 suites (`R5_3.C1`–`R5_3.C4` + 3 Minor Guards, covering all `C1` symlink/path attacks, `C2` `f0->f1->f2->f3` `color_rev` + mixed region + `restore-empty-target`, `C3` Cases `A`–`D`, `C4` two-island M2 fixture + partially stranded component + valid parent + unauthorized trunk contact + occluded component, and Minor Guards 1–3).
- **Phase 3 Exit Gate Commands (M3-A Only — Zero `.aseprite` References)**:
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

- **Backward Compatibility**: All 29 tracked legacy specs + 217 baseline tests run on the untouched `v0.2.0` path; `retime` works via `resolve_frames()`; standalone `pixelsmith patch` rejects M1/M2 directives with an actionable `PatchError`; M1/M2 specs require `pixelsmith >= 0.3.0`.
- **4-Tier Epistemic Guarantee Table**:

| Tier | Exact Scope & Honest Boundaries |
|---|---|
| **Tier 1 — Deterministic Algorithmic Behavior** | (1) 6-stage independent `trusted_workspace_root` & symlink path containment (`C1`); (2) Canonical `color_rev[u_0][y_0,x_0]` persistence across rigid ops & `--over` (`C2`); (3) Affine group $(T_u, \sigma_u)$ & base alignment $\Phi_{B \to F}$ on odd/even widths with `origin_coord != None` guard; (4) Universal centroid non-teleport theorem rejecting rigid integer translations $\|\Delta\|_\infty \ge 2$ across BOTH Branch A & Branch B (when `hole_max_centroid_shift < 2.0`), plus Branch B $d_H^\infty = 1$ & Jordan dual `(8,4)/(4,8)` floodfill; (5) Exhaustive Hard Invariant 1 partition & non-ignorable `LockError`; (6) Exact in-place M2 `flip x` & `shift` composite equivalence, Frame-0 `flip_reserve` 4-part check, `'1'`/`.`, verbatim `.mask`, LF/canonical-JSON SHA-256 parity, `0px` M3-A RGBA composite diff, and all-frame isolated-replay check. |
| **Tier 2 — Conditional Structural Invariants** *(assuming accurately authored anatomy/layers/masks; finite fixtures never prove zero global FPs)* | Frame-0 ownership & $\pi(S) \equiv P$; Group-A mirror symmetry; `ValidInteriorSupport` for `new-part-hole` (`C3`); component-scoped same-layer & cross-layer `forbidden-contact` / `wrong-parent` (`C4`); M1-in-M2 union masks; `joint-gap`, `separations`, `left-behind`, `partial-left-behind` (Invariants 1 & 2, noting full-row knuckle shift `CE-10b`), `VacatedLedger`, and Frame-0 $M_{\text{up}, c} \equiv E_{\text{cov}, c}$. |
| **Tier 3 — Empirically Tested Heuristics** *(all 10 constants frozen in `anatomy_params_frozen.json` from `anatomy_calibration/` before one-shot `M1c`)* | `min_socket_retain` (`0.50`), `hole_fwd_cov` (`0.50`), `hole_recip_cov` (`0.50`), `hole_thin_shift_overlap` (`0.50`), `hole_resize_min` (`0.25`), `hole_resize_max` (`2.0`), `hole_resize_abs_pad` (`2`), `hole_max_centroid_shift` (`1.75` in `(0, 2)`), `hole_merge_absorb` (`0.50`), `default_area_tolerance` (`0.25`). |
| **Tier 4 — Human Visual Judgment & Unverifiable Host Items** | Live GIF motion appeal; hidden silhouette artistic truth & moving-occluder cutouts (5-panel `layers preview` Panels 2 & 4); unkeyed Policy B lock limits (static drift only, not human identity); Unity C# compilation & macOS/Linux execution. *(M3-B `.aseprite` deferred to a separate plan.)* |

- **Remaining Uncertainties**: (1) Stationary-socket connected distal stubs (`2A`/`2E-2`) within `area_tolerance`; (2) Lateral full-redraw parent shifts along wide flat edges (`CE-10a`) & full-row knuckle shifts (`CE-10b`); (3) Non-rigid `1px`-shifted asymmetric hole merges & `> 1.75px` single-frame hole expansions; (4) `T_u` approximation drift after severe non-rigid bends (`rigid == False`); (5) Operational discipline keeping `anatomy_held_out/` unread prior to `M1c`; (6) Mocked symlink tests required alongside OS symlink tests on unprivileged Windows hosts.

---

## 11. Revision 5.2 -> Revision 5.3 Change Map

| Revision 5.2 ([PLAN-anatomy-attachments-R5.2.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.2.md)) | Revision 5.3 ([PLAN-anatomy-attachments-R5.3.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.3.md)) | Exact Refinement Applied |
|---|---|---|
| Sec 6.1 (`sprite_root` derived from `master_path.resolve()`, leading `..` only) | Sec 1.1 (`C1`), Sec 6.1 | Established independent `trusted_workspace_root`, rejected embedded `..`, added 6-stage lexical + resolved containment blocking master, sprite-root directory, and patch/grid symlink escapes. |
| Sec 4.1–4.2 (spatial `recolored_mask[y,x]`, wiped by `--over`) | Sec 1.2 (`C2`), Sec 4.1–4.2, Sec 7 | Replaced with canonical Frame-0 `color_rev[part_0_id][y_0,x_0]`, defined `V_U`, `p -> q0 -> p_src`, clarified `--over` preserves `rigid[V]` & `color_rev`, added `restore-empty-target` & `unknown-restore-source`. |
| Sec 5.1 (plain `M_k(u)` hole extraction) | Sec 1.3 (`C3`), Sec 4.4, Sec 5.1 | Added symmetric `ValidInteriorSupport_k(u)` (`C >= 0` & `P >= 0` ONLY; non-forbidden strict descendants + active occluders) strictly for `new-part-hole`; documented Cases A–D. |
| Sec 4.4 & 5.4 (`wrong-parent` gated on `joint-gap`; whole-part M2 cross-layer) | Sec 1.4 (`C4`), Sec 4.4, Sec 5.4, Sec 6.2 | Ungated same-layer `wrong-parent` & `forbidden-contact` on every frame; added `allowed_contacts` (+ `conflicting-allowed-and-forbidden-contact`); component-scoped M2 cross-layer checks on non-empty $C_i \cap R^*_F$ & $C_i^{\text{vis}}$ + two-island fixture. |
| Sec 4.2, 5.3, 6.3 (3 minor gaps) | Sec 1.5, Sec 4.2, 4.4, 5.3, 7 | Added `origin_coord_F[q] != None` guard, component-aware `tip_contact` in `move_part --with-children`, and 4-part Frame-0 `flip_reserve` check (`invalid-flip-reserve`). |
| Sec 9 (`104` codes; M3 included `--aseprite-experimental` M3-B; `master_x4.png` open) | Sec 1.6, Sec 7 (`108` codes), Sec 9–10 | Locked planning baseline (pending human sign-off): 5 direct-`main` commits (`M1a`/`M1b`/`M1c`/`M2`/`M3`), M3 strictly M3-A only (M3-B `.aseprite` deferred), `master_x4.png` untracked; audited all `108` codes (`+4` new). |
