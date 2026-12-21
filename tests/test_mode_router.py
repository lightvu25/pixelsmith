"""Tests for Task 2: Stage-0 Mode Router (`brief.py`, `spec_compiler.py`, `cli.py`)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import SLIME
from pixelsmith import brief as briefmod
from pixelsmith.anatomy import SpecError
from pixelsmith.anim import load_spec
from pixelsmith.cli import main
from pixelsmith.spec_compiler import (
    compile_prompt_to_work_order,
    resolve_work_order,
    validate_work_order,
)


def test_spec_compile_asks_pipeline_mode_upfront_unless_explicitly_stated_in_en_or_vi(tmp_path: Path):
    # 1. >=48px animated character without mode hint -> emits open pipeline_mode question FIRST recommending hybrid_3d_2d
    wo_64 = compile_prompt_to_work_order(
        "Create a 64x64 swordsman with idle, run, attack",
        out_path=tmp_path / "wo_64.json",
        non_interactive=False,
    )
    assert wo_64["status"] == "needs_clarification"
    q_by_id = {q["id"]: q for q in wo_64["questions"]}
    assert "pipeline_mode" in q_by_id
    assert wo_64["questions"][0]["id"] == "pipeline_mode"
    pm_q = q_by_id["pipeline_mode"]
    assert pm_q["key"] == "pipeline_mode"
    assert pm_q["options"] == ["pure_2d", "hybrid_3d_2d"]
    assert pm_q["recommended_default"] == "hybrid_3d_2d"
    assert pm_q["answered"] is False

    # 2. <=32px animated sprite without mode hint -> asks pipeline_mode with recommended_default == "pure_2d"
    wo_32 = compile_prompt_to_work_order(
        "Create a 32x32 slime idle",
        out_path=tmp_path / "wo_32.json",
        non_interactive=False,
    )
    q32 = {q["id"]: q for q in wo_32["questions"]}
    assert "pipeline_mode" in q32
    assert q32["pipeline_mode"]["options"] == ["pure_2d", "hybrid_3d_2d"]
    assert q32["pipeline_mode"]["recommended_default"] == "pure_2d"

    # 3. Vietnamese explicit pure 2D hint -> auto-resolves pure_2d + none without re-asking
    wo_vi_pure = compile_prompt_to_work_order(
        "Tạo kiếm sĩ thuần 2D 32x32",
        out_path=tmp_path / "wo_vi_pure.json",
        non_interactive=False,
    )
    assert "pipeline_mode" not in {q["id"] for q in wo_vi_pure["questions"]}
    d_vi = wo_vi_pure["deliverables"][0]
    assert d_vi["pipeline_mode"] == "pure_2d"
    assert d_vi["motion_backend"] == "none"

    # 4. Vietnamese animated character with explicit thuần 2D -> still no pipeline_mode question
    wo_vi_anim = compile_prompt_to_work_order(
        "Tạo kiếm sĩ thuần 2D 64x64 với idle, run, attack",
        out_path=tmp_path / "wo_vi_anim.json",
        non_interactive=False,
    )
    assert "pipeline_mode" not in {q["id"] for q in wo_vi_anim["questions"]}
    assert wo_vi_anim["deliverables"][0]["pipeline_mode"] == "pure_2d"
    assert wo_vi_anim["deliverables"][0]["motion_backend"] == "none"

    # 5. Explicit English/Vietnamese hybrid & backend hints -> auto-resolve without re-asking
    wo_blender = compile_prompt_to_work_order(
        "Create a 64x64 blender only swordsman with idle and attack",
        out_path=tmp_path / "wo_blender.json",
        non_interactive=False,
    )
    assert "pipeline_mode" not in {q["id"] for q in wo_blender["questions"]}
    assert wo_blender["deliverables"][0]["pipeline_mode"] == "hybrid_3d_2d"
    assert wo_blender["deliverables"][0]["motion_backend"] == "blender"

    wo_py25d = compile_prompt_to_work_order(
        "Create a 64x64 2.5D python only warrior with idle and walk",
        out_path=tmp_path / "wo_py25d.json",
        non_interactive=False,
    )
    assert "pipeline_mode" not in {q["id"] for q in wo_py25d["questions"]}
    assert wo_py25d["deliverables"][0]["pipeline_mode"] == "hybrid_3d_2d"
    assert wo_py25d["deliverables"][0]["motion_backend"] == "python_25d"

    wo_vi_hybrid = compile_prompt_to_work_order(
        "Tạo kiếm sĩ kết hợp 3D 64x64 với đứng yên, chạy, tấn công",
        out_path=tmp_path / "wo_vi_hybrid.json",
        non_interactive=False,
    )
    assert "pipeline_mode" not in {q["id"] for q in wo_vi_hybrid["questions"]}
    assert wo_vi_hybrid["deliverables"][0]["pipeline_mode"] == "hybrid_3d_2d"
    assert wo_vi_hybrid["deliverables"][0]["motion_backend"] == "auto"

    wo_en_pure = compile_prompt_to_work_order(
        "Create a 64x64 mode 1 hand-drawn 2D knight with idle and walk",
        out_path=tmp_path / "wo_en_pure.json",
        non_interactive=False,
    )
    assert "pipeline_mode" not in {q["id"] for q in wo_en_pure["questions"]}
    assert wo_en_pure["deliverables"][0]["pipeline_mode"] == "pure_2d"
    assert wo_en_pure["deliverables"][0]["motion_backend"] == "none"

    # 6. Scene background does NOT emit pipeline_mode question and defaults to pure_2d / none / unconstrained
    wo_scene = compile_prompt_to_work_order(
        "Create a 1920x1080 forest village background scene",
        out_path=tmp_path / "wo_scene.json",
        non_interactive=False,
    )
    assert "pipeline_mode" not in {q["id"] for q in wo_scene["questions"]}
    ds = wo_scene["deliverables"][0]
    assert ds["pipeline_mode"] == "pure_2d"
    assert ds["motion_backend"] == "none"
    assert ds["ground_policy"] == "unconstrained"


def test_brief_save_and_load_round_trip_preserves_mode_fields_and_zero_ground_y(tmp_path: Path):
    # Binding Phase 2 Condition C1 assertions
    assert briefmod.REQUIRED == ("description", "general.size", "general.palette")
    assert "pipeline_mode" not in briefmod.REQUIRED
    assert "ground_y" not in briefmod.REQUIRED
    assert "ground_y" not in briefmod.DEFAULTS
    assert "ground_y" not in briefmod.OPTIONS
    assert briefmod.PIPELINE_MODES == ("pure_2d", "hybrid_3d_2d")
    assert briefmod.MOTION_BACKENDS == ("auto", "blender", "python_25d", "none")
    assert tuple(briefmod.OPTIONS["pipeline_mode"]) == ("pure_2d", "hybrid_3d_2d")
    assert tuple(briefmod.OPTIONS["motion_backend"]) == ("auto", "blender", "python_25d", "none")
    assert tuple(briefmod.OPTIONS["ground_policy"]) == ("fixed_floor", "unconstrained")
    assert all(v is not None for v in briefmod.DEFAULTS.values())

    b = briefmod.new_brief()
    assert b["pipeline_mode"] is None
    assert b["motion_backend"] is None
    assert b["ground_policy"] is None
    assert b["ground_y"] is None

    assert briefmod.set_value(b, "mode", "hybrid_3d_2d") == "pipeline_mode"
    assert briefmod.set_value(b, "backend", "auto") == "motion_backend"
    assert briefmod.set_value(b, "ground_policy", "fixed_floor") == "ground_policy"
    assert briefmod.set_value(b, "ground_y", "0") == "ground_y"

    brief_file = tmp_path / "brief.json"
    briefmod.save_brief(b, str(brief_file))
    reloaded = briefmod.load_brief(str(brief_file))

    assert reloaded["pipeline_mode"] == "hybrid_3d_2d"
    assert reloaded["motion_backend"] == "auto"
    assert reloaded["ground_policy"] == "fixed_floor"
    assert reloaded["ground_y"] == 0

    formatted = briefmod.format_effective(reloaded)
    assert "pipeline_mode=hybrid_3d_2d" in formatted
    assert "motion_backend=auto" in formatted
    assert "ground_policy=fixed_floor" in formatted
    assert "ground_y=0" in formatted


def test_spec_resolve_propagates_pipeline_mode_motion_backend_and_ground_policy_to_brief(tmp_path: Path, capsys):
    # 1. Hybrid 3D/2D via CLI spec resolve
    wo_p = tmp_path / "hybrid_run" / "work_order.json"
    assert main(["spec", "compile", "Create a 64x64 swordsman with idle, run, attack", "-o", str(wo_p)]) == 0
    capsys.readouterr()
    assert (
        main([
            "spec",
            "resolve",
            str(wo_p),
            "--answer",
            "pipeline_mode=hybrid_3d_2d",
            "--accept-defaults",
            "--json",
        ])
        == 0
    )
    resolved = json.loads(capsys.readouterr().out)
    assert resolved["status"] == "ready"
    d = resolved["deliverables"][0]
    assert d["pipeline_mode"] == "hybrid_3d_2d"
    assert d["motion_backend"] == "auto"
    assert d["ground_policy"] == "fixed_floor"

    loaded_b = briefmod.load_brief(str(wo_p.parent / d["brief_path"]))
    assert loaded_b["pipeline_mode"] == "hybrid_3d_2d"
    assert loaded_b["motion_backend"] == "auto"
    assert loaded_b["ground_policy"] == "fixed_floor"

    # 2. Pure 2D + top-down camera -> unconstrained ground_policy & motion_backend == "none"
    wo_td = tmp_path / "pure_td" / "work_order.json"
    compile_prompt_to_work_order(
        "Create a 64x64 swordsman with idle and walk",
        out_path=wo_td,
        non_interactive=False,
    )
    res_td = resolve_work_order(
        wo_td,
        answers={"pipeline_mode": "pure_2d", "camera_view": "top-down"},
        accept_defaults=True,
    )
    d_td = res_td["deliverables"][0]
    assert d_td["pipeline_mode"] == "pure_2d"
    assert d_td["motion_backend"] == "none"
    assert d_td["ground_policy"] == "unconstrained"
    b_td = briefmod.load_brief(str(wo_td.parent / d_td["brief_path"]))
    assert b_td["pipeline_mode"] == "pure_2d"
    assert b_td["motion_backend"] == "none"
    assert b_td["ground_policy"] == "unconstrained"

    # 3. Direct override answers for motion_backend and ground_y propagate to work_order and brief
    wo_ov = tmp_path / "override_run" / "work_order.json"
    compile_prompt_to_work_order(
        "Create a 64x64 knight with idle and attack",
        out_path=wo_ov,
        non_interactive=False,
    )
    res_ov = resolve_work_order(
        wo_ov,
        answers={"pipeline_mode": "hybrid_3d_2d", "motion_backend": "blender", "ground_y": "54"},
        accept_defaults=True,
    )
    d_ov = res_ov["deliverables"][0]
    assert d_ov["motion_backend"] == "blender"
    assert d_ov["ground_y"] == 54
    b_ov = briefmod.load_brief(str(wo_ov.parent / d_ov["brief_path"]))
    assert b_ov["motion_backend"] == "blender"
    assert b_ov["ground_y"] == 54

    # 4. Negative: invalid pipeline_mode answer raises SpecError
    wo_bad = tmp_path / "bad_ans" / "work_order.json"
    compile_prompt_to_work_order(
        "Create a 64x64 knight with idle",
        out_path=wo_bad,
        non_interactive=False,
    )
    with pytest.raises(SpecError):
        resolve_work_order(wo_bad, answers={"pipeline_mode": "not_a_mode"}, accept_defaults=True)
    with pytest.raises(SpecError):
        resolve_work_order(wo_bad, answers={"pipeline_mode": "null"}, accept_defaults=True)


@pytest.mark.parametrize(
    "key,raw,match",
    [
        ("pipeline_mode", "3d_only", "must be one of"),
        ("mode", "invalid", "must be one of"),
        ("motion_backend", "maya", "must be one of"),
        ("backend", "unreal", "must be one of"),
        ("ground_policy", "floating", "must be one of"),
        ("ground_y", "-1", "at least 0"),
        ("ground_y", "-99", "at least 0"),
        ("ground_y", "abc", "whole number"),
        ("ground_y", "3.5", "whole number"),
    ],
)
def test_brief_set_rejects_invalid_pipeline_mode_motion_backend_and_negative_ground_y(key: str, raw: str, match: str):
    b = briefmod.new_brief()
    with pytest.raises(briefmod.BriefError, match=match):
        briefmod.set_value(b, key, raw)


def test_cli_anim_new_accepts_pipeline_mode_ground_policy_and_ground_y(tmp_path: Path, capsys):
    out_dir = tmp_path / "anim_explicit"
    rc = main([
        "anim",
        "new",
        "hero_idle",
        "--template",
        "idle",
        "--style",
        "limited",
        "--master",
        str(SLIME / "master.pgrid"),
        "--out",
        str(out_dir),
        "--pipeline-mode",
        "pure_2d",
        "--ground-policy",
        "fixed_floor",
        "--ground-y",
        "28",
    ])
    assert rc == 0
    capsys.readouterr()

    spec_raw = json.loads((out_dir / "spec.json").read_text(encoding="utf-8"))
    assert spec_raw["pipeline_mode"] == "pure_2d"
    assert spec_raw["ground_policy"] == "fixed_floor"
    assert spec_raw["ground_y"] == 28

    loaded = load_spec(str(out_dir / "spec.json"))
    assert loaded.pipeline_mode == "pure_2d"
    assert loaded.ground_policy == "fixed_floor"
    assert loaded.ground_y == 28

    # ground_y=0 is valid; negative ground_y fails cleanly with exit code 2
    out_zero = tmp_path / "anim_zero"
    assert (
        main([
            "anim",
            "new",
            "hero_zero",
            "--template",
            "idle",
            "--style",
            "limited",
            "--master",
            str(SLIME / "master.pgrid"),
            "--out",
            str(out_zero),
            "--ground-y",
            "0",
        ])
        == 0
    )
    assert load_spec(str(out_zero / "spec.json")).ground_y == 0

    out_neg = tmp_path / "anim_neg"
    assert (
        main([
            "anim",
            "new",
            "hero_neg",
            "--template",
            "idle",
            "--style",
            "limited",
            "--master",
            str(SLIME / "master.pgrid"),
            "--out",
            str(out_neg),
            "--ground-y",
            "-1",
        ])
        == 2
    )

    # Brief propagation + explicit flag override
    bf = tmp_path / "brief.json"
    b = briefmod.new_brief()
    for k, v in (
        ("description", "swordsman"),
        ("size", "64x64"),
        ("palette", "sweetie16"),
        ("pipeline_mode", "hybrid_3d_2d"),
        ("ground_policy", "fixed_floor"),
        ("ground_y", "56"),
    ):
        briefmod.set_value(b, k, v)
    briefmod.save_brief(b, str(bf))

    out_brief = tmp_path / "anim_from_brief"
    assert (
        main([
            "anim",
            "new",
            "hero_brief",
            "--template",
            "idle",
            "--style",
            "limited",
            "--brief",
            str(bf),
            "--master",
            str(SLIME / "master.pgrid"),
            "--out",
            str(out_brief),
        ])
        == 0
    )
    loaded_b = load_spec(str(out_brief / "spec.json"))
    assert loaded_b.pipeline_mode == "hybrid_3d_2d"
    assert loaded_b.ground_policy == "fixed_floor"
    assert loaded_b.ground_y == 56

    # Explicit CLI --ground-y 0 beats brief's ground_y=56 (and --pipeline-mode beats brief's hybrid_3d_2d)
    out_override = tmp_path / "anim_override_zero"
    assert (
        main([
            "anim",
            "new",
            "hero_ov_zero",
            "--template",
            "idle",
            "--style",
            "limited",
            "--brief",
            str(bf),
            "--pipeline-mode",
            "pure_2d",
            "--ground-policy",
            "unconstrained",
            "--ground-y",
            "0",
            "--master",
            str(SLIME / "master.pgrid"),
            "--out",
            str(out_override),
        ])
        == 0
    )
    loaded_ov = load_spec(str(out_override / "spec.json"))
    assert loaded_ov.pipeline_mode == "pure_2d"
    assert loaded_ov.ground_policy == "unconstrained"
    assert loaded_ov.ground_y == 0


def test_work_order_validates_mode_and_ground_fields(tmp_path: Path):
    wo = compile_prompt_to_work_order(
        "Create a 64x64 swordsman with idle",
        out_path=tmp_path / "wo.json",
        non_interactive=True,
    )
    assert validate_work_order(wo)["deliverables"][0]["pipeline_mode"] == "hybrid_3d_2d"

    for field, bad_val in (
        ("pipeline_mode", "bad_mode"),
        ("motion_backend", "bad_backend"),
        ("ground_policy", "bad_policy"),
        ("ground_y", -1),
        ("ground_y", True),
        ("ground_y", "50"),
    ):
        bad = json.loads(json.dumps(wo))
        bad["deliverables"][0][field] = bad_val
        with pytest.raises(SpecError):
            validate_work_order(bad)


def test_mixed_animated_and_static_character_keeps_static_pure_2d(tmp_path: Path):
    wo_p = tmp_path / "mixed_wo.json"
    wo = compile_prompt_to_work_order(
        "Create a 64x64 swordsman with idle and attack; also create a 64x64 static wizard character",
        out_path=wo_p,
        non_interactive=False,
    )
    assert len(wo["deliverables"]) == 2
    anim_d = next(d for d in wo["deliverables"] if d["animations"])
    static_d = next(d for d in wo["deliverables"] if not d["animations"])
    assert anim_d["kind"] == "character_sprite"
    assert static_d["kind"] == "character_sprite"
    assert static_d["pipeline_mode"] == "pure_2d"
    assert static_d["motion_backend"] == "none"

    resolved = resolve_work_order(
        wo_p,
        answers={"pipeline_mode": "hybrid_3d_2d", "motion_backend": "blender"},
        accept_defaults=True,
    )
    r_anim = next(d for d in resolved["deliverables"] if d["id"] == anim_d["id"])
    r_static = next(d for d in resolved["deliverables"] if d["id"] == static_d["id"])

    assert r_anim["pipeline_mode"] == "hybrid_3d_2d"
    assert r_anim["motion_backend"] == "blender"
    assert r_static["pipeline_mode"] == "pure_2d"
    assert r_static["motion_backend"] == "none"

    b_anim = briefmod.load_brief(str(tmp_path / r_anim["brief_path"]))
    b_static = briefmod.load_brief(str(tmp_path / r_static["brief_path"]))
    assert b_anim["pipeline_mode"] == "hybrid_3d_2d"
    assert b_anim["motion_backend"] == "blender"
    assert b_static["pipeline_mode"] == "pure_2d"
    assert b_static["motion_backend"] == "none"


def test_resolve_already_materialized_work_order_syncs_brief_json(tmp_path: Path):
    wo_p = tmp_path / "sync_wo" / "work_order.json"
    compile_prompt_to_work_order(
        "Create a 64x64 swordsman with idle and run",
        out_path=wo_p,
        non_interactive=True,
    )
    wo_before = json.loads(wo_p.read_text(encoding="utf-8"))
    d0 = wo_before["deliverables"][0]
    assert d0["materialized"] is True
    assert d0["pipeline_mode"] == "hybrid_3d_2d"
    assert d0["motion_backend"] == "auto"
    assert d0["ground_y"] is None

    # Re-resolve already-materialized work order with direct Stage-0 overrides
    wo_after = resolve_work_order(
        wo_p,
        answers={"motion_backend": "python_25d", "ground_y": "48"},
    )
    d_after = wo_after["deliverables"][0]
    assert d_after["motion_backend"] == "python_25d"
    assert d_after["ground_y"] == 48

    reloaded_b = briefmod.load_brief(str(wo_p.parent / d_after["brief_path"]))
    assert reloaded_b["motion_backend"] == "python_25d"
    assert reloaded_b["ground_y"] == 48

    # Switching an already-materialized work order to pure_2d updates brief.json coherently
    wo_pure = resolve_work_order(
        wo_p,
        answers={"pipeline_mode": "pure_2d", "ground_y": "null"},
    )
    d_pure = wo_pure["deliverables"][0]
    assert d_pure["pipeline_mode"] == "pure_2d"
    assert d_pure["motion_backend"] == "none"
    assert d_pure["ground_y"] is None

    reloaded_pure = briefmod.load_brief(str(wo_p.parent / d_pure["brief_path"]))
    assert reloaded_pure["pipeline_mode"] == "pure_2d"
    assert reloaded_pure["motion_backend"] == "none"
    assert reloaded_pure["ground_y"] is None


def test_direct_mode_override_sentinels_rejected_and_pure_2d_coherent_before_materialization(tmp_path: Path):
    # 1. Partial work order (still needs_clarification): pure_2d keeps motion_backend == "none" coherently
    wo_partial_p = tmp_path / "partial" / "work_order.json"
    compile_prompt_to_work_order(
        "Create a 64x64 swordsman with idle and attack",
        out_path=wo_partial_p,
        non_interactive=False,
    )
    wo_partial = resolve_work_order(
        wo_partial_p,
        answers={"pipeline_mode": "pure_2d", "motion_backend": "blender"},
        accept_defaults=False,
    )
    assert wo_partial["status"] == "needs_clarification"
    assert wo_partial["deliverables"][0]["pipeline_mode"] == "pure_2d"
    assert wo_partial["deliverables"][0]["motion_backend"] == "none"

    # 2. Direct override sentinel values ("null", "unset", "-") for enum Stage-0 fields raise SpecError
    wo_ready_p = tmp_path / "ready_sentinel" / "work_order.json"
    compile_prompt_to_work_order(
        "Create a 64x64 swordsman with idle",
        out_path=wo_ready_p,
        non_interactive=True,
    )
    for key in ("pipeline_mode", "motion_backend", "ground_policy"):
        for sentinel in ("null", "unset", "-"):
            with pytest.raises(SpecError):
                resolve_work_order(wo_ready_p, answers={key: sentinel})
