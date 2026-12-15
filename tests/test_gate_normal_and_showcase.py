"""Tests for Task 8B: gate.py Tier-1 normal-map parity, work_order.normal_maps, and *_showcase.gif discovery."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from pixelsmith.anim import build as anim_build
from pixelsmith.gate import format_gate_report, run_gate
from pixelsmith.rig25d import draft_rig25d_animation, init_rig25d
from pixelsmith.showcase import build_showcase
from pixelsmith.spec_compiler import compile_prompt_to_work_order


def _make_deliver_rig_ws(ws: Path, *, normal_maps: bool = True, action: str = "idle") -> Path:
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)
    rig_p = ws / "rig.json"
    rig_p.write_text(json.dumps(init_rig25d(archetype="humanoid", canvas_size=(64, 64)), indent=2), encoding="utf-8")
    anim_dir = ws / "anims" / action
    draft_rig25d_animation(
        rig_p,
        action=action,
        out_dir=anim_dir,
        frames=12,
        normal_maps=normal_maps,
    )
    return anim_dir / "spec.json"


def test_gate_tier1_missing_and_corrupted_normal_maps_and_build_honors_spec(tmp_path: Path):
    ws = tmp_path / "ws_gate_norm"
    sp = _make_deliver_rig_ws(ws, normal_maps=True)

    # 1. Build diffuse-only first -> gate read-only MUST fail T1 with missing-normal-maps!
    anim_build(str(sp), workspace_root=str(ws), normal_maps=False)
    rep_miss = run_gate(sp, workspace_root=ws, profile="deliver", build_missing=False)
    assert rep_miss["overall_passed"] is False
    d0 = rep_miss["deliverables"][0]
    assert d0["tier1_state"] == "FAIL"
    assert "missing-normal-maps" in d0["codes"]

    # 2. gate --build generates normals cleanly -> full deliver PASS!
    rep_ok = run_gate(sp, workspace_root=ws, profile="deliver", build_missing=True)
    assert rep_ok["overall_passed"] is True, f"expected PASS after --build: {rep_ok}"
    assert rep_ok["deliverables"][0]["tier1_state"] == "PASS"
    assert (sp.parent / "out" / f"{sp.parent.name}_normal.png").is_file() or any(
        (sp.parent / "out").glob("*_normal.png")
    )

    # 3. Corrupt 1 alpha pixel in frame 0 normal PNG -> gate MUST fail T1 with normal-map-parity-mismatch!
    f0_norm = sorted((sp.parent / "out" / "frames").glob("*_00_normal.png"))[0]
    arr = np.array(Image.open(f0_norm).convert("RGBA"), dtype=np.uint8)
    arr[0, 0] = (128, 128, 255, 255)  # opaque pixel where diffuse (0,0) is transparent
    Image.fromarray(arr, mode="RGBA").save(f0_norm, format="PNG")

    rep_bad = run_gate(sp, workspace_root=ws, profile="deliver", build_missing=False)
    assert rep_bad["overall_passed"] is False
    d_bad = rep_bad["deliverables"][0]
    assert d_bad["tier1_state"] == "FAIL"
    assert "normal-map-parity-mismatch" in d_bad["codes"]


def test_gate_discovers_exports_showcase_gif_and_flags_blank_frame0(tmp_path: Path):
    ws = tmp_path / "ws_gate_show"
    sp = _make_deliver_rig_ws(ws, normal_maps=False)
    anim_build(str(sp), workspace_root=str(ws))

    # Place a broken blank/title-card exports/hero_showcase.gif at project root exports/
    exp_dir = ws / "exports"
    exp_dir.mkdir(exist_ok=True)
    bad_gif = exp_dir / "hero_showcase.gif"
    tc = np.full((180, 180, 3), (16, 15, 24), dtype=np.uint8)
    tc[20:160, 10:170] = (24, 23, 35)
    tc[86, 36:144] = (90, 200, 220)
    hero = tc.copy()
    hero[48:136, 54:126] = (200, 120, 150)
    Image.fromarray(tc, "RGB").save(
        bad_gif,
        save_all=True,
        append_images=[Image.fromarray(hero, "RGB")],
        duration=100,
        loop=0,
    )

    rep_fail = run_gate(sp, workspace_root=ws, profile="deliver", build_missing=False)
    assert rep_fail["overall_passed"] is False
    all_codes = [c for d in rep_fail["deliverables"] for c in d["codes"]]
    assert "showcase-frame0-blank" in all_codes
    assert any(not sc["passed"] for sc in rep_fail["showcase_checks"])

    # Replace with real hero-Frame-0 pixelsmith showcase -> PASSES cleanly!
    build_showcase([sp], exp_dir, name="hero_showcase", scale=3, workspace_root=ws)
    rep_pass = run_gate(sp, workspace_root=ws, profile="deliver", build_missing=False)
    assert rep_pass["overall_passed"] is True, f"valid showcase should clear gate: {rep_pass}"
    assert rep_pass.get("showcase_checks") and all(s["passed"] for s in rep_pass["showcase_checks"])
    assert "showcase: 1/1 PASS" in format_gate_report(rep_pass)


def test_gate_work_order_normal_maps_flag_enforces_normals_even_if_spec_false(tmp_path: Path):
    ws = tmp_path / "ws_wo_norm"
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)

    wo = ws / "work_order.json"
    wo_obj = compile_prompt_to_work_order(
        "64x64 knight with idle animation and normal maps for Unity URP",
        out_path=wo,
        non_interactive=True,
    )
    d_name = wo_obj["deliverables"][0]["dir_name"]
    assert wo_obj["deliverables"][0].get("normal_maps") is True
    wo_obj["deliverables"][0]["animations"] = ["idle"]
    wo_obj["deliverables"][0]["min_frames"] = 12
    wo.write_text(json.dumps(wo_obj, indent=2), encoding="utf-8")

    # Build character deliverable under ws/<dir_name> with spec.normal_maps=False
    char_dir = ws / d_name
    sp = _make_deliver_rig_ws(char_dir, normal_maps=False)
    (char_dir / "visual_plan.json").write_text(
        (sp.parent / "visual_plan.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    anim_build(str(sp), workspace_root=str(ws), normal_maps=False)

    rep_miss = run_gate(wo, workspace_root=ws, profile="deliver", build_missing=False)
    assert rep_miss["overall_passed"] is False
    assert "missing-normal-maps" in rep_miss["deliverables"][0]["codes"]

    rep_ok = run_gate(wo, workspace_root=ws, profile="deliver", build_missing=True)
    assert rep_ok["overall_passed"] is True, f"work_order --build should satisfy normal_maps: {rep_ok}"


def test_gate_handles_corrupt_showcase_gif_and_missing_scaled_normals(tmp_path: Path):
    ws = tmp_path / "ws_corrupt_and_scale"
    sp = _make_deliver_rig_ws(ws, normal_maps=True)
    anim_build(str(sp), workspace_root=str(ws), normal_maps=True, export_scale=2)
    (ws / "visual_plan.json").write_text(
        (sp.parent / "visual_plan.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    # 1. Corrupt exports/bad_showcase.gif MUST return structured FAIL (never crash run_gate!)
    exp_dir = ws / "exports"
    exp_dir.mkdir(exist_ok=True)
    bad_gif = exp_dir / "bad_showcase.gif"
    bad_gif.write_bytes(b"GIF89a_CORRUPT_GARBAGE")
    rep_cor = run_gate(sp, workspace_root=ws, profile="deliver", build_missing=False)
    assert rep_cor["overall_passed"] is False
    all_codes = [c for d in rep_cor["deliverables"] for c in d["codes"]]
    assert "corrupt-showcase-gif" in all_codes
    bad_gif.unlink()

    # 2. Delete export_2x/*_normal.png while work_order requires export_scale=2 + normal_maps=True -> T1 missing-normal-maps!
    wo = ws / "work_order.json"
    wo_obj = compile_prompt_to_work_order(
        "64x64 knight with idle animation and normal maps for Unity URP",
        out_path=wo,
        non_interactive=True,
    )
    d_name = wo_obj["deliverables"][0]["dir_name"]
    wo_obj["deliverables"][0]["animations"] = ["idle"]
    wo_obj["deliverables"][0]["min_frames"] = 12
    wo_obj["deliverables"][0]["export_scale"] = 2
    wo_obj["deliverables"][0]["normal_maps"] = True
    wo.write_text(json.dumps(wo_obj, indent=2), encoding="utf-8")

    ws2 = tmp_path / "ws_scale_wo"
    ws2.mkdir()
    (ws2 / ".git").mkdir()
    char_dir = ws2 / d_name
    sp2 = _make_deliver_rig_ws(char_dir, normal_maps=True)
    (char_dir / "visual_plan.json").write_text(
        (sp2.parent / "visual_plan.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    wo2 = ws2 / "work_order.json"
    wo2.write_text(json.dumps(wo_obj, indent=2), encoding="utf-8")
    anim_build(str(sp2), workspace_root=str(ws2), normal_maps=True, export_scale=2)
    # Remove scaled normal sheet
    for nf in (sp2.parent / "out" / "export_2x").glob("*_normal.png"):
        nf.unlink()
    rep_s = run_gate(wo2, workspace_root=ws2, profile="deliver", build_missing=False)
    assert rep_s["overall_passed"] is False
    assert "missing-normal-maps" in rep_s["deliverables"][0]["codes"]
