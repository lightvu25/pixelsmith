# Visual Readability & Pixel Cluster Discipline

1. **Anatomical separation first:** Adjacent body parts must remain visually distinguishable at native resolution. Use deliberate silhouette boundaries, overlap, negative space, and sufficient hue/value contrast. Do not allow the arm, chest, torso, or other neighboring parts to merge visually.

2. **Form before texture:** Establish a readable silhouette, anatomical structure, and value grouping before adding surface details. Texture must never compensate for unclear forms.

3. **Intentional pixel clusters:** Organize pixels into coherent clusters that follow the object's shape, material, lighting, and surface direction. Vary cluster dimensions naturally; avoid repetitive uniform 2x2 blocks, mechanical checkerboard patterns, and randomly distributed pixel noise.

4. **Purposeful 1px details:** Use individual pixels selectively for highlights, edge accents, small features, and intentional texture details. Do not force every detail into isolated single pixels.

5. **Cluster-size variation:** Larger clusters are valid for broad color masses and shadows; smaller clusters refine contours, material transitions, and details. Use 1px, 2x2, and elongated clusters where visually appropriate. No fixed cluster size is universally correct.

6. **Material distinction:** Cloth, leather, skin, metal, and other materials must remain distinguishable through their value structure, hue relationships, edge treatment, and shading patterns.

7. **Visual inspection order:** Review silhouette and anatomical separation first, then lighting and material definition, then pixel-cluster quality and 1px details. Inspect at native resolution and with nearest-neighbor enlargement.

8. **Adaptive multi-scale detail hierarchy:** For rich scenes and medium-to-large sprites, construct connected visual depth across adaptive `Primary → Secondary → Tertiary → Micro` scales without collapsing forms into flat color blocks or forcing all four scales onto tiny/minimalist sprites (`references/detail-and-micro-animation.md`).

Do not add detail merely to increase pixel density. Every cluster and isolated pixel must contribute to form, readability, material, lighting, or visual emphasis.

## Applying in pixelsmith

- **Native + nearest-neighbor inspection:** Render both native resolution (`pixelsmith from-grid sprites/name.pgrid -o /tmp/view_1x.png --scale 1`) and nearest-neighbor enlargement (`pixelsmith from-grid sprites/name.pgrid -o /tmp/view_8x.png --scale 8`, or `pixelsmith clean IMG -o sprites/name.pgrid --brief brief.json --preview /tmp/view_8x.png --preview-scale 8`) and review them in the strict three-step order above before approving Frame 0 or key poses.
- **Targeted cluster & noise cleanup:** Run `pixelsmith lint sprites/name.pgrid` to flag orphan pixels, inspect coordinates via bounded `pixelsmith show sprites/name.pgrid --region X,Y,W,H`, and repair with small `set` / `at` patches (`references/patch-format.md`). Keep purposeful 1px details (pupils, specular glints, edge accents) and avoid `--despeckle`.
- **Palette & project bounds:** Separate adjacent parts and materials using hue/value contrast, edge treatment, overlap, and negative space *within* the locked palette in `brief.json` / `style.json` (never invent off-palette colors). When studying external artistic examples, consult `references/visual-index.md` under its task-scoped rules.
