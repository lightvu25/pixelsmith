"""Wave 6 (WP6.2) Python-side Unity Importer Contract Tests.

Verifies that Pixelsmith exported sheets (`NAME.json`) and layered manifests (`manifest.json`)
satisfy every contract expected by `unity/Editor/PixelsmithPostprocessor.cs`,
`unity/Editor/PixelsmithLayeredImporter.cs`, and `unity/Editor/PixelsmithClipBuilder.cs`.
"""
from __future__ import annotations

import json
from pathlib import Path

from pixelsmith.anim import build_with_resolved

ROOT = Path(__file__).resolve().parent.parent


def test_unity_package_and_editor_scripts_structure():
    """Unity package manifest, asmdefs, upgraded ISpriteEditorDataProvider importer, and EditMode tests exist."""
    pkg = json.loads((ROOT / "unity" / "package.json").read_text(encoding="utf-8"))
    assert pkg["name"] == "com.pixelsmith.unity"
    assert "com.unity.2d.sprite" in pkg["dependencies"]

    asm = json.loads((ROOT / "unity" / "Editor" / "Pixelsmith.Editor.asmdef").read_text(encoding="utf-8"))
    assert "Unity.2D.Sprite.Editor" in asm["references"]

    post_cs = (ROOT / "unity" / "Editor" / "PixelsmithPostprocessor.cs").read_text(encoding="utf-8")
    assert "ISpriteEditorDataProvider" in post_cs
    assert "ISpriteNameFileIdDataProvider" in post_cs
    assert "importer.spritesheet" not in post_cs  # Obsolete API fully removed!

    layered_cs = (ROOT / "unity" / "Editor" / "PixelsmithLayeredImporter.cs").read_text(encoding="utf-8")
    assert "pixelsmith-layer-manifest/1" in layered_cs
    assert "pivot_norm_unity" in layered_cs
    assert "Debug.LogError" in layered_cs

    clip_cs = (ROOT / "unity" / "Editor" / "PixelsmithClipBuilder.cs").read_text(encoding="utf-8")
    assert "ExpandPlaybackSequence" in clip_cs
    assert "sortingOrder" in clip_cs
    assert "AnimationUtility.SetAnimationEvents" in clip_cs

    assert (ROOT / "unity" / "Tests" / "Editor" / "Pixelsmith.Editor.Tests.asmdef").is_file()
    assert (ROOT / "unity" / "Tests" / "Editor" / "PixelsmithImporterTests.cs").is_file()


def test_unity_manifest_and_sheet_contract_on_target_rigs(tmp_path: Path):
    """Exported `sword_slash` and `claw_strike_vslice` bundles satisfy all Unity importer contracts."""
    for spec_rel, expected_layers, expected_events in (
        ("examples/player_rigged/anims/sword_slash/spec.json", 3, {"swing", "hit"}),
        ("examples/tree_enemy_remediated/anims/claw_strike_vslice/spec.json", 5, set()),
    ):
        out_dir = tmp_path / Path(spec_rel).parent.name
        summary, spec, frames, _ = build_with_resolved(str(ROOT / spec_rel), out_dir=str(out_dir))

        # 1. Verify flat sheet JSON contract (PixelsmithPostprocessor.cs)
        sheet_json = json.loads(Path(summary["files"]["json"]).read_text(encoding="utf-8"))
        assert sheet_json["meta"]["app"] == "pixelsmith"
        assert sheet_json["meta"]["size"]["w"] > 0
        assert sheet_json["meta"]["size"]["h"] > 0
        assert len(sheet_json["frames"]) == len(frames)
        assert sheet_json["meta"]["pixelsmith"]["ppu"] > 0

        # 2. Verify layered manifest contract (PixelsmithLayeredImporter.cs + PixelsmithClipBuilder.cs)
        manifest = json.loads(Path(summary["files"]["manifest"]).read_text(encoding="utf-8"))
        assert manifest["schema"] == "pixelsmith-layer-manifest/1"
        assert manifest["app"] == "pixelsmith"
        assert manifest["ppu"] > 0
        assert len(manifest["pivot_norm_unity"]) == 2
        assert len(manifest["layers"]) == expected_layers
        # Strictly ascending z order & opacity == 255
        zs = [l["z"] for l in manifest["layers"]]
        assert zs == sorted(zs) and len(set(zs)) == len(zs)
        assert all(l["opacity"] == 255 for l in manifest["layers"])

        seen_events = set()
        for fr in manifest["frames"]:
            assert fr["duration_ms"] > 0
            assert (out_dir / fr["flattened_png"]).is_file()
            for l in manifest["layers"]:
                assert (out_dir / fr["layer_pngs"][l["id"]]).is_file()
            seen_events.update(fr.get("events") or [])
        assert expected_events.issubset(seen_events)
