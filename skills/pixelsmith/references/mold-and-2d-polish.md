# Hybrid Soft Mold (Mode M) & Pass-3 2D Creative Polish

Use **Mode M Soft Mold** (`pixelsmith-mold/1`) together with the **Pass-3 2D Polish DSL** (`FrameSpec.override_patch`) for dynamic M2 character animations (`>= 48px`, `>= 10` frames, combat swings, lunges, dodges, jumps) where flat whole-part rigid rotation looks stiff, while hand-drawn master art must stay crisp and volume-preserving.

## 1. When to Use Mode M Soft Mold

- **Use Mode M (`master_cage25d`):** `>= 48px` M2 characters (`layers.json` + `anatomy.json`) performing `>= 10f` dynamic actions—especially torso flexion, limb squash/stretch, foreshortened weapon swings, and Z-crossing limbs (`layer_z_override`).
- **Skip Mode M:** Static sprites, small `16-32px` sprites, `sketch`/`limited` silhouettes, or simple rigid-only props where standard M2 patches suffice.
- **Rigging entrypoints:**
  - From an existing M2 `spec.json`: `pixelsmith mold init SPEC --attach` (presets: `auto`, `quadruped`, `humanoid`, `custom`).
  - From a `rig25d` skeleton driving a 2D master: `pixelsmith rig draft RIG --action ACT --out DIR --skin-master MASTER.pgrid --mode soft-mold`.
  - Locking anatomy with an attached mold: `pixelsmith anatomy lock ANAT --layers LAYERS --mold MOLD_RIG`.

## 2. The 3-Step Creative Loop (Mold -> Inspect -> Pass-3 2D Polish)

### Step 1 — Author & Validate the Structural Mold
1. Run `pixelsmith mold init SPEC --attach` to generate and attach `mold.json` (`pixelsmith-mold/1`).
2. Author the **3-segment Bézier spine** (`spine.pelvis_xy`, `spine.mid_xy`, `spine.chest_xy`, plus per-keyframe `pelvis_pitch_deg`, `chest_pitch_deg`, `mid_offset_xy`, `torso_yaw_deg`), **child-propagated squash** (`squash.axis_deg`, `factor`, `anchor_xy`, `propagate_children`), and **3D rigid props/bones** (`kind: "rigid_prop" | "ik_limb" | "rigid" | "soft"`, `yaw_deg`, `dz`, `layer_z_override` for Z-crossings).
3. Validate bounds, joints, kinematics, and part coverage:
   `pixelsmith mold check SPEC --strict`
4. Render the read-only guide overlay and landmark table:
   `pixelsmith mold inspect SPEC -o guide/`
   Inspect `*_mold_guide.png` and `mold_landmarks.json` (`spine:pelvis`, `spine:mid`, `spine:chest`, bone roots, `:elbow`, `:tip`, and custom `landmarks`) before writing Pass-3 edits.

### Step 2 — Pass-3 2D Creative Polish in `FrameSpec.override_patch`
All Pass-3 Polish DSL commands run natively inside `FrameSpec.override_patch` (alongside standard patch and `vfx_*` commands — there is no separate `polish_patch` field). Focus polish edits on the **4–6 high-energy frames** (`anticipation`, `breakdown_smear`, `impact_squash`, `overshoot`, `follow_through`, `recovery`):
- Declare semantic frame intent via `FrameSpec.role` (`neutral`, `anticipation`, `breakdown_smear`, `impact_squash`, `overshoot`, `follow_through`, `recovery`).
- Use landmark-anchored and silhouette/cluster verbs (`references/patch-format.md`):
  - `ground_squash PART factor S anchor_y Y [children] [--over]` — impact compression anchored to ground plane.
  - `exaggerate_part PART toward @LANDMARK|DX,DY stretch S [--over]` — directional stretch/lunge toward a `@landmark` or vector.
  - `limb_smear PART style serrated|streaked|solid [edge C] [colors C0,...] [--over]` — motion-hull smear anchored to swept `mold.json` motion.
  - `sculpt_ribbon X0,Y0|@L0 ctrl CX,CY|@LC to X1,Y1|@L1 width W0,W1 colors C0[,C1] [layer L] [part P] [--over]` — tapered Bézier energy/cloth ribbon.
  - `sculpt_contour PART push DX,DY radius R [at @LANDMARK|X,Y] [--over]` — local contour push/bulge.
  - `relight_clusters PART strength R [light_dir top-left|top-right|top|front] [ramp C0,C1,...]` — directional cluster relighting (`top-left`, `top-right`, `top`, `front`).
  - `pixel_craft_clean [PART|all] [jaggies] [orphans]` — targeted anti-jaggie/orphan cleanup honoring `intentional_1px`.

### Step 3 — Gate, Optional Bake & Delivery
- Build and review (`pixelsmith anim build SPEC`, inspect `*_contact.png`, `*_diff.png`, and `frames/*.png`).
- Enforce Era-1 structural and Era-2 anti-stiffness gates:
  `pixelsmith gate SPEC --profile deliver`
- If standalone M2 `.patch` files are needed without `mold.json` runtime dependency (one-way export):
  `pixelsmith mold bake SPEC -o baked/`

## 3. Mode-M Rules, Anti-Stiffness Opt-Outs & Honesty Limits

- **Single-hop master lineage:** Every Mode-M frame `k >= 1` MUST set `base` to `"master"` or Frame 0's id (`f0`) so deformations never compound across frames.
- **Deform-role budget (`excessive-deform-role-ratio`):** Deform roles (`breakdown_smear`, `impact_squash`, `overshoot`) are prohibited on `idle` clips and capped at `<= 40%` of frames on `>= 4f` clips.
- **Stoic / mechanical rig opt-out:** Robots, turrets, statues, or stoic casters opt out of `rigid-spine-in-dynamic-motion` explicitly in `choreography.json` via `part_roles["torso"] = "quiet"` or `"pinned_anchor"` (never via a bare `rigid_skeleton` flag).
- **3-stage visual triage:** Always review in order: (1) `*_mold_guide.png` (spine curve, bone anchors, landmarks), (2) Mold-only rendered sheet before Pass-3 polish, (3) Pass-3 contact & `*_diff.png` sheets.
- **Honesty boundaries:** CLI gates verify structural parity, lineage, and measurable motion metrics—not subjective 60Hz live `.gif` playback feel, interactive Aseprite GUI opening, or external Unity URP shader rendering. Tier-4 human sign-off remains `PENDING_HUMAN_REVIEW` until a human reviews and signs acceptance.
