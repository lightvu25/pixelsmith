"""Engine-Agnostic Portable Sprite Sheet (`NAME.json`) and Layered Manifest (`manifest.json`) Contract Tests.

Verifies that Pixelsmith exported sheets and layered manifests satisfy structural,
z-ordering, pivot, frame-duration, and animation-event contracts for portable multi-engine handoff.
"""
from __future__ import annotations

import json
from pathlib import Path

from pixelsmith.anim import build_with_resolved

ROOT = Path(__file__).resolve().parent.parent


def test_portable_manifest_and_sheet_contract_on_target_rigs(tmp_path: Path):
    """Exported `sword_slash` and `claw_strike_vslice` bundles satisfy portable sheet and manifest contracts."""
    for spec_rel, expected_layers, expected_events in (
        ("examples/player_rigged/anims/sword_slash/spec.json", 3, {"swing", "hit"}),
        ("examples/tree_enemy_remediated/anims/claw_strike_vslice/spec.json", 5, set()),
    ):
        out_dir = tmp_path / Path(spec_rel).parent.name
        summary, spec, frames, _ = build_with_resolved(str(ROOT / spec_rel), out_dir=str(out_dir))

        # 1. Verify portable flat sprite sheet JSON contract
        sheet_json = json.loads(Path(summary["files"]["json"]).read_text(encoding="utf-8"))
        assert sheet_json["meta"]["app"] == "pixelsmith"
        assert sheet_json["meta"]["size"]["w"] > 0
        assert sheet_json["meta"]["size"]["h"] > 0
        assert len(sheet_json["frames"]) == len(frames)
        assert sheet_json["meta"]["pixelsmith"]["ppu"] > 0

        # 2. Verify portable layered manifest contract (`pixelsmith-layer-manifest/1`)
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
