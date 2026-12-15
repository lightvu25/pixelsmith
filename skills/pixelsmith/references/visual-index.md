# Visual Reference Library (V1)

Curated pixel-art reference system for complete game art—covering **UI**, **Background**, **Tilemap**, **ColorPalette**, **Material Rendering**, **Pixel Clusters Shading**, **Silhouette and Shape Language**, **Animation Principles**, and **VFX**. This is a reference-guided art workflow that teaches transferable visual principles without loading raw images into context unnecessarily and without training or fine-tuning models.

## Task-based selection

1. Identify the visual problem or game-art task first.
2. Use the **Task-to-reference routing** table below to choose the relevant categories, then read the category learning rules.
3. Scan the **Catalog** below instead of browsing folders or loading images blindly, and select at most **1–3** relevant individual references for the active task.
4. For `Explicitly confirmed` entries, inspect the bundled image in `visual/` directly (at most once per task while unchanged; never load all images or categories by default). For `INSPIRATION ONLY` entries, consult the external reference when accessible without downloading, copying, or storing the image inside the Skill.
5. Extract the transferable visual principles and apply only what fits the current artwork and project constraints.

## Task-to-reference routing

| Current task | Preferred reference categories |
|---|---|
| Create a game HUD | `UI`, `ColorPalette`, `Pixel Clusters Shading` |
| Create an inventory menu, dialog, or popup | `UI`, `ColorPalette` |
| Create a sci-fi or themed environment background | `Background`, `ColorPalette`, `Material Rendering` |
| Create a top-down dungeon floor | `Tilemap`, `Pixel Clusters Shading`, `ColorPalette` |
| Create a tileset for terrain | `Tilemap`, `Material Rendering`, `ColorPalette` |
| Create an animated explosion, hit, or magic effect | `VFX`, `Animation Principles` |
| Create a new character or creature sprite | `Material Rendering`, `Pixel Clusters Shading`, `Silhouette and Shape Language` |
| Animate character or creature motion | `Animation Principles`, `Silhouette and Shape Language` |

## Category-specific visual learning rules

1. **`UI` (`visual/UI/`):** Inspect HUD composition and information hierarchy; pixel UI panels, frames, borders, and corners; button visual states (normal, hover, pressed, selected, disabled); pixel icons and small-scale readability; pixel fonts and typography; inventory grids, menus, dialogs, and popups; consistent spacing, alignment, padding, and visual rhythm; 9-slice or modular UI construction where applicable; and UI color palettes and contrast. Learn reusable UI systems—never blindly copy an existing game's interface.
2. **`Background` (`visual/Background/`):** Inspect foreground, midground, and background separation; depth, atmospheric perspective, and parallax composition; environment palette design; lighting and ambient color; silhouette separation and focal points; pixel cluster organization across large areas; repeating patterns and controlled visual variation; and gameplay readability with clear contrast around characters and interactive objects. Never introduce smooth gradients or anti-aliasing when the active project's art constraints prohibit them.
3. **`Tilemap` (`visual/Tilemap/` — planned):** Treat *Tilemap* (assembled environment layout) and *Tileset* (modular reusable tile pieces) as related but distinct. Inspect grid consistency and tile dimensions; tileset organization and modular pieces; terrain edges, inner corners, outer corners, and transitions; autotiling patterns and adjacency rules; seamless tiling without visible seams; ground, wall, floor, obstacle, and decoration variants; controlled repetition and tile variation; visual consistency across an environment; and gameplay readability / collision clarity. Do not treat an attractive isolated tile as sufficient evidence of a good tileset—prefer references showing the complete tileset, transitions, and assembled environment examples.
4. **`ColorPalette` (`visual/ColorPalette/`):** Inspect palette size and color relationships; hue shifting and color ramps; value separation and contrast; environment-specific and material-specific palettes; foreground/background readability; and palette consistency across UI, environment, characters, and VFX.
5. **`Material Rendering` (`visual/Material Rendering/`):** Inspect how metal, stone, wood, cloth, leather, skin, organic surfaces, glass, liquid, and energy are differentiated through value structure, hue relationships, edge treatment, and specular/diffuse shading; apply to sprites, UI elements, tilesets, and environments when appropriate.
6. **`Pixel Clusters Shading` (`visual/Pixel Clusters Shading/`):** Inspect intentional pixel placement, coherent cluster flow following form and lighting, clean edges and corners, shading transitions, highlight placement, natural cluster-size variation (1px, 2x2, and larger clusters), and purposeful 1px details without stray noise or density-only texture (pair with `references/visual-discipline.md`).
7. **`Silhouette and Shape Language` (cross-cutting):** Inspect native-scale silhouette readability, anatomical separation, shape distinction, proportions, negative space, and visual hierarchy across sprites, props, and focal elements.
8. **`Animation Principles` (`visual/Animation Principles/`):** Inspect timing and spacing, anticipation, follow-through, overlapping action, squash and stretch, arcs, volume consistency, and frame-to-frame readability.
9. **`VFX` (`visual/VFX/`):** Inspect impact and hit effects, explosions and particles, energy and magic effects, effect shape and timing, pixel cluster flow, controlled brightness, and visual hierarchy between the effect and gameplay objects. Do not mix VFX references with general `Material Rendering` references unless the reference genuinely teaches both.

