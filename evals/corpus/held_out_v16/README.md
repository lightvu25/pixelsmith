# Synthetic v1.6.0 Held-Out Validation Corpus (`held_out_v16`)

**Label: synthetic / hand-crafted fixtures.** Six standalone, unseen validation fixtures (`3` clean + `3` targeted defects) frozen in their own dedicated commit prior to Tasks 8-11 to prevent tuning bias.

## Freeze Policy

- **Frozen before Tasks 8-11:** Never edit fixtures, patches, locks, or `expected.json` inside `evals/corpus/held_out_v16/` after the freeze commit.
- **Legacy corpora untouched:** Preserves `evals/corpus/held_out/` (`ho_01..12`) and `evals/corpus/held_out_v15/` (`hv15_01..08`) completely unchanged.
- **No generated build outputs:** Zero `out/` directories are committed inside this corpus; `deliver` gate checks run on temporary copies.

## Fixtures (`n = 6`)

| ID | Variant | Kind | Mode | Expected T1 | Expected T2 | Required Code(s) |
|---|---|---|---|---|---|---|
| `hv16_01_pure2d_slash_clean` | clean | `animation` | `pure_2d` | `PASS` | `PASS` | `[]` |
| `hv16_02_hybrid_locked_vfx_clean` | clean | `animation` | `hybrid_3d_2d` | `PASS` | `PASS` | `[]` |
| `hv16_03_suite_ground_parity_clean` | clean | `character_suite` | `pure_2d` | `PASS` | `PASS` | `[]` |
| `hv16_04_defect_ground_penetration` | defect | `animation` | `pure_2d` | `PASS` | `FAIL` | `ground-plane-penetration` |
| `hv16_05_defect_suite_ground_mismatch` | defect | `character_suite` | `pure_2d` | `PASS` | `FAIL` | `suite-ground-plane-mismatch` |
| `hv16_06_defect_body_lock_mutated` | defect | `animation` | `hybrid_3d_2d` | `FAIL` | `PASS` | `locked-body-layer-mutated` |
