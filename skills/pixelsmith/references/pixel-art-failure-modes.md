# Pixel-Art Failure Modes & Check-Linked Remediation

Use this catalog to diagnose and repair structural, visual, and motion defects without guesswork. Every failure mode links to its exact check code and Pixelsmith command.

## 1. Static & Reference-Clean Defects
- **`DEF-01` Cross-material color bleed** (`material-color-violation`): Noisy downscaling or quantization injects foliage/cool colors into warm bark/skin parts. Inspect via `pixelsmith ref analyze` and `pixelsmith qa`, then recolor inside a bounded repair scope.
- **`DEF-03` Accidental 1px specks vs intentional eye glints** (`part-local-orphan`): Never run blind `--despeckle` (which erases pupils). Declare purposeful 1px highlights in `visual_plan.pixel_grammar.intentional_1px` and remove only unexempted specks via targeted `set X,Y C` patches.
- **Low-confidence reference boundaries (`?` `PART_UNKNOWN`):** `pixelsmith ref convert` writes `?` in `master.parts` wherever pixel assignment confidence is `< 0.70`; resolve every `?` before running `pixelsmith anatomy check`.

## 2. Multi-Layer, Underpainting & Scope-Leak Defects
- **`DEF-02` Underpaint boundary orphan** (`underpaint-boundary-orphan`): Sliding a foreground limb exposes mismatched `underpaint/*.pgrid` color, isolating a 1px neighbor pixel on the lower layer. Diagnose exact root op with `pixelsmith trace SPEC --frame F --at X,Y`, fix `underpaint/*.pgrid`, and verify `0` new orphans.
- **Unrelated region mutation during repair** (`repair-scope-violation`, `downstream-base-regression`): Before patching a defect, capture `pixelsmith repair snapshot SPEC -o before.npz`, author `repair_scope.json`, edit only the target scope, and verify via `pixelsmith repair check SPEC --scope repair_scope.json --before before.npz`.

## 3. Motion, Grip & Choreography Defects
- **`DEF-04` Near-static / frozen-body action** (`pose-distinctness`, `body-participation`, `arc-continuity`): Validate action-specific `choreography.json` contracts with `pixelsmith choreo check SPEC --strict` and inspect 1x + zoomed key poses via `pixelsmith choreo silhouettes SPEC -o silhouettes.png`.
- **Weapon detachment / 1px corner grip** (`grip-contact-insufficient`): Declare `motion_contract.grip_contacts` (`min_contact_edges >= 3`) so hand-to-weapon contact stays solid across discrete pixel poses.
- **`DEF-05` Material/glow dropout & spec override masking** (`material-color-conservation`, `AUDIT: overridden checks`): Run `pixelsmith qa SPEC` to catch sudden color disappearance (e.g., glowing sword dropping to 0px) and surface relaxed `spec.checks` overrides.
- **Live playback review:** Generate an HTML Look-Round Review Pack with `pixelsmith choreo review-pack SPEC -o review_pack` and inspect 1x/3x/6x playback before final acceptance.
