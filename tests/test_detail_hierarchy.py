"""Stage 1 tests — Mask `[x, y, w, h]` shorthand & adaptive `visual_plan.detail_hierarchy` schema."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from pixelsmith.anatomy import SpecError
from pixelsmith.masks import build_mask_from_spec, rect_mask, validate_mask_spec_structure
from pixelsmith.visual_plan import (
    VisualPlanError,
    format_visual_plan,
    load_visual_plan,
    new_visual_plan,
    validate_visual_plan,
)


def test_mask_rect_shorthand_matches_rect_mask_and_works_in_composite():
    m_short = build_mask_from_spec([4, 3, 10, 6], 24, 16)
    m_dict = build_mask_from_spec({"kind": "rect", "x": 4, "y": 3, "w": 10, "h": 6}, 24, 16)
    m_direct = rect_mask(24, 16, 4, 3, 10, 6)
    assert np.array_equal(m_short, m_dict)
    assert np.array_equal(m_short, m_direct)
    assert int((m_short == 255).sum()) == 60

    # Shorthand works recursively inside composite masks
    comp = build_mask_from_spec(
        {"kind": "composite", "mode": "union", "items": [[0, 0, 4, 4], [2, 2, 4, 4]]},
        12,
        12,
    )
    assert int((comp == 255).sum()) == 28


@pytest.mark.parametrize(
    ("bad_mask", "expected_code"),
    [
        ([1, 2, 3], "invalid-field-type"),
        ([1, 2, 3.5, 4], "invalid-field-type"),
        ([True, 0, 4, 4], "invalid-field-type"),
        ([0, 0, 0, 4], "invalid-spec-field"),
        ([0, 0, 4, -1], "invalid-spec-field"),
        ("not-a-mask", "invalid-field-type"),
    ],
)
def test_mask_rect_shorthand_rejects_invalid_inputs(bad_mask, expected_code):
    with pytest.raises(SpecError) as exc1:
        build_mask_from_spec(bad_mask, 16, 16)
    assert exc1.value.code == expected_code

    with pytest.raises(SpecError) as exc2:
        validate_mask_spec_structure(bad_mask)
    assert exc2.value.code == expected_code


def test_visual_plan_new_backward_compatible_and_optional_detail_hierarchy():
    default_vp = new_visual_plan(subject="lantern", canvas=[32, 32])
    assert "detail_hierarchy" not in default_vp
    assert "minimal_style" not in default_vp["pixel_grammar"]
    validated = validate_visual_plan(default_vp)
    assert "detail_hierarchy" not in validated

    # Adaptive: only primary + micro (does NOT require secondary or tertiary!)
    dh = [
        {"id": "body", "scale": "primary", "motion_role": "static"},
        {
            "id": "spark",
            "parent_id": "body",
            "scale": "micro",
            "motion_role": "dynamic",
            "motion_kind": "appearance",
            "coords": [[10, 12], [14, 9]],
            "synchronized": False,
        },
    ]
    vp = new_visual_plan(subject="lantern", canvas=[32, 32], detail_hierarchy=dh)
    vp["pixel_grammar"]["minimal_style"] = True
    out = validate_visual_plan(vp)
    assert len(out["detail_hierarchy"]) == 2
    assert out["pixel_grammar"]["minimal_style"] is True
    summary = format_visual_plan(out)
    assert "details (2): body(primary:static), spark(micro:dynamic)" in summary


def test_detail_hierarchy_full_field_matrix_and_cross_checks():
    vp = new_visual_plan(
        subject="clockwork console",
        canvas=[80, 64],
        materials={
            "brass": {"palette_chars": ["1", "2"], "surface_class": "metal", "assigned_parts": ["gear"]},
            "stone": {"palette_chars": ["0"], "surface_class": "stone", "assigned_parts": ["housing"]},
        },
    )
    vp["detail_hierarchy"] = [
        {
            "id": "console_body",
            "scale": "primary",
            "motion_role": "static",
            "layer_id": "console",
            "part": "housing",
            "material": "stone",
            "mask": [4, 8, 72, 48],
            "notes": "Main carved housing",
        },
        {
            "id": "main_gear",
            "parent_id": "console_body",
            "scale": "secondary",
            "motion_role": "dynamic",
            "layer_id": "console",
            "part": "gear",
            "material": "brass",
            "mask": {"kind": "ellipse", "cx": 40, "cy": 32, "rx": 10, "ry": 10},
            "motion_kind": "geometric",
            "motion_intent": "continuous clockwise rotation",
        },
        {
            "id": "alarm_lamp",
            "parent_id": "console_body",
            "scale": "micro",
            "motion_role": "conditional",
            "coords": [[20, 18], [21, 18]],
            "motion_kind": "appearance",
            "condition": "pressure_high",
            "condition_active": False,
            "synchronized": True,
        },
    ]
    out = validate_visual_plan(vp, anatomy_parts=["housing", "gear"])
    assert len(out["detail_hierarchy"]) == 3


def test_detail_hierarchy_validation_errors():
    base = new_visual_plan(
        subject="test",
        canvas=[32, 32],
        materials={"steel": {"palette_chars": ["1"], "surface_class": "metal"}},
    )

    # 1. Duplicate ID
    p = json.loads(json.dumps(base))
    p["detail_hierarchy"] = [
        {"id": "a", "scale": "primary", "motion_role": "static"},
        {"id": "a", "scale": "secondary", "motion_role": "dynamic"},
    ]
    with pytest.raises(VisualPlanError) as exc:
        validate_visual_plan(p)
    assert exc.value.code == "invalid-spec-field"

    # 2. Unknown parent_id -> unknown-reference-id
    p = json.loads(json.dumps(base))
    p["detail_hierarchy"] = [
        {"id": "child", "parent_id": "ghost_parent", "scale": "secondary", "motion_role": "dynamic"},
    ]
    with pytest.raises(VisualPlanError) as exc:
        validate_visual_plan(p)
    assert exc.value.code == "unknown-reference-id"

    # 3. Self-cycle -> cycle-in-detail-hierarchy
    p = json.loads(json.dumps(base))
    p["detail_hierarchy"] = [
        {"id": "self_node", "parent_id": "self_node", "scale": "primary", "motion_role": "static"},
    ]
    with pytest.raises(VisualPlanError) as exc:
        validate_visual_plan(p)
    assert exc.value.code == "cycle-in-detail-hierarchy"

    # 4. 3-node cycle -> cycle-in-detail-hierarchy
    p = json.loads(json.dumps(base))
    p["detail_hierarchy"] = [
        {"id": "n1", "parent_id": "n3", "scale": "primary", "motion_role": "static"},
        {"id": "n2", "parent_id": "n1", "scale": "secondary", "motion_role": "static"},
        {"id": "n3", "parent_id": "n2", "scale": "tertiary", "motion_role": "static"},
    ]
    with pytest.raises(VisualPlanError) as exc:
        validate_visual_plan(p)
    assert exc.value.code == "cycle-in-detail-hierarchy"

    # 5. Unknown anatomy part -> unknown-part-in-visual-plan
    p = json.loads(json.dumps(base))
    p["detail_hierarchy"] = [
        {"id": "d1", "scale": "secondary", "motion_role": "static", "part": "missing_part"},
    ]
    with pytest.raises(VisualPlanError) as exc:
        validate_visual_plan(p, anatomy_parts=["torso", "head"])
    assert exc.value.code == "unknown-part-in-visual-plan"

    # 6. Unknown material -> unknown-reference-id
    p = json.loads(json.dumps(base))
    p["detail_hierarchy"] = [
        {"id": "d1", "scale": "secondary", "motion_role": "static", "material": "gold"},
    ]
    with pytest.raises(VisualPlanError) as exc:
        validate_visual_plan(p)
    assert exc.value.code == "unknown-reference-id"

    # 7. Invalid scale / motion_role / motion_kind / coords / mask / minimal_style
    for bad_entry, code in [
        ({"id": "d", "scale": "nano", "motion_role": "static"}, "invalid-spec-field"),
        ({"id": "d", "scale": "micro", "motion_role": "moving"}, "invalid-spec-field"),
        ({"id": "d", "scale": "micro", "motion_role": "dynamic", "motion_kind": "color"}, "invalid-spec-field"),
        ({"id": "d", "scale": "micro", "motion_role": "dynamic", "coords": [[1, 2.5]]}, "invalid-field-type"),
        ({"id": "d", "scale": "micro", "motion_role": "dynamic", "coords": [[-1, 2]]}, "coord-out-of-bounds"),
        ({"id": "d", "scale": "micro", "motion_role": "dynamic", "mask": [0, 0, 0, 5]}, "invalid-spec-field"),
        ({"id": "d", "scale": "micro", "motion_role": "conditional", "condition_active": "yes"}, "invalid-field-type"),
        ({"id": "d", "scale": "micro", "motion_role": "dynamic", "synchronized": 1}, "invalid-field-type"),
        ({"id": "d", "scale": "micro", "motion_role": "dynamic", "unknown_key": 1}, "unknown-schema-field"),
    ]:
        p = json.loads(json.dumps(base))
        p["detail_hierarchy"] = [bad_entry]
        with pytest.raises(VisualPlanError) as exc:
            validate_visual_plan(p)
        assert exc.value.code == code, f"entry={bad_entry!r}: got {exc.value.code!r}"

    p = json.loads(json.dumps(base))
    p["pixel_grammar"]["minimal_style"] = "true"
    with pytest.raises(VisualPlanError) as exc:
        validate_visual_plan(p)
    assert exc.value.code == "invalid-field-type"


def test_existing_repo_visual_plans_remain_valid():
    root = Path(__file__).resolve().parent.parent
    found = list(root.glob("examples/**/visual_plan.json"))
    for vp_path in found:
        # Skip unrelated user-created experimental scenes if any don't conform to pixelsmith-visual-plan/1
        raw = json.loads(vp_path.read_text(encoding="utf-8"))
        if raw.get("schema") == "pixelsmith-visual-plan/1":
            loaded = load_visual_plan(vp_path)
            assert loaded["schema"] == "pixelsmith-visual-plan/1"
