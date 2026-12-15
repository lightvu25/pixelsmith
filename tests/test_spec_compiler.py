"""Tests for Task 1: Non-Blocking Quality Spec Compiler, extended brief.py & visual_plan.py form_mode."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from pixelsmith import brief as briefmod
from pixelsmith.anatomy import SpecError
from pixelsmith.cli import main
from pixelsmith.spec_compiler import (
    WORK_ORDER_SCHEMA,
    compile_prompt_to_work_order,
    resolve_work_order,
    validate_work_order,
)
from pixelsmith.visual_plan import (
    VisualPlanError,
    init_visual_plan_from_brief,
    load_visual_plan,
)

T5_VI = (
    "Kết nối MCP Aseprite, sử dụng Pixelsmith Skill, tạo kiếm sĩ với run, idle, attack, die, "
    "mỗi animation ít nhất 8 frame; đồng thời tạo một cảnh làng quê 1920×1080."
)
T5_EN = (
    "Connect to MCP Aseprite, use Pixelsmith Skill, create a swordsman with run, idle, attack, "
    "and die animations, at least 8 frames each; also create a 1920x1080 village scene."
)


class _BlockedStdin:
    def read(self, *args, **kwargs):
        raise AssertionError("stdin.read() must not be called")

    def readline(self, *args, **kwargs):
        raise AssertionError("stdin.readline() must not be called")

    def readlines(self, *args, **kwargs):
        raise AssertionError("stdin.readlines() must not be called")

    def __iter__(self):
        raise AssertionError("iter(stdin) must not be called")


def test_interactive_compile_defers_subdirs_and_never_reads_stdin(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(sys, "stdin", _BlockedStdin())
    wo_p = tmp_path / "work_order.json"
    wo = compile_prompt_to_work_order(
        "Create a swordsman with run, idle, attack and die",
        out_path=wo_p,
        non_interactive=False,
    )
    assert wo["schema"] == WORK_ORDER_SCHEMA
    assert wo["status"] == "needs_clarification"
    assert len(wo["questions"]) >= 3
    assert wo_p.is_file()
    # Zero deliverable subdirectories materialized until resolve_work_order runs
    assert [p for p in tmp_path.iterdir() if p.is_dir()] == []
    assert all(d["materialized"] is False for d in wo["deliverables"])
    assert all(d.get("brief_path") is None and d.get("visual_plan_path") is None for d in wo["deliverables"])


def test_resolve_work_order_accept_defaults_materializes_volumetric_plans(tmp_path: Path):
    wo_p = tmp_path / "work_order.json"
    compile_prompt_to_work_order(
        "Create a swordsman with run, idle, attack and die",
        out_path=wo_p,
        non_interactive=False,
    )
    # Negative: resolving with neither answers nor accept_defaults=True raises SpecError
    with pytest.raises(SpecError):
        resolve_work_order(wo_p)

    resolved = resolve_work_order(wo_p, accept_defaults=True)
    assert resolved["status"] == "ready"
    assert len(resolved["assumptions"]) >= 1
    assert len(resolved["deliverables"]) == 1
    d = resolved["deliverables"][0]
    assert d["materialized"] is True
    assert d["kind"] == "character_sprite"
    assert d["animations"] == ["run", "idle", "attack", "death"]
    assert d["min_frames"] >= 12
    assert d["form_mode"] == "volumetric_2d"

    brief_file = tmp_path / d["brief_path"]
    vp_file = tmp_path / d["visual_plan_path"]
    assert brief_file.is_file()
    assert vp_file.is_file()

    loaded_brief = briefmod.load_brief(str(brief_file))
    assert loaded_brief["asset_role"] == "character_sprite"
    assert loaded_brief["animations"] == ["run", "idle", "attack", "death"]
    assert loaded_brief["export_scale"] >= 1

    loaded_vp = load_visual_plan(vp_file)
    assert loaded_vp["form"]["mode"] == "volumetric_2d"
    assert loaded_vp["intent"]["role"] == "character_sprite"


def test_resolve_work_order_via_cli_with_explicit_answers(tmp_path: Path, capsys):
    wo_p = tmp_path / "work_order.json"
    assert main(["spec", "compile", "Create a knight with idle and walk", "-o", str(wo_p)]) == 0
    out_text = capsys.readouterr().out
    assert "needs_clarification" in out_text
    assert "default:" in out_text

    assert (
        main([
            "spec",
            "resolve",
            str(wo_p),
            "--answer",
            "palette=pico8",
            "--answer",
            "size=32x32",
            "--accept-defaults",
            "--json",
        ])
        == 0
    )
    resolved = json.loads(capsys.readouterr().out)
    assert resolved["status"] == "ready"
    d = resolved["deliverables"][0]
    assert d["palette"] == "pico8"
    assert d["native_size"] == [32, 32]
    loaded_brief = briefmod.load_brief(str(tmp_path / d["brief_path"]))
    assert loaded_brief["general"]["palette"] == "pico8"
    assert loaded_brief["general"]["size"] == [32, 32]


@pytest.mark.parametrize("prompt", [T5_EN, T5_VI], ids=["T5_EN", "T5_VI"])
def test_review_focus_3_bilingual_multi_asset(tmp_path: Path, capsys, prompt: str):
    wo_p = tmp_path / "work_order.json"
    rc = main(["spec", "compile", prompt, "-o", str(wo_p), "--non-interactive", "--json"])
    assert rc == 0
    wo = json.loads(capsys.readouterr().out)
    assert wo["schema"] == WORK_ORDER_SCHEMA
    assert wo["status"] == "ready"
    assert [d["kind"] for d in wo["deliverables"]] == ["character_sprite", "scene_background"]

    char_d, scene_d = wo["deliverables"]
    assert char_d["animations"] == ["run", "idle", "attack", "death"]
    assert char_d["min_frames"] >= 12
    assert scene_d["native_size"] == [480, 270]
    assert scene_d["export_scale"] == 4
    assert scene_d["target_export_size"] == [1920, 1080]
    assert wo["aseprite_policy"] == "handoff_only"
    assert len(wo["assumptions"]) >= 1
    assert any("12" in a for a in wo["assumptions"])
    assert any("aseprite" in item.lower() for item in (wo["rules"] + wo["assumptions"]))

    for d in wo["deliverables"]:
        assert d["materialized"] is True
        vp = load_visual_plan(tmp_path / d["visual_plan_path"])
        assert vp["form"]["mode"] == "volumetric_2d"
        assert (tmp_path / d["brief_path"]).is_file()


def test_scene_mentioned_first_orders_character_before_scene_and_hd_720p(tmp_path: Path):
    wo_p = tmp_path / "wo.json"
    wo = compile_prompt_to_work_order(
        "Create a 1280x720 village landscape background and also a slime enemy with idle, jump, hurt, cast",
        out_path=wo_p,
        non_interactive=True,
    )
    assert [d["kind"] for d in wo["deliverables"]] == ["enemy_sprite", "scene_background"]
    enemy_d, scene_d = wo["deliverables"]
    assert enemy_d["animations"] == ["idle", "jump", "hurt", "cast"]
    assert enemy_d["min_frames"] >= 12
    assert scene_d["native_size"] == [320, 180]
    assert scene_d["export_scale"] == 4
    assert scene_d["target_export_size"] == [1280, 720]


@pytest.mark.parametrize("bad_prompt", ["", "   ", "\n\t  "])
def test_empty_or_whitespace_prompt_rejected(tmp_path: Path, capsys, bad_prompt: str):
    with pytest.raises(SpecError):
        compile_prompt_to_work_order(bad_prompt, out_path=tmp_path / "bad.json")
    assert main(["spec", "compile", bad_prompt, "-o", str(tmp_path / "cli_bad.json"), "--non-interactive"]) == 2
    assert capsys.readouterr().err


def test_work_order_closed_schema_and_no_approval_keys(tmp_path: Path):
    wo = compile_prompt_to_work_order(
        "Create a hero knight with idle",
        out_path=tmp_path / "wo.json",
        non_interactive=True,
    )
    validated = validate_work_order(wo)
    assert validated["schema"] == WORK_ORDER_SCHEMA

    bad_extra = json.loads(json.dumps(wo))
    bad_extra["extra_unknown_key"] = 123
    with pytest.raises(SpecError, match="unknown-schema-field"):
        validate_work_order(bad_extra)

    bad_approval = json.loads(json.dumps(wo))
    bad_approval["deliverables"][0]["approved"] = True
    with pytest.raises(SpecError, match="ai-approval-field-forbidden"):
        validate_work_order(bad_approval)

    bad_bool_int = json.loads(json.dumps(wo))
    bad_bool_int["deliverables"][0]["export_scale"] = True
    with pytest.raises(SpecError):
        validate_work_order(bad_bool_int)

    # Negative: invalid scalar types on optional deliverable strings & question fields
    for bad_field, bad_val in (
        ("palette", {"nested": 1}),
        ("camera_view", True),
        ("outline", ""),
        ("animation_style", 123),
    ):
        bad_deliv = json.loads(json.dumps(wo))
        bad_deliv["deliverables"][0][bad_field] = bad_val
        with pytest.raises(SpecError, match="invalid-field-type"):
            validate_work_order(bad_deliv)

    wo_q = compile_prompt_to_work_order(
        "Create a knight with idle",
        out_path=tmp_path / "wo_q.json",
        non_interactive=False,
    )
    for q_field, bad_q_val in (
        ("recommended_default", None),
        ("recommended_default", True),
        ("recommended_default", {"k": "v"}),
        ("target", 42),
        ("answer", False),
    ):
        bad_q = json.loads(json.dumps(wo_q))
        bad_q["questions"][0][q_field] = bad_q_val
        with pytest.raises(SpecError, match="invalid-field-type"):
            validate_work_order(bad_q)


def test_trailing_modifier_clause_updates_frame_count_and_animation_style(tmp_path: Path):
    wo_1 = compile_prompt_to_work_order(
        "Create a knight with idle. At least 16 frames.",
        out_path=tmp_path / "wo1.json",
        non_interactive=True,
    )
    assert len(wo_1["deliverables"]) == 1
    d1 = wo_1["deliverables"][0]
    assert d1["animations"] == ["idle"]
    assert d1["requested_min_frames"] == 16
    assert d1["min_frames"] == 16

    wo_2 = compile_prompt_to_work_order(
        "Create a snappy knight with idle. Add attack with 16 frames and 64x64.",
        out_path=tmp_path / "wo2.json",
        non_interactive=True,
    )
    d2 = wo_2["deliverables"][0]
    assert d2["animations"] == ["idle", "attack"]
    assert d2["requested_min_frames"] == 16
    assert d2["min_frames"] == 16
    assert d2["native_size"] == [64, 64]
    assert d2["animation_style"] == "snappy"

    wo_3 = compile_prompt_to_work_order(
        "Create a snappy knight. Add attack.",
        out_path=tmp_path / "wo3.json",
        non_interactive=True,
    )
    d3 = wo_3["deliverables"][0]
    assert d3["animations"] == ["attack"]
    assert d3["min_frames"] == 12
    assert d3["animation_style"] == "snappy"
    assert any("12" in a for a in wo_3["assumptions"])


def test_brief_additive_keys_and_ask_include_defaults(tmp_path: Path, capsys):
    f = tmp_path / "brief.json"
    b = briefmod.new_brief()
    assert "asset_role" in b and b["asset_role"] is None
    assert "animations" in b and b["animations"] is None
    assert "export_scale" in b and b["export_scale"] is None

    assert briefmod.set_value(b, "asset_role", "character_sprite") == "asset_role"
    assert briefmod.set_value(b, "animations", "run, idle, attack") == "animations"
    assert briefmod.set_value(b, "export_scale", "4") == "export_scale"
    assert b["animations"] == ["run", "idle", "attack"]
    assert b["export_scale"] == 4
    briefmod.save_brief(b, str(f))

    reloaded = briefmod.load_brief(str(f))
    assert reloaded["asset_role"] == "character_sprite"
    assert reloaded["animations"] == ["run", "idle", "attack"]
    assert reloaded["export_scale"] == 4

    # Preserves existing required_only behavior when include_defaults=False
    assert briefmod.render_ask(briefmod.new_brief(), required_only=True).count("\n") == 2

    # --include-defaults surfaces recommended defaults even with --required-only
    assert main(["brief", "ask", "--file", str(f), "--required-only", "--include-defaults"]) == 0
    ask_out = capsys.readouterr().out
    assert "default" in ask_out.lower()


def test_visual_plan_init_from_brief_supports_form_mode(tmp_path: Path):
    f = tmp_path / "brief.json"
    b = briefmod.new_brief()
    briefmod.set_value(b, "description", "swordsman")
    briefmod.set_value(b, "size", "48x48")
    briefmod.set_value(b, "palette", "sweetie16")
    briefmod.set_value(b, "asset_role", "character_sprite")
    briefmod.save_brief(b, str(f))

    plan = init_visual_plan_from_brief(str(f), form_mode="volumetric_2d")
    assert plan["form"]["mode"] == "volumetric_2d"
    assert plan["intent"]["role"] == "character_sprite"

    with pytest.raises(VisualPlanError):
        init_visual_plan_from_brief(str(f), form_mode="invalid_mode")
