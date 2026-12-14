# Visual Discipline: Form, Spatial Detail, Texture, Grounding & Environment Validation

Core visual reasoning principles for sprites, props, tilesets, UI, and complete multi-layer pixel-art environments. Every principle is general-purpose and adaptable—do not hardcode subject-specific motifs or treat examples as mandatory elements for unrelated scenes.

## 1. Silhouette, Separation & Visual Inspection Order

1. **Form and separation before texture:** Establish readable silhouettes, structural boundaries (anatomical limbs on characters; foreground/midground/background planes and architectural volumes in scenes), and value grouping before adding fine surface detail. Texture must never compensate for unclear forms.
2. **Coherent pixel clusters:** Organize pixels into clusters that follow form, surface orientation, material identity, and lighting. Vary cluster sizes naturally—larger clusters for broad masses and shadows, smaller clusters for contours and material transitions, selective 1px accents for glints, pupils, or micro features. Never add pixels solely to raise pixel density.
3. **Adaptive multi-scale detail:** Build connected visual depth across `Primary → Secondary → Tertiary → Micro` scales proportional to canvas size, viewing scale, and art style (`references/detail-and-micro-animation.md`).
4. **Mandatory inspection order:** Inspect at native resolution (`--scale 1`) and integer nearest-neighbor enlargement (`--scale 8`, or `--scale 2`/`--scale 4` for wide scenes) in strict order:
   1. Silhouette, composition, depth planes & structural separation,
   2. Global lighting, shadows & material identity,
   3. Pixel clusters, dithering, contours & 1px details.

## 2. Terrain & Spatial Detail Distribution

Apply to any environment or large asset containing multiple regions across depth:

1. **Compare comparable regions:** Compare areas at similar depth, scale, material, and focal importance to spot unexplained richness gaps (e.g., one half of a midground ridge richly sculpted while an adjacent same-depth ridge stays an unfinished flat polygon).
2. **Preserve near-to-far hierarchy (`VR-005`):** Detail frequency, edge sharpness, and value contrast must scale across three distinct depth planes (**BG < MG < FG**): keep far **BG** planes low-contrast, sky-tinted, and free of dark ink outlines; reserve crisp, medium-contrast silhouettes for playable **MG** terrain and actors; and use highest-contrast **FG** framing elements only at edges/corners without obscuring playable MG lanes.
3. **Follow structural and geological form:** Distribute cracks, ridges, strata, grass tufts, erosion, and surface accents along terrain contours, slopes, and ridges rather than scattering dots arbitrarily.
4. **Prevent detail cliffs and dead patches:** Flag large unintended featureless blocks sitting abruptly next to hyper-detailed patches (`uneven-detail-distribution` provides a diagnostic cue, never an automatic rule).
5. **Protect intentional negative space:** Open sky corridors, calm water lanes, clear gameplay paths, and deliberate quiet framing areas are valid compositional negative space—equal depth does **not** require mechanically uniform detail density.

## 3. Texture & Dithering Discipline

Dithering must serve an explicit purpose—tonal transition, atmospheric gradient, translucent mist, or material surface texture. Never use checkerboard dithering as a default filler for empty space or artificial detail.

- **Defects to catch:** Excessive mechanical 2x2 checkerboards (`excessive-checkerboard`), repetitive stamp/tile noise (`repetitive-texture-pattern`), uniformly scattered salt-and-pepper noise (`orphan-color-pixel`, `cluster-anomaly`), unintended horizontal/vertical banding, abrupt texture-density jumps, inconsistent cluster scale on comparable surfaces, dithering that breaks silhouettes or competes with focal subjects, and textures that ignore surface plane angle.
- **Material-specific texture grammar (adaptable, never uniform across materials):**
  - *Rock / stone:* Faceted angular planes, directional strata, crevice shadows, and irregular chunky clusters.
  - *Soil / paths:* Soft layered horizontal/contour strokes with subtle edge break-up where terrain meets grass.
  - *Grass / meadows:* Directional tufts and layered blade clusters following slope flow—avoid raw flat checkerboard fields.
  - *Foliage / canopies:* Grouped leafy volume clumps catching directional light on upper/lit planes with deeper shadow pockets underneath.
  - *Water:* Perspective-foreshortened horizontal ripple bands (tighter near horizon, broader near foreground) and broken directional reflections.
  - *Wood / timber:* Directional grain, joined plank/beam edges, and visible structural seams rather than noisy speckle.
  - *Roofs / masonry:* Course lines, tiles, or bricks oriented consistently along the roof or wall plane perspective.