## Reference quality criteria

- Every reference must teach a specific, observable visual lesson (e.g., UI: readable button states and consistent panel construction; Background: clear depth separation and balanced environmental palette; Tilemap: consistent grid, seamless transitions, reusable edge/corner tiles; ColorPalette: coherent color ramps and readable value structure).
- Do not classify an image merely by its subject. A game UI screenshot is not automatically a useful UI reference, and an attractive environment screenshot is not automatically a good tilemap reference. Prefer references where the underlying principle is directly observable.

## Principles, not copying

- **Learn from:** color relationships, value grouping, contrast, pixel-cluster construction, edge/outline treatment, shading and highlight placement, material rendering, silhouette readability, modular UI/tileset systems, depth separation, VFX hierarchy, and animation timing/spacing.
- **Do not:** reproduce an existing sprite, UI layout, tileset, or full composition; copy character designs; import style elements that conflict with project art direction; or treat one reference as a universal style rule.
- **Guidance only:** visual references never replace full-resolution PNG review, native + nearest-neighbor inspection (`references/visual-discipline.md`), lint, anatomy/layer/lock/manifest validation, or user approval of the master sprite.

## Project constraints take precedence

Project requirements (`brief.json`, `style.json`, and explicit user instructions) always override external visual references, including canvas or tile dimensions, locked color palettes, PPU, camera and perspective, rendering restrictions (such as no gradients or no anti-aliasing), layer architecture, and sprite-specific rules. A reference may guide how you use the project palette, never introduce unauthorized colors.

## Storage, IDs, and redistribution policy

Visual-reference utility is strictly separate from redistribution permission:

- **IDs:** assign stable, deterministic IDs using `VR-NNN` (`VR-001`, `VR-002`, ...).
- **`Explicitly confirmed` (bundled):** the repository owner has reviewed actual license documentation or explicit written permission and confirmed redistribution rights. Store only curated, unmodified image files inside `visual/` or its nested category subdirectories using POSIX paths (e.g. `visual/UI/VR-001.png`, `visual/Tilemap/VR-002.png`, or `.gif` with `Animation Principles` such as `visual/Animation Principles/VR-003.gif`). Never place non-image files (JSON, scripts, Tiled maps, text docs), unindexed packs, stray images outside `visual/`, or forbidden archive directory segments (`assets`, `unity`, `src`, `tests`, `docs`, `scripts`, `examples`, etc.) inside `skills/pixelsmith/`. Included in the Skill ZIP via `build_skill_zip`. Must record an identifiable `Source / Creator`, exact `License`, and traceable `Permission Evidence` (`https://...` license/permission URL or structured record: `owner-original: ...`, `written-permission: ...`, or `license-doc: ...`).
- **`INSPIRATION ONLY` (external, non-bundled):** artwork recorded as a visual reference without redistribution permission. Preserve its identifiable `Source / Creator`, `License` statement when available (or explicit note such as `All rights reserved` / `Unstated on source page (not redistributable)` — never blank or placeholders), relevant visual lessons, and external source/artwork URL (`https://...` or `http://...`) in `Permission Evidence`. Set `Image` to `none` and **never** store, download, copy, or bundle the image file inside `skills/pixelsmith/`. The agent may consult the reference when accessible, but must never interpret public visibility as redistribution permission.
- **Restricted and unknown materials:** do **not** bundle any image with restricted or unknown redistribution rights anywhere under `skills/pixelsmith/`. Exclude `Restricted` and `Unknown` rows from the distributable Catalog below: publicly viewable restricted-redistribution art safe to cite by link belongs under `INSPIRATION ONLY` (`Image: none`), while confidential, NDA, takedown-restricted, or unverified `Unknown` materials are excluded completely.
- **No agent self-certification:** agents must never infer, guess, or self-certify redistribution permission from public visibility, filenames, missing notices, or assumptions. Only the repository owner may set `Redistribution: Explicitly confirmed`.
- **Automated checks are syntactic only:** automated tests validate metadata syntax, evidence format, POSIX paths, and file presence only. They do **not** establish legal permission or replace owner verification. Every image file inside `skills/pixelsmith/` must live under `visual/` and be indexed exactly once by an `Explicitly confirmed` row below.

