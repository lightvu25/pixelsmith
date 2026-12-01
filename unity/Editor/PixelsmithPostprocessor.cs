// Pixelsmith Unity importer.
//
// When a PNG has a sidecar JSON with the same name written by `pixelsmith anim build`
// (meta.app == "pixelsmith"), this applies pixel-art import settings and slices the
// sprite sheet into one sprite per frame. Delete the JSON to opt a texture out.
//
// NOTE: written without access to a Unity install; it has not been compiled by the
// repository's CI. If it fails to compile or import on your Unity version, please open an issue.
#if UNITY_EDITOR
using System;
using System.IO;
using UnityEditor;
using UnityEngine;

namespace Pixelsmith.Editor
{
    [Serializable] public class PsRect { public int x; public int y; public int w; public int h; }
    [Serializable] public class PsFrame { public string filename; public PsRect frame; public int duration; }
    [Serializable] public class PsSize { public int w; public int h; }
    [Serializable] public class PsExtra { public int cellWidth; public int cellHeight; public int columns; public int ppu = 16; public string pivot = "bottom"; }
    [Serializable] public class PsMeta { public string app; public PsSize size; public PsExtra pixelsmith; }
    [Serializable] public class PsSheet { public PsFrame[] frames; public PsMeta meta; }

    public class PixelsmithPostprocessor : AssetPostprocessor
    {
        private void OnPreprocessTexture()
        {
            string jsonPath = Path.ChangeExtension(assetPath, ".json");
            if (!File.Exists(jsonPath)) return;

            PsSheet sheet;
            try { sheet = JsonUtility.FromJson<PsSheet>(File.ReadAllText(jsonPath)); }
            catch (Exception) { return; }
            if (sheet == null || sheet.meta == null || sheet.meta.app != "pixelsmith") return;
            if (sheet.frames == null || sheet.frames.Length == 0 || sheet.meta.size == null) return;

            var importer = (TextureImporter)assetImporter;
            int ppu = sheet.meta.pixelsmith != null && sheet.meta.pixelsmith.ppu > 0 ? sheet.meta.pixelsmith.ppu : 16;
            string pivotName = sheet.meta.pixelsmith != null ? sheet.meta.pixelsmith.pivot : "bottom";
            Vector2 pivot = pivotName == "center" ? new Vector2(0.5f, 0.5f) : new Vector2(0.5f, 0f);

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

            string baseName = Path.GetFileNameWithoutExtension(assetPath);
            int sheetHeight = sheet.meta.size.h;
            var metas = new SpriteMetaData[sheet.frames.Length];
            for (int i = 0; i < metas.Length; i++)
            {
                PsRect f = sheet.frames[i].frame;
                metas[i] = new SpriteMetaData
                {
                    name = baseName + "_" + i,
                    // Unity's texture origin is bottom-left; the sheet's is top-left.
                    rect = new Rect(f.x, sheetHeight - f.y - f.h, f.w, f.h),
                    alignment = (int)SpriteAlignment.Custom,
                    pivot = pivot
                };
            }
#pragma warning disable 618 // TextureImporter.spritesheet is obsolete in newer Unity versions but still works.
            importer.spritesheet = metas;
#pragma warning restore 618
        }
    }
}
#endif