- **False-positive discipline:** Intentional Bayer dithering on sky gradients, fog, or declared `dither_layers` and intentional architectural tiling (`texture_conventions.allow_repetition: true`) are valid.

## 4. Material & Form Definition (`VR-004`)

Validate that every distinct material remains recognizable through the combined signal of **shape structure**, **silhouette**, **value/color hierarchy**, **highlight & shadow placement**, **texture grammar**, **surface orientation**, and **contact with neighboring materials**. Two adjacent materials (e.g., stone wall vs. timber beam, grass bank vs. foliage canopy, rock vs. shadow) must not become visually indistinguishable merely because they share nearby palette values.

- **3D volumetric form construction (4-plane discipline):** Shade solid volumes using coherent **top** (brightest lit), **front** (key midtone), **side** (cool shadow mid), and **under** (deepest core shadow) planes aligned with `visual_plan.palette_light.lighting`—never flat pillow shading.
- **Overhang cast shadows:** Shelves, brims, eaves, belts, shoulder pads, and foliage canopies cast crisp, directional shadow bands onto the front/under planes directly beneath them to lock structural depth.
- **Foreshortening & receding limb depth:** When limbs or weapons angle toward or away from the camera, compress axial length using overlapping cylindrical cuffs while preserving cross-sectional thickness, and darken receding far limbs (~25–35% lower value than near limbs) so silhouettes read cleanly in 3D space.

## 5. Geometry, Attachment, Occlusion & Grounding

Review component relationships **both before and after compositing**:

- **Structural logic:** Beams, posts, rails, stilts, roofs, stairs, hinges, handles, and limbs must show coherent attachment and load-bearing alignment. Flag floating supports, misaligned rail joints, disconnected piers/fences, or ambiguous intersections (`structural-attachment-broken` enforces declared contracts in `visual_plan.structural_attachments`).
- **Grounding & contact:** Grounded objects (buildings, boulders, trees, posts, characters) must meet terrain cleanly along the scene's perspective plane with appropriate occlusion and contact shadows—never floating above ground or slicing implausibly through terrain.
- **Foreground/background occlusion:** Verify crisp layer stacking (`z`-order) so foreground elements cleanly occlude background forms without stray background pixels peeking across silhouettes (`composite-boundary-artifact`).
- **Stylized abstraction vs. accidental breaks:** Deliberate stylized simplification is valid; accidental geometric ambiguity or unintentional disconnection must be flagged.

## 6. Environment-Specific Visual Validation (Reusable & Adaptable)

Apply only the categories present in the active scene—do not expect every scene to contain all categories:

- **A. Sky & Clouds:** Smooth or intentionally dithered atmospheric depth; readable volumetric cloud puffs with coherent sunlit/shadowed planes; continuous silhouettes free of stray floating single pixels; clean atmospheric separation from distant mountains/horizons.
- **B. Mountains & Hills:** Believable geological ridges and continuous ridgelines; readable lit vs. shadow terrain planes; balanced detail distribution along forms; zero foreign color contamination; reduced contrast relative to midground/foreground.
- **C. Water:** Organized perspective-scaled ripples/waves; reflections aligned with light sources (and broken cleanly by ripples, not randomly fragmented); continuous shorelines and natural water-to-land/pier contact; no floating ungrounded waterfront structures.
- **D. Architecture:** Coherent perspective and structural geometry; roof tiles/shingles following roof-plane slope; aligned walls, eaves, windows, and doors; consistent contour thickness; clean component intersections and grounded contact shadows.
- **E. Vegetation:** Coherent trunk → branch → canopy support; grouped readable leaf clusters (not raw dot-noise); organic silhouette read; clear separation from background foliage or ground grass; grounded roots/stems and anchored flowers/grass tufts without stray floating dots.
- **F. Paths, Fences & Small Structures:** Continuous width and perspective taper on paths; aligned posts and properly connected rails/segments on fences and bridges; clean terrain contact; consistent cast/contact shadows; believable intersections with surrounding grass and props.

## 7. Applying in Pixelsmith

- Render and inspect native (`pixelsmith from-grid GRID -o /tmp/view_1x.png --scale 1`) and enlarged (`--scale 8` for sprites, `--preview-scale 2` for wide scenes) PNGs alongside composite and individual layer PNGs before approval.
- Never run blind `--despeckle` or auto-erase flagged pixels—inspect coordinates via bounded `pixelsmith show GRID --region X,Y,W,H` or layer PNGs, verify semantic intent, and apply targeted patches (`references/patch-format.md`) or update explicit allowlists in `visual_plan.json`.
- For curated style inspiration without copying artwork, consult `references/visual-index.md` (1–3 task-scoped references max).
