# Color Integrity, Material Ramps & Global Lighting Consistency

Every enforceable or diagnostic rule below links directly to `visual_plan.json` and Pixelsmith's unified QA engine (`pixelsmith qa` / `pixelsmith scene check`). Subjective color and lighting judgments remain the responsibility of AI visual review and human sign-off.

## 1. First-Class QA Category: Color Integrity

**Palette membership alone never proves semantic color correctness.** A pixel can belong to the locked palette and still be a color defect if it violates its component's material identity, lighting role, or local cluster coherence.

### Four Color Integrity Concepts

1. **Orphan Color Pixels (`orphan-color-pixel`, `part-local-orphan`):** Individual pixels or tiny isolated specks lacking a meaningful relationship to component ownership, material ramp, local color hierarchy, scene lighting, or intentional decorative accents.
   - *Local color-cluster coherence:* Multi-tone pairs or small accents sharing the same declared material ramp with an 8-neighbor (e.g., highlight + shadow pixel of a 2px rivet or leaf cluster) are locally coherent, not color orphans.
   - *Context exemptions:* Declare valid 1px highlights, pupils, glints, stars, sparks, or foliage tips in `visual_plan.pixel_grammar.intentional_1px` or `intentional_clusters` so QA preserves them. Never run blind `--despeckle`.
2. **Color Contamination (`color-contamination`):** Unintended color leakage between adjacent or overlapping components/materials (e.g., foliage green bleeding into stone walls, sky hue leaking into midground timber, cool water pixels straying into warm terrain).
3. **Material-Color Mismatch (`material-color-mismatch`, `material-color-violation`):** Colors that exist in the scene palette yet are inappropriate for the assigned material or semantic component.
   - *ENFORCE vs. DETECT:* On character rigs (`assigned_parts`) and on scene materials declaring `strict_palette: true`, out-of-material pixels fail Tier-2 (`material-color-violation`). On general scene layers/components (`strict_palette` omitted/`false`), out-of-material pixels emit a Tier-3 diagnostic (`material-color-mismatch`) so valid accents (e.g., moss on rock, reflected sky tint on stone) are reviewed rather than falsely hard-failed.
4. **Local Color-Cluster Coherence & Palette Validity (`scene-palette-violation`, `scene-palette-drift`, `material-color-conservation`):** Inspect neighboring colors, cluster size/shape, semantic purpose, strict palette compliance (when `color_mode: "indexed"` or `strict_palette: true`), and frame-to-frame conservation of key material/emissive colors across animations.

### Mandatory 4-Way Classification of Suspicious Color Findings

Whenever CLI diagnostics or visual inspection flag a suspicious pixel or small color cluster, classify it explicitly before acting—**never auto-delete or auto-recolor without semantic evidence**:

| Classification | Meaning | Action |
|---|---|---|
| **Intentional and valid** | Serves a clear semantic purpose (eye glint, moss patch, specular highlight, blossom, reflected light, star/spark) | Keep pixel; optionally document in `intentional_1px` / `intentional_clusters` |
| **Potential inconsistency** | Plausible accent or subtle edge transition that weakens local material/value read | Inspect at 1x + enlarged view in scene context; refine if it hurts readability |
| **Confirmed defect** | Unexplained stray speck, quantization bleed, or wrong-material contamination | Repair with targeted patch/edit within the owning component or layer |
| **Uncertain — requires visual review** | Ambiguous at pixel scale or depends on artistic intent | Escalate to human review with region coordinates and supporting evidence |

## 2. Material Ramp Ownership

- Declare each material in `visual_plan.materials` with `surface_class`, `palette_chars` and/or `palette_hex`, and semantic ownership: `assigned_parts` (character rigs), `assigned_layers`, `assigned_details`, or `assigned_components` (scenes).
- Run `pixelsmith qa MASTER.pgrid --visual-plan visual_plan.json --anatomy anatomy.json` (sprites) or `pixelsmith scene check scene.json --visual-plan visual_plan.json` (scenes) to detect cross-material bleed early.
- Explicitly declare `emissive` / `vfx` materials (or `lighting_response: {"emissive": true}`) so directional lighting checks exempt self-lit pixels and `material-color-conservation` catches glow drop-outs across animation frames.

## 3. Global Lighting & Shadow Consistency

Before rendering detailed components, define a **scene-wide lighting contract** in `visual_plan.palette_light`:

- **Legacy / simple sprites:** `light_dir` (`top-left`, `top-right`, `top`, `front`, `side-left`, `side-right`, `bottom`, `ambient`, or `none`) + `value_hierarchy` + `hue_shift_notes`.
- **Multi-source scenes (`palette_light.lighting`):** Declare `sources[]` (primary directional light with `direction`/`position` and `elevation_deg`, plus any secondary bounce, ambient, or local emissive sources such as glowing windows, lamps, beacons, or magic with `affects_layers`/`affects_components`), plus `ambient`, `cast_shadows`, `contact_shadows`, and `atmospheric_perspective`.

### Lighting Validation Checklist

1. **Primary directional alignment (`shading-direction`, `lighting-direction-mismatch`):** Lit faces and highlight clusters across non-emissive volumetric components must agree with the primary light direction and elevation rather than inventing independent light directions per object.
2. **Avoid pillow shading (`pillow-shading`):** Do not shade symmetrically darker around every silhouette edge under directional light; shift highlights toward the lit planes and hue-shift shadows cool/deep on opposing planes. For flat-cel or uniform ambient art, set `light_dir: "ambient"` or `"none"` so QA records `INDETERMINATE` honestly.
3. **Cast shadows & elevation:** Cast shadows across comparable objects should project consistently opposite the primary light direction, with lengths matching light elevation (low sun/horizon light -> long shadows; high overhead light -> short shadows).
4. **Contact & occlusion shadows:** Verify grounded contact shadows where buildings, posts, rocks, trees, and characters meet the ground or supporting surfaces, and occlusion shadows under eaves, canopies, and overhangs.
5. **Separate sunlight, ambient & local emissive sources:** A glowing window, lantern, or crystal does **not** have to follow the sun's direction—its local glow and nearby spill light must have a coherent local purpose and falloff, without contradicting the global ambient mood. Do not assume a single light source when multiple sources are intentionally declared in `palette_light.lighting.sources`.
6. **Material illumination response & atmosphere:** Differentiate matte diffusion, metallic specular peaks, water reflections, and translucent foliage rim-light; preserve atmospheric contrast falloff and tint across BG → MG → FG depth planes.

## 4. Dithering & Cluster Coherence Links

- Set `visual_plan.pixel_grammar.dither_policy` (`none` | `selective` | `ordered`) and optional per-layer overrides (`dither_layers`, `no_dither_layers`).
- Under `"none"`, mechanical 2x2 checkerboards trigger `cluster-anomaly` (sprites) or `excessive-checkerboard` (scenes).
- Pair with `references/visual-discipline.md` (texture grammar) and `references/pixel-art-failure-modes.md` (QA-1..QA-7 workflow).

## 5. Seamless Joint Shading & Custom Blender Shading Continuity

- **Default `"seamless"` vs. `"articulated"` opt-out:** All `pixelsmith-rig25d/1` character archetypes and `pixelsmith render3d ingest` (`--joint-shading seamless|articulated`) default to `joint_shading: "seamless"`. Use `"articulated"` (`rig25d.style_3d.joint_shading`, `rig25d.surface_detail.joint_shading` with fail-closed conflict rejection, or `--joint-shading articulated`) only when mechanical or robotic joints need crisp segment breaks.
- **Continuous cel ramps without joint bands:** Under `"seamless"`, `python_25d` uses C¹ 2D-SDF limb fusion (`nz >= 0.25` rim floor) with longitudinal `u_chain` form detail instead of internal `rim_out`/transverse joint creases, honors explicit `cel_bands` and `cel_only`/`surface_detail=False` (`flat_cel`), and skips same-plane `limbs_front <-> torso_core` socket AO while keeping `limbs_back` darkened. Blender `draft_rig` uses non-swimming cylindrical-UV (limbs) / Object-space (torso/head) clamped anisotropic 3D noise cel shading (directional-light-dominant with lit-side-only rim) and respects explicit vs. omitted `cel_bands`.
- **Lab- & angle-gated normal continuity:** Pre-outline/pre-hole-fill normal continuity in `blender_bridge.py` filters only across smooth same-material edges (`dot(N_a, N_b) >= cos(55°)` and CIE Lab `hypot(Δa*, Δb*) <= 16.0`, `|ΔL*| <= 24.0` same part / `18.0` cross part—no unconditional `same Part-ID` bypass), preserving crisp blades, bone spikes, and near-vs-far limb value separation.
- **Custom AI-agent Blender script shading rules:** Build limbs as welded smooth-shaded tubes (`poly.use_smooth = True`) driven by unified character-space normals (clearing `custom_normal` and welding split vertices before `< 55°` smoothing on `.glb` imports); never stack flat frustums with loose joint sphere caps or local `TexBrick`/`LayerWeight` Fresnel joint cuffs, and always preserve near-vs-far limb and distinct-material/attachment contrast.
