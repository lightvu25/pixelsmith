"""Stage 4 tests — Adaptive Detail Coverage QA (Contract F), Geometry-Only Deadband Telemetry (Rev 4.1 Fix B), Tier-3 Advisories & CLI."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pytest

from pixelsmith.cli import main as cli_main
from pixelsmith.grid import Grid
from pixelsmith.qa import evaluate_anim_qa, evaluate_scene_qa
from pixelsmith.scene import SCENE_SCHEMA, composite_scene_frames, render_scene_layers, validate_scene_spec
from pixelsmith.visual_plan import new_visual_plan


def _scene(layers: List[Dict[str, Any]], *, width: int = 32, height: int = 32, frames: int = 4) -> Dict[str, Any]:
    return validate_scene_spec(
        {
            "schema": SCENE_SCHEMA,
            "name": "qa_scene",
            "canvas": {"width": width, "height": height},
            "frames": frames,
            "duration_ms": 100,
            "loop": True,
            "layers": layers,
        }
    )


def _run_scene_qa(spec: Dict[str, Any], *, visual_plan: Dict[str, Any] | None = None) -> Dict[str, Any]:
    rendered = render_scene_layers(spec)
    comp, lframes = composite_scene_frames(spec, rendered)
    return evaluate_scene_qa(
        spec,
        comp,
        layer_frames=lframes,
        layer_meta=rendered["layer_meta"],
        visual_plan=visual_plan,
        detail_telemetry=rendered,
    )


# ---------------------------------------------------------------------------
# 1. Rev 4.1 Fix B — Geometry-Only Rasterized QA Telemetry & Sub-Pixel Deadband
# ---------------------------------------------------------------------------


def test_geometry_only_telemetry_deadband_isolation_and_parent_motion():
    # 1. Sub-pixel deadband oscillate(amp_x=0.1) -> 0px rasterized movement -> FAILS dynamic-detail-unanimated!
    sp_deadband = _scene(
        [
            {
                "id": "base",
                "kind": "solid",
                "color": "#203040",
                "details": [
                    {
                        "id": "tiny_wobble",
                        "color": "#ffcc00",
                        "mask": [6, 6, 4, 4],
                        "motion_role": "dynamic",
                        "motion_kind": "geometric",
                        "operators": [{"kind": "oscillate", "amp_x": 0.1, "amp_y": 0.0, "cycles_per_loop": 1}],
                    }
                ],
            }
        ]
    )
    rend_db = render_scene_layers(sp_deadband)
    assert rend_db["has_geom_local_motion"]["tiny_wobble"] is False
    qa_db = _run_scene_qa(sp_deadband)
    assert qa_db["tier2_contracts"]["state"] == "FAIL"
    assert any(f["code"] == "dynamic-detail-unanimated" and f.get("detail_id") == "tiny_wobble" for f in qa_db["findings"])

    # 2. Actual rasterized movement (amp_x=2) PASSES motion_kind="geometric" AND FAILS motion_kind="appearance"!
    sp_geom = _scene(
        [
            {
                "id": "base",
                "kind": "solid",
                "color": "#203040",
                "details": [
                    {
                        "id": "mover_g",
                        "color": "#ffcc00",
                        "mask": [6, 6, 4, 4],
                        "motion_role": "dynamic",
                        "motion_kind": "geometric",
                        "operators": [{"kind": "oscillate", "amp_x": 2.0, "amp_y": 0.0}],
                    },
                    {
                        "id": "mover_wrong_appear",
                        "color": "#ff4444",
                        "mask": [16, 6, 4, 4],
                        "motion_role": "dynamic",
                        "motion_kind": "appearance",
                        "operators": [{"kind": "oscillate", "amp_x": 2.0, "amp_y": 0.0}],
                    },
                ],
            }
        ]
    )
    rend_g = render_scene_layers(sp_geom)
    assert rend_g["has_geom_local_motion"]["mover_g"] is True
    qa_g = _run_scene_qa(sp_geom)
    codes_by_id = {(f.get("detail_id"), f["code"]) for f in qa_g["findings"]}
    assert ("mover_g", "dynamic-detail-unanimated") not in codes_by_id
    assert ("mover_wrong_appear", "dynamic-detail-unanimated") in codes_by_id

    # 3. Appearance-only brightness_pulse FAILS motion_kind="geometric" AND PASSES motion_kind="appearance"!
    sp_app = _scene(
        [
            {
                "id": "base",
                "kind": "solid",
                "color": "#203040",
                "details": [
                    {
                        "id": "lamp_ok",
                        "color": "#cc8844",
                        "mask": [4, 4, 4, 4],
                        "motion_role": "dynamic",
                        "motion_kind": "appearance",
                        "operators": [{"kind": "brightness_pulse", "min_gain": 0.6, "max_gain": 1.3}],
                    },
                    {
                        "id": "lamp_wrong_geom",
                        "color": "#cc8844",
                        "mask": [12, 4, 4, 4],
                        "motion_role": "dynamic",
                        "motion_kind": "geometric",
                        "operators": [{"kind": "brightness_pulse", "min_gain": 0.6, "max_gain": 1.3}],
                    },
                ],
            }
        ]
    )
    rend_a = render_scene_layers(sp_app)
    assert rend_a["has_geom_local_motion"]["lamp_wrong_geom"] is False
    qa_a = _run_scene_qa(sp_app)
    codes_a = {(f.get("detail_id"), f["code"]) for f in qa_a["findings"]}
    assert ("lamp_ok", "dynamic-detail-unanimated") not in codes_a
    assert ("lamp_wrong_geom", "dynamic-detail-unanimated") in codes_a

    # 4 & 5. Moving parent: static child does NOT false-drift; dynamic child without local ops FAILS!
    sp_par = _scene(
        [
            {
                "id": "base",
                "kind": "solid",
                "color": "#203040",
                "details": [
                    {
                        "id": "moving_parent",
                        "color": "#446688",
                        "mask": [4, 4, 16, 16],
                        "motion_role": "dynamic",
                        "operators": [{"kind": "oscillate", "amp_x": 3.0}],
                    },
                    {
                        "id": "static_rivet",
                        "parent_id": "moving_parent",
                        "color": "#dddddd",
                        "mask": [6, 6, 2, 2],
                        "motion_role": "static",
                    },
                    {
                        "id": "forgotten_dynamic_child",
                        "parent_id": "moving_parent",
                        "color": "#ff3333",
                        "mask": [12, 12, 2, 2],
                        "motion_role": "dynamic",
                    },
                ],
            }
        ]
    )
    qa_p = _run_scene_qa(sp_par)
    codes_p = {(f.get("detail_id"), f["code"]) for f in qa_p["findings"]}
    assert ("static_rivet", "static-detail-drift") not in codes_p
    assert ("forgotten_dynamic_child", "dynamic-detail-unanimated") in codes_p


# ---------------------------------------------------------------------------
# 2. Contract F `static` Drift & `conditional` (`true` | `false` | `None` / `INDETERMINATE`)
# ---------------------------------------------------------------------------


def test_static_drift_and_conditional_semantics_including_1frame_exemption():
    sp = _scene(
        [
            {
                "id": "base",
                "kind": "solid",
                "color": "#1a2a3a",
                "details": [
                    {
                        "id": "drifting_static",
                        "color": "#999999",
                        "mask": [2, 2, 4, 4],
                        "motion_role": "static",
                        "operators": [{"kind": "oscillate", "amp_x": 2.0}],
                    },
                    {
                        "id": "cond_active_unanim",
                        "color": "#ffaa00",
                        "mask": [8, 2, 4, 4],
                        "motion_role": "conditional",
                        "condition": "alarm_on",
                        "condition_active": True,
                    },
                    {
                        "id": "cond_inactive_ok",
                        "color": "#00aa88",
                        "mask": [14, 2, 4, 4],
                        "motion_role": "conditional",
                        "condition": "rain_on",
                        "condition_active": False,
                    },
                    {
                        "id": "cond_unknown_still",
                        "color": "#aa44ff",
                        "mask": [20, 2, 4, 4],
                        "motion_role": "conditional",
                        "condition": "wind_gust",
                    },
                ],
            }
        ]
    )
    qa = _run_scene_qa(sp)
    codes = {(f.get("detail_id"), f["code"]) for f in qa["findings"]}
    assert ("drifting_static", "static-detail-drift") in codes
    assert ("cond_active_unanim", "dynamic-detail-unanimated") in codes
    assert ("cond_inactive_ok", "static-detail-drift") not in codes
    assert ("cond_unknown_still", "dynamic-detail-unanimated") not in codes
    assert any(
        ind["check"] == "conditional-detail-coverage" and ind.get("detail_id") == "cond_unknown_still"
        for ind in qa["indeterminate_checks"]
    )

    # On 1-frame static scenes, temporal conditional INDETERMINATE is NOT emitted
    sp_1f = _scene(
        [
            {
                "id": "base",
                "kind": "solid",
                "color": "#1a2a3a",
                "details": [
                    {
                        "id": "cond_still",
                        "color": "#aa44ff",
                        "mask": [2, 2, 4, 4],
                        "motion_role": "conditional",
                        "condition": "wind_gust",
                    }
                ],
            }
        ],
        frames=1,
    )
    qa_1f = _run_scene_qa(sp_1f)
    assert qa_1f["indeterminate_checks"] == []


# ---------------------------------------------------------------------------
# 3. Tier-3 Advisories: `uniform-detail-motion` & Adaptive `detail-hierarchy-shallow`
# ---------------------------------------------------------------------------


def test_tier3_uniform_detail_motion_and_adaptive_detail_hierarchy_shallow():
    # 3 sibling dynamic needles with identical pivot_rotate params except different spatial pivots -> warns!
    sp_uni = _scene(
        [
            {
                "id": "base",
                "kind": "solid",
                "color": "#202020",
                "details": [
                    {
                        "id": f"n{i}",
                        "color": "#ffcc00",
                        "mask": [4 + i * 8, 4, 2, 7],
                        "motion_role": "dynamic",
                        "operators": [{"kind": "pivot_rotate", "pivot": [5 + i * 8, 11], "angle_deg": 35, "phase_rad": 0.0}],
                    }
                    for i in range(3)
                ],
            }
        ]
    )
    qa_u = _run_scene_qa(sp_uni)
    assert qa_u["tier2_contracts"]["state"] == "PASS"
    assert any(f["code"] == "uniform-detail-motion" for f in qa_u["findings"])

    # Opting into synchronized=True suppresses uniform-detail-motion
    sp_sync = json.loads(json.dumps(sp_uni))
    sp_sync.pop("asset_kind", None)
    sp_sync.pop("_resolved_palette", None)
    sp_sync.pop("frames", None)
    for d in sp_sync["layers"][0]["details"]:
        d["synchronized"] = True
    qa_sync = _run_scene_qa(validate_scene_spec(sp_sync))
    assert not any(f["code"] == "uniform-detail-motion" for f in qa_sync["findings"])

    # detail-hierarchy-shallow fires on >=48x48 volumetric_2d with only primary entries
    vp_shallow = new_visual_plan(
        subject="console",
        canvas=[64, 64],
        form_mode="volumetric_2d",
        detail_hierarchy=[{"id": "body", "scale": "primary", "motion_role": "static"}],
    )
    sp_big = _scene([{"id": "bg", "kind": "solid", "color": "#202020"}], width=64, height=64, frames=2)
    qa_sh = _run_scene_qa(sp_big, visual_plan=vp_shallow)
    assert any(f["code"] == "detail-hierarchy-shallow" for f in qa_sh["findings"])

    # Adaptive skips: <48x48, flat_cel, and minimal_style=True all skip detail-hierarchy-shallow!
    sp_small = _scene([{"id": "bg", "kind": "solid", "color": "#202020"}], width=32, height=32, frames=2)
    assert not any(f["code"] == "detail-hierarchy-shallow" for f in _run_scene_qa(sp_small, visual_plan=vp_shallow)["findings"])

    vp_flat = json.loads(json.dumps(vp_shallow))
    vp_flat["form"]["mode"] = "flat_cel"
    assert not any(f["code"] == "detail-hierarchy-shallow" for f in _run_scene_qa(sp_big, visual_plan=vp_flat)["findings"])

    vp_min = json.loads(json.dumps(vp_shallow))
    vp_min["pixel_grammar"]["minimal_style"] = True
    assert not any(f["code"] == "detail-hierarchy-shallow" for f in _run_scene_qa(sp_big, visual_plan=vp_min)["findings"])


# ---------------------------------------------------------------------------
# 4. Pre-Detail Dither Shimmer, Rigged .pgrid QA Exemption & CLI Exit Code / --visual-plan
# ---------------------------------------------------------------------------


def test_cli_scene_build_qa_visual_plan_exit_code_and_canvas_size_print(tmp_path: Path, capsys):
    sc = {
        "schema": SCENE_SCHEMA,
        "name": "cli_qa_test",
        "canvas": {"width": 24, "height": 24},
        "frames": 4,
        "duration_ms": 100,
        "layers": [
            {
                "id": "base",
                "kind": "solid",
                "color": "#203040",
                "details": [
                    {
                        "id": "lamp",
                        "color": "#ffcc00",
                        "mask": [6, 6, 4, 4],
                        # No operators, yet visual_plan declares it dynamic!
                    }
                ],
            }
        ],
    }
    vp = new_visual_plan(
        subject="cli_qa_test",
        canvas=[24, 24],
        detail_hierarchy=[{"id": "lamp", "scale": "micro", "motion_role": "dynamic", "layer_id": "base"}],
    )
    sc_p = tmp_path / "scene.json"
    vp_p = tmp_path / "visual_plan.json"
    sc_p.write_text(json.dumps(sc, indent=2), encoding="utf-8")
    vp_p.write_text(json.dumps(vp, indent=2), encoding="utf-8")

    # 1. `pixelsmith scene check --visual-plan` returns exit code 1 on Tier-2 FAIL
    rc_chk = cli_main(["scene", "check", str(sc_p), "--visual-plan", str(vp_p), "--json"])
    out_chk = json.loads(capsys.readouterr().out)
    assert rc_chk == 1
    assert out_chk["tier2_contracts"]["state"] == "FAIL"
    assert any(f["code"] == "dynamic-detail-unanimated" for f in out_chk["findings"])

    # 2. `pixelsmith scene build --qa --visual-plan` returns exit code 1 AND non-JSON text prints canvas_size cleanly (cli.py:1465 fix!)
    rc_bld = cli_main(["scene", "build", str(sc_p), "-o", str(tmp_path / "out_fail"), "--qa", "--visual-plan", str(vp_p)])
    txt_bld = capsys.readouterr().out
    assert rc_bld == 1
    assert "24x24" in txt_bld
    assert "dynamic-detail-unanimated" in txt_bld


def test_rigged_pgrid_multihop_pixel_pulse_qa_zero_orphan_false_positives(tmp_path: Path):
    from pixelsmith.anim import _make_op_table, load_spec, resolve_frames_with_motion_context

    rig_dir = tmp_path / "rig_qa"
    rig_dir.mkdir()
    pal = [(20, 20, 30), (70, 80, 110), (160, 80, 30), (255, 210, 80), (255, 250, 210)]
    g = np.full((16, 20), -1, dtype=np.int16)
    g[8:14, 4:10] = 1
    g[4:8, 6:10] = 1
    g[5, 7] = 2  # 1px micro jewel inside staff
    g[10, 6] = 0  # static bolt on body
    Grid(g, pal).save(str(rig_dir / "master.pgrid"))

    p_rows = []
    for py in range(16):
        row = []
        for px in range(20):
            if 8 <= py < 14 and 4 <= px < 10:
                row.append("b")
            elif 4 <= py < 8 and 6 <= px < 10:
                row.append("s")
            else:
                row.append(".")
        p_rows.append("".join(row))
    (rig_dir / "master.parts").write_text(
        "\n".join(["pixelsmith-parts v1", "size 20x16", "parts", ". none", "? unknown", "b body", "s staff", "---", *p_rows]) + "\n",
        encoding="utf-8",
    )

    anat = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "parts": {
            "body": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
            "staff": {"parent": "body", "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
        },
        "joints": {
            "grip": {"child": "staff", "connectivity": 4, "min_contact_edges": 2},
        },
    }
    (rig_dir / "anatomy.json").write_text(json.dumps(anat, indent=2), encoding="utf-8")
    (rig_dir / "f1.patch").write_text("move_part body by 2,0 --with-children\n", encoding="utf-8")
    (rig_dir / "f2.patch").write_text("move_part body by 2,0 --with-children\n", encoding="utf-8")
    mplan = {
        "schema": "pixelsmith-motion-plan/1",
        "execution_profile": "character_cyclic",
        "operators": [
            {
                "id": "jewel_pulse",
                "kind": "micro_motion",
                "mode": "pixel_pulse",
                "part": "staff",
                "ramp_chars": ["2", "3", "4"],
                "coords": [[7, 5]],
                "cycles_per_loop": 1,
                "phase_rad": 0.0,
                "phase_spread_rad": 0.5,
            }
        ],
    }
    (rig_dir / "motion_plan.json").write_text(json.dumps(mplan, indent=2), encoding="utf-8")
    vp = new_visual_plan(
        subject="staff_rig",
        canvas=[20, 16],
        detail_hierarchy=[
            {"id": "body_bolt", "scale": "micro", "motion_role": "static", "part": "body", "coords": [[6, 10]]},
            {
                "id": "staff_jewel",
                "scale": "micro",
                "motion_role": "dynamic",
                "motion_kind": "appearance",
                "part": "staff",
                "coords": [[7, 5]],
            },
        ],
    )
    sp_obj = {
        "name": "rig_qa",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "motion_plan": "motion_plan.json",
        "loop": True,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 100},
            {"id": "f2", "base": "f1", "patch": "f2.patch", "duration_ms": 100},
        ],
    }
    sp_path = rig_dir / "spec.json"
    sp_path.write_text(json.dumps(sp_obj, indent=2), encoding="utf-8")
    sp = load_spec(str(sp_path), workspace_root=str(rig_dir))
    op_table = _make_op_table(sp)
    frames, mctx = resolve_frames_with_motion_context(sp, trace_enabled=True, op_table=op_table, visual_plan=vp)
    qa = evaluate_anim_qa(sp, frames, op_table=op_table, motion_ctx=mctx, visual_plan=vp)

    codes = {f["code"] for f in qa["findings"]}
    assert "dynamic-detail-unanimated" not in codes
    assert "static-detail-drift" not in codes
    assert "part-local-orphan" not in codes
    assert "new-orphans" not in codes
    assert "cluster-noise-regression" not in codes


def test_pre_detail_dither_shimmer_recognizes_oscillate_wrap():
    """Pre-detail dither-shimmer runs on parent_pre_detail_frames and recognizes oscillate(wrap=True)."""
    # 1. Layer with screen-space dither (`anchor_uv=False`) + `oscillate(wrap=True)` triggers `dither-shimmer`
    sc_shimmer = {
        "schema": SCENE_SCHEMA,
        "name": "dither_wrap_osc",
        "canvas": {"width": 24, "height": 24},
        "frames": 4,
        "duration_ms": 100,
        "layers": [
            {
                "id": "sky",
                "kind": "gradient",
                "stops": ["#102040", "#5080c0"],
                "direction": "horizontal",
                "dither": {"matrix": 4, "levels": 4, "strength": 1.0, "anchor_uv": False},
                "operators": [{"kind": "oscillate", "amp_x": 3, "wrap": True, "cycles_per_loop": 1}],
                "details": [
                    {
                        "id": "star",
                        "color": "#ffffff",
                        "mask": [10, 10, 2, 2],
                        "operators": [{"kind": "brightness_pulse", "min_gain": 0.6, "max_gain": 1.2}],
                    }
                ],
            }
        ],
    }
    v_shimmer = validate_scene_spec(sc_shimmer)
    rend_s = render_scene_layers(v_shimmer)
    assert next(m for m in rend_s["layer_meta"] if m["id"] == "sky")["has_wrap_op"] is True
    qa_s = _run_scene_qa(v_shimmer)
    assert any(f["code"] == "dither-shimmer" for f in qa_s["findings"])

    # 2. Anchored dither (`anchor_uv=True`) on the same moving parent with an animated sub-detail does NOT false-positive!
    sc_anchored = json.loads(json.dumps(sc_shimmer))
    sc_anchored["layers"][0]["dither"]["anchor_uv"] = True
    v_anchored = validate_scene_spec(sc_anchored)
    qa_a = _run_scene_qa(v_anchored)
    assert not any(f["code"] == "dither-shimmer" for f in qa_a["findings"])


def test_review_h2_m3_rigged_qa_coords_only_whole_part_file_mask_and_vp_motion_kind(tmp_path: Path, monkeypatch):
    """Covers H-2 (coords-only static detail on moving part, whole-part rigid motion, file-backed mask base_dir) & M-3 (visual_plan motion_kind inheritance)."""
    from PIL import Image
    from pixelsmith.anim import _make_op_table, load_spec, resolve_frames_with_motion_context

    # 1. M-3: scene.json declares motion_role="dynamic" WITHOUT motion_kind; visual_plan requires motion_kind="geometric"
    sc_m3 = _scene(
        [
            {
                "id": "base",
                "kind": "solid",
                "color": "#203040",
                "details": [
                    {
                        "id": "lamp",
                        "motion_role": "dynamic",
                        # motion_kind omitted in scene.json!
                        "color": "#ffcc00",
                        "mask": [6, 6, 4, 4],
                        "operators": [{"kind": "brightness_pulse", "min_gain": 0.5, "max_gain": 1.4}],
                    }
                ],
            }
        ],
        width=20,
        height=20,
        frames=4,
    )
    vp_m3 = new_visual_plan(
        subject="m3_inherit",
        canvas=[20, 20],
        detail_hierarchy=[{"id": "lamp", "scale": "micro", "motion_role": "dynamic", "motion_kind": "geometric", "layer_id": "base"}],
    )
    qa_m3 = _run_scene_qa(sc_m3, visual_plan=vp_m3)
    assert qa_m3["tier2_contracts"]["state"] == "FAIL"
    assert any(f["code"] == "dynamic-detail-unanimated" and f["detail_id"] == "lamp" for f in qa_m3["findings"])

    # 2. H-2: Rigged .pgrid with coords-only static detail (no "part"), whole-part dynamic "body", and relative file-backed PNG mask!
    rig_dir = tmp_path / "rig_h2"
    rig_dir.mkdir()
    pal = [(20, 20, 30), (70, 80, 110), (200, 100, 40), (255, 220, 90)]
    g = np.full((16, 20), -1, dtype=np.int16)
    g[8:14, 4:10] = 1   # body
    g[10, 6] = 0        # static bolt on body (declared via coords ONLY without "part"!)
    g[4:8, 6:10] = 2    # head
    Grid(g, pal).save(str(rig_dir / "master.pgrid"))

    # File-backed relative mask PNG covering body_bolt at (6, 10)
    mask_img = np.zeros((16, 20), dtype=np.uint8)
    mask_img[10, 6] = 255
    Image.fromarray(mask_img, mode="L").save(rig_dir / "bolt_mask.png")

    p_rows = []
    for py in range(16):
        row = []
        for px in range(20):
            if 8 <= py < 14 and 4 <= px < 10:
                row.append("b")
            elif 4 <= py < 8 and 6 <= px < 10:
                row.append("h")
            else:
                row.append(".")
        p_rows.append("".join(row))
    (rig_dir / "master.parts").write_text(
        "\n".join(["pixelsmith-parts v1", "size 20x16", "parts", ". none", "? unknown", "b body", "h head", "---", *p_rows]) + "\n",
        encoding="utf-8",
    )
    anat = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "parts": {
            "body": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
            "head": {"parent": "body", "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
        },
        "joints": {"neck": {"child": "head", "connectivity": 4, "min_contact_edges": 2}},
    }
    (rig_dir / "anatomy.json").write_text(json.dumps(anat, indent=2), encoding="utf-8")
    (rig_dir / "f1.patch").write_text("move_part body by 2,0 --with-children\n", encoding="utf-8")
    aspec = {
        "name": "h2_rig",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "loop": True,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 100},
        ],
    }
    sp_p = rig_dir / "spec.json"
    sp_p.write_text(json.dumps(aspec, indent=2), encoding="utf-8")

    # Change CWD away from rig_dir so relative file-backed mask tests base_dir propagation!
    other_cwd = tmp_path / "other_cwd"
    other_cwd.mkdir()
    monkeypatch.chdir(other_cwd)

    vp_h2 = new_visual_plan(
        subject="h2_rig",
        canvas=[20, 16],
        detail_hierarchy=[
            # Coords-only static micro detail (NO "part" field!) on moving body -> must PASS!
            {"id": "bolt_coords_only", "scale": "micro", "motion_role": "static", "coords": [[6, 10]]},
            # Relative file-backed PNG mask static detail on moving body -> must load via spec.dir and PASS!
            {"id": "bolt_file_mask", "scale": "micro", "motion_role": "static", "mask": {"kind": "png", "path": "bolt_mask.png"}},
            # Whole-part dynamic root "body" moving rigidly -> must PASS geometric!
            {"id": "body_whole", "scale": "primary", "motion_role": "dynamic", "motion_kind": "geometric", "part": "body"},
            # Whole-part static child "head" riding rigidly with body (zero motion relative to parent body!) -> must PASS!
            {"id": "head_follows_body", "scale": "secondary", "motion_role": "static", "part": "head"},
        ],
    )
    sp = load_spec(str(sp_p), workspace_root=str(rig_dir))
    op_table = _make_op_table(sp)
    frames, mctx = resolve_frames_with_motion_context(sp, trace_enabled=True, op_table=op_table, visual_plan=vp_h2)
    qa_h2 = evaluate_anim_qa(sp, frames, op_table=op_table, motion_ctx=mctx, visual_plan=vp_h2)
    codes_h2 = {f["code"] for f in qa_h2["findings"]}
    assert "static-detail-drift" not in codes_h2, qa_h2["findings"]
    assert "dynamic-detail-unanimated" not in codes_h2, qa_h2["findings"]

    # Negative check: declaring moving whole root part "body" as "static" MUST fail static-detail-drift!
    vp_h2_bad = new_visual_plan(
        subject="h2_rig_bad",
        canvas=[20, 16],
        detail_hierarchy=[{"id": "body_claimed_static", "scale": "primary", "motion_role": "static", "part": "body"}],
    )
    qa_h2_bad = evaluate_anim_qa(sp, frames, op_table=op_table, motion_ctx=mctx, visual_plan=vp_h2_bad)
    assert any(f["code"] == "static-detail-drift" and f["detail_id"] == "body_claimed_static" for f in qa_h2_bad["findings"])
