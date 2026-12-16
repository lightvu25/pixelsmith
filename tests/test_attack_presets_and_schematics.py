"""Tests for Task 6A: High-to-low attack choreography, hit-stop timing, run loop seams, and VR-006/VR-007 schematics."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from pixelsmith.anim import load_spec, resolve_frames
from pixelsmith.ref_intel import pick_visual_references
from pixelsmith.rig25d import draft_rig25d_animation, init_rig25d, validate_rig25d
from pixelsmith.templates import TEMPLATES


@pytest.mark.parametrize("archetype", ["humanoid", "heavy_boss", "quadruped", "slime_blob"])
def test_rig25d_attack_high_to_low_reach_smear_decay_and_hitstop(tmp_path: Path, archetype: str):
    ws = tmp_path / f"ws_{archetype}"
    ws.mkdir()
    (ws / ".git").mkdir()
    rig = init_rig25d(archetype=archetype, canvas_size=(64, 64))
    val = validate_rig25d(rig)
    assert val["ik_ok"] is True, f"{archetype} attack/run preset failed IK reachability: {val['unreachable_count']}"

    # Verify high-to-low arc in attack keyframes: anticipation driver Y > strike driver Y, and outward reach extends >= 1.35x
    atk_keys = rig["actions"]["attack"]
    drv = "hand_r" if "hand_r" in rig["ik_chains"] else ("fore_r" if "fore_r" in rig["ik_chains"] else "pseudopod_r")
    k_neut = atk_keys[0]
    k_ant = next(k for k in atk_keys if k.get("phase") == "anticipation")
    k_str = next(k for k in atk_keys if k.get("phase") == "strike")

    y_ant = float(k_ant["ik_targets"][drv][1]) + float(k_ant["root_offset"][1])
    y_str = float(k_str["ik_targets"][drv][1]) + float(k_str["root_offset"][1])
    assert y_ant > y_str + 6.0, f"{archetype}.attack must swing high-to-low (ant y={y_ant}, strike y={y_str})"

    x_neut = float(k_neut["ik_targets"][drv][0]) + float(k_neut["root_offset"][0])
    x_str = float(k_str["ik_targets"][drv][0]) + float(k_str["root_offset"][0])
    assert x_str >= 1.35 * x_neut, f"{archetype}.attack outward reach {x_str} < 1.35x neutral {x_neut}"

    rig_p = ws / "rig.json"
    rig_p.write_text(json.dumps(rig, indent=2), encoding="utf-8")
    out_dir = ws / "attack"
    rep = draft_rig25d_animation(rig_p, action="attack", out_dir=out_dir, frames=12)

    # Verify crunchy VFX smear fan + splash/serrated decay + asymmetric ~2x hit-stop timing
    spec_raw = json.loads((out_dir / "spec.json").read_text(encoding="utf-8"))
    durs = [int(f["duration_ms"]) for f in spec_raw["frames"]]
    assert min(durs) <= 65, f"{archetype}.attack missing fast smear frame (min_dur={min(durs)}ms)"
    assert max(durs) >= 2.0 * min(durs), f"{archetype}.attack missing ~2x hit-stop ratio (durs={durs})"

    all_patches = "\n".join(Path(p).read_text(encoding="utf-8") for p in rep["patches"])
    assert "vfx_smear_fan" in all_patches
    assert "style serrated" in all_patches
    assert "style splash" in all_patches
    assert "style pushoff" in all_patches
    assert len(rep["vfx_frames"]) >= 2

    # Template attack hints mention smear fan / high-to-low / hit-stop
    atk_text = " ".join(desc for desc, _, _ in TEMPLATES["attack"]["frames"]).lower()
    assert "high" in atk_text and "low" in atk_text and ("smear" in atk_text or "hit-stop" in atk_text)


@pytest.mark.parametrize("archetype", ["humanoid", "quadruped"])
def test_rig25d_run_loop_seam_clean(tmp_path: Path, archetype: str):
    ws = tmp_path / f"ws_run_{archetype}"
    ws.mkdir()
    (ws / ".git").mkdir()
    rig = init_rig25d(archetype=archetype, canvas_size=(64, 64))
    assert validate_rig25d(rig)["ik_ok"] is True
    rig_p = ws / "rig.json"
    rig_p.write_text(json.dumps(rig, indent=2), encoding="utf-8")
    out_dir = ws / "run"
    draft_rig25d_animation(rig_p, action="run", out_dir=out_dir, frames=12)

    spec = load_spec(str(out_dir / "spec.json"), workspace_root=str(ws))
    frames = resolve_frames(spec)
    n = len(frames)
    rates = []
    for i in range(n):
        a = frames[i].grid.data
        b = frames[(i + 1) % n].grid.data
        union = int(((a >= 0) | (b >= 0)).sum())
        diff = int((a != b).sum())
        rates.append(diff / max(1, union))
    internal_max = max(rates[:-1])
    seam_rate = rates[-1]
    assert seam_rate <= internal_max + 0.02, (
        f"{archetype}.run loop seam spike: seam={seam_rate:.3f} > internal_max={internal_max:.3f}"
    )


def test_vr006_and_vr007_schematics_generated_indexed_and_picked():
    repo_root = Path(__file__).resolve().parents[1]
    vr6 = repo_root / "skills" / "pixelsmith" / "references" / "visual" / "Animation Principles" / "VR-006_crunchy_attack_high_to_low_smear.png"
    vr7 = repo_root / "skills" / "pixelsmith" / "references" / "visual" / "Pixel Clusters Shading" / "VR-007_pixel_detail_density_and_normal_shading.png"
    assert vr6.is_file(), f"missing {vr6}"
    assert vr7.is_file(), f"missing {vr7}"

    idx_p = repo_root / "skills" / "pixelsmith" / "references" / "visual-index.md"
    picked_atk = pick_visual_references(
        "high to low crunchy sword attack smear fan and hit-stop",
        index_path=idx_p,
        max_results=3,
    )
    assert any(r["id"] == "VR-006" and r["redistribution"] == "Explicitly confirmed" for r in picked_atk["matches"]), (
        f"VR-006 not picked: {picked_atk}"
    )

    picked_det = pick_visual_references(
        "pixel detail density clusters and normal map shading",
        index_path=idx_p,
        max_results=3,
    )
    assert any(r["id"] == "VR-007" and r["redistribution"] == "Explicitly confirmed" for r in picked_det["matches"]), (
        f"VR-007 not picked: {picked_det}"
    )