## Required metadata fields

| Field | Required information |
|---|---|
| ID | Stable ID (`VR-NNN`, e.g. `VR-001`) |
| Image | For `Explicitly confirmed`: POSIX path under `visual/` (e.g. `visual/UI/VR-001.png`, or `.gif` with `Animation Principles`). For `INSPIRATION ONLY`: `none` |
| Category | One or more categories from the learning rules above (`UI`, `Background`, `Tilemap`, `ColorPalette`, `Material Rendering`, `Pixel Clusters Shading`, `Silhouette and Shape Language`, `Animation Principles`, `VFX`) |
| Visual lessons | Concrete, transferable techniques demonstrated (no generic praise) |
| Applicable tasks | Specific game-art tasks where this reference is useful |
| Cautions | Aspects that should not be copied or applied blindly |
| Source / Creator | Identifiable original source and creator for every entry (no blanks or placeholders such as `unknown`, `n/a`, `tbd`, or `-`) |
| License | Exact license or permission basis (`Explicitly confirmed`), or stated license / explicit non-redistributable note (`INSPIRATION ONLY`); no blanks or placeholders |
| Redistribution | `Explicitly confirmed` (owner-verified, bundled in `visual/`) or `INSPIRATION ONLY` (external URL only, never bundled); `Unknown` and `Restricted` entries are excluded |
| Permission Evidence | For `Explicitly confirmed`: traceable URL (`https://...`) or structured record (`owner-original: ...`, `written-permission: ...`, `license-doc: ...`). For `INSPIRATION ONLY`: external source/artwork URL (`https://...` or `http://...`) |

## Catalog

_Status: Curated MIT Owner-Original Schematics Active (v1.5.0)._

