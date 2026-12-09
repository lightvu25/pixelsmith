# Pixelsmith — Third-Party Visual Reference Credits

**Audit date:** 2026-12-07  
**Scope reviewed:** `visual.zip` supplied for this audit and the existing creator list supplied in `CREDITS.md`.

This file records known creators, source pages, license statements, and restrictions for third-party material in `skills/pixelsmith/references/visual/`. It is not a blanket license for the repository and does not replace the terms published by each creator.

> **Important:** The root `LICENSE` (MIT) applies to Pixelsmith's own code unless explicitly stated otherwise. It does **not** automatically relicense third-party images, palettes, tutorials, sprite sheets, or animations stored under `references/visual/`.

## 1. Status key

| Status | Meaning |
|---|---|
| `BUNDLE-CANDIDATE` | A traceable source explicitly provides a license that appears to allow redistribution of the relevant material, subject to its attribution and license conditions. Preserve the license and required attribution. This is not a substitute for owner review. |
| `DO-NOT-BUNDLE` | The source explicitly prohibits redistribution or repackaging of the asset files. Keep the image files out of the public repository and Skill ZIP unless the creator gives written permission. |
| `AI-USE-RESTRICTED` | The source expressly prohibits AI-image-related use or use in AI training sets. Do not use the files as Pixelsmith visual inputs unless the creator clarifies in writing that the intended use is permitted. |
| `HOLD—LICENSE UNVERIFIED` | The source/creator may be identifiable, but the material's license or redistribution permission was not established from the supplied archive and source page. Do not bundle the file until verified. |
| `HOLD—SOURCE MAPPING UNVERIFIED` | A creator name appears in the supplied credit list, but the specific local file-to-creator relationship could not be independently established. Do not publish that attribution as confirmed. |

## 2. Verified file-level source records

### 2.1 Animation Principles

