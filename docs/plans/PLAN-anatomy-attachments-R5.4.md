# Plan: Semantic Anatomy, Render Layers, Underpainting, and Layered Asset Delivery (`anatomy-attachments` — Revision 5.4)

> **Phase 1 Planning Document — Revision 5.4 (Final Targeted Specification Corrections: Nested `--over` LIFO & Restored Origins, Strictly Visible Contacts & Tree Enemy Frame-0 Audit, Direct CLI Containment, Canonical $\sigma_u$ & Explicit M2 Per-Layer Formulas, and Minor Precision)**
> - **Status**: **`DRAFT — NOT YET APPROVED FOR PHASE 3 IMPLEMENTATION.`** Ready for final independent Phase 2 review and subsequent human sign-off. No planning decision below is marked `HUMAN APPROVED`.
> - **Preservation Guarantee**: Retains the R5.3 3-level architecture (`M1` Semantic Anatomy -> `M2` Render Layers & Underpainting -> `M3` Layered PNG & Manifest Export; `.aseprite` M3-B deferred to a separate future plan) and locked planning baseline (five sequential direct-`main` commits `M1a`/`M1b`/`M1c`/`M2`/`M3`, M3-A only, `examples/tree_enemy/master_x4.png` kept untracked). Leaves [PLAN-anatomy-attachments-R5.3.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.3.md) and all prior plans, assessments, and verification reports completely intact.
> - **Observed Repository Baseline**: `D:/pixelsmith` (`d:\pixelsmith`), branch `main`, `HEAD 6d8ff80`, `git diff` empty, `git diff --cached` empty, `217 passed` (`tests/test_evals.py`: `7 passed`), `29` git-tracked legacy specs, `SKILL.md` = `70` lines, Windows Python `3.14.2`.

---

## 1. Revision 5.4 Final Targeted Corrections (`F1`–`F5`) & Locked Baseline

### 1.1 `F1` — Nested `--over`, History Inheritance & Restored `origin_coord`
- **Root cause**: R5.3 left three gaps in Flat Mode (`M1`) patch state: (1) `history_under` and unresolved `VacatedLedger` entries were omitted from frame-to-frame inheritance (`fs.base` -> `F`), breaking multi-frame `--over` / uncover sequences; (2) `history_under[p]` stored a single scalar part ID, silently overwriting earlier occluded parts on nested `--over` (`A <- B <- C`); (3) `restore` wrote `origin_coord = None`, hiding restored pixels from stationary-remnant detection $R_F(u)$ and parent socket retention $\widetilde{K}^{\text{orig}}_F(J)$ and failing to define exact coordinate mapping across Frame-0, base frame $B$, source frame $S$, target frame $F$, and canvas flip parity.
- **Normative behavior** (full state machine in Sections 4.1–4.3):
  1. **Per-frame inheritance from `fs.base` ($B \to F$)**: At Frame 0, `history_under[y, x] = []` (empty LIFO stack per pixel) and `VacatedLedger_0 = {}`. When starting frame $F$ from `fs.base = B`, deep-copy **`history_under_F = deepcopy(history_under_B)`** and carry forward every unresolved **`VacatedLedger_B`** entry (`state in {NEEDS_RESTORATION, STALE_OR_AMBIGUOUS}` where $C_B[p] = -1$).
  2. **Per-pixel LIFO stack (`history_under[y, x]`)**:
     - **Canonical storage (`F4`)**: Each stack entry stores the **Frame-0 canonical source part ID** $u_0 = \sigma_v$ (never mutable post-flip IDs).
     - **Push on `--over`**: When `move --over`, `move_part --over`, or `copy --over` overwrites an opaque owned pixel $p$ ($v = P[p] \ge 0$) with a different part $w \ne v$: **push $\sigma_v$ onto `history_under[p]`** (leaving deeper buried entries intact). Never push `-1` or `UNKNOWN (-2)`.
     - **Reveal & top-entry liveness**: When $p$ becomes vacant ($C_F[p] = -1$), inspect the stack top if `history_under[p]` is non-empty: let $\text{top}_0 = \text{history\_under}[p][-1]$ and $u_{\text{top}} = (\sigma^{(F)})^{-1}(\text{top}_0)$. The top entry is **live** iff `rigid_F[u_top] == True` AND $(T_{u_{\text{top}}}^{(F)})^{-1}(p) \in M_0(\text{top}_0)$.
       - If live: $E_0(p) = \{\text{top}_0\}$, $E_F(p) = \{u_{\text{top}}\}$, state = `NEEDS_RESTORATION` (`WARN [unrestored-vacated]`). Buried entries below $\text{top}_0$ remain hidden until $u_{\text{top}}$ is restored and later vacates $p$.
       - If **stale** (`not rigid_F[u_top]` or $(T_{u_{\text{top}}}^{(F)})^{-1}(p) \notin M_0(\text{top}_0)$): state = **`STALE_OR_AMBIGUOUS`** (`WARN [restore-ambiguous]`). `restore` NEVER silently skips over a stale top entry; attempting `restore u_top` raises **`PatchError("restore-stale")`**, and attempting `restore <buried_part>` raises **`PatchError("restore-empty-target")`** (requiring explicit `expose` or manual `own <part>` repaint).
       - If `history_under[p]` is empty: fallback to Frame-0 active `overlaps[]` candidates $E_0(p) = \{\text{ov}.\text{behind}_0 \mid \text{ov active on } F \land p \in R_{\text{eff}}(\text{ov})\}$, resolved via $E_F(p) = \{(\sigma^{(F)})^{-1}(u_0) \mid u_0 \in E_0(p)\}$ (`|E_0| = 0 -> VALID_TRANSPARENT`, `|E_0| = 1 -> NEEDS_RESTORATION`, `|E_0| > 1 -> STALE_OR_AMBIGUOUS`).
     - **Pop on `restore`**: Executing `restore <U> from <S> [in R]` pops $\text{top}_0$ off `history_under[p]` for every restored $p \in V_U$ where `history_under[p]` is non-empty, leaving deeper buried entries intact underneath $U$.
     - **`expose X,Y,W,H` & manual repaint**: For every transparent pixel $p \in R$ ($C_F[p] = -1$), `expose` clears `history_under[p] = []` and sets `VacatedLedger_F[p] = VALID_TRANSPARENT` (no-op on opaque pixels). Manual repaint (`own <A>` + `set`/`fill`/`at`) onto a vacated transparent pixel sets `VacatedLedger_F[p] = OCCUPIED` and clears `history_under[p] = []`.
  3. **Exact `restore <U> from <S> [in R]` coordinate mapping & restored `origin_coord`**:
     - Let $u_0 = \sigma_U^{(F)}$, source-frame counterpart $u_S = (\sigma^{(S)})^{-1}(u_0)$, base-frame step parity $s_{\text{step}} = s_{\text{canvas}}^{(F)} \cdot s_{\text{canvas}}^{(B)}$, and base-frame counterpart $u_B = U$ if $s_{\text{step}} = +1$ else $\mu(U)$. *(Theorem: `rigid_F[U] == True` guarantees `rigid_B[u_B] == True` and $\sigma_{u_B}^{(B)} = u_0$ because `rigid` never transitions `False -> True`.)*
     - Target set $V_U = \{p \in \text{VacatedLedger}_F \cap R \mid C_F[p] = -1 \land \text{VacatedLedger}_F[p] \ne \text{VALID\_TRANSPARENT} \land U \in E_{\text{top}}(p)\}$ where $E_{\text{top}}(p) = \{(\sigma^{(F)})^{-1}(\text{history\_under}[p][-1])\}$ if `history_under[p]` is non-empty else $E_{\text{ov}}(p)$ (if `|E_ov(p)| > 1` with empty stack, raise `PatchError("restore-stale")`).
     - Validate: $V_U \ne \emptyset$ (`restore-empty-target`); `rigid_F[U] && rigid_S[u_S]` (`restore-stale`); for all $p \in V_U$:
       1. **Frame-0 canonical coord**: $q_0 = (T_U^{(F)})^{-1}(p)$ — must satisfy $q_0 \in M_0(u_0)$ (`restore-stale`).
       2. **Source-frame coord**: $p_{\text{src}} = T_{u_S}^{(S)}(q_0)$ — must be in-bounds with $C_S[p_{\text{src}}] \ge 0 \land P_S[p_{\text{src}}] = u_S$ (`restore-source-not-owner`) and $\text{color\_rev}_F[u_0][q_0] = \text{color\_rev}_S[u_0][q_0]$ (`restore-stale`).
       3. **Base-frame origin coord**: $p_B = T_{u_B}^{(B)}(q_0)$ (in-bounds tuple `(bx, by)`, else `None`).
     - Only after ALL $p \in V_U$ validate, atomically commit: $C_F[p] = C_S[p_{\text{src}}]$, $P_F[p] = U$, **`origin_coord_F[p] = p_B`**, `prov_F[p] = BASE_STATIONARY` if ($p_B = p \land s_{\text{step}} = +1$) else `DISPLACED`, pop `history_under[p]` (if non-empty), and set `VacatedLedger_F[p] = OCCUPIED`.
     - Result: $\Delta_{\text{rel}}[p] = p - \Phi_{B \to F}(p_B) = T_U^{(F)}(q_0) - \widetilde{T}_U^{(B)}(q_0)$, so stationary restored pixels evaluate to $\Delta_{\text{rel}}[p] = (0, 0)$ (visible to $R_F(U)$ and $\widetilde{K}^{\text{orig}}_F(J)$!) while displaced or flipped-then-displaced pixels evaluate to exact net displacement across all 8 $(s_S, s_B, s_F) \in \{+1, -1\}^3$ parities!
- **Minimal counterexample**: (a) `f1` covers `trunk` with `right_hand --over`, `f2` (`base: f1`) uncovers `trunk`: without `history_under` inheritance, `f2` forgets `trunk`; (b) `vine --over` `right_hand --over` `trunk`: scalar `history_under` wipes `trunk`; (c) stationary attachment/socket pixel uncovered & restored with `origin_coord = None` vanishes from $R_F$ / $\widetilde{K}^{\text{orig}}_F$.
- **Positive & negative tests** (all verified in scratch simulation `verify_r5_4_math.py`):
  - **`F1-A` (Inheritance)**: Positive: `f1` `--over` -> `f2` (`base: f1`) uncovers & `restore trunk from f0` succeeds (`9px`); Negative: `f2` leaves vacated pixel unrestored -> `f3` (`base: f2`) still carries `NEEDS_RESTORATION` (`WARN [unrestored-vacated]`).
  - **`F1-B` (Nested LIFO & Stale/Expose)**: Positive: `trunk <- right_hand <- vine` -> `vine` leaves -> `restore right_hand from f0` pops `right_hand` leaving `['trunk']` -> `right_hand` leaves -> `restore trunk from f0` pops to `[]`; Negative: out-of-order `restore trunk` while `right_hand` is top raises `restore-empty-target`; restoring `right_hand` from occluded `f1b` raises `restore-source-not-owner`; shearing buried `right_hand` while under `vine` marks `STALE_OR_AMBIGUOUS` (`restore-stale`); `expose` clears buried stack to `VALID_TRANSPARENT`.
  - **`F1-C` (Restored `origin_coord` & Flip Parity)**: Positive: restored stationary `trunk` / mirrored `left_hand` passes across all `8/8` $(s_S, s_B, s_F)$ parities + post-restore `flip x` with 100% of restored pixels in $R_F$ and $\widetilde{K}^{\text{orig}}_F$; Negative: stationary restored attachment pixel when parent moves is caught by `left-behind`/`partial-left-behind` (no longer hidden by `origin_coord = None`).
- **Backward compatibility**: Legacy `v0.2.0` specs never allocate `history_under`, `VacatedLedger`, or `restore`; M2 forbids `restore` (`restore-in-multilayer-forbidden`) and inherits per-layer `(C_L, P_L, S_L, origin_L, prov_L)` directly.
- **Remaining uncertainty**: If a part is occluded at Frame 0 (`master`) AND never unoccluded in any earlier frame, Flat Mode `restore from master` intentionally raises `restore-source-not-owner` (artist must repaint manually or adopt M2 underpaint).