| ID | Image | Category | Visual lessons | Applicable tasks | Cautions | Source / Creator | License | Redistribution | Permission Evidence |
|---|---|---|---|---|---|---|---|---|---|
| VR-001 | `visual/Animation Principles/VR-001_run_8_6_4_torso_yaw.png` | Animation Principles, Silhouette and Shape Language | 8/6/4 run drop-out formula (contact, recoil, passing, high flight), torso-bounce-first head-bob guides, 3D (X,Y,Z) torso-yaw landmark shifting, and ~30% value darkening on receding far limbs for depth | Character run cycle, locomotion, 4-frame snappy run, 6-frame punchy run, 8-frame smooth run, torso yaw turnarounds | Do not copy stick proportions directly; adapt stride length, head-bob amplitude, and locked palette values to project character specs | Pixelsmith Team (Owner-Original) | MIT (Repository License) | Explicitly confirmed | owner-original: generated deterministically for pixelsmith v1.5.0 via scripts/generate_pose_schematics.py |
| VR-002 | `visual/Animation Principles/VR-002_jump_5phase_squash.png` | Animation Principles | 5-phase jump arc (takeoff, rise, apex_invert, fall, contact_squash), directional squash/stretch volume conservation (W*H=const), brake settle, and takeoff/landing dust staging | Character jump animation, hop cycle, dash launch, landing impact and brake recovery | Avoid ballooning total pixel area during squash/stretch; lock ground anchor on takeoff and contact_squash only | Pixelsmith Team (Owner-Original) | MIT (Repository License) | Explicitly confirmed | owner-original: generated deterministically for pixelsmith v1.5.0 via scripts/generate_pose_schematics.py |
| VR-003 | `visual/Animation Principles/VR-003_attack_hero_vs_enemy_smear.png` | Animation Principles, VFX | Hero 1f anticipation snappiness vs. enemy 3-4f telegraph windup, crescent slash arc smear with bright leading edge, and radial VFX charge staging | Hero melee sword slash attack, enemy telegraphed attack, strike smear arc, charge-up VFX | Never use 3-4f anticipation on responsive player inputs; keep smear colors within project palette | Pixelsmith Team (Owner-Original) | MIT (Repository License) | Explicitly confirmed | owner-original: generated deterministically for pixelsmith v1.5.0 via scripts/generate_pose_schematics.py |
| VR-004 | `visual/Pixel Clusters Shading/VR-004_3d_volume_planes_limb_depth.png` | Pixel Clusters Shading, Material Rendering | 3D 4-plane volume construction (top, front, side, under), crisp overhang cast shadow bands, receding limb value darkening, and overlapping cuff foreshortening | 3D pixel volume shading, limb depth separation, foreshortened strike poses, armor and prop shading | Match light direction to visual_plan.palette_light.lighting instead of assuming top-left light | Pixelsmith Team (Owner-Original) | MIT (Repository License) | Explicitly confirmed | owner-original: generated deterministically for pixelsmith v1.5.0 via scripts/generate_pose_schematics.py |
| VR-005 | `visual/Background/VR-005_bg_3plane_atmospheric_depth.png` | Background | 3-plane BG/MG/FG atmospheric depth separation, progressive value contrast and edge sharpness scaling (BG < MG < FG), and dark FG corner framing without blocking MG playability | Environment background composition, parallax depth layers, horizon and terrain value grouping | Never place dark high-contrast outlines on far BG planes or obscure playable MG focal silhouettes | Pixelsmith Team (Owner-Original) | MIT (Repository License) | Explicitly confirmed | owner-original: generated deterministically for pixelsmith v1.5.0 via scripts/generate_pose_schematics.py |
| VR-006 | `visual/Animation Principles/VR-006_crunchy_attack_high_to_low_smear.png` | Animation Principles, VFX | High-to-low diagonal melee attack cleave from elevated overhead coil to low extended strike (>=1.35x reach), giant serrated smear fan (vfx_smear_fan), foot push-off dust, ~2x hit-stop hold (55ms smear vs 140ms impact), and 3-frame smear decay with directional hit splash | Crunchy melee attack, high-to-low sword or claw slash, smear fan VFX, hit-stop timing, impact splash and push-off dust | Clear ephemeral VFX before recovery and keep smear colors strictly inside the project palette | Pixelsmith Team (Owner-Original) | MIT (Repository License) | Explicitly confirmed | owner-original: generated deterministically for pixelsmith v1.5.1 via scripts/generate_pose_schematics.py |
| VR-007 | `visual/Pixel Clusters Shading/VR-007_pixel_detail_density_and_normal_shading.png` | Pixel Clusters Shading, Material Rendering | High-detail pixel cluster density (>=3 tones, coherent 2x2 clusters, armor/chitin plate seams, socket inter-part depth AO, crisp light-facing rim highlights) versus flat low-poly 2-tone limbs, paired with OpenGL +Y tangent-space normal maps for Dead Cells-style dynamic 2D relighting | High-detail character and creature sprites, pixel detail density, armor and organic muscle shading, tangent-space normal map export for Unity URP 2D lighting | Avoid random 1px confetti noise; lock micro-detail clusters to surface form and preserve 0px alpha parity on normal maps | Pixelsmith Team (Owner-Original) | MIT (Repository License) | Explicitly confirmed | owner-original: generated deterministically for pixelsmith v1.5.1 via scripts/generate_pose_schematics.py |
