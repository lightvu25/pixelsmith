# Synthetic Animation Regression & Calibration Corpus

**Label: synthetic / hand-crafted fixtures.** Every sprite master and patch in this folder was authored deterministically inside this repository to test specific mechanical animation properties. None of these files are outputs from live multi-agent LLM benchmark runs.

## Splits and anti-leakage rules

- `masters/`: 7 clean `.pgrid` sprite masters (`slime_16`, `knight_32`, `sym_16`, plus 4 held-out masters: `beetle_24`, `lantern_16`, `fencer_32`, `mage_32`).
- `calibration/` ($N = 10$): 5 clean and 5 defective specs (4 matched pairs + 2 standalone cases) used to verify motion channels and calibrate check thresholds.
- `held_out/` ($N = 12$): 6 clean and 6 defective specs (4 matched pairs + 4 standalone cases) on the 4 unseen masters, frozen **before** Tasks 3–5 were implemented. Check thresholds must not be edited after evaluating `held_out/`.
- `blind_extra/` ($N = 4$): 4 animations containing visual flaws that `animlint` does **not** have checks for (linear L-path limb trajectory without an arc, self-occluded limb jump across torso interior, stiff zero-overlap block bob, diagonal outline step shimmer), included in `evals/blind_pack.py` to test human-vs-linter disagreement honestly.
- `baseline_v0_2_0.json`: Measured output of the unchanged v0.2.0 `lint_animation` across `calibration/` (`6/10` exact matches) and `held_out/` (`4/12` exact matches: `3/6` clean false positives, `1/6` defect recall).