### 1.2 `F2` — Strictly Visible Contact Footprints, `anatomy check` Frame-0 Semantics & Tree Enemy Frame-0 Audit
- **Root cause**: R5.3's cross-layer contact formula $X(C_i, v)$ tested `q ∈ M^union_F(v)` and `q ∈ C_i` instead of strictly visible composite pixels and unshielded immediate-depth neighbors, causing hidden underpaint or lower layers shielded behind an intermediate opaque layer (e.g., `back_roots` shielded behind `body` `trunk`) to produce false contact warnings; R5.3 did not define `anatomy check`'s exact Frame-0 checks; and after ungating `wrong-parent` from `joint-gap`, the canonical Tree Enemy Frame-0 contact matrix had legitimate sibling root and webbed-claw contacts missing from `allowed_contacts`.
- **Normative behavior** (full M2 subscripted equations in Section 5.4):
  1. **Composite Depth Stack**: Over visible layers $\mathcal{L}_{\text{vis}} = \{L \in \mathcal{L} \mid L.\text{visible} = \text{True}\}$ sorted by descending $z$, define at every pixel $p$:
     $$\text{Stack}_F(p) = \big[(L, z_L, P_{L,F}[p]) \;\big|\; L \in \mathcal{L}_{\text{vis}},\; C_{L,F}[p] \ge 0\big]$$
     with $\text{Top}_F(p) = (L_1, u_1)$ if $|\text{Stack}_F(p)| \ge 1$ else `None`, $\text{NextBelow}_F(p) = (L_2, u_2)$ if $|\text{Stack}_F(p)| \ge 2$ else `None`, visible layer-part mask $M^{\text{vis}}_{L,F}(v) = \{p \in M_{L,F}(v) \mid \text{Top}_F(p) = (L, v)\}$, and component visible pixels $C_i^{\text{vis}} = \{q \in C_i \mid \text{Top}_F(q) = (L_u, u)\}$.
  2. **Separate Strictly Visible Adjacency vs Unshielded Stacked Overlap**:
     - **Visible Adjacency** *(M1 & M2, same-layer and cross-layer)*:
       $$X^{\text{adj}}(C_i, L_v, v) = \big\{q \in C_i^{\text{vis}} \;\big|\; N_{c_u}(q) \cap M^{\text{vis}}_{L_v,F}(v) \ne \emptyset\big\} \setminus R_{\text{eff}}(u, v)$$
     - **Unshielded Visible Stacked Overlap** *(M2 cross-layer $z_{L_u} > z_{L_v}$ ONLY; $\emptyset$ in M1 and whenever $z_{L_u} \le z_{L_v}$)*:
       $$X^{\text{stack}}(C_i, L_v, v) = \begin{cases} \big\{q \in C_i^{\text{vis}} \;\big|\; \text{NextBelow}_F(q) = (L_v, v)\big\} \setminus R_{\text{eff}}(u, v) & \text{if } N_{c_u}(C_i^{\text{vis}}) \cap M^{\text{vis}}_{L_v,F}(v) \ne \emptyset \\ \emptyset & \text{otherwise} \end{cases}$$
     - Total strictly visible contact footprint: $X^{\text{vis}}(C_i, L_v, v) = X^{\text{adj}}(C_i, L_v, v) \cup X^{\text{stack}}(C_i, L_v, v)$.
     - **Properties**: (a) Hidden/occluded pixels of $C_i$ ($q \notin C_i^{\text{vis}}$) never trigger visible contact; (b) hidden underpaint or any lower layer shielded by an intermediate opaque layer ($\text{NextBelow}_F(q) \ne (L_v, v)$ and $M^{\text{vis}}_{L_v,F}(v)$ absent at the boundary) produces $X^{\text{adj}} = X^{\text{stack}} = \emptyset$; (c) active `overlaps[]` exempt contact between `(occluder_F, behind_F)` **symmetrically** inside $R_{\text{eff}}$ for both sides.
  3. **Consistent `wrong-parent` vs `forbidden-contact` scope (all sections)**:
     - **`wrong-parent`**: Applies **strictly to `is_attachment_unit: true` parts** against any non-allowed $v \notin \{u, p\} \cup \text{children}(u) \cup \text{expand}(\text{allowed\_contacts}(u))$ (never gated on `joint-gap`).
     - **`forbidden-contact`**: Applies to **every part** (attachment or non-attachment) that declares `forbidden_contacts`, against any $v \in \text{expand}(\text{forbidden\_contacts}(u))$.
     - On **same layer ($L_u = L_v$)**: never excused as depth crossing; emit immediately when $X^{\text{vis}} \ne \emptyset$. On **cross layer ($L_u \ne L_v$)**: clean depth crossing iff $C_i \cap R^*_{L_u,F}(u) = \emptyset$ (vacuously $\emptyset$ when `is_attachment_unit: false`) AND ($C_i$ contacts parent $p$ on $M^{\text{union}}_F(p)$ OR `parent == null` OR active `separations` covers $u$); otherwise emit attributed to $(L_u, C_i)$, $X^{\text{adj}}$, $X^{\text{stack}}$, and $C_i \cap R^*_{L_u,F}(u)$.
  4. **Explicit `pixelsmith anatomy check <anatomy.json> [--strict] [--workspace-root <dir>]` Frame-0 Behavior**:
     - **Hard load/Frame-0 errors (`AnatomyError`, exit `2`)**: F3 pre-parse containment & closed-schema load, all static graph/Group-A mirror-symmetry/cross-reference (`unknown-reference-id`) checks, `(W, H)` dimension parity, `unknown-part-in-parts-grid`, `frame0-ownership-mismatch` (`(master >= 0) == (parts >= 0)`, zero `UNKNOWN`), `empty-joint-anchor`.
     - **Frame-0 structural & contact warnings (`WARN`, exit `0` / exit `1` with `--strict`)**: Frame-0 `topology-change`, `joint-gap`/`wrong-contact-zone` (outside active Frame-0 `separations`), Frame-0 `separations` bounds (`separation-gap-too-small`, `separation-distance-exceeded`, `missing-separated-part`), and **Frame-0 Contact Matrix** (`forbidden-contact` + `wrong-parent` on visible Frame-0 `PartGrid` respecting Frame-0 active `overlaps[]` and `allowed_contacts`).
     - **Not executed by `anatomy check`** (require animation `spec.json`): `left-behind`, `partial-left-behind`, `part-area-drift`, `new-part-hole`, `unrestored-vacated`, `restore-ambiguous`, `split-part-move`, `unknown-frame-in-anatomy-rule`.
  5. **Audited Canonical Tree Enemy Frame-0 Contact Matrix** (pixel-verified directly on `examples/tree_enemy/master.pgrid`, full JSON in Section 8.2):
     - **Sibling root seams** (pixel-verified in `y=106..114, x=34..91`):
       - `root_right`: `"allowed_contacts": ["root_center", "root_back"]` (touches `root_center` at `x=44..48, y=106..114` and `root_back` at `x=34..37, y=110..112`).
       - `root_left`: `"allowed_contacts": ["root_center", "root_back"]` (touches `root_center` at `x=64..74, y=106..111` and `root_back` at `x=87..91, y=110..113`; Group-A symmetric with `root_right`).
       - `root_center`: `"allowed_contacts": ["root_right", "root_left", "root_back"]` (self-symmetric under $\mu$).
     - **Webbed outer/middle claw bases** (pixel-verified: `right_claw_outer` & `right_claw_middle` 4-adjacent at `y=91..95, x=33..35`; `left_claw_outer` & `left_claw_middle` 4-adjacent at `y=95, x=104..105`; `*_claw_inner` separated by palm + `4px` gap at `y=93`/`y=95`):
       - `right_claw_outer`: `"allowed_contacts": ["right_claw_middle"]`; `right_claw_middle`: `"allowed_contacts": ["right_claw_outer"]`; `right_claw_inner`: `[]`.
       - `left_claw_outer`: `"allowed_contacts": ["left_claw_middle"]`; `left_claw_middle`: `"allowed_contacts": ["left_claw_outer"]`; `left_claw_inner`: `[]` (Group-A mirror-symmetric).
     - **Zero blanket whitelisting**: `trunk` and `group:roots` remain strictly in `forbidden_contacts` for all 6 claws, and right-claw contacts against `trunk`/`root_right` stay strictly confined to the 3 verified `overlaps[]` boxes (`ov_right_claw_inner_trunk` `[45,93,6,4]`, `ov_right_claw_mid_root` `[36,100,7,7]`, `ov_right_claw_outer_root` `[30,103,5,4]`).
- **Minimal counterexample**: 3-layer sandwich `back_roots (z=10, root_back)` beneath `body (z=30, trunk)` beneath `front_arms (z=40, stranded claw)`: R5.3 tested `q ∈ M^union_F(root_back)` and falsely flagged `root_back` through opaque `trunk`; R5.4 checks `NextBelow_F(q) = (body, trunk) != (back_roots, root_back)` and flags ONLY `trunk` (`4px` adj, `4px` stack).
- **Positive & negative tests** (verified in `verify_r5_4_math.py`):
  - *Positive*: Shielded `back_roots` behind opaque `trunk` (`X^adj = X^stack = ∅`); claw completely hidden behind `front_details` (`z=50`, `C_i^vis = ∅` -> `0` warnings); hidden underpaint beneath `right_hand` (`0` warnings); Tree Enemy `anatomy check --strict` passes with `0` errors / `0` warnings.
  - *Negative*: Visible stranded claw on `front_arms` over `trunk` flags `WARN [wrong-parent]` + `WARN [forbidden-contact]` with exact `X^adj` & `X^stack`; visible stranded claw on `back_limbs` (`z=20`) peeking behind `trunk` (`z=30`) flags via `X^adj`; Tree Enemy Frame-0 with a claw pixel touching `trunk` outside `[45,93,6,4]` fails `anatomy check --strict`.
- **Backward compatibility**: Zero impact on `v0.2.0` legacy specs (no `"anatomy"`).
- **Remaining uncertainty**: If a sprite intentionally draws two non-parent attachment units touching at Frame 0 without declaring an `allowed_contacts` or `overlaps[]` entry, `anatomy check --strict` will intentionally require the author to declare that contact explicitly before locking.

