"""Tests for Wave 3 presets, `pixelsmith motion init|check|bake` CLI, and §9.4 bake parity."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pixelsmith.anim import load_spec, resolve_frames
from pixelsmith.cli import main as cli_main
from pixelsmith.layers import verify_isolated_layer_replay
from pixelsmith.motion_ops import bake_motion_to_patches
from pixelsmith.motion_plan import MOTION_PLAN_SCHEMA
from pixelsmith.profiles import inspect_spec_for_routing
from pixelsmith.templates import MOTION_LAYER_PROFILES, init_motion_plan_for_spec


def _setup_player_bench(tmp_path: Path) -> tuple[Path, Path]:
    ws = tmp_path / "ws"
    pr = ws / "player_rigged"
    shutil.copytree(ROOT / "examples" / "player_rigged", pr)
    ss_spec = pr / "anims" / "sword_slash" / "spec.json"
    return ws, ss_spec


def test_all_7_presets_and_routing_metadata(tmp_path: Path):
    ws, ss_spec = _setup_player_bench(tmp_path)
    assert inspect_spec_for_routing(ss_spec)["has_motion_plan"] is False

    sp = load_spec(str(ss_spec), workspace_root=str(ws))
    vp = json.loads((ws / "player_rigged" / "visual_plan.json").read_text(encoding="utf-8"))
    expected = (
        "idle",
        "walk",
        "run",
        "jump",
        "attack",
        "attack_hero",
        "attack_enemy",
        "hurt",
        "death",
        "power_up",
        "custom",
    )
    assert set(expected) == set(MOTION_LAYER_PROFILES.keys())
    for preset in expected:
        plan = init_motion_plan_for_spec(sp, preset=preset, visual_plan=vp)
        assert plan["schema"] == MOTION_PLAN_SCHEMA
        assert plan["operators"], f"preset {preset} produced empty operators"
        # Rigid part `sword` (metal) must never receive non-rigid ops
        for op in plan["operators"]:
            if op.get("kind") in ("anchored_shear", "squash_stretch", "wave_ripple"):
                assert op.get("part") != "sword"


def test_cli_motion_init_check_and_rigid_veto_exit_code(tmp_path: Path, capsys):
    ws, ss_spec = _setup_player_bench(tmp_path)

    # 1. pixelsmith motion init --preset attack --attach --json
    rc = cli_main([
        "motion", "init", str(ss_spec),
        "--preset", "attack", "--attach",
        "--workspace-root", str(ws), "--json",
    ])
    assert rc == 0
    out_init = json.loads(capsys.readouterr().out)
    assert out_init["attached"] is True
    assert inspect_spec_for_routing(ss_spec)["has_motion_plan"] is True

    # 2. pixelsmith motion check --json
    rc_chk = cli_main([
        "motion", "check", str(ss_spec),
        "--workspace-root", str(ws), "--json",
    ])
    assert rc_chk == 0
    out_chk = json.loads(capsys.readouterr().out)
    assert out_chk["tier1_invariants"]["state"] == "PASS"

    # 3. Rigid-material veto on `sword` returns non-zero error exit code
    mp_path = ss_spec.parent / "motion_plan.json"
    mp_path.write_text(json.dumps({
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "operators": [{
            "id": "bad_sword_bend",
            "kind": "anchored_shear",
            "part": "sword",
            "axis": "y",
            "anchor_edge": "left",
            "anchor_lock_lines": 2,
            "frame_q": {"f2": 1},
        }],
    }), encoding="utf-8")
    rc_bad = cli_main(["motion", "check", str(ss_spec), "--workspace-root", str(ws)])
    capsys.readouterr()
    assert rc_bad == 2


    # 4. Fallback on M2/M1 rig without soft parts emits schema-valid non-empty cycle_driver
    b17_sp = load_spec(str(ROOT / "evals" / "benchmark_v3" / "pilot_12" / "B17" / "spec.json"), workspace_root=str(ROOT))
    no_soft_plan = init_motion_plan_for_spec(b17_sp, preset="idle")
    assert no_soft_plan["operators"][0]["kind"] == "cycle_driver" and no_soft_plan["operators"][0]["offsets"]
    flat_sp = load_spec(str(ROOT / "examples" / "slime" / "anims" / "idle" / "spec.json"), workspace_root=str(ROOT))
    flat_plan = init_motion_plan_for_spec(flat_sp, preset="idle")
    assert flat_plan["operators"][0]["kind"] == "squash_stretch"


def test_motion_bake_four_parity_checks_and_cli(tmp_path: Path, capsys):
    ws, ss_spec = _setup_player_bench(tmp_path)
    ss_dir = ss_spec.parent
    # Strip manual scarf move_part lines so live spring+shear+override_patch runs cleanly
    for pf in ss_dir.glob("*.patch"):
        kept = [ln for ln in pf.read_text(encoding="utf-8").splitlines() if not ln.strip().startswith("move_part scarf")]
        pf.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    (ss_dir / "overrides").mkdir(exist_ok=True)
    (ss_dir / "overrides" / "f4_override.patch").write_text("layer bg_scarf_arm\nown scarf\nset 10,27 2\n", encoding="utf-8")
    raw_sp = json.loads(ss_spec.read_text(encoding="utf-8"))
    raw_sp["motion_plan"] = "motion_plan.json"
    for fr in raw_sp["frames"]:
        if fr["id"] == "f4":
            fr["override_patch"] = "overrides/f4_override.patch"
    ss_spec.write_text(json.dumps(raw_sp, indent=2), encoding="utf-8")
    (ss_dir / "motion_plan.json").write_text(json.dumps({
        "schema": MOTION_PLAN_SCHEMA,
        "execution_profile": "character_action",
        "operators": [
            {
                "id": "scarf_whip",
                "kind": "spring_follow",
                "driver_part": "torso",
                "axis": "y",
                "omega0": 14.0,
                "zeta_rel": 0.16,
                "zeta_drag": 0.16,
                "gain": 2.0,
                "max_disp_px": 2,
                "hysteresis_px": 0.25,
                "dt_q_ms": 5.0,
                "events": [{"trigger_event": "hit", "offset_ms": 0.0, "amp": -220.0, "tau_s": 0.12, "recurrence": "one_shot"}],
            },
            {
                "id": "scarf_shear",
                "kind": "anchored_shear",
                "part": "scarf",
                "target_layer": "bg_scarf_arm",
                "source_spring_id": "scarf_whip",
                "axis": "y",
                "anchor_edge": "right",
                "anchor_lock_lines": 3,
                "curve": "quadratic",
                "layer_collision": "forbid",
            },
        ],
    }), encoding="utf-8")

    live_sp = load_spec(str(ss_spec), workspace_root=str(ws))
    live_frames = resolve_frames(live_sp)

    baked_dir = ws / "player_rigged" / "anims" / "sword_slash_baked"
    rc = cli_main([
        "motion", "bake", str(ss_spec),
        "--out-dir", str(baked_dir),
        "--workspace-root", str(ws), "--json",
    ])
    assert rc == 0
    bake_meta = json.loads(capsys.readouterr().out)

    # Mandatory §9.4 Check 1 & 2: 0px RGBA (composite + per-layer) and 0px part/segment ownership diff
    assert bake_meta["rgba_diff_px"] == 0
    assert bake_meta["ownership_diff_px"] == 0
    assert "provenance-lossy" in bake_meta["provenance_warning"].lower() or "root_origin_xy" in bake_meta["provenance_warning"]

    baked_sp = load_spec(bake_meta["baked_spec"], workspace_root=str(ws))
    assert getattr(baked_sp, "motion_plan", None) is None
    baked_frames = resolve_frames(baked_sp)

    # §9.4 Check 3: Exact frame count, durations, events, loop, direction timing parity
    assert len(baked_frames) == len(live_frames)
    assert baked_sp.loop == live_sp.loop and baked_sp.direction == live_sp.direction
    for lf, bf in zip(live_frames, baked_frames):
        assert bf.spec.id == lf.spec.id
        assert bf.spec.duration_ms == lf.spec.duration_ms
        assert bf.spec.events == lf.spec.events
        assert np.array_equal(bf.grid.data, lf.grid.data)
        for lid in live_sp.layers_spec.layers_by_id:
            assert np.array_equal(bf.m2_state.layer_colors[lid], lf.m2_state.layer_colors[lid])
            assert np.array_equal(bf.m2_state.layer_parts[lid], lf.m2_state.layer_parts[lid])
            assert np.array_equal(bf.m2_state.layer_segments[lid], lf.m2_state.layer_segments[lid])

    # §9.4 Check 4: --hide-layer isolation replay passes cleanly on baked output
    _iso, replay_f = verify_isolated_layer_replay(baked_sp, baked_frames, ["fg_weapon_arm"])
    assert replay_f == []


def test_cli_motion_check_propagates_choreo_grip_contracts_positive_and_negative(tmp_path: Path, capsys):
    ws, ss_spec = _setup_player_bench(tmp_path)

    # Positive: B20 with choreography.json grip_contacts must evaluate Tier 2 PASS (not INDETERMINATE!)
    rc_ok = cli_main(["motion", "check", str(ss_spec), "--workspace-root", str(ws), "--json"])
    assert rc_ok == 0
    rep_ok = json.loads(capsys.readouterr().out)
    assert rep_ok["tier2_contracts"]["state"] == "PASS"
    assert not any(c.get("check") == "grip-contact-insufficient" for c in rep_ok["indeterminate_checks"])

    # Negative: detach sword far away in f2 -> motion check MUST fail Tier 2 with grip-contact-insufficient!
    f2_p = ss_spec.parent / "f2.patch"
    f2_p.write_text(
        f2_p.read_text(encoding="utf-8") + "\nlayer fg_weapon_arm\nmove_part sword by 6,-5 --self-only\n",
        encoding="utf-8",
    )
    rc_fail = cli_main(["motion", "check", str(ss_spec), "--workspace-root", str(ws), "--json"])
    assert rc_fail == 2
    rep_fail = json.loads(capsys.readouterr().out)
    assert rep_fail["tier2_contracts"]["state"] == "FAIL"
    assert any(f["code"] == "grip-contact-insufficient" and f.get("frame") == "f2" for f in rep_fail["findings"])
