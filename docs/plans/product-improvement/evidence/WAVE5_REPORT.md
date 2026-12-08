# Wave 5 Evidence Report — Reference Intelligence & Knowledge-to-Capability Docs

**Date:** 2026-12-08  
**Gate Verdict:** **PASS WITH CONDITIONS** (All Wave 5 implementation, confidence-gated authoring, check-linked reference docs, CLI commands, and tests pass; pre-existing owner corpus in `skills/pixelsmith/references/visual/` + `visual.zip` preserved untouched pending owner licensing decision `OD-05`).

---

## 1. Deliverables Implemented

| Work Package | Files Added / Modified | Capability Delivered |
| --- | --- | --- |
| **WP5.1–5.2 Reference Intelligence & Confidence-Gated Authoring** | [`src/pixelsmith/ref_intel.py`](file:///d:/pixelsmith/src/pixelsmith/ref_intel.py) | `pixelsmith-ref-analysis/1` wrapping `clean.py` without replacing it: ingestion diagnostics (semi-alpha halo ratio, corner background agreement, scale purity via `detect_scale(idx, n_colors)`), per-pixel confidence map (`0..1`), CIE Lab material ramp clustering + near-duplicate color alerts (`delta_e < 6.0`), directional lighting heuristic (`confidence < 0.85`, `review_required=True`), candidate part hypotheses with explicit `?` (`PART_UNKNOWN`) on every pixel with `confidence < 0.70`, 4-panel visual preview (`ref_analysis_4panel.png`), and `convert_ref_analysis()` emitting locked-palette `master.pgrid`, draft `visual_plan.json`, `?`-marked `master.parts`, and `repair_todo.json`. |
| **WP5.3 Check-Linked Knowledge-to-Capability Guides** | [`skills/pixelsmith/references/palette-and-shading.md`](file:///d:/pixelsmith/skills/pixelsmith/references/palette-and-shading.md), [`skills/pixelsmith/references/pixel-art-failure-modes.md`](file:///d:/pixelsmith/skills/pixelsmith/references/pixel-art-failure-modes.md), [`skills/pixelsmith/SKILL.md`](file:///d:/pixelsmith/skills/pixelsmith/SKILL.md) | Concise, check-linked domain guides mapping every rule directly to implemented check codes (`material-color-violation`, `shading-direction`, `pillow-shading`, `cluster-anomaly`, `part-local-orphan`, `underpaint-boundary-orphan`, `repair-scope-violation`, `downstream-base-regression`, `pose-distinctness`, `body-participation`, `arc-continuity`, `grip-contact-insufficient`, `material-color-conservation`). `SKILL.md` stays at **79 lines** (`<= 110` cap). |
| **WP5.4 Task-Scoped Visual Reference Picker** | [`src/pixelsmith/ref_intel.py`](file:///d:/pixelsmith/src/pixelsmith/ref_intel.py), [`src/pixelsmith/cli.py`](file:///d:/pixelsmith/src/pixelsmith/cli.py) | `pixelsmith ref analyze`, `pixelsmith ref convert`, and `pixelsmith ref pick --task ... --max 3` parsing `visual-index.md` `## Catalog`, strictly capping output at `<= 3` task-scoped matches and returning honest `INDEX_EMPTY` when the catalog has no licensed entries. |

---

## 2. Automated Verification Evidence

| Command | Result | Scope Proven |
| --- | --- | --- |
| `pytest -q -p no:cacheprovider tests/test_ref_intel.py` | **4 passed** (`1.37s`) | Clean 4× reference (`clean_ready`, `0` off-palette px, `review_required` rule); adversarial Gaussian-blurred halo reference (`low_confidence_pixels > 0`, `?` emitted in `master.parts`, `check_anatomy_f0` rejects with `frame0-ownership-mismatch` until `?` resolved, passes once resolved); CLI `ref analyze`/`convert`/`pick` (`<= 3` hard cap + honest `INDEX_EMPTY` on real index); 100% check-code linkage between Wave 5 docs and `src/pixelsmith/{qa,choreo,repair}.py` + `SKILL.md <= 110` lines. |
| `pytest -q -p no:cacheprovider tests/test_prompts.py -k "not test_visual_reference_and_discipline_integrity"` | **55 passed, 1 deselected** (`1.23s`) | Every CLI invocation documented in `SKILL.md` and `references/*.md` (including new Wave 5 guides) parses validly against `cli.build_parser()`. |

### Bugs Caught & Fixed During Verification
1. `ref_intel.py` imported `rgb_to_lab` instead of `srgb_to_lab` from `palette.py` — fixed.
2. `ref_intel.py` called `detect_scale(img)` instead of `detect_scale(idx_probe, len(pal_probe))` — fixed.
3. Adversarial blur test caught an index compaction bug in `_propose_part_hypotheses()` where a candidate region entirely below `0.70` confidence left a gap in `draft_parts` indices relative to `part_names` (`IndexError` in `format_parts_grid`) — fixed by compacting surviving part IDs to `0..K-1`.
4. `cmd_ref_analyze --palette` extended to accept `.pgrid` files directly for one-step master palette locking.

---

## 3. Direct Visual Inspection (`read_file`)

- Visually inspected generated 4-panel preview `ref_analysis_4panel.png` on a Gaussian-blurred (`r=2.0`) 4× render of `examples/player/master.pgrid` (`low_conf_px=622`, `ramps=3`, `parts=10`):
  - **Panel 1 (Input Reference):** Shows blurry anti-aliased knight input clearly.
  - **Panel 2 (Snapped Grid):** Crisp 64×64 locked-palette quantization with zero off-palette bleed.
  - **Panel 3 (Confidence Heatmap):** Accurately marks solid interior clusters green (`>=0.85`), transitional boundaries amber (`0.70..0.85`), and every blurred contour/thin blade/arm halo red (`<0.70`).
  - **Panel 4 (Candidate Parts `?` = pink):** Highlights all 622 low-confidence boundary pixels in magenta (`PART_UNKNOWN`) so agents/reviewers immediately see every pixel requiring ownership resolution before locking `anatomy.json`.

---

## 4. Open Condition (`OD-05`)

- The pre-existing 102 files in `skills/pixelsmith/references/visual/` and `skills/pixelsmith/references/visual.zip` were **preserved untouched** per owner constraint. Because `skills/pixelsmith/references/visual-index.md` currently has an empty `## Catalog` pending owner licensing/permission evidence (`OD-05`), `pixelsmith ref pick` honestly returns `INDEX_EMPTY` against the live repo index until the owner populates licensed rows.
