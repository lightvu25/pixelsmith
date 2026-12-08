# Palette, Material Ramps & Directional Shading

Every rule in this reference maps directly to a deterministic check in `pixelsmith qa` or field in `visual_plan.json`.

## 1. Material Ramp Isolation (`material-color-violation`)
- Declare each surface material (`bark`, `cloth`, `metal`, `foliage`, `emissive`) inside `visual_plan.materials` with explicit `palette_chars` and `assigned_parts`.
- Run `pixelsmith qa MASTER.pgrid --visual-plan visual_plan.json --anatomy anatomy.json` to catch cross-material quantization bleed (e.g., cool blue/teal foliage pixels contaminating warm bark parts) before locking or animating.
- Keep `emissive` / `vfx` glow pixels (`#73eff7`, `#ffcd75`) explicitly declared so lighting checks exempt self-lit surfaces and `material-color-conservation` catches glow drop-outs across animation frames.

## 2. Value Hierarchy & Directional Light (`shading-direction`, `pillow-shading`)
- Declare `visual_plan.palette_light.light_dir` (`top-left`, `top-right`, `top`, `side-left`, `side-right`, `bottom`, `ambient`, or `none`).
- **Avoid pillow shading (`pillow-shading`):** Do not shade symmetrically darker around every silhouette edge regardless of light direction; place brightest highlight clusters on the planes facing `light_dir` and hue-shift shadow clusters cool/deep on the opposite planes.
- When a sprite intentionally uses flat-cel or ambient shading, set `light_dir: "ambient"` or `"none"` so QA honestly marks directional shading `INDETERMINATE` instead of false-positiving.

## 3. Dithering & Cluster Coherence (`cluster-anomaly`, `part-local-orphan`)
- Declare `visual_plan.pixel_grammar.dither_policy` (`none` | `selective` | `ordered`). Under `"none"`, mechanical 2x2 checkerboards trigger `cluster-anomaly`.
- Declare purposeful 1px specular glints, pupils, or highlights in `visual_plan.pixel_grammar.intentional_1px` so `part-local-orphan` distinguishes accidental quantization specks from intentional pixel craftsmanship.
