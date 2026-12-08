// Pixelsmith Unity sprite-sheet importer (ISpriteEditorDataProvider).
//
// When a PNG has a sidecar JSON with the same name written by `pixelsmith anim build`
// (meta.app == "pixelsmith"), this applies pixel-art import settings and slices the
// sprite sheet into one sprite per frame (`NAME_0`, `NAME_1`, ...) while preserving
// deterministic Sprite GUIDs (`ISpriteNameFileIdDataProvider`) across re-imports.
// Delete the sidecar `.json` to opt a texture out.
#if UNITY_EDITOR
using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEditor.U2D.Sprites;
using UnityEngine;

namespace Pixelsmith.Editor
{
    [Serializable] public class PsRect { public int x; public int y; public int w; public int h; }
    [Serializable] public class PsFrame { public string filename; public PsRect frame; public int duration; }
    [Serializable] public class PsSize { public int w; public int h; }
    [Serializable] public class PsEvent { public int frame; public string name; }
    [Serializable] public class PsFrameTag { public string name; public int from; public int to; public string direction; }
    [Serializable]
    public class PsExtra
    {
        public int cellWidth;
        public int cellHeight;
        public int columns;
        public int ppu = 16;
        public string pivot = "bottom";
        public bool loop = true;
        public PsEvent[] events;
    }
    [Serializable]
    public class PsMeta
    {
        public string app;
        public string version;
        public string image;
        public PsSize size;
        public PsFrameTag[] frameTags;
        public PsExtra pixelsmith;
    }
    [Serializable] public class PsSheet { public PsFrame[] frames; public PsMeta meta; }

    public class PixelsmithPostprocessor : AssetPostprocessor
    {
        public static Vector2 PivotFromName(string pivotName)
        {
            if (string.Equals(pivotName, "center", StringComparison.OrdinalIgnoreCase))
                return new Vector2(0.5f, 0.5f);
            if (string.Equals(pivotName, "top", StringComparison.OrdinalIgnoreCase))
                return new Vector2(0.5f, 1.0f);
            return new Vector2(0.5f, 0.0f);
        }

        private void OnPreprocessTexture()
        {
            string jsonPath = Path.ChangeExtension(assetPath, ".json");
            if (!File.Exists(jsonPath)) return;

            PsSheet sheet;
            try
            {
                sheet = JsonUtility.FromJson<PsSheet>(File.ReadAllText(jsonPath));
            }
            catch (Exception ex)
            {
                Debug.LogError($"[Pixelsmith] Failed to parse sidecar JSON '{jsonPath}': {ex.Message}");
                return;
            }
            if (sheet == null || sheet.meta == null || sheet.meta.app != "pixelsmith") return;
            if (sheet.frames == null || sheet.frames.Length == 0 || sheet.meta.size == null)
            {
                Debug.LogError($"[Pixelsmith] Invalid sprite sheet metadata in '{jsonPath}': missing frames or meta.size.");
                return;
            }
            if (sheet.meta.size.w <= 0 || sheet.meta.size.h <= 0)
            {
                Debug.LogError($"[Pixelsmith] Invalid sheet dimensions ({sheet.meta.size.w}x{sheet.meta.size.h}) in '{jsonPath}'.");
                return;
            }

            var importer = (TextureImporter)assetImporter;
            int ppu = sheet.meta.pixelsmith != null && sheet.meta.pixelsmith.ppu > 0 ? sheet.meta.pixelsmith.ppu : 16;
            string pivotName = sheet.meta.pixelsmith != null ? sheet.meta.pixelsmith.pivot : "bottom";
            Vector2 pivot = PivotFromName(pivotName);

            importer.textureType = TextureImporterType.Sprite;
            importer.spriteImportMode = SpriteImportMode.Multiple;
            importer.spritePixelsPerUnit = ppu;
            importer.filterMode = FilterMode.Point;
            importer.textureCompression = TextureImporterCompression.Uncompressed;
            importer.mipmapEnabled = false;
            importer.wrapMode = TextureWrapMode.Clamp;
            importer.alphaIsTransparency = true;
            importer.npotScale = TextureImporterNPOTScale.None;
            importer.maxTextureSize = Mathf.Max(32, Mathf.NextPowerOfTwo(Mathf.Max(sheet.meta.size.w, sheet.meta.size.h)));

            ApplySpriteRectsPreservingGuids(importer, sheet, Path.GetFileNameWithoutExtension(assetPath), pivot);
        }

        internal static void ApplySpriteRectsPreservingGuids(
            TextureImporter importer,
            PsSheet sheet,
            string baseName,
            Vector2 pivot)
        {
            var factory = new SpriteDataProviderFactories();
            factory.Init();
            ISpriteEditorDataProvider dataProvider = factory.GetSpriteEditorDataProviderFromObject(importer);
            if (dataProvider == null)
            {
                Debug.LogError($"[Pixelsmith] Could not obtain ISpriteEditorDataProvider for '{importer.assetPath}'. Ensure com.unity.2d.sprite is installed.");
                return;
            }

            dataProvider.InitSpriteEditorDataProvider();
            var existingByName = new Dictionary<string, GUID>(StringComparer.Ordinal);
            SpriteRect[] existingRects = dataProvider.GetSpriteRects();
            if (existingRects != null)
            {
                for (int i = 0; i < existingRects.Length; i++)
                {
                    if (!string.IsNullOrEmpty(existingRects[i].name))
                        existingByName[existingRects[i].name] = existingRects[i].spriteID;
                }
            }

            ISpriteNameFileIdDataProvider nameFileIdProvider = dataProvider.GetDataProvider<ISpriteNameFileIdDataProvider>();
            if (nameFileIdProvider != null)
            {
                IEnumerable<SpriteNameFileIdPair> existingPairs = nameFileIdProvider.GetNameFileIdPairs();
                if (existingPairs != null)
                {
                    foreach (SpriteNameFileIdPair pair in existingPairs)
                    {
                        if (!string.IsNullOrEmpty(pair.name) && !existingByName.ContainsKey(pair.name))
                            existingByName[pair.name] = pair.GetFileGUID();
                    }
                }
            }

            int sheetHeight = sheet.meta.size.h;
            var newRects = new SpriteRect[sheet.frames.Length];
            var newPairs = new List<SpriteNameFileIdPair>(sheet.frames.Length);

            for (int i = 0; i < sheet.frames.Length; i++)
            {
                PsRect f = sheet.frames[i].frame;
                string spriteName = baseName + "_" + i;
                if (!existingByName.TryGetValue(spriteName, out GUID spriteId) || spriteId.Empty())
                    spriteId = GUID.Generate();

                // Unity texture origin is bottom-left; Pixelsmith sheet origin is top-left.
                newRects[i] = new SpriteRect
                {
                    name = spriteName,
                    spriteID = spriteId,
                    rect = new Rect(f.x, sheetHeight - f.y - f.h, f.w, f.h),
                    alignment = SpriteAlignment.Custom,
                    pivot = pivot
                };
                newPairs.Add(new SpriteNameFileIdPair(spriteName, spriteId));
            }

            dataProvider.SetSpriteRects(newRects);
            if (nameFileIdProvider != null)
                nameFileIdProvider.SetNameFileIdPairs(newPairs);
            dataProvider.Apply();
        }
    }
}
#endif