### 1.3 `F3` — Direct CLI Strict-Artifact Containment
- **Root cause**: R5.3 anchored workspace containment around `spec.json`, leaving direct strict-artifact CLI entry points (`pixelsmith anatomy check|preview|lock <anatomy.json>`, `pixelsmith layers propose|check|preview <layers.json>`, `anatomy.lock.json`, `manifest.json`, `freeze_manifest.json`) without pre-parse resolution and containment checks on the entry file itself, its intermediate parent directory symlinks, and its referenced files against an independently established `trusted_workspace_root`.
- **Normative behavior** (full specification in Section 6.1):
  1. **Independent `trusted_workspace_root` (established BEFORE opening or parsing ANY file)**:
     - **Priority 1**: Explicit `--workspace-root <dir>` CLI flag / `workspace_root` API arg -> `Path(workspace_root).resolve(strict=True)` (must be an existing directory, else `path-escapes-trusted-root`).
     - **Priority 2**: Starting from the **lexical** absolute path `lexical_entry = Path(os.path.abspath(entry_path))` (NEVER resolving `entry_path` before finding the repo root, so an escaping symlink `repo/anatomy.json -> /outside/evil.json` is judged against `repo`!), walk upward from `lexical_entry.parent` to the nearest ancestor containing `.git` or `pyproject.toml`, and set `trusted_workspace_root = repo_root.resolve(strict=True)`.
     - **Priority 3** *(isolated non-repo test environments)*: `Path.cwd().resolve(strict=True)` if `lexical_entry.parent` is lexically inside it; else for strict artifacts `lexical_entry.parent.resolve(strict=True)` (rejecting escaping symlinks on `entry_path` itself), and for `spec.json` at most 2 lexical parents above `lexical_entry.parent`.
  2. **Pre-parse entry validation (for ALL direct CLI strict-artifact entry points BEFORE `open()` / `json.loads()`)**:
     - Verify `lexical_entry.parent` is lexically inside `trusted_workspace_root` and walk every intermediate directory from `trusted_workspace_root` to `lexical_entry.parent`, verifying each resolves inside `trusted_workspace_root` (blocks directory symlinks like `examples/tree_enemy -> /outside_dir`).
     - Resolve `resolved_artifact_root = lexical_entry.parent.resolve(strict=True)` (existing directory inside `trusted_workspace_root`).
     - Resolve `resolved_entry = lexical_entry.resolve(strict=True)` (existing regular file, else `missing-referenced-file`) and enforce **BOTH `resolved_entry.is_relative_to(trusted_workspace_root)` AND `resolved_entry.is_relative_to(resolved_artifact_root)`** (blocks direct CLI entry-file symlinks escaping either the workspace OR the artifact's own directory -> `path-escapes-trusted-root`).
  3. **Referenced-file containment (after parsing)**: Strict artifacts (`anatomy.json`, `layers.json`, `anatomy.lock.json`, `manifest.json`, `freeze_manifest.json`, `anatomy_params_frozen.json`) allow **zero `..` segments** (`invalid-relative-path`). Every referenced path resolves through intermediate directory checks to a regular file inside **BOTH `resolved_artifact_root` AND `trusted_workspace_root`** (`path-escapes-trusted-root`, `missing-referenced-file`). Recursive loads (e.g., `layers.json` -> `anatomy.json` -> `master.pgrid`) reuse the exact same `trusted_workspace_root` and `resolved_artifact_root`.
- **Minimal counterexample**: Running `pixelsmith anatomy check examples/tree_enemy/anatomy.json` when `anatomy.json` symlinks to `/etc/secret.json` or `../slime/anatomy.json`, or `examples/tree_enemy` symlinks to `/outside/dir`, or `layers.json` references `underpaint/body.pgrid -> /outside/pwn.pgrid`.
- **Positive & negative tests** (verified in `verify_r5_4_math.py`):
  - *Positive*: Direct CLI `anatomy check`, `layers check`, `anatomy lock`, and `manifest.json` verification inside `trusted_workspace_root` (both auto-detected repo root and explicit `--workspace-root`) pass cleanly.
  - *Negative*: (1) direct CLI entry-file symlink escaping workspace -> `path-escapes-trusted-root` BEFORE parse; (2) entry-file symlink escaping artifact directory into sibling sprite inside workspace -> `path-escapes-trusted-root`; (3) directory symlink on direct CLI path -> `path-escapes-trusted-root`; (4) referenced-file symlink inside strict artifact -> `path-escapes-trusted-root`; (5) `../` in strict artifact -> `invalid-relative-path`.
- **Backward compatibility**: All existing `v0.2.0` CLI commands operate on regular files inside the workspace with zero regressions; `--workspace-root` is strictly optional.
- **Remaining uncertainty**: On unprivileged Windows CI where `os.symlink` raises `OSError`, test suites must run both real OS symlink checks (where permitted) and deterministic mocked `Path.resolve()` checks covering every pre-parse and referenced-file stage.

### 1.4 `F4` — Canonical Frame-0 Source Identity ($\sigma_u$) & Explicit M2 Per-Layer Subscript Semantics
- **Root cause**: R5.3 left `history_under` / `VacatedLedger` post-flip ID mapping informal and wrote several M2 validator formulas (`B1` $\widetilde{K}^{\text{orig}}_F$, `B3` $R_F$, `C3` `ValidInteriorSupport`, `C4` contacts) without explicit layer subscripts `L`, leaving ambiguity when a part spans multiple layers or sits underneath another layer.
- **Normative behavior** (Sections 3.4, 4.4, 5.1–5.4):
  1. **Universal Frame-0 Source Identity ($\sigma_u$ & $(\sigma^{(F)})^{-1}$)**: Since $\sigma^{(F)} : \text{Parts} \to \text{Parts}$ is a bijection ($\sigma_u^{(F)} = u$ if $s_{\text{canvas}}^{(F)} = +1$, else $\mu(u)$, with $(\sigma^{(F)})^{-1} = \sigma^{(F)}$), apply canonical Frame-0 source IDs uniformly across ALL FIVE state/rule entities:
     - **`overlaps[]`**: `behind_F = (σ_F)^-1(behind_0)`, `occluders_F = {(σ_F)^-1(x) | x ∈ expand(occluder_0)}`; `region` transformed by $T_{\text{behind}_F}^{(F)}$ (`behind_master`), $T_{\text{occ}_F}^{(F)}$ (`occluder_master`), or mirrored across $W$ iff $s_{\text{canvas}}^{(F)} = -1$ (`world_master`).
     - **`occlusions[]`**: `part_F = (σ_F)^-1(part_0)`, `occluded_by_F = (σ_F)^-1(occluded_by_0)`; `region` transformed by $T_{\text{occluded\_by}_F}^{(F)}$ / $T_{\text{part}_F}^{(F)}$ / canvas mirror.
     - **`cavities[]`**: `part_F = (σ_F)^-1(part_0)`; `region` transformed by $T_{\text{part}_F}^{(F)}$ / canvas mirror.
     - **`history_under[y, x]`**: Stores LIFO stacks of canonical Frame-0 IDs `u_0`; on `flip x`, reverses the 2D array horizontally **without mutating `u_0`**, and resolves the active top via `u_top = (σ_F)^-1(top_0)`.
     - **`VacatedLedger_F`**: Stores canonical Frame-0 candidate set `E_0(p)`; on `flip x`, reverses keys `(x, y) -> (W - 1 - x, y)` without mutating `E_0(p)`, and resolves active Frame-$F$ targets via `E_F(p) = {(σ_F)^-1(u_0) | u_0 ∈ E_0(p)}`.
  2. **Explicit M2 Per-Layer Representation & Mask Hierarchy**:
     - Each layer $L \in \mathcal{L}$ carries five aligned `(H, W)` arrays $(C_{L,k}, P_{L,k}, S_{L,k}, \text{prov}_{L,k}, \text{origin}_{L,k})$ satisfying $\pi(S_{L,k}[p]) \equiv P_{L,k}[p]$ and $(C_{L,k}[p] \ge 0) \iff (S_{L,k}[p] \ge 0 \lor P_{L,k}[p] = -2)$.
     - Layer-part mask: $M_{L,k}(u) = \{p \mid P_{L,k}[p] = u\}$.
     - Visible-layer set $\mathcal{L}_{\text{vis}} = \{L \in \mathcal{L} \mid L.\text{visible} = \text{True}\}$ (invisible reference layers never pollute geometry).
     - **Per-part unoccluded union mask**: $M^{\text{union}}_k(u) = \bigcup_{L \in \mathcal{L}_{\text{vis}}} M_{L,k}(u)$.
     - **Visible composite mask**: $M^{\text{vis}}_{L,k}(u) = \{p \in M_{L,k}(u) \mid \text{Top}_k(p) = (L, u)\}$ and $M^{\text{vis}}_k(u) = \bigcup_{L \in \mathcal{L}_{\text{vis}}} M^{\text{vis}}_{L,k}(u)$, satisfying $M^{\text{vis}}_k(u) \subseteq M^{\text{union}}_k(u)$ (and collapsing to $M_{L_0,k}(u) \equiv M^{\text{union}}_k(u) \equiv M^{\text{vis}}_k(u)$ in M1 Flat Mode).
  3. **Exact Layer-Subscripted Validator Inputs**:
     - **`C3` (`new-part-hole`)**: On each $L \in \mathcal{L}_{\text{vis}}(u)$ (visible layers owning a segment of $u$), $\text{ValidInteriorSupport}_{L,k}(u) = \{q \mid C_{L,k}[q] \ge 0 \land P_{L,k}[q] \ge 0 \land P_{L,k}[q] \ne u \land (\text{non-forbidden strict descendant or active same-layer occluder})\}$, $\text{ValidInteriorSupport}_k(u) = \bigcup_{L \in \mathcal{L}_{\text{vis}}(u)} \text{ValidInteriorSupport}_{L,k}(u)$, and $M^{\text{hole}}_k(u) = M^{\text{union}}_k(u) \cup \text{ValidInteriorSupport}_k(u)$.
     - **`B1` (`socket_moved`)**: Uses union masks $\widetilde{M}^{\text{union}}_B(u)$, $\widetilde{M}^{\text{union}}_B(p)$, $M^{\text{union}}_F(p)$; a pixel $q \in \widetilde{K}_B(J)$ enters $\widetilde{K}^{\text{orig}}_F(J)$ iff $\exists L \in \mathcal{L}_{\text{vis}}$ with $P_{L,F}[q] = p \land \text{origin}_{L,F}[q] \ne \text{None} \land (q - \Phi_{B \to F}(\text{origin}_{L,F}[q])) = (0, 0)$, and enters via `NEWLY_PAINTED` (when `band_unchanged(J)` holds on union masks) iff $\exists L \in \mathcal{L}_{\text{vis}}$ with $P_{L,F}[q] = p \land \text{prov}_{L,F}[q] = \text{NEWLY\_PAINTED}$.
     - **`B3` (Remnants)**: Per-layer stationary set $R_{L,F}(u) = \{q \in M_{L,F}(u) \mid \text{origin}_{L,F}[q] \ne \text{None} \land (q - \Phi_{B \to F}(\text{origin}_{L,F}[q])) = (0, 0)\}$; union $R_F(u) = \bigcup_{L \in \mathcal{L}_{\text{vis}}} R_{L,F}(u)$, $D_F(u) = M^{\text{union}}_F(u) \setminus R_F(u)$, $E_F(u) = \widetilde{M}^{\text{union}}_B(u) \setminus M^{\text{union}}_F(u)$; unexcused $R^*_F(u) = R_F(u) \setminus P_{\text{pin},F}(u)$ and per-layer $R^*_{L,F}(u) = R_{L,F}(u) \setminus P_{\text{pin},F}(u)$.
     - **`C4` (Contacts)**: Decomposes each $M_{L_u,F}(u)$ per visible layer $L_u$ into components $C_i$, tests strictly visible footprints $X^{\text{adj}}(C_i, L_v, v)$ & $X^{\text{stack}}(C_i, L_v, v)$ against `M^vis_{L_v,F}(v)` / `NextBelow_F`, and tests remnant intersection against per-layer $R^*_{L_u,F}(u)$.
- **Minimal counterexample**: (a) After `flip x` on Tree Enemy, `left_claw_middle` (sourced from `right_claw_middle`) uncovers `root_left` (sourced from `root_right`): without canonical `u_0` in `history_under` + $(\sigma_F)^{-1}$, `restore` looks up the wrong side (`root_right`); (b) in M2 when `front_arms` covers `body` at the shoulder socket, reading composite `P^vis` instead of `∃ L: P_{L,F}[q] == trunk` falsely reports `socket_moved == True`!
- **Positive & negative tests** (verified in `verify_r5_4_math.py`):
  - *Positive*: Mirrored Tree Enemy `flip x` preserves `ov_right_claw_inner_trunk` (now covering `left_claw_inner` over `trunk`), `ov_right_claw_mid_root` (now covering `left_claw_middle` over `root_left`), and mirrored `left_hand` restore from unflipped `master`; M2 `body` underpaint beneath `front_arms` preserves `B1` socket retention and `C3` hole integrity while producing zero false visible contacts.
  - *Negative*: Unexempted mirrored `left_claw_inner` contact outside transformed `ov_right_claw_inner_trunk` fails `wrong-parent` + `forbidden-contact`; split-part remnant left on layer $L_1$ while $L_2$ moves is still caught by $R_{L_1,F}(u) \subseteq R_F(u)$.
- **Backward compatibility**: Zero impact on `v0.2.0` legacy specs; collapses identically to single-layer M1 formulas when `layers.json` is absent.
- **Remaining uncertainty**: If a user marks an active gameplay layer `visible: false`, it is excluded from $\mathcal{L}_{\text{vis}}$ and from `composite(visible, f0) == master` (which immediately catches missing Frame-0 pixels via `composite-mismatch-f0`).

### 1.5 `F5` — Minor Precision (`flip x` Immutable Origins, `unknown-reference-id`, `M1a` Standalone Preflight)
- **Root cause**: (1) R5.3's `flip x` row wrote *"Mirrors `(P, S, origin)`"* without stating that stored `(ox, oy)` tuples inside `origin_coord` remain immutable during horizontal array reversal (risking double-mirroring when $\Phi_{B \to F}$ runs); (2) invalid cross-references inside `anatomy.json`/`layers.json` lacked a dedicated canonical registry code; (3) `M1a` froze `anatomy_held_out/` before `src/pixelsmith/anatomy.py` exists in `M1b`, needing a validator-independent preflight gate.
- **Normative behavior**:
  1. **`flip x` array reversal vs immutable stored tuples**: On `flip x`, reverse the 2D arrays horizontally in pixel slots ONLY (`origin_L = origin_L[:, ::-1]`, `history_under = history_under[:, ::-1]`), keeping every stored `(ox, oy)` base-frame coordinate tuple in `origin_L` and every canonical Frame-0 part ID `u_0` in `history_under` **strictly immutable**. Horizontal mirror alignment of `(ox, oy)` happens **exactly once** at validation time via $\Phi_{B \to F}(\text{origin}_{L,F}[q])$.
  2. **`unknown-reference-id` (Registry Total: `109` Audited Codes)**:
     - **`AnatomyError` (`load_anatomy`)**: Any unknown part ID or `group:<gid>` in `parts[].{parent, mirror_of, forbidden_contacts, allowed_contacts}`, `groups[].members`, `joints[].child`, `overlaps[].{occluder, behind}`, `separations[].child`, `occlusions[].{part, occluded_by}`, or `cavities[].part`.
     - **`LayerError` (`load_layers`)**: Any unknown part, layer, or segment ID in `segments[].{part, layer, mirror_segment}` or `underpaint_contracts[].{layer, segment, allowed_occluders}`.
  3. **`M1a` Validator-Independent Pre-Freeze Preflight** (implemented in `tests/test_evals.py` using Python stdlib + existing `pixelsmith.grid.load_grid` ONLY — **zero imports from `src/pixelsmith/anatomy.py`**):
     - Validates UTF-8 JSON syntax, closed top-level keys, and zero `"approved"`/`"approval*"` keys on `spec.json`, `anatomy.json`, `expected.json`, and `freeze_manifest.json`.
     - Runs F3/C1 lexical path syntax (`<= 2` leading `..` in `spec.json`, `0` `..` in `anatomy.json`/`freeze_manifest.json`) and file-existence checks inside the corpus case directory.
     - Parses `.parts` with a lightweight ~15-line preflight reader checking `pixelsmith-parts v1` header, `<= 62` legend entries, legend parts present in `anatomy.json["parts"]`, exact `(W, H)` parity with `load_grid(master.pgrid)`, and `(master >= 0) == (parts != '.')` with zero unknown glyphs.
     - Validates `expected.json` frame IDs exist in `spec.json` and expected finding codes belong to the frozen registry.
     - Verifies `anatomy_held_out/freeze_manifest.json` hashes 100% of files inside `anatomy_held_out/` (LF-normalized text / sorted-key compact JSON SHA-256; rejects any unhashed extra file or digest mismatch).
- **Minimal counterexample**: (a) Mutating `(ox, oy) -> (W-1-ox, oy)` during `flip x` causes $\Phi_{B \to F}$ to mirror it a second time back to `(ox, oy)`, yielding $\Delta_{\text{rel}} = (W - 1 - 2x, 0) \ne (0, 0)$ for a stationary part; (b) typo `"parent": "trnk"` had no dedicated registry code; (c) a broken `.parts` width frozen into `anatomy_held_out/` during `M1a` would only be caught in `M1c`.
- **Positive & negative tests** (verified in `verify_r5_4_math.py`):
  - *Positive*: Post-`flip x` stationary pixels keep immutable `(ox, oy)` and yield $\Delta_{\text{rel}} = (0, 0)$ across all 8 parity combinations; valid references load cleanly; `M1a` standalone preflight validates LF/JSON canonical SHA-256 and grid parity with zero `anatomy.py` import.
  - *Negative*: Typo in `parts[].parent` or `underpaint_contracts[].allowed_occluders` raises `AnatomyError`/`LayerError("unknown-reference-id")`; malformed `.parts` dimensions or unhashed file in `anatomy_held_out/` fails `M1a` preflight before freeze commit.
- **Backward compatibility**: Zero impact on `v0.2.0` legacy specs or tests (`217 passed`).
- **Remaining uncertainty**: `M1a` preflight catches structural/format/hash defects prior to `M1b` without guaranteeing semantic optimality of authored held-out labels (which remains guaranteed by separate zero-context human/agent corpus authoring).

### 1.6 Locked Planning Baseline (Pending Human Sign-Off — NOT Marked `HUMAN APPROVED`)
- **Five direct-on-`main` commits** (3 architecture milestones `M1`/`M2`/`M3`, `M1` split into `M1a`/`M1b`/`M1c`; zero branches, worktrees, or pushes): `M1a` -> `M1b` -> `M1c` -> `M2` -> `M3`.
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
        A3["Affine State (T_u, sigma_u) + Phi_{B->F} + Canonical color_rev<br/>Inherited LIFO history_under + Restored Origins + ValidInteriorSupport + F3 Containment"]
        A1 --> A3
        A2 --> A3
    end

    subgraph L2["LEVEL 2 — Render Layers & Underpainting (M2)"]
        B1["layers.json (pixelsmith-layers/1, unique z, opacity=255)<br/>flip_x_policy + Layers + N->1 Segments + Validated flip_reserve"]
        B2["master.segments (if K>1) + underpaint/<layer>.{pgrid,segments}<br/>+ expected_coverage_mask (pixelsmith-mask v1, '1'/'.')"]
        B3["Per-Layer Stack: (C_L, P_L, S_L, prov_L, origin_L)<br/>Union Masks vs Composite Stack (Top_F, NextBelow_F) + 5-Panel Preview + Isolated Replay"]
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

- **Operating Modes**: (1) Legacy Mode (`anatomy` & `layers` absent -> untouched `v0.2.0`, `0` allocation); (2) M1 Flat Anatomy Mode (`anatomy` only); (3) M2/M3 Multi-Layer Mode (`anatomy` + `layers`); (4) Invalid (`layers` without `anatomy` -> `SpecError("layers-requires-anatomy")`).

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

### 3.3 Discrete Affine State $(T_u, \sigma_u)$ & Base-to-Target Alignment $\Phi_{B \to F}$
Each part $u$ carries $(T_u, \sigma_u, \text{rigid}_u)$ initialized at Frame 0 to $T_u^{(0)} = (+1, 0, 0)$, $\sigma_u^{(0)} = u$, $\text{rigid}_u^{(0)} = \text{True}$, plus canvas parity $s_{\text{canvas}} \in \{+1, -1\}$ (`+1` at Frame 0). $\sigma^{(F)}$ is a bijection (`(σ_F)^-1(u_0) = u_0` if $s_{\text{canvas}}^{(F)} = +1$, else $\mu(u_0)$).
- **Point & Rect Maps**: $T_u(x, y) = (s_x x + t_x,\; y + t_y)$; for Frame-0 box $[x, y, w, h]$, $T_u(R) = [x + t_x, y + t_y, w, h]$ if $s_x = +1$, else $[t_x - (x + w - 1), y + t_y, w, h]$. Inverse: $T_u^{-1} = (s_x, -s_x t_x, -t_y)$.
- **Composition**: Whole-part translation `+(dx, dy)` updates $T_u \leftarrow (s_x, t_x + dx, t_y + dy)$. `flip x` (width $W$) simultaneously updates for all $u$: $T_u^{\text{new}} = (-s_x^{\text{old}}(\mu(u)),\; W - 1 - t_x^{\text{old}}(\mu(u)),\; t_y^{\text{old}}(\mu(u)))$, $\sigma_u^{\text{new}} = \sigma_{\mu(u)}^{\text{old}}$, $\text{rigid}_u^{\text{new}} = \text{rigid}_{\mu(u)}^{\text{old}}$, and $s_{\text{canvas}} \leftarrow -s_{\text{canvas}}$.
- **Base Alignment $\Phi_{B \to F}$**: Let $s_{\text{step}} = s_{\text{canvas}}^{(F)} \cdot s_{\text{canvas}}^{(B)}$. If $s_{\text{step}} = +1$: $\Phi_{B \to F}(x, y) = (x, y)$, $u_B = u$, $p_B = p$. If $s_{\text{step}} = -1$: $\Phi_{B \to F}(x, y) = (W - 1 - x, y)$, $u_B = \mu(u)$, $p_B = \mu(p)$. Aligned base transform $\widetilde{T}_p^{(B)} = \Phi_{B \to F} \circ T_{p_B}^{(B)}$; on any layer $L$, aligned displacement $\Delta_{\text{rel},L}[q] = q - \Phi_{B \to F}(\text{origin}_{L,F}[q])$ (defined strictly when `origin_{L,F}[q] != None`, with stored `(ox, oy)` tuples remaining **immutable** across `flip x` per `F5`).

### 3.4 Complete `flip x` Metadata & State Mapping Table (`F4`, `F5`)

| Field / State Entity | Policy Category | Exact Runtime Behavior Under `flip x` |
|---|---|---|
| `parts.{parent, is_attachment_unit, connectivity, topology, forbidden_contacts, allowed_contacts}` | **Group A (Load-Symmetric)** | Preserved & symmetric under $\mu$; evaluated on post-flip `PartGrid` IDs (`group:` expanded). |
| `joints` existence, `connectivity`, `min_contact_edges` | **Group A (Load-Symmetric)** | Identical across `joint(u)` and `joint(μ(u))`. |
| `parts.area_tolerance` | **Group B ($\sigma_u$)** | Resolved from `parts[σ_u].area_tolerance`, matching Frame-0 `|M_0(σ_u)|`. |
| `joints.{anchor_box, allowed_contact}` | **Group B ($\sigma_u$ + $T_{\text{parent}}$)** | Resolved from $J_0 = \text{joint}(\sigma_u)$, transformed via $\widetilde{T}_p^{(B)}$ / $T_p^{(F)}$. |
| `joints.pin_policy` | **Group B ($\sigma_u$ + $s_{\text{canvas}}$)** | Resolved via $J_0 = \text{joint}(\sigma_u)$ in `B3` & component-aware `move_part --with-children`; `anchor_region` mirrors $[W-(x+w), y, w, h]$ iff $s_{\text{canvas}} = -1$. |
| `overlaps`, `occlusions`, `cavities` (`F4`) | **Group B ($(\sigma^{(F)})^{-1}$ + $T_{\text{anchor}}$)** | All part IDs (`behind_0`, `occluder_0`, `part_0`, `occluded_by_0`) resolve to Frame-$F$ IDs via $(\sigma^{(F)})^{-1}$ (`group:` expanded before mapping); `region` transforms via $T_{\text{anchor}}^{(F)}$ or canvas mirror (`world_master`). |
| `history_under[y, x]` & `VacatedLedger_F` (`F1`, `F4`, `F5`) | **Canonical `u_0` + Array Reversal** | Reverses pixel slots horizontally (`[:, ::-1]` / `(x,y) -> (W-1-x, y)`) keeping stored Frame-0 canonical IDs `u_0` immutable; active targets resolve via $(\sigma^{(F)})^{-1}(u_0)$. |
| `origin_{L,F}[y, x]` (`F5`) | **Array Reversal + Immutable Tuples** | Reverses pixel slots horizontally (`origin_L = origin_L[:, ::-1]`) keeping every stored base-frame `(ox, oy)` tuple **strictly immutable**; single mirror alignment runs in $\Phi_{B \to F}$. |
| `separations.child` | **Frame-$F$ Post-Flip ID** | Authored in frame-$F$ IDs; post-flip runtime check verifies `conflicting-overlap-and-separation` against $(\sigma^{(F)})^{-1}$-resolved `overlaps`. |
| `underpaint_contracts.{allowed_occluders, candidate_regions}` | **Frame-0 Only (Preserved)** | Validated strictly at Frame 0 before patches run; never transformed at runtime. |
| `segments` & `mirror_segment` | **In-Place Same-Layer Swap or Rejected** | Under `in_place_same_layer`, swaps `segment_id` in place (`0` cross-layer transfer); under `forbidden`, raises `flip-x-forbidden-by-layers`. |

---

## 4. Flat Mode, Multi-Layer Mode & Patch State Machine (`F1`, `F4`, `F5`)

### 4.1 Per-Frame Inherited State, Canonical `color_rev` & `T_u` vs `rigid` Consumer Contract
At the start of patching frame $F$ from base frame $B = \text{fs.base}$:
- **Per-layer arrays** (1 layer $L_0$ in M1 Flat Mode; all $L \in \mathcal{L}$ in M2):
  - $C_{L,F} = C_{L,B}.\text{copy}()$, $P_{L,F} = P_{L,B}.\text{copy}()$, $S_{L,F} = S_{L,B}.\text{copy}()$ (M2).
  - $\text{prov}_{L,F}[y, x] = \text{BASE\_STATIONARY}$ where $C_{L,B}[y, x] \ge 0$, else `EMPTY`.
  - $\text{origin}_{L,F}[y, x] = (x, y)$ where $C_{L,B}[y, x] \ge 0$, else `None` (immutable `(bx, by)` tuples recording base frame $B$ coordinates).
- **Inherited Flat Mode occlusion history (`F1`, M1 only)**:
  - `history_under_F = deepcopy(history_under_B)` (per-pixel LIFO stack of canonical Frame-0 source part IDs `u_0`; `[]` everywhere at Frame 0).
  - `VacatedLedger_F`: deep-copies every unresolved entry from `VacatedLedger_B` (`state in {NEEDS_RESTORATION, STALE_OR_AMBIGUOUS}` where $C_B[p] = -1$).
- **Canonical `color_rev[part_0_id][y_0, x_0]` (`uint32`, `C2`, M1)**: Deep-copied from $B$ (`0` at Frame 0 for all Frame-0 part pixels). Incremented by `+1` ONLY when an in-place same-part color write changes `C_new != C_old` on `P[q] == u` with `rigid[u] == True` (`u_0 = σ_u`, `q_0 = T_u^-1(q)`). Never wiped by rigid moves, flips, or `--over` occlusion by another part `V != U`.
- **Transforms**: $(T_u, \sigma_u, \text{rigid}_u)$ and $s_{\text{canvas}}$ deep-copied from $B$.
- **Consumer Contract when `rigid[u] == False`**:
  - `restore <U> from <S>`: **FORBIDDEN** (`rigid_F[U] && rigid_S[u_S]` required -> `restore-stale`).
  - `new-part-hole`, `joints.{anchor_box, allowed_contact}`, `overlaps`, `occlusions`, `cavities`: MAY use $T_u$ (always updated by whole-part rigid ops even after `rigid[u] == False`) as a Tier-2 approximate bulk reference (with `anchor_box` falling back to full $\widetilde{M}^{\text{union}}_B(p)$ + info note when `rigid_B[p] == False` and anchor intersection is empty).

### 4.2 Exhaustive Patch Operation Semantics Table (M1 & M2)
> Canonical `--reown` and `--allow-reserve` flags are valid **solely** on `own <part> [--reown] [--allow-reserve]` (`invalid-patch-syntax` elsewhere).

| Command / Directive | `ColorGrid` | `PartGrid`, `SegmentGrid`, `prov`, `origin_L`, `history_under`, `color_rev`, `(T_u, σ_u, rigid)` | Errors & Warnings |
|---|---|---|---|
| `layer <L>` / `layer -` | No change | *(M2 only)* Sets/clears active layer `<L>` for `at`/`set`/`fill`/`move`/`copy`/`replace`. | M1 -> `layer-directive-in-flat-mode`; unknown -> `unknown-layer-in-patch`. |
| `own <part> [--reown] [--allow-reserve]` / `own -` | No change | Sets/clears active `<part>` ownership and opt-in flags. Ignored by `move`, `move_part`, `move_segment`, `shift`, `flip x`. | Unknown `<part>` -> `unknown-part-in-patch`; absent on `<L>` -> `part-not-on-layer`; inactive flip-reserve without `--allow-reserve` -> `inactive-flip-reserve-segment`. |
| `set X,Y .` / `fill X,Y,W,H .` | `C_L = -1` | `P_L = -1, S_L = -1, prov_L = EMPTY, origin_L = None`; sets **`rigid = False`** on affected part(s); in M1 classifies vacated cell in `VacatedLedger_F`. | M2 unscoped -> `unscoped-coord-op-in-multilayer`. |
| `set X,Y C` / `fill X,Y,W,H C` (`C != '.'`) | `C_L = color` | On `P_L in {-1, -2}`: uses `own <A>` (`P_L = A, S_L = seg(A,L), prov_L = NEWLY_PAINTED, origin_L = None`, sets **`rigid[A] = False`**), else `P_L = -2`; in M1 marks `VacatedLedger[p] = OCCUPIED` and clears `history_under[p] = []`. On `P_L == A >= 0`: with `own -`/`own A`, **preserves `(P_L, S_L, prov_L, origin_L, history_under, T_A, rigid_A)`** and if `C_new != C_old && rigid[A]` increments **`color_rev[σ_A][T_A^-1(q)] += 1`**; with `own B` (`B != A`), requires `--reown` (`P_L = B, prov_L = NEWLY_PAINTED, origin_L = None`, sets **`rigid[A] = rigid[B] = False`**). | `P_L == -2` -> `WARN [unowned-pixels]`; missing `--reown` -> `ownership-reassignment-conflict`. |
| `at X,Y` + rows | `.` no-op, `~` keep, `C` write | `.` and `~` preserve all state; `C` follows `set`/`fill` rules identically. | Same as `set`/`fill`. |
| `replace A B` | `C_L[C_L==A] = B` | `B != '.'`: preserves `(P_L, S_L, prov_L, origin_L, history_under, T, rigid)`; where `C_L == A && B != A && rigid[P_L[q]]`, increments **`color_rev[σ_P][T_P^-1(q)] += 1`**. `B == '.'`: clears `(P_L, S_L)` to `-1`, `prov_L = EMPTY, origin_L = None`, sets **`rigid = False`**, logs `VacatedLedger_F` (M1). | `A == '.'` -> `PatchError`; M2 unscoped -> `unscoped-coord-op-in-multilayer`. |
| `shift DX,DY` | Shifts opaque by `(DX,DY)` | **`(0,0)` strict no-op**. Else *(canvas-wide across ALL layers in M2, ignoring `layer <L>`)* shifts `(P_L, S_L, origin_L)` (and M1 `history_under` / `VacatedLedger` keys) identically without mutating stored tuples or `u_0`, sets `prov_L = DISPLACED`, left-composes `+(DX,DY)` onto $T_u$ for every shifted part. `color_rev` untouched. | Off-canvas -> `PatchError`; inline `as` -> `invalid-patch-syntax`. |
| `flip x` | `C_L[:, ::-1]` | Reverses `(P_L, S_L, origin_L)` (and M1 `history_under` / `VacatedLedger` keys) horizontally per layer (**zero cross-layer transfer**; stored `origin_L` `(ox, oy)` tuples and `history_under` Frame-0 `u_0` IDs remain **strictly immutable** — `F4`/`F5`), swaps `mirror_of` / same-layer `mirror_segment` in `(P_L, S_L)`, sets `prov_L = DISPLACED`, left-composes $\text{Flip}_W$ onto $(T_u, \sigma_u, \text{rigid}_u)$, negates $s_{\text{canvas}}$. `color_rev` untouched. | M2 `flip_x_policy == "forbidden"` -> `flip-x-forbidden-by-layers`. |
| `move X,Y,W,H by DX,DY [--over]` | Clears `R_src`, pastes `C_buf >= 0` | **`(0,0)` strict no-op**. Clears `R_src` (`P_L=-1, prov_L=EMPTY, origin_L=None`, classifies M1 `VacatedLedger`), carries `(P_buf, S_buf, origin_buf)` (`prov_L = DISPLACED`). `--over` onto owned `V != U` pushes **`σ_V`** onto M1 LIFO **`history_under[p]`** without clearing `rigid[V]` or `color_rev`. Whole-part selection left-composes `+(DX,DY)` onto $T_u$ (setting `rigid[u] = False` if `u` currently has M1 buried `history_under` or unrestored `VacatedLedger` pixels); partial selection sets **`rigid = False`** (`WARN [split-part-move]` if attachment unit). | `move-collision`; M2 unscoped -> `unscoped-coord-op-in-multilayer`. |
| `copy X,Y,W,H to X2,Y2 [as <T>] [--over]` | Pastes `C_buf >= 0` | 5-case contract; `--over` pushes **`σ_V`** onto M1 LIFO `history_under[p]` without clearing `rigid[V]` or `color_rev`; sets `prov_L = NEWLY_PAINTED, origin_L = None`, **`rigid[T] = False`**. | `duplicate-attachment-copy`, `ambiguous-multipart-copy`, `copy-collision`, `unknown-part-in-patch`. |
| `move_part <id> by DX,DY (--with-children \| --self-only) [--over \| --under]` | Lifts mask `M`, writes at `M+(DX,DY)` | **`(0,0)` or `0px` part strict no-op**. Simultaneous lift (on `--with-children`, resolves child `pin_policy` via $J_0 = \text{joint}(\sigma_c)$: skips `whole_unit`-pinned children; for **`tip_contact`**, decomposes `c` into connected components and keeps components hitting `R_anchor` unlifted while lifting unanchored components). `--over` onto owned `V != U` pushes **`σ_V`** onto M1 LIFO `history_under[p]` without clearing `rigid[V]` or `color_rev`. Carries `(P_L, S_L, origin_L)` (`prov_L = DISPLACED`), left-composes `+(DX,DY)` onto $T_u$ (setting `rigid[u] = False` if moved `u` has M1 buried `history_under` or unrestored `VacatedLedger` pixels). | `invalid-patch-syntax`, `unknown-part-in-patch`, `move-part-collision`. |
| `move_segment <seg_id> by DX,DY [--over \| --under]` | *(M2 only)* Lifts `S_L == seg_id` | **`(0,0)` or `0px` segment strict no-op**. Moves `(C_L, P_L, S_L, origin_L)` on `L` (`prov_L = DISPLACED`). If `seg_id` owns **100% of `part`'s occupied pixels across all visible layers**, left-composes `+(DX,DY)` onto $T_{\text{part}}$ and preserves `rigid[part]`; else leaves $T_{\text{part}}$ unchanged and sets **`rigid[part] = False`**. | `move-segment-in-flat-mode`, `unknown-segment-in-patch`, `move-segment-collision`. |
| `restore <U> from <S> [in R]` & `expose X,Y,W,H` | *(M1 Flat Mode ONLY)* Fills `-1` cells in $V_U$ from `C_S[p_src]` | Resolves $u_0 = \sigma_U^{(F)}$, $u_S = (\sigma^{(S)})^{-1}(u_0)$, $u_B = U$ (if $s_{\text{step}}=+1$) else $\mu(U)$; computes $V_U$ from LIFO top (or fallback `overlaps[]` if stack empty; `restore-empty-target` if $\emptyset$); checks `rigid_F[U] && rigid_S[u_S]`, $q_0 = (T_U^{(F)})^{-1}(p) \in M_0(u_0)$, `color_rev_F[u_0][q_0] == color_rev_S[u_0][q_0]` (`restore-stale`), $P_S[T_{u_S}^{(S)}(q_0)] == u_S$ (`restore-source-not-owner`). Atomically writes $C_F[p] = C_S[p_{\text{src}}]$, $P_F[p] = U$, **`origin_coord_F[p] = T_{u_B}^{(B)}(q_0)`** (`F1`), `prov_F[p] = BASE_STATIONARY` if ($p_B = p \land s_{\text{step}}=+1$) else `DISPLACED`, pops `history_under[p]`, marks `OCCUPIED`. `expose` clears `history_under[p] = []` on transparent $p \in R$ and marks `VALID_TRANSPARENT`. | In M2 -> `restore-in-multilayer-forbidden`; `unknown-part-in-patch`, `unknown-restore-source`, `restore-empty-target`, `restore-source-not-owner`, `restore-stale`. |

### 4.3 Flat Mode 4-State `VacatedLedger` (`F1`, `F4`)
Every vacated pixel $p$ (`C_F[p] == -1`) evaluates via its inherited LIFO stack `history_under[p]` (canonical `u_0` IDs; fallback to active Frame-0 `overlaps[]` `behind_0` only when `history_under[p]` is empty):
- `OCCUPIED`: $C_F[p] \ge 0$.
- `VALID_TRANSPARENT`: `expose`d OR (`history_under[p] == []` and $E_{\text{ov}}(p) = \emptyset$).
- `NEEDS_RESTORATION`: live LIFO top `u_top` (`rigid_F[u_top]` and $(T_{u_{\text{top}}}^{(F)})^{-1}(p) \in M_0(\text{top}_0)$), OR empty stack with $|E_{\text{ov}}(p)| = 1$ -> `WARN [unrestored-vacated]`.
- `STALE_OR_AMBIGUOUS`: stale LIFO top (`not rigid_F[u_top]` or $q_0 \notin M_0(\text{top}_0)$), OR empty stack with $|E_{\text{ov}}(p)| > 1$ -> `WARN [restore-ambiguous]`.

### 4.4 Multi-Layer (`M2`) Representation, Source Masks & Invariants (`F2`, `F4`)

| M1 Validator Running in M2 | Explicit Layer-Subscripted Source | Underpaint & Depth Handling |
|---|---|---|
| `topology-change`, `part-area-drift` | **Per-part unoccluded union** $M^{\text{union}}_k(u) = \bigcup_{L \in \mathcal{L}_{\text{vis}}} M_{L,k}(u)$ | Hidden underpaint completes occluded `body`; **never** uses `ValidInteriorSupport`. |
| `new-part-hole` (`C3`, `F4`) | $M^{\text{hole}}_k(u) = M^{\text{union}}_k(u) \cup \bigcup_{L \in \mathcal{L}_{\text{vis}}(u)} \text{ValidInteriorSupport}_{L,k}(u)$ | Underpaint fills cross-layer occlusions; $\text{ValidInteriorSupport}_{L,k}(u)$ requires strictly $C_{L,k}[q] \ge 0 \land P_{L,k}[q] \ge 0$ on layer $L$. |
| Socket (`B1`, `F4`) & Remnants (`B3`, `F4`) | Union masks $M^{\text{union}}_k$ + per-layer `origin_{L,F}`, `prov_{L,F}`, $R_{L,F}(u)$, $R_F(u) = \bigcup_{L \in \mathcal{L}_{\text{vis}}} R_{L,F}(u)$ | Socket checks $\exists L \in \mathcal{L}_{\text{vis}}$ with $P_{L,F}[q] = p$ and $\Delta_{\text{rel},L}[q] = (0,0)$; contacts include $J_0$-adjacency AND cross-layer overlap. |
| `joint-gap` / `wrong-contact-zone` | $M^{\text{union}}_k(u)$ vs $M^{\text{union}}_k(p)$ inside $T_p^{(F)}(J_0.\text{allowed\_contact})$ | Counts $J_0$-adjacency AND cross-layer same-`(x, y)` overlap with underpaint. |
| `forbidden-contact` & `wrong-parent` (`F2`, `F4`) | **Per-layer components** $C_i \subseteq M_{L_u,F}(u)$ with **strictly visible footprints** $X^{\text{adj}}(C_i, L_v, v)$ & $X^{\text{stack}}(C_i, L_v, v)$ via $(\text{Top}_F, \text{NextBelow}_F)$, and per-layer remnants $R^*_{L_u,F}(u)$ | Shielded/hidden layers & hidden underpaint produce `0` visible contacts; `wrong-parent` strictly on `is_attachment_unit: true`; `forbidden-contact` on all parts with `forbidden_contacts`; never gated on `joint-gap`. |

- **Frame-0 `flip_reserve` 4-part guard (`LayerError("invalid-flip-reserve")`)**: Whenever `"flip_reserve": true`, `layers check` enforces: (1) `mirror_segment` exists; (2) `mirror_segment` is on the same layer (symmetric, `flip_reserve == false`); (3) $|S_{L,0} = s| = 0$; (4) $|S_{L,0} = s.\text{mirror\_segment}| \ge 1$. Writing to an inactive reserve requires `own <part> --allow-reserve` (`inactive-flip-reserve-segment`).
- **Other M2 invariants**: Unique `z`, `opacity == 255`, `segments_grid` mandatory when $K(u) > 1$, $\pi(S_{L,k}) \equiv P_{L,k}$, `mirror_segment == null` when `mirror_of == null` (`invalid-mirror-segment-for-unmirrored-part`), `segments[contract.segment].layer == contract.layer` (`underpaint-contract-layer-mismatch`), `allowed_occluders` on `visible == true` higher-`z` layers (`invisible-underpaint-occluder`), `segment-seam-gap` on Frame-0 simultaneously occupied split pairs only, and `--hide-layer` isolated-replay check $C_{L,k} \equiv C^{\text{iso}}_{L,k}$ (`hidden-layer-body-mismatch`).

---

## 5. Animation and Geometry Validation (`F2`, `F4`)

Every rule is tagged under the **4-Tier Epistemic Taxonomy**: **[TIER 1 — DETERMINISTIC ALGORITHMIC]**, **[TIER 2 — CONDITIONAL STRUCTURAL INVARIANT]**, **[TIER 3 — EMPIRICALLY TESTED HEURISTIC]**, or **[TIER 4 — HUMAN VISUAL JUDGMENT]**.

### 5.1 `new-part-hole` (`B2` + `C3` + `F4` Per-Layer `ValidInteriorSupport` + Universal Centroid Bound)
1. **Effective Hole Foreground [TIER 1 / TIER 2] (`C3`, `F4`)**: Symmetrically at Frame 0 and Frame F, build $M^{\text{hole}}_k(u) = M^{\text{union}}_k(u) \cup \bigcup_{L \in \mathcal{L}_{\text{vis}}(u)} \text{ValidInteriorSupport}_{L,k}(u)$ (strictly $C_{L,k}[q] \ge 0 \land P_{L,k}[q] \ge 0$; non-forbidden strict descendants or active same-layer `overlaps[]`/`occlusions[]`; **used ONLY by `new-part-hole`**). Extract enclosed holes using Jordan dual connectivity `(c_fg, c_bg) in {(8,4), (4,8)}` ordered by `(min_y, min_x)`.
2. **Affine Transform & Cavity Exemption [TIER 1 / TIER 2]**: Transform Frame-0 holes $H_{0,i}(\sigma_u)$ via $T_u$ to $\widehat{H}_{0,i}$; discard $H_j$ completely inside active $(\sigma^{(F)})^{-1}$-resolved $T_u(\text{cavity.region})$. Never delete ambiguous $H_j$ before matching.
3. **Candidate Edge Eligibility $(i, j) \in E_{\text{valid}}$ [TIER 1 UNIVERSAL RIGID-TELEPORT PROOF + TIER 3 HEURISTICS]**:
   - **Forward coverage** *(Tier 3, `hole_fwd_cov = 0.50`)*: $O^{\text{dil}}_{i,j} / |H_j| \ge \text{hole\_fwd\_cov}$.
   - **Universal centroid displacement bound** *(Tier 1 proof when `< 2.0`; frozen `hole_max_centroid_shift = 1.75` in `(0.0, 2.0)`)*: $\|\bar{c}(H_j) - \bar{c}(\widehat{H}_{0,i})\|_\infty \le \text{hole\_max\_centroid\_shift}$ — deterministically rejects **every** rigid integer translation $\|\Delta\|_\infty \ge 2$ across BOTH Branch A and Branch B.
   - **Branch A (`O_exact >= 1`)**: $R^{\text{dil}}_{i,j} / |\widehat{H}_{0,i}| \ge \text{hole\_recip\_cov}$ *(Tier 3, `0.50`)*.
   - **Branch B (`O_exact == 0`)**: $\widehat{H}_{0,i} \subseteq M^{\text{hole}}_F(u)$ AND $d_H^\infty(\widehat{H}_{0,i}, H_j) = 1$ ($O^{\text{dil}} = |H_j| \land R^{\text{dil}} = |\widehat{H}_{0,i}|$) AND $\exists v \in \{-1,0,1\}^2 \setminus \{(0,0)\}$ with $(\widehat{H}_{0,i}+v) \cap \widehat{H}_{0,i} = \emptyset$, $|(\widehat{H}_{0,i}+v) \cap H_j| / \max(|\widehat{H}_{0,i}|, |H_j|) \ge \text{hole\_thin\_shift\_overlap}$ (`0.50`), and $H_j \subseteq \operatorname{dilate}_8(\widehat{H}_{0,i}+v, 1)$.
   - **Resize bound** *(Tier 3, `0.25`, `2.0`, `pad = 2`)*: $\text{min} \cdot |\widehat{H}_{0,i}| \le |H_j| \le \max(|\widehat{H}_{0,i}| + \text{pad},\; \text{max} \cdot |\widehat{H}_{0,i}|)$.
4. **Exact Matching & Post-Matching Rules [TIER 1 / TIER 2 / TIER 3]**: Max-cardinality matching maximizing lexicographic $\sum(O^{\text{exact}}, O^{\text{dil}})$, then smallest edge list. Unmatched $H_j \implies$ `WARN [new-part-hole]` (`unmatched-or-split`); unmatched $\widehat{H}_{0,u}$ closing to foreground OR opening to exterior passes; unmatched $\widehat{H}_{0,u}$ with $|\widehat{H}_{0,u} \cap H_j| / |\widehat{H}_{0,u}| \ge \text{hole\_merge\_absorb}$ (`0.50`, Tier 3) $\implies$ `WARN [new-part-hole]` (`merged-holes`).

### 5.2 Transform-Aware Layer-Subscripted Socket Movement Evaluation (`B1`, `F4`)
Using $\Phi_{B \to F}$ (Section 3.3), align base union masks $\widetilde{M}^{\text{union}}_B(u)$, $\widetilde{M}^{\text{union}}_B(p)$, and $\widetilde{T}_p^{(B)}(J_0.\text{anchor\_box})$ (fallback to $\widetilde{M}^{\text{union}}_B(p)$ + info note if `rigid_B[p] == False` and empty) to obtain $\widetilde{K}_B(J)$.
- $\widetilde{K}^{\text{orig}}_F(J) = \big\{q \in \widetilde{K}_B(J) \;\big|\; \exists L \in \mathcal{L}_{\text{vis}}:\; P_{L,F}[q] = p \land \text{origin}_{L,F}[q] \ne \text{None} \land \Delta_{\text{rel},L}[q] = (0, 0)\big\}$.
- `band_unchanged(J)` $\iff (M^{\text{union}}_F(p) \cap \operatorname{dilate}_8(\widetilde{K}_B(J), 1)) \equiv (\widetilde{M}^{\text{union}}_B(p) \cap \operatorname{dilate}_8(\widetilde{K}_B(J), 1))$.
- $\widetilde{K}^{\text{eff}}_F(J)$ adds $\{q \in \widetilde{K}_B(J) \mid \exists L \in \mathcal{L}_{\text{vis}}:\; P_{L,F}[q] = p \land \text{prov}_{L,F}[q] = \text{NEWLY\_PAINTED}\}$ iff `band_unchanged(J)` is `True`; else $\widetilde{K}^{\text{orig}}_F(J)$.
- $\operatorname{socket\_moved}(J) \iff (\widetilde{K}_B(J) \ne \emptyset) \land (\operatorname{socket\_contacts}_{J_0}(\widetilde{M}^{\text{union}}_B(u), \widetilde{K}^{\text{eff}}_F(J)) < J_0.\text{min\_contact\_edges} \lor |\widetilde{K}^{\text{eff}}_F(J)| / |\widetilde{K}_B(J)| < \text{min\_socket\_retain})$.

### 5.3 Layer-Subscripted Attachment Remnant Detection & `pin_policy` (`B3`, `F1`, `F4`)
Applies strictly to `is_attachment_unit: true`. On every visible layer $L \in \mathcal{L}_{\text{vis}}$, define:
$$R_{L,F}(u) = \big\{q \in M_{L,F}(u) \;\big|\; \text{origin}_{L,F}[q] \ne \text{None} \land \Delta_{\text{rel},L}[q] = (0, 0)\big\}$$
$$R_F(u) = \bigcup_{L \in \mathcal{L}_{\text{vis}}} R_{L,F}(u), \qquad D_F(u) = M^{\text{union}}_F(u) \setminus R_F(u), \qquad E_F(u) = \widetilde{M}^{\text{union}}_B(u) \setminus M^{\text{union}}_F(u)$$
- **`pin_policy` [TIER 2]** (resolved via $J_0 = \text{joint}(\sigma_u)$, mirrored across $W$ iff $s_{\text{canvas}} = -1$):
  - `whole_unit`: if `joint-gap` passes AND (`anchor_region == null` OR $R_F(u) \cap R_{\text{anchor}} \ne \emptyset$), $P_{\text{pin},F}(u) = R_F(u)$; else $\emptyset$.
  - `tip_contact`: $P_{\text{pin},F}(u) = \bigcup \{C \in \operatorname{components}(R_F(u), c_u) \mid C \cap R_{\text{anchor}} \ne \emptyset\}$.
  - Unexcused stationary remnants: $R^*_F(u) = R_F(u) \setminus P_{\text{pin},F}(u)$ and per-layer $R^*_{L,F}(u) = R_{L,F}(u) \setminus P_{\text{pin},F}(u)$.
- **Structural Invariant 1 (`socket_moved == True`, outside active `separations`) [TIER 1 PARTITION / TIER 2]**: Whenever $|R^*_F(u)| \ge 1$: if $|R^*_F(u)| = |M^{\text{union}}_F(u)| \implies$ `WARN [left-behind]`; else ($1 \le |R^*_F(u)| < |M^{\text{union}}_F(u)|$) $\implies$ `WARN [partial-left-behind]`.
- **Structural Invariant 2 (`socket_moved == False`, $|D_F| \ge 1, |R^*_F| \ge 1, |E_F| \ge 1$) [TIER 2]**: Every component $C \subseteq R^*_F(u)$ MUST directly contact **both** $\widetilde{K}^{\text{eff}}_F(J)$ and $D_F(u)$, else `WARN [partial-left-behind]`.
- **Stationary-socket connected distal stubs (`2A`/`2E-2`)**: Intentionally excluded from default structural invariants; tracked via `part-area-drift`, crops/diff sheets, and `anatomy_calibration/` research.

### 5.4 Strictly Visible Same-Layer & Cross-Layer Contacts (`F2`, `F4`), Separations & Level 1 Checks
- **Unified Strictly Visible Contact Model (M1 & M2) [TIER 2]**: For every visible layer $L_u \in \mathcal{L}_{\text{vis}}$, every part $u$, each connected component $C_i \subseteq M_{L_u,F}(u)$ (`parts[u].connectivity`), and every non-allowed part $v \notin \{u, p\} \cup \text{children}(u) \cup \text{expand}(\text{allowed\_contacts}(u))$ on visible layer $L_v \in \mathcal{L}_{\text{vis}}$:
  - Compute strictly visible adjacency $X^{\text{adj}}(C_i, L_v, v)$ and unshielded visible stacked overlap $X^{\text{stack}}(C_i, L_v, v)$ (Section 1.2), subtracting active $(\sigma^{(F)})^{-1}$-resolved `overlaps[]` $R_{\text{eff}}(u, v)$ symmetrically for both `(occluder_F, behind_F)`. Let $X^{\text{vis}} = X^{\text{adj}} \cup X^{\text{stack}}$.
  - Skip if $C_i^{\text{vis}} = \emptyset$ OR active `complete_occlusion: true` on $u$ OR $X^{\text{vis}} = \emptyset$.
  - **Same layer ($L_u = L_v$, including all of M1 Flat Mode)**: Never excused as depth crossing; emit `WARN [wrong-parent]` (iff `is_attachment_unit: true`) and/or `WARN [forbidden-contact]` (iff $v \in \text{expand}(\text{forbidden\_contacts}(u))$) on every frame (including Frame 0 in `anatomy check`).
  - **Cross layer ($L_u \ne L_v$)**: Clean depth crossing ($z_{L_u} > z_{L_v}$ pass-over or $z_{L_u} < z_{L_v}$ pass-behind) iff $C_i \cap R^*_{L_u,F}(u) = \emptyset$ (vacuously $\emptyset$ when `is_attachment_unit: false`) AND ($C_i$ contacts parent $p$ on $M^{\text{union}}_F(p)$ via $J_0$-adjacency or cross-layer overlap OR `parent == null` OR active `separations` covers $u$); otherwise emit `WARN [wrong-parent]` (iff `is_attachment_unit: true`) and/or `WARN [forbidden-contact]` (iff $v \in \text{expand}(\text{forbidden\_contacts}(u))$) attributed strictly to $(L_u, C_i)$, $X^{\text{adj}}$, $X^{\text{stack}}$, and $C_i \cap R^*_{L_u,F}(u)$.
- **Separations [TIER 1 / TIER 2]**: $d_{\text{cell}}$ on $M^{\text{union}}_F$ with empty-mask guard (`complete_occlusion: true` -> pass; else `WARN [missing-separated-part]`); exempts `joint-gap` and `left-behind`, never suppressing Structural Invariant 2 when `min_gap_px == 0`; post-flip runtime check enforces `conflicting-overlap-and-separation` against $(\sigma^{(F)})^{-1}$-resolved `overlaps`.
- **`part-area-drift` [TIER 3]** (`default_area_tolerance = 0.25`, resolved via `parts[σ_u].area_tolerance` on $M^{\text{union}}_F$) & 4x–8x failure crops to `<out>/anatomy/<frame_id>_<code>.png` **[TIER 1]**.

---

## 6. Complete Formal Artifact Schemas (`C1`, `F3`, `F5`)

### 6.1 Independent Trusted Workspace Root & Unified Containment for `spec.json` and Direct CLI Strict Artifacts (`C1`, `F3`)
1. **Canonical serialization**: Text grids emit UTF-8 LF (`\n`), accept CRLF/LF on read, and normalize `\r\n`/`\r` -> `\n` before SHA-256 hashing. JSON hashes via `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")`.
2. **Independent `trusted_workspace_root` (established BEFORE reading ANY file — applies to ALL CLI commands & Python loaders)**:
   - Priority 1: Explicit `--workspace-root <dir>` / `workspace_root` API arg (`Path(workspace_root).resolve(strict=True)` directory).
   - Priority 2: Walk upward from lexical `Path(os.path.abspath(entry_path)).parent` (BEFORE symlink resolution of `entry_path`!) to the nearest ancestor containing `.git` or `pyproject.toml`, then resolve.
   - Priority 3 *(isolated non-repo test environments)*: `Path.cwd().resolve(strict=True)` if containing `lexical_entry.parent`; else `lexical_entry.parent.resolve(strict=True)` for strict artifacts (or at most 2 lexical parents above `lexical_entry.parent` for `spec.json`).
3. **6-Stage Path Syntax & Containment (`C1` for `spec.json` + `F3` for Direct CLI Strict Artifacts)**:
   - **Stage 1 (Lexical syntax -> `invalid-relative-path`)**: Reject empty, NUL, `\`, leading `/`, `:`, `//`, `.`, embedded `..`; `spec.json` path fields (`master`, `anatomy`, `layers`, `frames[].{grid,patch,parts}`) allow `<= 2` leading `..` relative to `spec_path.parent`; strict artifacts (`anatomy.json`, `layers.json`, `manifest.json`, `anatomy.lock.json`, `freeze_manifest.json`, `anatomy_params_frozen.json`) allow **zero `..`**.
   - **Stage 2 (Pre-parse entry-file & parent-directory containment -> `path-escapes-trusted-root`)**: For BOTH `spec.json` AND every direct CLI strict artifact (`anatomy.json`, `layers.json`, `anatomy.lock.json`, `manifest.json`, `freeze_manifest.json`), BEFORE opening or parsing the file: walk intermediate directories from `trusted_workspace_root` to `lexical_entry.parent` (rejecting escaping directory symlinks), resolve `resolved_entry_dir = lexical_entry.parent.resolve(strict=True)` inside `trusted_workspace_root`, and resolve `resolved_entry = lexical_entry.resolve(strict=True)` (regular file) enforcing **BOTH `resolved_entry.is_relative_to(trusted_workspace_root)` AND `resolved_entry.is_relative_to(resolved_entry_dir)`**.
   - **Stage 3 (Lexical `sprite_root` — `spec.json`)**: `lexical_master = normpath(resolved_entry_dir / spec.master)` and `lexical_sprite_root = lexical_master.parent` must stay lexically inside `trusted_workspace_root`. *(For direct strict artifacts, `resolved_artifact_root = resolved_entry_dir`.)*
   - **Stage 4 (Resolved `sprite_root` — `spec.json`)**: `resolved_sprite_root = lexical_sprite_root.resolve(strict=True)` must be an existing directory inside `trusted_workspace_root` (walking intermediate parents to reject directory symlink escapes).
   - **Stage 5 (Resolved `master` — `spec.json`)**: `resolved_master = lexical_master.resolve(strict=True)` must be a regular file inside BOTH `resolved_sprite_root` AND `trusted_workspace_root`.
   - **Stage 6 (All other referenced files — `spec.json` & all strict artifacts)**: Every referenced path resolves through intermediate directory checks to a regular file inside BOTH `resolved_sprite_root` (or `resolved_artifact_root` for strict artifacts) AND `trusted_workspace_root` (`path-escapes-trusted-root`, `missing-referenced-file`). Recursive strict-artifact loads (`layers.json` -> `anatomy.json`) preserve the same `trusted_workspace_root` and `resolved_artifact_root`. All referenced pixel/mask grids must match `master.pgrid`'s `(W, H)` (`grid-dimension-mismatch`).
4. **Closed vs Open Unknown-Field Policy & Strict JSON Types**: Closed schemas (`anatomy.json`, `layers.json`, `manifest.json`, `anatomy.lock.json`, `freeze_manifest.json`, `anatomy_params_frozen.json`) reject unknown keys (`unknown-schema-field`) and `"approved"`/`"approval*"` (`ai-approval-field-forbidden`). `spec.json` keeps open top-level legacy compatibility (`invalid-spec-field` on known M1/M2 keys). All numeric fields reject `isinstance(v, bool)` (`invalid-field-type`). Frame-0 boxes fit `[0..W, 0..H]` (`rect-out-of-bounds`). `coordinate_space` enums (`invalid-coordinate-space`): `"world_master"`, `"behind_master"`, `"occluder_master"`, `"part_master"`.

### 6.2 `anatomy.json` (`pixelsmith-anatomy/1`, Closed Schema)
Required: `schema`, `master`, `parts_grid`, `handedness`, `parts` (`1..62` entries, `legend-capacity-exceeded`), `joints`. Optional: `groups` (`{}`), `overlaps` (`[]`), `separations` (`[]`), `occlusions` (`[]`), `cavities` (`[]`).
- **Part fields**: `parent` (req; `"group"` forbidden), `mirror_of` (`null`), `is_attachment_unit` (`false`), `topology` (req), `connectivity` (req, `4|8`), `area_tolerance` (`0.25`, `float>=0|null`), `forbidden_contacts` (`[]`, no self/parent), **`allowed_contacts`** (`[]`, no self, disjoint from `forbidden_contacts` -> `conflicting-allowed-and-forbidden-contact`, Group-A mirror-symmetric). All cross-references validated against declared parts/groups (`unknown-reference-id`).
- **Joint & array rules**: Unique `id` (`duplicate-rule-id`), no self-ref (`invalid-self-reference`), non-empty `frames` (`empty-frame-list`), `"all"` forbidden on `occlusions`/`cavities`.

### 6.3 `layers.json` (`pixelsmith-layers/1`, Closed Schema)
Required: `schema`, `anatomy`, `flip_x_policy` (`"forbidden"|"in_place_same_layer"`), `segments_grid` (non-null if any $K(u) > 1$), `layers[]` (unique `id`, unique `z`, `visible`, `opacity: 255`), `segments` (`1..62` entries, `<= 1` per `(part, layer)`, `mirror_segment`, optional `flip_reserve: bool` default `false` subject to Frame-0 4-part `invalid-flip-reserve` check). Optional: `underpaint_contracts[]` (unique `(layer, segment)`, segment on layer, `visible: true` higher-`z` `allowed_occluders`, `"required_coverage"` forbidden). All part/layer/segment cross-references validated (`unknown-reference-id`).

### 6.4 `spec.json`, `manifest.json` (`M3-A`), `anatomy.lock.json`, Text Grids & Frozen Corpus
- **`spec.json` extensions**: Optional `anatomy`, `layers` (requires `anatomy`), `frames[i].parts`, `checks.min_socket_retain` (`(0.0, 1.0]`, forbidden in `anatomy_held_out/`).
- **`manifest.json` (`pixelsmith-layer-manifest/1`, Closed — M3-A)**: `schema`, `app`, `version`, `name`, `size`, `ppu`, `loop`, `pivot` (`"bottom"|"center"`), optional `pivot_norm_unity` (`[0.5,0.0]|[0.5,0.5]`), `direction` (`"forward"|"pingpong"`), `palette`, ascending `layers[]`, `frames[]` (`flattened_png`, `layer_pngs` all `0` `..` within build dir).
- **`anatomy.lock.json` (`pixelsmith-rig-lock/1`, Closed — Policy B)**: `schema`, `mode` (`"m1"|"m2"`), `canonicalization: {"text":"utf8-lf","json":"utf8-sorted-keys-compact"}`, `files` (exact required file set, `0` `..`).
- **Text grids (`.parts`, `.segments`, `.mask`)**: Verbatim post-`---` rows stripping only a single optional EOF `\n`; `.mask` allows ONLY `'.'` and `'1'` (`invalid-mask-character`); `MAX_PARTS = MAX_SEGMENTS = 62`.
- **`anatomy_params_frozen.json` (`pixelsmith-anatomy-params/1`, Closed)**: All **10** Tier-3 constants (`min_socket_retain`, `hole_fwd_cov`, `hole_recip_cov`, `hole_thin_shift_overlap`, `hole_resize_min`, `hole_resize_max`, `hole_resize_abs_pad`, `hole_max_centroid_shift` in `(0, 2)`, `hole_merge_absorb`, `default_area_tolerance`) + `calibration_log_sha256`.
- **`anatomy_held_out/freeze_manifest.json` (`pixelsmith-corpus-freeze/1`, Closed)**: Must hash 100% of files inside `anatomy_held_out/` (including `expected.json`, rejecting any extra unhashed file; verified by standalone `M1a` preflight before `anatomy.py` exists).

---

## 7. Complete Canonical Error & Lint Code Registry (`109` Audited Codes)

| Code | Kind / Stage | Trigger Condition |
|---|---|---|
| `layers-requires-anatomy` / `invalid-spec-field` / `unknown-frame-in-anatomy-rule` | `SpecError` (`load_spec`) | `layers` without `anatomy`, invalid M1/M2 field in `spec.json`, or anatomy rule naming nonexistent frame ID |
| `lock-invalidated` | **`LockError` (`SpecError` subclass, exit `2`, non-ignorable under `--require-lock`)** | Missing `anatomy.lock.json`, M1 lock on M2 spec, extra/missing entries, or canonical SHA-256 mismatch |
| `unknown-schema-field` / `invalid-field-type` / `invalid-relative-path` / `path-escapes-trusted-root` / `missing-referenced-file` / `grid-dimension-mismatch` / `rect-out-of-bounds` / `legend-capacity-exceeded` | `AnatomyError` / `LayerError` / `SpecError` | Closed-schema unknown key, bad type (`bool`-as-`int`), bad syntax/embedded or excessive `..`, symlink or path escape outside trusted root (`C1`/`F3`), missing file, `(W, H)` mismatch, out-of-bounds rect, or `> 62` parts/segments |
| `ai-approval-field-forbidden` | `AnatomyError` / `LayerError` | `"approved"` or `"approval*"` key present at any depth |
| `unknown-reference-id` | `AnatomyError` (`load_anatomy`) / `LayerError` (`load_layers`) | Unknown part or `group:<gid>` cross-reference in `anatomy.json`, or unknown part/layer/segment cross-reference in `layers.json` (`F5`) |
| `invalid-handedness` / `asymmetric-mirror-of` / `asymmetric-mirror-hierarchy` / `asymmetric-mirror-contract` / `invalid-coordinate-space` / `conflicting-allowed-and-forbidden-contact` | `AnatomyError` (load) | Bad `handedness`, non-symmetric `mirror_of`, broken Group-A mirror symmetry, bad `coordinate_space` enum, or part listed in both `allowed_contacts` and `forbidden_contacts` |
| `duplicate-relationship-field` / `part-in-multiple-groups` / `root-part-cannot-have-parent-joint` / `duplicate-child-joint` / `missing-joint-or-separation` / `empty-joint-anchor` / `duplicate-rule-id` / `invalid-self-reference` / `empty-frame-list` | `AnatomyError` / `LayerError` (load) | Duplicate `"group"`/`"parent"`, multi-group part, bad joint hierarchy, empty Frame-0 `anchor_box`, duplicate rule `id`/contract pair, self-reference, or empty `frames: []` |
| `invalid-pin-policy` / `pin-policy-requires-attachment-unit` / `invalid-separation-bounds` / `duplicate-separation-rule` / `conflicting-overlap-and-separation` / `invalid-occlusion-or-cavity-frames` | `AnatomyError` (load / runtime) | Invalid `pin_policy`, `pin_policy` on non-attachment, bad separation bounds, duplicate separation, overlap-vs-separation conflict (load + post-flip runtime), or `"all"`/`[]` on `occlusions`/`cavities` |
| `unknown-part-in-parts-grid` / `frame0-ownership-mismatch` | `AnatomyError` (`anatomy check`) | Unknown part in `.parts`, `(master >= 0) != (parts >= 0)`, or `UNKNOWN` at Frame 0 |
| `invalid-patch-syntax` / `layer-directive-in-flat-mode` / `move-segment-in-flat-mode` / `restore-in-multilayer-forbidden` / `unknown-part-in-patch` / `unknown-layer-in-patch` / `unknown-segment-in-patch` / `unknown-restore-source` | `PatchError` | Malformed flags, M2 ops in M1, `restore` in M2, or unknown part/layer/segment/source-frame ID |
| `unscoped-coord-op-in-multilayer` / `part-not-on-layer` / `inactive-flip-reserve-segment` / `ownership-reassignment-conflict` | `PatchError` | M2 coord op without `layer <L>`, part absent on `<L>`, writing inactive flip-reserve without `--allow-reserve`, or cross-part write without `own --reown` |
| `copy-collision` / `move-collision` / `move-part-collision` / `move-segment-collision` / `duplicate-attachment-copy` / `ambiguous-multipart-copy` / `restore-empty-target` / `restore-source-not-owner` / `restore-stale` / `flip-x-forbidden-by-layers` | `PatchError` | Unflagged cross-part overwrite, duplicate/ambiguous `copy`, empty `V_U` / out-of-order LIFO target (`F1`), bad restore owner, stale `rigid`/buried entry/`color_rev` (`C2`/`F1`), or `flip x` under `flip_x_policy: "forbidden"` |
| `invalid-flip-x-policy` / `invalid-flip-reserve` / `duplicate-layer-z` / `unsupported-layer-opacity` / `unmapped-part-in-layers` / `missing-segments-grid-for-split-part` / `segment-multi-layer` / `duplicate-part-segment-on-layer` / `unknown-segment-in-segments-grid` / `segment-part-mismatch` | `LayerError` (M2 load/check) | Bad `flip_x_policy`, failed Frame-0 4-part `flip_reserve` check, duplicate `z`, `opacity != 255`, unmapped part, split part missing `segments_grid`, duplicate `(part, layer)` segment, unknown `.segments` ID, or $\pi(S_L) \ne P_L$ |
| `cross-layer-mirror-segment-forbidden` / `missing-same-layer-mirror-segment` / `invalid-mirror-segment-for-unmirrored-part` / `underpaint-contract-layer-mismatch` / `invisible-underpaint-occluder` | `LayerError` (M2 load/check) | Cross-layer/asymmetric `mirror_segment`, missing same-layer reserve, `mirror_segment` on `mirror_of: null` part, contract segment on wrong layer, or occluder on `visible: false` layer |
| `rect-coverage-not-ground-truth` / `missing-expected-coverage-mask` / `invalid-mask-character` / `empty-expected-coverage-mask` / `overlapping-expected-coverage-masks` / `missing-underpaint-segments-for-multi-contract` / `expected-coverage-outside-occluder` / `underpaint-outside-occluder` / `underpaint-overwrites-visible` / `invalid-underpaint-occluder` / `underpaint-incomplete` / `underpaint-exceeds-expected-coverage` / `composite-mismatch-f0` | `LayerError` (M2 check) | Legacy `required_coverage`, bad/empty/overlapping `.mask`, missing `underpaint_segments`, occluder bounds, $M_{\text{up}, c} \ne E_{\text{cov}, c}$, or `composite(visible, f0) != master` |
| `segment-seam-gap` | `LayerError` / `WARN` (M2) | Frame-0 simultaneously occupied split-part segments separate across frames |
| `missing-frame-parts` / `unowned-pixels` / `unowned-segments` / `missing-attachment-unit` / `missing-separated-part` | `WARN` (frame lint) | Full-grid frame lacks `.parts`, `UNKNOWN` pixels/segments, or vanished attachment/separated part without `complete_occlusion: true` |
| `part-area-drift` / `new-part-hole` / `joint-gap` / `wrong-contact-zone` / `separation-gap-too-small` / `separation-distance-exceeded` / `wrong-parent` / `forbidden-contact` | `WARN` (frame lint / Frame-0 `anatomy check`) | Area drift (`Tier 3`), hole failure (`C3`), joint contact gap, separation bounds, or strictly visible component-scoped unauthorized (`is_attachment_unit: true`) / forbidden contact (`F2`/`F4`) |
| `left-behind` / `partial-left-behind` / `topology-change` / `invalid-occlusion` / `unrestored-vacated` / `restore-ambiguous` / `split-part-move` / `hidden-layer-body-mismatch` | `WARN` (frame lint / `--hide-layer`) | Unpinned stationary remnants, topology breach, empty occlusion, vacated ledger / stale LIFO warnings (`F1`), partial raw `move` on attachment unit, or `--hide-layer` isolated-replay diff |

---

## 8. Tree Enemy Canonical Example (Pixel-Verified Frame-0 Contact Audit, `F2`)

### 8.1 Pixel-Verified Frame-0 Contact Audit (`examples/tree_enemy/master.pgrid`, `128x128`, `6,655` px)
- **Localized claw-vs-body/root overlaps (`overlaps[]`, never blanket-whitelisted)**: `ov_right_claw_inner_trunk` `[45,93,6,4]` (`18px`), `ov_right_claw_mid_root` `[36,100,7,7]` (`32px`), `ov_right_claw_outer_root` `[30,103,5,4]` (`12px`). All 6 claws retain `"forbidden_contacts": ["trunk", "group:roots"]`.
- **Verified minimal sibling `allowed_contacts` (100% Group-A mirror-symmetric, zero blanket whitelisting)**:
  - Roots: `root_right` touches `root_center` (`x=44..48, y=106..114`) & `root_back` (`x=34..37, y=110..112`); `root_left` touches `root_center` (`x=64..74, y=106..111`) & `root_back` (`x=87..91, y=110..113`); `root_center` flanks `root_right`, `root_left`, and `root_back`.
  - Claws: `right_claw_outer` 4-connects to `right_claw_middle` at webbed base (`y=91..95, x=33..35`); `left_claw_outer` 4-connects to `left_claw_middle` (`y=95, x=104..105`); both `*_claw_inner` parts are separated from `*_claw_middle` by palm + `4px` gap (`y=93`/`y=95`) and keep `allowed_contacts: []`.
- **Verified anchors**: `j_root_right` `[22,110,14,6]` (`26px`), `j_root_center` `[36,114,30,8]` (`97px`), `j_root_left` `[73,110,32,10]` (`120px`; `0px` overlap, `0px` in `x=66..72` gap), `j_right_shoulder` `[42,62,10,14]` (`109px`), `j_left_shoulder` `[76,72,10,14]` (`118px`), `j_right_wrist` `[32,81,14,6]` (`62px`), `j_left_wrist` `[90,84,14,6]` (`75px`).
- **`examples/tree_enemy/master_x4.png`**: Explicitly kept **untracked**.

### 8.2 Updated Canonical `anatomy.json` (`pixelsmith-anatomy/1`, Frame-0 Clean under `F2`)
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
    "root_right":        {"parent": "trunk",         "mirror_of": "root_left",  "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.25, "allowed_contacts": ["root_center", "root_back"]},
    "root_center":       {"parent": "trunk",         "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.25, "allowed_contacts": ["root_right", "root_left", "root_back"]},
    "root_left":         {"parent": "trunk",         "mirror_of": "root_right", "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.25, "allowed_contacts": ["root_center", "root_back"]},
    "right_forearm":     {"parent": "trunk",         "mirror_of": "left_forearm",      "topology": "single", "connectivity": 4, "area_tolerance": 0.25},
    "right_hand":        {"parent": "right_forearm", "mirror_of": "left_hand",         "topology": "single", "connectivity": 4, "area_tolerance": 0.25},
    "right_claw_outer":  {"parent": "right_hand",    "mirror_of": "left_claw_outer",   "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "allowed_contacts": ["right_claw_middle"], "forbidden_contacts": ["trunk", "group:roots"]},
    "right_claw_middle": {"parent": "right_hand",    "mirror_of": "left_claw_middle",  "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "allowed_contacts": ["right_claw_outer"],  "forbidden_contacts": ["trunk", "group:roots"]},
    "right_claw_inner":  {"parent": "right_hand",    "mirror_of": "left_claw_inner",   "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "forbidden_contacts": ["trunk", "group:roots"]},
    "left_forearm":      {"parent": "trunk",         "mirror_of": "right_forearm",     "topology": "single", "connectivity": 4, "area_tolerance": 0.25},
    "left_hand":         {"parent": "left_forearm",  "mirror_of": "right_hand",        "topology": "single", "connectivity": 4, "area_tolerance": 0.25},
    "left_claw_inner":   {"parent": "left_hand",     "mirror_of": "right_claw_inner",  "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "forbidden_contacts": ["trunk", "group:roots"]},
    "left_claw_middle":  {"parent": "left_hand",     "mirror_of": "right_claw_middle", "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "allowed_contacts": ["left_claw_outer"],   "forbidden_contacts": ["trunk", "group:roots"]},
    "left_claw_outer":   {"parent": "left_hand",     "mirror_of": "right_claw_outer",  "is_attachment_unit": true, "topology": "single", "connectivity": 8, "area_tolerance": 0.20, "allowed_contacts": ["left_claw_middle"],  "forbidden_contacts": ["trunk", "group:roots"]}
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
- **Canonical `layers.json`**: Inherited verbatim from [PLAN-anatomy-attachments-R5.2.md Section 8](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.2.md#L392-L454) (`28` segments, `flip_x_policy: "in_place_same_layer"`, `10` `"flip_reserve": true` entries passing all 4 Frame-0 checks, multi-contract `underpaint/body.segments`).

---

## 9. Milestones, Rollout Plan & Verification Gate (M3 Restricted to M3-A)

> **Planning Baseline (Pending Human Sign-Off — NOT `HUMAN APPROVED`)**: Three architecture milestones (`M1`, `M2`, `M3` = M3-A only; M3-B `.aseprite` deferred to a separate future plan) delivered as **five sequential commits directly on `main`** (`M1a`, `M1b`, `M1c`, `M2`, `M3`; zero branches, worktrees, or pushes; logged override of [3-implement.md](file:///d:/pixelsmith/prompts/3-implement.md#L14)).

- **CLI Surface**:
  - **M1**: `pixelsmith anatomy check|preview|lock [--workspace-root <dir>]`, `pixelsmith anim lint|build --require-lock [--workspace-root <dir>]` (non-ignorable `LockError`).
  - **M2**: `pixelsmith layers propose|check|preview [--workspace-root <dir>]`, `pixelsmith anim lint|build [--hide-layer <id>]...`.
  - **M3 (M3-A Only)**: Automatic `layers/<layer_id>/frame_NNN.png` + AnimSpec-aligned `manifest.json` (`pixelsmith-layer-manifest/1`) on Multi-Layer `anim build` with `0px` RGBA composite equivalence. *(No `--aseprite-experimental`, no `src/pixelsmith/aseprite.py`, no `tests/aseprite_verify.py`, no `import_aseprite.lua` in this plan.)*
- **Five Sequential Direct-`main` Commits (Each Rollbackable via `git revert`)**:
  1. **`M1a` (Freeze Corpus & Validator-Independent Preflight Gates, `F5`)**: Track `examples/tree_enemy/{brief.json,master.pgrid,anims/idle/spec.json,anims/idle/*.patch}` (excluding `**/out/` and keeping `master_x4.png` untracked), create `evals/corpus/anatomy_calibration/`, author blind `evals/corpus/anatomy_held_out/` + 100%-coverage `freeze_manifest.json` + `baseline_anatomy_v0_2_0.json` in a separate zero-context session, and `[MODIFY] tests/test_evals.py` to enforce the standalone pre-freeze preflight (JSON/closed keys/F3 lexical paths/grid-dimension & `.parts` parity/canonical SHA-256 — zero `anatomy.py` dependency).
  2. **`M1b` (M1 Engine, Validators & Frozen Params Gate)**: Implement `src/pixelsmith/anatomy.py`, `[MODIFY] src/pixelsmith/{patch,anim,animlint,cli}.py`, `tests/test_anatomy_m1.py`, `tests/fixtures/syn_3claw/*`; calibrate Tier-3 constants strictly on `anatomy_calibration/`; commit `evals/corpus/anatomy_params_frozen.json` (all 10 constants) + `tests/test_evals.py` runtime-parity & zero-held-out-override gates.
  3. **`M1c` (One-Shot `M1.4` Evaluation & Human Review)**: Run single untuned evaluation on `anatomy_held_out/` (non-Goodhart fallback: structural diagnosis + `anatomy_held_out_v2`, never tuning on `anatomy_held_out/`), commit eval report + `examples/tree_enemy/{anatomy.json,master.parts,anatomy.lock.json,anims/claw_reach/*}`, pause for human review of `claw_reach.gif`.
  4. **`M2` (Render Layers & Underpainting)**: Implement `src/pixelsmith/layers.py`, `[MODIFY] src/pixelsmith/{anatomy,patch,anim,cli}.py`, `tests/test_layers_m2.py`, `examples/tree_enemy/{layers.json,master.segments,underpaint/*,anims/claw_reach_layered/*}`; enforce M1-in-M2 per-layer & union masks, strictly visible contact footprints (`F2`), `flip_reserve` 4-part check, 5-panel `layers preview`, and all-frame `--hide-layer` replay; pause for human 5-panel + GIF review.
  5. **`M3` (M3-A Layered PNG Export, `manifest.json` & Clean-Archive Gate)**: Implement `src/pixelsmith/export_layers.py`, `[MODIFY] src/pixelsmith/{anim,cli}.py`, `tests/test_export_m3.py`, `[MODIFY] {README.md,CHANGELOG.md,skills/pixelsmith/SKILL.md}`, `[NEW] skills/pixelsmith/references/anatomy-and-layers.md`; assert `0px` RGBA composite equivalence vs `frames/NAME_kk.png`, `SKILL.md <= 110` lines (`tests/test_prompts.py`), and clean `git archive HEAD` fresh-venv `pytest -q`.
- **Paired Regression Matrix (`88` Paired Cases)**: All `81` R5.3 cases + `7` dedicated R5.4 suites (`R5_4.F1A`, `R5_4.F1B`, `R5_4.F1C`, `R5_4.F2`, `R5_4.F3`, `R5_4.F4`, `R5_4.F5`).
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
| **Tier 1 — Deterministic Algorithmic Behavior** | (1) 6-stage independent `trusted_workspace_root` & pre-parse symlink containment for BOTH `spec.json` and direct CLI strict artifacts (`C1`/`F3`); (2) Inherited LIFO `history_under`, canonical `color_rev[u_0][y_0,x_0]`, and restored `origin_coord = T_{u_B}^{(B)}(q_0)` across all 8 $(s_S, s_B, s_F)$ parities (`C2`/`F1`); (3) Affine group $(T_u, \sigma_u)$, immutable `origin_L` tuples under `flip x`, and base alignment $\Phi_{B \to F}$ (`F4`/`F5`); (4) Universal centroid non-teleport theorem rejecting rigid integer translations $\|\Delta\|_\infty \ge 2$ across BOTH Branch A & Branch B (when `hole_max_centroid_shift < 2.0`), plus Branch B $d_H^\infty = 1$ & Jordan dual `(8,4)/(4,8)` floodfill; (5) Exhaustive Hard Invariant 1 partition, non-ignorable `LockError`, and `M1a` validator-independent pre-freeze preflight (`F5`); (6) Exact in-place M2 `flip x` & `shift` composite equivalence, Frame-0 `flip_reserve` 4-part check, `'1'`/`.`, verbatim `.mask`, LF/canonical-JSON SHA-256 parity, `0px` M3-A RGBA composite diff, and all-frame isolated-replay check. |
| **Tier 2 — Conditional Structural Invariants** *(assuming accurately authored anatomy/layers/masks; finite fixtures never prove zero global FPs)* | Frame-0 ownership, `anatomy check` Frame-0 contact matrix, & $\pi(S_L) \equiv P_L$; Group-A mirror symmetry & canonical $(\sigma^{(F)})^{-1}$ resolution (`F4`); per-layer `ValidInteriorSupport_{L,k}` for `new-part-hole` (`C3`/`F4`); strictly visible component-scoped `X^adj` & unshielded `X^stack` contacts (`F2`/`F4`); layer-subscripted `B1`/`B3` (`F4`), `joint-gap`, `separations`, `left-behind`, `partial-left-behind` (Invariants 1 & 2, noting full-row knuckle shift `CE-10b`), `VacatedLedger`, and Frame-0 $M_{\text{up}, c} \equiv E_{\text{cov}, c}$. |
| **Tier 3 — Empirically Tested Heuristics** *(all 10 constants frozen in `anatomy_params_frozen.json` from `anatomy_calibration/` before one-shot `M1c`)* | `min_socket_retain` (`0.50`), `hole_fwd_cov` (`0.50`), `hole_recip_cov` (`0.50`), `hole_thin_shift_overlap` (`0.50`), `hole_resize_min` (`0.25`), `hole_resize_max` (`2.0`), `hole_resize_abs_pad` (`2`), `hole_max_centroid_shift` (`1.75` in `(0, 2)`), `hole_merge_absorb` (`0.50`), `default_area_tolerance` (`0.25`). |
| **Tier 4 — Human Visual Judgment & Unverifiable Host Items** | Live GIF motion appeal; hidden silhouette artistic truth & moving-occluder cutouts (5-panel `layers preview` Panels 2 & 4); unkeyed Policy B lock limits (static drift only, not human identity); Unity C# compilation & macOS/Linux execution. *(M3-B `.aseprite` deferred to a separate plan.)* |

- **Remaining Uncertainties**: (1) Stationary-socket connected distal stubs (`2A`/`2E-2`) within `area_tolerance`; (2) Lateral full-redraw parent shifts along wide flat edges (`CE-10a`) & full-row knuckle shifts (`CE-10b`); (3) Non-rigid `1px`-shifted asymmetric hole merges & `> 1.75px` single-frame hole expansions; (4) `T_u` approximation drift after severe non-rigid bends (`rigid == False`); (5) Operational discipline keeping `anatomy_held_out/` unread prior to `M1c`; (6) Mocked symlink tests required alongside OS symlink tests on unprivileged Windows hosts.

---

## 11. Revision 5.3 -> Revision 5.4 Change Map

| Revision 5.3 ([PLAN-anatomy-attachments-R5.3.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.3.md)) | Revision 5.4 ([PLAN-anatomy-attachments-R5.4.md](file:///d:/pixelsmith/docs/plans/PLAN-anatomy-attachments-R5.4.md)) | Exact Refinement Applied |
|---|---|---|
| Sec 4.1–4.3 (scalar `history_under`, no inheritance, `restore` set `origin_coord = None`) | Sec 1.1 (`F1`), Sec 4.1–4.3 | Inherited LIFO `history_under` & unresolved `VacatedLedger` from `fs.base`; defined LIFO push/pop, stale buried detection, `expose` clearing; restored `origin_coord = T_{u_B}^{(B)}(q_0)` across all 8 $(s_S, s_B, s_F)$ parities + `F1-A`/`F1-B`/`F1-C` tests. |
| Sec 1.4, 4.4, 5.4 (`X(C_i, v)` used `M^union_F(v)` & `C_i`; Tree Enemy `anatomy.json` lacked sibling root/claw `allowed_contacts`; `anatomy check` Frame-0 checks implicit) | Sec 1.2 (`F2`), Sec 4.4, Sec 5.4, Sec 8.1–8.2 | Replaced hidden/underpaint contact candidates with strictly visible `X^adj` & unshielded `X^stack` via `(Top_F, NextBelow_F)`; applied `wrong-parent` consistently to `is_attachment_unit: true`; defined `anatomy check` Frame-0 checks; published audited Tree Enemy `anatomy.json` with verified minimal `allowed_contacts`. |
| Sec 1.1, 6.1 (pre-parse workspace containment detailed only for `spec.json`) | Sec 1.3 (`F3`), Sec 6.1 | Extended independent `trusted_workspace_root` & pre-parse entry-file/directory/referenced-file symlink containment to ALL direct CLI strict-artifact entry points (`anatomy.json`, `layers.json`, `anatomy.lock.json`, `manifest.json`, `freeze_manifest.json`). |
| Sec 3.4, 4.4, 5.1–5.4 (mixed layer subscripts; informal post-flip `history_under`/`VacatedLedger` mapping) | Sec 1.4 (`F4`), Sec 3.4, Sec 4.4, Sec 5.1–5.4 | Applied canonical Frame-0 source IDs via $\sigma_u$ / $(\sigma^{(F)})^{-1}$ uniformly across `overlaps`, `occlusions`, `cavities`, `history_under`, `VacatedLedger`; wrote explicit per-layer subscripted M2 formulas for `C3`, `B1`, `B3`, and `C4`. |
| Sec 4.2, 7, 9 (`flip x` origin mutability ambiguous; `108` codes; `M1a` freeze gate lacked validator-free preflight) | Sec 1.5 (`F5`), Sec 3.4, Sec 4.2, Sec 7 (`109` codes), Sec 9 | Clarified `flip x` reverses `origin_L` arrays horizontally leaving stored `(ox, oy)` tuples immutable; added `unknown-reference-id` (`AnatomyError`/`LayerError`, registry `109` codes); specified validator-independent `M1a` pre-freeze JSON/grid/hash preflight. |