| Local path / files | Creator(s) | Original source | License / source statement | Status | Attribution / notes |
|---|---|---|---|---|---|
| `Animation Principles/Fully Animated Character - Asset files/*` | **LuckyLoops** | [Complete Remake! Fully Animated Character Template](https://lucky-loops.itch.io/animated-character-template) | The product page states **CC BY 4.0**. Its listed animations correspond to the local files (Idle, Walk, Run, Roll, Jump, Hurt/Hit, Defeat/Dead, weapon and punch attacks). | `BUNDLE-CANDIDATE` | Attribute LuckyLoops and link the product page and [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Preserve the license conditions and identify any changes made to the files. |
| `Animation Principles/Metroidvania - Roguelike Tamplate/*` | **Kendrick ML** (modification); **Hayden Zegley** (original asset) | [Roguelike - Metroidvania Template (All in 1)](https://xthekendrick.itch.io/roguelike-metroidvania-tamplate-all-in-1) · [Original 2D Pixel Art Character Template](https://zegley.itch.io/2d-platformermetroidvania-asset-pack) | The Kendrick ML page states: original asset © 2023 Hayden Zegley, modified by Kendrick ML, licensed under **CC BY 4.0**. | `BUNDLE-CANDIDATE` | Credit both creators and distinguish original work from Kendrick ML's modifications. Link [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). |
| `Animation Principles/Monster_Creatures_Fantasy(Version 1.3)/*` | **LuizMelo** | [Monsters Creatures Fantasy](https://luizmelo.itch.io/monsters-creatures-fantasy) | The product page identifies the pack as **CC0 (Creative Commons Zero)** and says attribution is appreciated but not required. | `BUNDLE-CANDIDATE` | Courtesy credit: “Monsters Creatures Fantasy — LuizMelo (CC0).” |
| `Animation Principles/13-Idle_Cycles.gif`; `Animation Principles/15-Run_Cycles.gif` | **Slynyrd** (Raymond Schlitter) | [Slynyrd Pixelblog catalogue](https://www.slynyrd.com/pixelblog-catalogue), especially [8 — Intro to Animation](https://www.slynyrd.com/blog/2018/8/8/pixelblog-8-intro-to-animation) | The local GIFs visibly carry the Slynyrd byline. The catalogue confirms that Pixelblog 8 covers idle animations and run cycles. No redistribution license for these specific image files was established in the reviewed page. | `HOLD—LICENSE UNVERIFIED` | Slynyrd is the artist name of Raymond Schlitter; do not list “Slynyrd” and “Raymond Schlitter” as two separate creators. Do not bundle the GIFs without permission or a clear license. |
| `Animation Principles/AnimationPlanning.webp`; `Animation Principles/Jump.gif`; `Animation Principles/Squash and Stretch.gif` | **Pedro Medeiros (Saint11)** | [Saint11 Pixel Art Tutorials](https://saint11.org/blog/pixel-art-tutorials/) · [Saint11Tutorials repository](https://github.com/saint11/Saint11Tutorials) | The local graphics display Saint11 attribution. The public tutorial repository states that the tutorials are released under **CC BY 4.0**. | `BUNDLE-CANDIDATE` | Attribute **Pedro Medeiros / Saint11** (one creator, not two), link the source and [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), and indicate changes if any. |
| `Animation Principles/Anti.jpg`; `Animation Principles/RunTips.jpg` | **penusbmic** | Creator byline is visible inside both supplied graphics; creator page: [penusbmic on itch.io](https://penusbmic.itch.io/) | The supplied images identify penusbmic, but the exact original post/page and a redistribution license for these two graphics were not established. | `HOLD—LICENSE UNVERIFIED` | Credit the visible creator name, but do not bundle these files until the original source and permission are confirmed. |
| `Animation Principles/NightBorne.png`; `Animation Principles/Obelisk_effects.png` | Not established | No source URL, creator mark, or license statement in the supplied ZIP identified these files. | Unverified. | `HOLD—SOURCE MAPPING UNVERIFIED` | Do not assign one of the names from the old creator list to these files by guesswork. |

### 2.2 Background

| Local path / files | Creator | Original source | License / source statement | Status | Attribution / notes |
|---|---|---|---|---|---|
| `Background/Mondstadt Background Wallpaper/*`; `Background/Mondstadt Tileset Platform - Basic/*` | **The Flavare** | [Mondstadt Theme — Genshin Inspired — Parallax Background Pixel Art](https://theflavare.itch.io/mondstadt-theme-background-pixel-art) | The local `readme.md` says the assets may be used in commercial or non-commercial projects but may not be resold or redistributed. The current product page additionally says the assets may **not** be used for image-generation AI models or any AI-image-related purposes. | `AI-USE-RESTRICTED` | **Exclude from Pixelsmith's AI visual-reference workflow and do not bundle.** This is stronger than a simple no-redistribution condition: the creator explicitly restricts AI-image-related use. |
| `Background/Autumn Tree.png` | **TrashBoat93** | [Autumn Tree — TrashBoat93](https://trashboat93.itch.io/autumn-tree) | The creator and artwork page are identifiable, but the reviewed page did not provide a clear redistribution license for the image. | `HOLD—LICENSE UNVERIFIED` | Do not bundle until the license or written permission is confirmed. |

### 2.3 ColorPalette

| Local path | Creator | Original source | License / source statement | Status | Attribution / notes |
|---|---|---|---|---|---|
| `ColorPalette/cyberpunk-neon-city-32x.png` | **Paleto** | [CYBERPUNK / NEON CITY — Lospec](https://lospec.com/palette-list/cyberpunk-neon-city) · [Paleto product/license page](https://paleto.itch.io/paleto-cyberpunk-neon-city) | The creator's product page identifies the palette as **CC0**. The page also discloses “AI Assisted, Graphics.” | `BUNDLE-CANDIDATE` | Attribute Paleto as a courtesy even though CC0 does not require attribution. Retain the AI-assistance disclosure when describing the source. |
| `ColorPalette/resurrect-32-32x.png`; `ColorPalette/resurrect-64-32x.png` | **Kerrie Lake** | [Resurrect 32 — Lospec](https://lospec.com/palette-list/resurrect-32) · [Resurrect 64 — Lospec](https://lospec.com/palette-list/resurrect-64) | Lospec identifies Kerrie Lake as the creator. No explicit license for redistribution of the local palette PNGs was established on the reviewed palette pages. | `HOLD—LICENSE UNVERIFIED` | The artist identity is verified; permission to redistribute the exported PNG files is not. Do not assume that a downloadable palette has a redistribution license. |
| `ColorPalette/rpgvania-32x.png` | **Rexsarus** | [RPGVania — Lospec](https://lospec.com/palette-list/rpgvania) | Lospec identifies Rexsarus as the creator. No explicit redistribution license for the local PNG was established on the reviewed page. | `HOLD—LICENSE UNVERIFIED` | Do not bundle the PNG until the license is confirmed. |
| `ColorPalette/ty-monster-dungeons-22-32x.png` | **Toby_Yasha** | [TY — Monster Dungeons 22 — Lospec](https://lospec.com/palette-list/ty-monster-dungeons-22) | Lospec identifies Toby_Yasha as the creator. No explicit redistribution license for the local PNG was established on the reviewed page. | `HOLD—LICENSE UNVERIFIED` | Do not bundle the PNG until the license is confirmed. |

### 2.4 Pixel Clusters Shading

| Local path / files | Creator / publisher | Original source | License / source statement | Status | Attribution / notes |
|---|---|---|---|---|---|
| `Pixel Clusters Shading/Cluster sketching and painting.png`; `Pixel Clusters Shading/Cluster sketching and painting 2.png` | **Pedro Medeiros (Saint11)** | [2 — Cluster Sketching and Painting](https://saint11.art/pixel_art_articles/article2/) · [Saint11Tutorials repository](https://github.com/saint11/Saint11Tutorials) | Saint11's tutorial repository states **CC BY 4.0** for the tutorials. The local filenames correspond to the named tutorial. | `BUNDLE-CANDIDATE` | Credit Pedro Medeiros / Saint11 and link [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). |
| `Pixel Clusters Shading/what-is-pixel-clusters-in-pixel-art_261030172715.jpg` | **TourBoxTech** (publisher/source page; original image artist not separately identified) | [How to Draw Pixel Art — TourBoxTech](https://www.tourboxtech.com/en/news/how-to-draw-pixel-art.html) | The article is identifiable, but no redistribution license for the embedded image was found. | `HOLD—LICENSE UNVERIFIED` | Do not attribute the embedded artwork to TourBoxTech as its original artist unless the page establishes that. Cite TourBoxTech as the source page only. |
| `Pixel Clusters Shading/Basic Shading.png`; `Pixel Clusters Shading/51-Tree.gif` | Not established | No file-specific source or license was identifiable from the supplied archive. | Unverified. | `HOLD—SOURCE MAPPING UNVERIFIED` | The earlier list names Raymond Schlitter, but the supplied files do not prove which of these images, if any, are his. |

### 2.5 UI

| Local path / files | Creator | Original source | License / source statement | Status | Attribution / notes |
|---|---|---|---|---|---|
| `UI/16x16.png`; `UI/32x32.png`; `UI/64x64.png` | **Clockwork Raven** | [Raven Fantasy Pixel Art Icons — Clockwork Raven](https://clockworkraven.itch.io/raven-fantasy-icons) · [Raven Fantasy GUI and Interface pack](https://clockworkraven.itch.io/raven-fantasy-pixel-art-icons-hd-ui-and-interface) | The product pages allow use/modification in projects but prohibit distributing or selling the asset as a separate product without the creator's permission. | `DO-NOT-BUNDLE` | The 16×16, 32×32 and 64×64 formats match the creator's described pack. Keep source metadata only; do not include the image files in the repository/Skill ZIP without permission. The reviewed terms did not clearly address AI-reference use, so obtain permission before feeding the files to an AI agent. |

### 2.6 Material Rendering

| Local path / files | Creator listed in the supplied credit sheet | Original source | License / source statement | Status | Attribution / notes |
|---|---|---|---|---|---|
| `Material Rendering/texturing.png`; `Material Rendering/Material 1.jpg`; `Material Rendering/Material 2.jpg`; `Material Rendering/rendering.jpg` | The supplied credit sheet lists **PENU31** and **Wolf Kayla**, but does not map either person to a specific file. | No exact artwork/source page was identified from the filenames and supplied ZIP. | No license or redistribution permission was established. | `HOLD—SOURCE MAPPING UNVERIFIED` | Keep PENU31 and Wolf Kayla as leads to verify, not as confirmed attribution for every file in this folder. Do not bundle until each image is traced to its creator and license. |

### 2.7 VFX

| Local path / files | Creator | Original source | License / source statement | Status | Attribution / notes |
|---|---|---|---|---|---|
| `VFX/FREE_20+_VFX_Pixel_Art_Asset_Pack/*` | **ThePixelGame** | The included `README.txt` identifies ThePixelGame as creator and contains the pack's license. A canonical product URL was not present in the supplied files and was not independently established. | The included README permits personal/commercial game use and modification, but prohibits reselling the assets as standalone files, redistributing the original files, or re-uploading the pack. | `DO-NOT-BUNDLE` | Preserve the README as source documentation. Do not bundle the original images in the public repository or Skill ZIP. The README does not state a specific AI-reference permission. |
| `VFX/Smoke N Dust 03/SmokeNDust P03 VFX 1.png` through `SmokeNDust P03 VFX 5.png` | **pimen** | [Smoke n Dust 03 — pimen](https://pimen.itch.io/smoke-n-dust-03) | The page permits personal/commercial use and modification but explicitly prohibits reselling or redistributing the sprites. | `DO-NOT-BUNDLE` | Keep the source URL and creator credit; do not include the original sprite files in the repository/Skill ZIP without written permission. The page does not clearly state whether AI-reference input is permitted. |
| `VFX/Mega Pack VFX RPG Lite/Arcane Beam.png`; `Explosion.png`; `Fireball.png`; `Ice Shatter.png`; `Meteor Impact.png`; `Tidal Wave.png` | **IceMaan** | [Free 160 Pixel Art Effects — IceMaan](https://icemaan.itch.io/free-500-pixel-art-effects) | The product page says the pack may be used and modified in projects but may not be resold or redistributed as an asset pack or uploaded to another asset store or an **AI training set**. The downloadable archive is named `Mega Pack VFX RPG Lite.rar`, matching the local folder. | `DO-NOT-BUNDLE` | Do not redistribute the image files in Pixelsmith's Skill ZIP. The page expressly prohibits AI-training-set uploads; it does not precisely define whether live, retrieval-based visual reference during generation is included. Do not feed the files to the agent until that intended AI use is clarified with IceMaan. |

## 3. Creator names from the original credit list that need normalization or more evidence

| Name in the original list | Finding | Action in this file |
|---|---|---|
| Pedro Medeiros / Saint11 | Same creator. Saint11 identifies himself as Pedro Medeiros. | Consolidated as **Pedro Medeiros (Saint11)**. |
| Slynyrd / Raymond Schlitter | Same creator. Slynyrd's About page identifies Slynyrd as the artist name of Raymond Schlitter. | Consolidated as **Slynyrd (Raymond Schlitter)**. |
| penusbmic | Byline visible in `Anti.jpg` and `RunTips.jpg`. | Credited at file level, but license still unverified. |
| Kendrick ML | Matched to the `Metroidvania - Roguelike Tamplate` folder. | Credited with original creator Hayden Zegley and CC BY 4.0 terms. |
| CreativeKind | No file-level match could be established from the supplied ZIP. | Keep as a pending source lead; do not attribute any current file without identifying the matching artwork. |
| PENU31 / Wolf Kayla | Names appear under Material Rendering in the old list, but no file-to-creator mapping or source URL was supplied or verified. | Keep as pending attribution leads only. |
| tourboxtech | The local pixel-cluster explainer appears to originate from a TourBoxTech article; original image artist is not separately identified. | Cite TourBoxTech as source publisher, not confirmed image artist. |
| TrashBoat93 / The Flavare | Matched to `Autumn Tree.png` and the Mondstadt folders respectively. | Their different terms are recorded separately above. |
| pimen / ThePixelGame / IceMaan | Matched to three different VFX packs. | Their licenses are recorded separately; all prohibit redistribution of the original asset files. |
| Paleto / Kerrie Lake / Rexsarus / Toby_Yasha | Matched to the five local palette images using their individual Lospec palette pages. | License status is recorded per palette; only Paleto's Cyberpunk/Neon City palette has a verified CC0 statement in the linked creator product page. |

## 4. Important handling rules for Pixelsmith

1. Do not infer permission from a free download, public visibility, a creator name, or a site's general terms.
2. A license that permits use of an asset in a game does not automatically permit repackaging the original PNG/GIF in Pixelsmith's repository or Skill ZIP.
3. Do not treat `INSPIRATION ONLY` as permission for AI input. Where AI-related terms are absent or ambiguous, record the uncertainty and obtain the creator's permission before feeding the image to an AI agent.
4. For `CC BY 4.0` items, retain attribution, identify the source, link the license, and indicate modifications. For CC0 items, keep courtesy attribution even though it is not required.
5. Keep each asset's original license/readme evidence with the source archive. Do not replace it with this summary.
6. `CREDITS.md` is a human-readable attribution summary. `visual-index.md` remains the machine-readable/task-routing catalog and must separately record each file's `Source / Creator`, `License`, `Redistribution`, and `Permission Evidence`.

## 5. Sources consulted

- [Saint11 — Pixel Art Tutorials](https://saint11.org/blog/pixel-art-tutorials/)
- [Saint11Tutorials — GitHub (CC BY 4.0 statement)](https://github.com/saint11/Saint11Tutorials)
- [Saint11 — Cluster Sketching and Painting](https://saint11.art/pixel_art_articles/article2/)
- [Slynyrd — Pixelblog Catalogue](https://www.slynyrd.com/pixelblog-catalogue)
- [Slynyrd — About (artist name Raymond Schlitter)](https://www.slynyrd.com/about/)
- [Penusbmic — itch.io creator page](https://penusbmic.itch.io/)
- [LuckyLoops — Fully Animated Character Template](https://lucky-loops.itch.io/animated-character-template)
- [Kendrick ML — Roguelike / Metroidvania Template](https://xthekendrick.itch.io/roguelike-metroidvania-tamplate-all-in-1)
- [Hayden Zegley — Original Character Template](https://zegley.itch.io/2d-platformermetroidvania-asset-pack)
- [LuizMelo — Monsters Creatures Fantasy](https://luizmelo.itch.io/monsters-creatures-fantasy)
- [The Flavare — Mondstadt Theme (license and AI restriction)](https://theflavare.itch.io/mondstadt-theme-background-pixel-art)
- [TrashBoat93 — Autumn Tree](https://trashboat93.itch.io/autumn-tree)
- [Paleto — Cyberpunk / Neon City on Lospec](https://lospec.com/palette-list/cyberpunk-neon-city)
- [Paleto — Cyberpunk / Neon City license page](https://paleto.itch.io/paleto-cyberpunk-neon-city)
- [Kerrie Lake — Resurrect 32](https://lospec.com/palette-list/resurrect-32)
- [Kerrie Lake — Resurrect 64](https://lospec.com/palette-list/resurrect-64)
- [Rexsarus — RPGVania](https://lospec.com/palette-list/rpgvania)
- [Toby_Yasha — TY Monster Dungeons 22](https://lospec.com/palette-list/ty-monster-dungeons-22)
- [TourBoxTech — How to Draw Pixel Art](https://www.tourboxtech.com/en/news/how-to-draw-pixel-art.html)
- [Clockwork Raven — Raven Fantasy Icons](https://clockworkraven.itch.io/raven-fantasy-icons)
- [Clockwork Raven — Raven Fantasy GUI and Interface](https://clockworkraven.itch.io/raven-fantasy-pixel-art-icons-hd-ui-and-interface)
- [pimen — Smoke n Dust 03](https://pimen.itch.io/smoke-n-dust-03)
- [IceMaan — Free 160 Pixel Art Effects](https://icemaan.itch.io/free-500-pixel-art-effects)

---

**Unresolved before public packaging:** all rows marked `DO-NOT-BUNDLE`, `AI-USE-RESTRICTED`, `HOLD—LICENSE UNVERIFIED`, or `HOLD—SOURCE MAPPING UNVERIFIED`. The owner should either remove those image files from the distributable Skill package, replace them with independently licensed material, or obtain explicit permission from the relevant rights holder.
