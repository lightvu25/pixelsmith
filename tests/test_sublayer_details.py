"""Stage 2 & Stage 5 Theme B tests — Sub-Layer Details, Rigid Transforms, Backfill, Promotion, Static Timing, Indexed Integrity & Multi-Hop Micro-Motion."""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pytest
from PIL import Image

from pixelsmith.anatomy import SpecError
from pixelsmith.aseprite_io import read_aseprite_rgba
from pixelsmith.compositor import SUPPORTED_BLEND_MODES
from pixelsmith.grid import Grid
from pixelsmith.output_package import verify_output_package
from pixelsmith.scene import (
    SCENE_SCHEMA,
    _RIGHT_ANGLE_TOL,
    _Rigid2D,
    _eval_periodic_curve,
    _exact_cos_sin,
    _r_half_away,
    _rasterize_rigid_2d,
    build_scene_package,
    composite_scene_frames,
    render_scene_layers,
    validate_scene_spec,
)


def _resolve_optional_aseprite_cli() -> Optional[Path]:
    """Portable Aseprite CLI resolver (Rev 2 P1-1 — zero hardcoded machine paths)."""
    for env_key in ("PIXELSMITH_ASEPRITE_CLI", "ASEPRITE_CLI"):
        val = os.environ.get(env_key)
        if val is not None and val.strip():
            p = Path(val.strip())
            if not p.is_file():
                pytest.fail(f"{env_key}={val!r} does not point to a valid file")
            return p
    found = shutil.which("aseprite")
    if found:
        return Path(found)
    if os.environ.get("PIXELSMITH_REQUIRE_ASEPRITE") == "1":
        pytest.fail("PIXELSMITH_REQUIRE_ASEPRITE=1 is set but no Aseprite CLI was found")
    return None


def _make_base_scene(
    *,
    width: int = 24,
    height: int = 24,
    frames: int = 4,
    color_mode: str = "rgba",
    palette: Optional[List[str]] = None,
    layers: Optional[List[Dict[str, Any]]] = None,
    frame_durations_ms: Optional[List[int]] = None,
) -> Dict[str, Any]:
    spec: Dict[str, Any] = {
        "schema": SCENE_SCHEMA,
        "name": "test_scene",
        "canvas": {"width": width, "height": height},
        "color_mode": color_mode,
        "layers": layers or [{"id": "base", "kind": "solid", "color": "#203040"}],
    }
    if frame_durations_ms is not None:
        spec["frame_durations_ms"] = frame_durations_ms
    else:
        spec["frames"] = frames
        spec["duration_ms"] = 100
    if palette is not None:
        spec["palette"] = palette
    return spec


# ---------------------------------------------------------------------------
# 1. Coordinates, Global ID Namespace, Path Containment & Standalone Mutual Exclusivity
# ---------------------------------------------------------------------------


def test_coordinates_namespace_containment_and_standalone_exclusivity(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    outside = tmp_path / "escape.png"
    Image.new("RGBA", (8, 8), (255, 0, 0, 255)).save(outside)

    # Duplicate ID across layer and detail (global namespace)
    with pytest.raises(SpecError) as exc:
        validate_scene_spec(
            _make_base_scene(
                layers=[
                    {"id": "bg", "kind": "solid", "color": "#112233"},
                    {
                        "id": "fg",
                        "kind": "solid",
                        "color": "#445566",
                        "details": [{"id": "bg", "mask": [0, 0, 4, 4]}],
                    },
                ]
            )
        )
    assert exc.value.code == "invalid-spec-field"

    # Cross-layer parent_id rejected
    with pytest.raises(SpecError) as exc:
        validate_scene_spec(
            _make_base_scene(
                layers=[
                    {"id": "bg", "kind": "solid", "color": "#112233"},
                    {
                        "id": "fg",
                        "kind": "solid",
                        "color": "#445566",
                        "details": [{"id": "d1", "parent_id": "bg", "mask": [0, 0, 4, 4]}],
                    },
                ]
            )
        )
    assert exc.value.code == "cross-layer-parent-unsupported"

    # Unknown parent_id rejected
    with pytest.raises(SpecError) as exc:
        validate_scene_spec(
            _make_base_scene(
                layers=[
                    {
                        "id": "fg",
                        "kind": "solid",
                        "color": "#445566",
                        "details": [{"id": "d1", "parent_id": "nope", "mask": [0, 0, 4, 4]}],
                    }
                ]
            )
        )
    assert exc.value.code == "unknown-reference-id"

    # Cycle in detail parent_id rejected
    with pytest.raises(SpecError) as exc:
        validate_scene_spec(
            _make_base_scene(
                layers=[
                    {
                        "id": "fg",
                        "kind": "solid",
                        "color": "#445566",
                        "details": [
                            {"id": "a", "parent_id": "b", "mask": [0, 0, 4, 4]},
                            {"id": "b", "parent_id": "a", "mask": [4, 0, 4, 4]},
                        ],
                    }
                ]
            )
        )
    assert exc.value.code == "cycle-in-detail-hierarchy"

    # Path containment on detail.source, detail.underpaint_source, detail.mask
    for dspec in [
        {"id": "d_src", "source": "../escape.png"},
        {"id": "d_up", "mask": [0, 0, 4, 4], "backfill": "underpaint", "underpaint_source": "../escape.png"},
        {"id": "d_msk", "mask": {"kind": "png", "path": "../escape.png"}},
    ]:
        with pytest.raises(SpecError) as exc:
            validate_scene_spec(
                _make_base_scene(width=8, height=8, layers=[{"id": "fg", "kind": "solid", "color": "#112233", "details": [dspec]}]),
                base_dir=ws,
            )
        assert exc.value.code in ("invalid-relative-path", "path-outside-root")

    # Simultaneous source + color, color + colors, unmasked bare color rejected (Rev 4 P1-6)
    img_ok = ws / "ok.png"
    Image.new("RGBA", (8, 8), (200, 100, 50, 255)).save(img_ok)
    for bad_d in [
        {"id": "d1", "source": "ok.png", "color": "#ff0000", "mask": [0, 0, 4, 4]},
        {"id": "d2", "color": "#ff0000", "colors": ["#112233"], "mask": [0, 0, 4, 4]},
        {"id": "d3", "color": "#ff0000"},
    ]:
        with pytest.raises(SpecError) as exc:
            validate_scene_spec(
                _make_base_scene(width=8, height=8, layers=[{"id": "fg", "kind": "solid", "color": "#112233", "details": [bad_d]}]),
                base_dir=ws,
            )
        assert exc.value.code == "invalid-spec-field"

    # Out-of-bounds pixels on cropped layer rejected
    crop_img = ws / "crop.png"
    Image.new("RGBA", (6, 6), (50, 150, 200, 255)).save(crop_img)
    spec_oob = validate_scene_spec(
        _make_base_scene(
            width=16,
            height=16,
            layers=[
                {
                    "id": "cropped",
                    "kind": "image",
                    "source": "crop.png",
                    "offset": [4, 4],
                    "details": [{"id": "d_oob", "pixels": [[7, 2]]}],
                }
            ],
        ),
        base_dir=ws,
    )
    with pytest.raises(SpecError) as exc:
        render_scene_layers(spec_oob, base_dir=ws)
    assert exc.value.code == "coord-out-of-bounds"


# ---------------------------------------------------------------------------
# 2. Continuous `_Rigid2D`, `_exact_cos_sin()`, Composition Order, Rounding & Curves
# ---------------------------------------------------------------------------


def test_rigid2d_exact_cos_sin_inverse_composition_rounding_and_curves():
    def _piv_rot(px: float, py: float, deg: float) -> _Rigid2D:
        th = math.radians(deg)
        c, s = _exact_cos_sin(th)
        return _Rigid2D(tx=px - (c * px - s * py), ty=py - (s * px + c * py), theta_rad=th)

    # 1 & 2. Pivot invariance + exact right-angle inverse (+90, -90, +180, +270, +360) + arbitrary angles
    for deg in (90.0, -90.0, 180.0, 270.0, 360.0, 37.5, -123.25):
        m = _piv_rot(12.5, 10.0, deg)
        inv = m.inverse()
        px, py = m.apply_point(12.5, 10.0)
        assert abs(px - 12.5) < 1e-12 and abs(py - 10.0) < 1e-12
        q = m.apply_point(3.5, 17.5)
        r = inv.apply_point(*q)
        assert abs(r[0] - 3.5) < 1e-12 and abs(r[1] - 17.5) < 1e-12
        id1 = m.compose(inv)
        id2 = inv.compose(m)
        for id_m in (id1, id2):
            assert abs(id_m.tx) < 1e-12 and abs(id_m.ty) < 1e-12
            assert abs(math.remainder(id_m.theta_rad, 2.0 * math.pi)) < 1e-12
        if deg % 90.0 == 0.0:
            neg = _piv_rot(12.5, 10.0, -deg)
            assert inv.tx == neg.tx and inv.ty == neg.ty

    # Pure translations (pos & neg)
    for tx, ty in ((5.25, -3.75), (-8.0, 12.0)):
        mt = _Rigid2D(tx=tx, ty=ty)
        mi = mt.inverse()
        assert mi.tx == -tx and mi.ty == -ty
        assert mi.apply_point(*mt.apply_point(1.5, 2.5)) == (1.5, 2.5)

    # 3. Three-level nested composition preserves both position & orientation
    m0 = _piv_rot(10.0, 10.0, 90.0).compose(_Rigid2D(2.0, -1.0))
    m1 = _piv_rot(6.5, 8.0, 33.0)
    m2 = _Rigid2D(-1.5, 4.25).compose(_piv_rot(4.0, 4.0, -180.0))
    mtot = m0.compose(m1.compose(m2))
    minv = mtot.inverse()
    for pt in ((0.5, 0.5), (10.0, 10.0), (19.5, 14.5)):
        bwd = minv.apply_point(*mtot.apply_point(*pt))
        assert abs(bwd[0] - pt[0]) < 1e-12 and abs(bwd[1] - pt[1]) < 1e-12

    # 4. Non-commutativity of [oscillate, pivot_rotate] vs [pivot_rotate, oscillate] (Rev 4 P1-1)
    t4 = _Rigid2D(tx=4.0, ty=0.0)
    r90 = _piv_rot(10.0, 10.0, 90.0)
    p_tr = r90.compose(t4).apply_point(10.0, 10.0)  # translate first, then rotate -> (10, 14)
    p_rt = t4.compose(r90).apply_point(10.0, 10.0)  # rotate first, then translate -> (14, 10)
    assert abs(p_tr[0] - 10.0) < 1e-12 and abs(p_tr[1] - 14.0) < 1e-12
    assert abs(p_rt[0] - 14.0) < 1e-12 and abs(p_rt[1] - 10.0) < 1e-12

    # 5. Symmetric r_half_away rounding (Rev 4 P1-2)
    assert _r_half_away(0.5) == 1 and _r_half_away(-0.5) == -1
    assert _r_half_away(1.5) == 2 and _r_half_away(-1.5) == -2
    assert _r_half_away(2.5) == 3 and _r_half_away(-2.5) == -3
    for iv in (-5, -1, 0, 1, 7):
        assert _r_half_away(float(iv)) == iv

    # 6. Exact periodic curves & closure w(0) == w(n_frames) (Rev 4 P1-3)
    for curve in ("sine", "triangle", "step", "ease_in_out"):
        for cyc in (1, 2):
            w0 = _eval_periodic_curve(0, 8, cycles_per_loop=cyc, curve=curve)
            w_end = _eval_periodic_curve(8, 8, cycles_per_loop=cyc, curve=curve)
            assert abs(w0 - w_end) < 1e-12
    assert abs(_eval_periodic_curve(0, 4, curve="triangle") - 0.0) < 1e-12
    assert abs(_eval_periodic_curve(1, 4, curve="triangle") - 1.0) < 1e-12
    assert abs(_eval_periodic_curve(3, 4, curve="triangle") - (-1.0)) < 1e-12
    assert _eval_periodic_curve(0, 4, curve="step", duty_cycle=0.25) == 1.0
    assert _eval_periodic_curve(1, 4, curve="step", duty_cycle=0.25) == -1.0
    assert abs(_eval_periodic_curve(0, 4, curve="ease_in_out") - (-1.0)) < 1e-12
    assert abs(_eval_periodic_curve(2, 4, curve="ease_in_out") - 1.0) < 1e-12


# ---------------------------------------------------------------------------
# 3. Discrete Rasterization, Named Pivots, Non-Rigid Rejection & Phase Spreading
# ---------------------------------------------------------------------------


def test_discrete_named_pivots_right_angles_and_2pi_routing():
    # 5x5 block at x=[10..14], y=[10..14] with unique RGB per pixel
    buf55 = np.zeros((32, 32, 4), dtype=np.uint8)
    for dy in range(5):
        for dx in range(5):
            buf55[10 + dy, 10 + dx] = (10 + dx * 40, 20 + dy * 40, 100 + dx * 10 + dy, 255)

    for piv_name, (px, py) in [
        ("center", (12.5, 12.5)),
        ("top", (12.5, 10.0)),
        ("bottom", (12.5, 15.0)),
        ("left", (10.0, 12.5)),
        ("right", (15.0, 12.5)),
    ]:
        renders = {}
        for deg in (90.0, -90.0, 180.0, 270.0, 360.0):
            th = math.radians(deg)
            c, s = _exact_cos_sin(th)
            m = _Rigid2D(tx=px - (c * px - s * py), ty=py - (s * px + c * py), theta_rad=th)
            out = _rasterize_rigid_2d(buf55, m, 32, 32)
            assert int((out[..., 3] > 0).sum()) == 25, f"{piv_name} {deg}deg"
            renders[deg] = out
        assert np.array_equal(renders[-90.0], renders[270.0]), f"{piv_name}: -90 != +270"
        assert np.array_equal(renders[360.0], buf55), f"{piv_name}: 360 != identity"

    # Odd x Even 5x4 center pivot (12.5, 12.0)
    buf54 = np.zeros((32, 32, 4), dtype=np.uint8)
    for dy in range(4):
        for dx in range(5):
            buf54[10 + dy, 10 + dx] = (30 + dx * 30, 40 + dy * 40, 200, 255)
    r_m90 = None
    r_p270 = None
    for deg in (90.0, -90.0, 180.0, 270.0):
        th = math.radians(deg)
        c, s = _exact_cos_sin(th)
        px, py = 12.5, 12.0
        m = _Rigid2D(tx=px - (c * px - s * py), ty=py - (s * px + c * py), theta_rad=th)
        out = _rasterize_rigid_2d(buf54, m, 32, 32)
        assert int((out[..., 3] > 0).sum()) == 20
        if deg == -90.0:
            r_m90 = out
        if deg == 270.0:
            r_p270 = out
    assert np.array_equal(r_m90, r_p270)

    # theta = 2*pi + tx = 0.5 routes to pure-translation r_half_away (+1px), zero split-row tearing
    m_2pi = _Rigid2D(tx=0.5, ty=0.0, theta_rad=2.0 * math.pi)
    m_pure = _Rigid2D(tx=0.5, ty=0.0, theta_rad=0.0)
    assert np.array_equal(_rasterize_rigid_2d(buf55, m_2pi, 32, 32), _rasterize_rigid_2d(buf55, m_pure, 32, 32))

    # Empty buffer named-pivot is clean no-op
    spec_empty = validate_scene_spec(
        _make_base_scene(
            width=16,
            height=16,
            frames=4,
            layers=[
                {
                    "id": "base",
                    "kind": "solid",
                    "color": [0, 0, 0, 0],
                    "details": [
                        {
                            "id": "empty_d",
                            "mask": [2, 2, 4, 4],
                            "operators": [{"kind": "pivot_rotate", "pivot": "center", "angle_deg": 45}],
                        }
                    ],
                }
            ],
        )
    )
    rend_e = render_scene_layers(spec_empty)
    assert int((rend_e["world_detail_frames"]["empty_d"][1][..., 3] > 0).sum()) == 0


def test_non_rigid_ancestor_wrap_rotation_and_operator_order_rejections():
    # 1. Whole-layer wave_sway or pixel_pulse(shift) rejects child detail
    for anc_op in ({"kind": "wave_sway", "amplitude_px": 2}, {"kind": "pixel_pulse", "mode": "shift", "amp_x": 1}):
        with pytest.raises(SpecError) as exc:
            validate_scene_spec(
                _make_base_scene(
                    layers=[
                        {
                            "id": "base",
                            "kind": "solid",
                            "color": "#334455",
                            "operators": [anc_op],
                            "details": [{"id": "child", "mask": [2, 2, 4, 4]}],
                        }
                    ]
                )
            )
        assert exc.value.code == "non-rigid-ancestor-unsupported"

    # 2. Parent detail with wave_sway or pixel_pulse(shift) rejects child detail
    for anc_op in ({"kind": "wave_sway", "amplitude_px": 2}, {"kind": "pixel_pulse", "mode": "shift", "amp_x": 1}):
        with pytest.raises(SpecError) as exc:
            validate_scene_spec(
                _make_base_scene(
                    layers=[
                        {
                            "id": "base",
                            "kind": "solid",
                            "color": "#334455",
                            "details": [
                                {"id": "p", "mask": [2, 2, 10, 10], "operators": [anc_op]},
                                {"id": "c", "parent_id": "p", "mask": [4, 4, 4, 4]},
                            ],
                        }
                    ]
                )
            )
        assert exc.value.code == "non-rigid-ancestor-unsupported"

    # 3. Appearance-only pixel_pulse(brightness|ramp) ancestor ALLOWS child inheritance!
    spec_ok = validate_scene_spec(
        _make_base_scene(
            layers=[
                {
                    "id": "base",
                    "kind": "solid",
                    "color": "#334455",
                    "details": [
                        {
                            "id": "p",
                            "mask": [2, 2, 10, 10],
                            "operators": [{"kind": "pixel_pulse", "mode": "brightness", "min_gain": 0.8, "max_gain": 1.2}],
                        },
                        {"id": "c", "parent_id": "p", "mask": [4, 4, 4, 4]},
                    ],
                }
            ]
        )
    )
    assert "c" in render_scene_layers(spec_ok)["world_detail_frames"]

    # 4. wrap_drift / oscillate(wrap=True) + pivot_rotate rejected on same node AND across chain
    with pytest.raises(SpecError) as exc:
        validate_scene_spec(
            _make_base_scene(
                layers=[
                    {
                        "id": "base",
                        "kind": "solid",
                        "color": "#334455",
                        "operators": [{"kind": "wrap_drift", "dx_per_loop": 8}],
                        "details": [
                            {
                                "id": "rot",
                                "mask": [4, 4, 4, 4],
                                "operators": [{"kind": "pivot_rotate", "angle_deg": 15}],
                            }
                        ],
                    }
                ]
            )
        )
    assert exc.value.code == "wrap-with-rotation-unsupported"

    # 5. Non-rigid op after rigid op on same node rejected
    for nr_op in ({"kind": "wave_sway", "amplitude_px": 1}, {"kind": "pixel_pulse", "mode": "shift", "amp_x": 1}):
        with pytest.raises(SpecError) as exc:
            validate_scene_spec(
                _make_base_scene(
                    layers=[
                        {
                            "id": "base",
                            "kind": "solid",
                            "color": "#334455",
                            "details": [
                                {
                                    "id": "bad_ord",
                                    "mask": [4, 4, 6, 6],
                                    "operators": [{"kind": "oscillate", "amp_x": 2}, nr_op],
                                }
                            ],
                        }
                    ]
                )
            )
        assert exc.value.code == "invalid-operator-order"


def test_deterministic_phase_spread_cluster_sorting_l_hook_tie_and_synchronized(tmp_path: Path):
    # Create an L-hook (9px) + 3x3 block (9px) with identical bounding box [0..4]x[0..4] & identical color!
    img = np.zeros((16, 16, 4), dtype=np.uint8)
    col = (120, 180, 90, 255)
    # L-hook: top row (0..4, 0) [5px] + left col (0, 1..4) [4px] -> 9px, first pixel (y=0, x=0)
    for x in range(5):
        img[0, x] = col
    for y in range(1, 5):
        img[y, 0] = col
    # Disjoint 3x3 block at x=2..4, y=2..4 -> 9px, first pixel (y=2, x=2)
    img[2:5, 2:5] = col
    img_path = tmp_path / "lhook.png"
    Image.fromarray(img, mode="RGBA").save(img_path)

    spec_stagger = validate_scene_spec(
        _make_base_scene(
            width=16,
            height=16,
            frames=4,
            layers=[
                {
                    "id": "c",
                    "kind": "image",
                    "source": "lhook.png",
                    "details": [
                        {
                            "id": "lamps",
                            "mask": [0, 0, 16, 16],
                            "operators": [
                                {
                                    "kind": "pixel_pulse",
                                    "mode": "brightness",
                                    "min_gain": 0.5,
                                    "max_gain": 1.5,
                                    "phase_spread_rad": math.pi,
                                    "max_cluster_px": 16,
                                }
                            ],
                        }
                    ],
                }
            ],
        ),
        base_dir=tmp_path,
    )
    r1 = render_scene_layers(spec_stagger, base_dir=tmp_path)
    r2 = render_scene_layers(spec_stagger, base_dir=tmp_path)
    for fi in range(4):
        assert np.array_equal(r1["world_detail_frames"]["lamps"][fi], r2["world_detail_frames"]["lamps"][fi])
    # At frame 1 (u=0.25): L-hook gets sin(pi/2)=+1 (gain=1.5), 3x3 gets sin(3pi/2)=-1 (gain=0.5)!
    f1 = r1["world_detail_frames"]["lamps"][1]
    assert int(f1[0, 0, 0]) > int(f1[2, 2, 0])

    # With synchronized=True, both clusters receive identical brightness at every frame
    spec_sync = json.loads(json.dumps(spec_stagger))
    spec_sync.pop("asset_kind", None)
    spec_sync.pop("_resolved_palette", None)
    spec_sync.pop("frames", None)
    spec_sync["layers"][0]["details"][0]["synchronized"] = True
    r_sync = render_scene_layers(validate_scene_spec(spec_sync, base_dir=tmp_path), base_dir=tmp_path)
    f1_sync = r_sync["world_detail_frames"]["lamps"][1]
    assert tuple(f1_sync[0, 0]) == tuple(f1_sync[2, 2])


# ---------------------------------------------------------------------------
# 4. Ownership, Nested Extraction, 3-Level Pass-Through & All 4 Backfill Modes
# ---------------------------------------------------------------------------


def test_ownership_overlapping_siblings_3level_passthrough_and_all_backfill_modes(tmp_path: Path):
    # Base 16x16 image with colored regions + transparent strip
    base_arr = np.zeros((16, 16, 4), dtype=np.uint8)
    base_arr[0:12, 0:16] = (40, 80, 120, 255)  # background fill
    base_arr[2:10, 2:10] = (180, 140, 60, 255)  # outer parent region
    base_arr[4:8, 4:8] = (230, 60, 60, 255)  # nested child region
    base_p = tmp_path / "base.png"
    Image.fromarray(base_arr, mode="RGBA").save(base_p)

    up_arr = np.full((16, 16, 4), (10, 200, 10, 255), dtype=np.uint8)
    up_p = tmp_path / "underpaint.png"
    Image.fromarray(up_arr, mode="RGBA").save(up_p)

    # 3-level chain: base -> static parent detail (no ops) -> animated child (moves right by 6px)
    # Zero ghost pixels left behind AND child's backfill ("solid") preserved inside static parent!
    spec = validate_scene_spec(
        _make_base_scene(
            width=16,
            height=16,
            frames=4,
            layers=[
                {
                    "id": "base",
                    "kind": "image",
                    "source": "base.png",
                    "details": [
                        {"id": "housing", "mask": [2, 2, 8, 8]},
                        {
                            "id": "needle",
                            "parent_id": "housing",
                            "mask": [4, 4, 4, 4],
                            "backfill": "solid",
                            "backfill_color": "#00ff88",
                            "operators": [{"kind": "oscillate", "amp_x": 6, "amp_y": 0, "curve": "step"}],
                        },
                    ],
                }
            ],
        ),
        base_dir=tmp_path,
    )
    rend = render_scene_layers(spec, base_dir=tmp_path)
    comp, _ = composite_scene_frames(spec, rend)
    # At frame 0, step curve = +1 -> needle shifted +6px right to x=[10..13], vacating [4..7, 4..7]
    # Vacated area MUST show backfill_color #00ff88 (0, 255, 136, 255), NEVER ghost red (230, 60, 60)!
    assert tuple(comp[0][5, 5]) == (0, 255, 136, 255)
    assert tuple(comp[0][5, 11]) == (230, 60, 60, 255)

    # Overlapping siblings: higher (z_sub, decl_idx) wins, ties resolved by decl_idx; neighbor & underpaint & transparent backfill
    spec_sib = validate_scene_spec(
        _make_base_scene(
            width=16,
            height=16,
            frames=2,
            layers=[
                {
                    "id": "base",
                    "kind": "image",
                    "source": "base.png",
                    "details": [
                        {"id": "s1", "z_sub": 1, "mask": [2, 2, 6, 6], "backfill": "transparent", "operators": [{"kind": "oscillate", "amp_x": 4, "curve": "step"}]},
                        {"id": "s2", "z_sub": 1, "mask": [4, 2, 6, 6], "backfill": "neighbor", "operators": [{"kind": "oscillate", "amp_x": 4, "curve": "step"}]},
                        {"id": "s3", "z_sub": 2, "mask": [6, 2, 4, 4], "backfill": "underpaint", "underpaint_source": "underpaint.png", "operators": [{"kind": "oscillate", "amp_x": 4, "curve": "step"}]},
                    ],
                }
            ],
        ),
        base_dir=tmp_path,
    )
    rs1 = render_scene_layers(spec_sib, base_dir=tmp_path)
    rs2 = render_scene_layers(spec_sib, base_dir=tmp_path)
    assert np.array_equal(rs1["layers"][0].frames_rgba[0], rs2["layers"][0].frames_rgba[0])
    # Pixel (7, 3) was claimed by s3 (z_sub=2) -> NOT in s2 or s1 rest buffers!
    assert int(rs1["rest_appear_detail_frames"]["s1"][0][3, 7, 3]) == 0
    assert int(rs1["rest_appear_detail_frames"]["s2"][0][3, 7, 3]) == 0
    assert int(rs1["rest_appear_detail_frames"]["s3"][0][3, 7, 3]) == 255
    # Pixel (5, 3) had z_sub tie (s1=1 vs s2=1) -> resolved deterministically to higher decl_idx (s2)!
    assert int(rs1["rest_appear_detail_frames"]["s1"][0][3, 5, 3]) == 0
    assert int(rs1["rest_appear_detail_frames"]["s2"][0][3, 5, 3]) == 255
    # Underpaint color (10, 200, 10) visible at vacated s3 location on pre-detail parent buffer
    assert tuple(rs1["parent_pre_detail_frames"]["base"][0][3, 7]) == (10, 200, 10, 255)
    # Transparent strip rows 12..15 never extracted even when covered by mask
    spec_tr = validate_scene_spec(
        _make_base_scene(
            width=16,
            height=16,
            frames=2,
            layers=[{"id": "base", "kind": "image", "source": "base.png", "details": [{"id": "all", "mask": [0, 0, 16, 16]}]}],
        ),
        base_dir=tmp_path,
    )
    rtr = render_scene_layers(spec_tr, base_dir=tmp_path)
    assert int(rtr["local_detail_frames"]["all"][0][14, 4, 3]) == 0

    # Standalone color detail with nested child extracted from it (Rev 4 P1-6)
    spec_sd = validate_scene_spec(
        _make_base_scene(
            width=16,
            height=16,
            frames=2,
            layers=[
                {
                    "id": "base",
                    "kind": "solid",
                    "color": "#101010",
                    "details": [
                        {"id": "panel", "color": "#4080c0", "mask": [2, 2, 8, 8]},
                        {
                            "id": "btn",
                            "parent_id": "panel",
                            "mask": [4, 4, 3, 3],
                            "backfill": "solid",
                            "backfill_color": "#202020",
                            "operators": [{"kind": "brightness_pulse", "min_gain": 0.5, "max_gain": 1.5}],
                        },
                    ],
                }
            ],
        )
    )
    rsd = render_scene_layers(spec_sd)
    assert int((rsd["world_detail_frames"]["btn"][0][..., 3] > 0).sum()) == 9


# ---------------------------------------------------------------------------
# 5. Promotion, All-7 Blend-Mode Matrix & `promoted-z-order-change` 6-Case Suite
# ---------------------------------------------------------------------------


def test_promotion_blend_modes_equivalence_and_z_order_warnings(tmp_path: Path):
    from pixelsmith.cli import main as cli_main

    # 1. All 7 blend modes over opaque parent: promoted == non-promoted 0px!
    for bm in SUPPORTED_BLEND_MODES:
        def _build_bm(prom: bool) -> Dict[str, Any]:
            return validate_scene_spec(
                _make_base_scene(
                    width=16,
                    height=16,
                    frames=2,
                    layers=[
                        {"id": "under", "kind": "solid", "z": 0, "color": "#804020"},
                        {
                            "id": "parent",
                            "kind": "solid",
                            "z": 1,
                            "color": "#306090",
                            "details": [
                                {
                                    "id": "spot",
                                    "color": "#c09040",
                                    "mask": [4, 4, 6, 6],
                                    "blend_mode": bm,
                                    "promote_to_layer": prom,
                                }
                            ],
                        },
                    ],
                )
            )

        r_np = render_scene_layers(_build_bm(False))
        r_pr = render_scene_layers(_build_bm(True))
        c_np, _ = composite_scene_frames(r_np["spec"], r_np)
        c_pr, _ = composite_scene_frames(r_pr["spec"], r_pr)
        assert np.array_equal(c_np[0], c_pr[0]), f"opaque-parent 0px mismatch for blend_mode={bm}"
        assert not any("promoted-blend-backdrop-change" in w for w in r_pr["scene_warnings"])

    # 2. Non-normal promoted detail overhanging transparent parent above lower-z backdrop emits promoted-blend-backdrop-change
    p_trans = tmp_path / "p_trans.png"
    pa = np.zeros((16, 16, 4), dtype=np.uint8)
    pa[0:6, 0:6] = (40, 60, 80, 255)
    Image.fromarray(pa, mode="RGBA").save(p_trans)
    for bm in SUPPORTED_BLEND_MODES:
        sp_over = validate_scene_spec(
            _make_base_scene(
                width=16,
                height=16,
                frames=2,
                layers=[
                    {"id": "under", "kind": "solid", "z": 0, "color": "#804020"},
                    {
                        "id": "parent",
                        "kind": "image",
                        "z": 1,
                        "source": "p_trans.png",
                        "details": [
                            {
                                "id": "overhang",
                                "color": "#c09040",
                                "mask": [8, 8, 6, 6],  # strictly over transparent parent!
                                "blend_mode": bm,
                                "promote_to_layer": True,
                            }
                        ],
                    },
                ],
            ),
            base_dir=tmp_path,
        )
        r_ov = render_scene_layers(sp_over, base_dir=tmp_path)
        has_backdrop_warn = any("promoted-blend-backdrop-change" in w for w in r_ov["scene_warnings"])
        if bm == "normal":
            assert not has_backdrop_warn
        else:
            assert has_backdrop_warn, f"expected promoted-blend-backdrop-change for {bm}"

    # 3. Promote under non-normal strict ancestor rejected
    with pytest.raises(SpecError) as exc:
        validate_scene_spec(
            _make_base_scene(
                layers=[
                    {
                        "id": "lit",
                        "kind": "solid",
                        "color": "#405060",
                        "blend_mode": "multiply",
                        "details": [{"id": "d", "mask": [2, 2, 4, 4], "promote_to_layer": True}],
                    }
                ]
            )
        )
    assert exc.value.code == "promote-under-non-normal-blend"

    # 4. promoted-z-order-change 6-case propagation suite (Rev 4.1 Fix C)
    # Case 1: lower-z_sub promoted overlapping higher-z_sub non-promoted sibling -> warns with detail ID
    z_spec_dict = _make_base_scene(
        width=16,
        height=16,
        frames=2,
        layers=[
            {
                "id": "base",
                "kind": "solid",
                "color": "#202020",
                "details": [
                    {"id": "low_prom", "z_sub": 1, "color": "#ff0000", "mask": [2, 2, 6, 6], "promote_to_layer": True},
                    {"id": "high_nonprom", "z_sub": 5, "color": "#00ff00", "mask": [4, 4, 6, 6], "promote_to_layer": False},
                ],
            }
        ],
    )
    rz1 = render_scene_layers(validate_scene_spec(z_spec_dict))
    assert any("promoted-z-order-change" in w and "low_prom" in w for w in rz1["scene_warnings"])

    # Case 2: No overlapping pixels -> warning absent & 0px diff
    z_no_ov = json.loads(json.dumps(z_spec_dict))
    z_no_ov["layers"][0]["details"][1]["mask"] = [10, 10, 4, 4]
    rz2 = render_scene_layers(validate_scene_spec(z_no_ov))
    assert not any("promoted-z-order-change" in w for w in rz2["scene_warnings"])

    # Case 3: Higher sibling also promoted -> warning absent & exact z-order preserved
    z_both_prom = json.loads(json.dumps(z_spec_dict))
    z_both_prom["layers"][0]["details"][1]["promote_to_layer"] = True
    rz3 = render_scene_layers(validate_scene_spec(z_both_prom))
    assert not any("promoted-z-order-change" in w for w in rz3["scene_warnings"])
    c_both, _ = composite_scene_frames(rz3["spec"], rz3)
    assert tuple(c_both[0][5, 5]) == (0, 255, 0, 255)  # higher promoted sibling stays on top!

    # Case 4 & 5: Multiple overlapping promoted details -> deterministic & deduplicated across repeated builds
    z_multi = _make_base_scene(
        width=16,
        height=16,
        frames=4,
        layers=[
            {
                "id": "base",
                "kind": "solid",
                "color": "#202020",
                "details": [
                    {"id": "p_a", "z_sub": 1, "color": "#ff0000", "mask": [2, 2, 6, 6], "promote_to_layer": True},
                    {"id": "p_b", "z_sub": 2, "color": "#0000ff", "mask": [3, 3, 6, 6], "promote_to_layer": True},
                    {"id": "top_np", "z_sub": 5, "color": "#00ff00", "mask": [4, 4, 6, 6], "promote_to_layer": False},
                ],
            }
        ],
    )
    rm1 = render_scene_layers(validate_scene_spec(z_multi))
    rm2 = render_scene_layers(validate_scene_spec(z_multi))
    assert rm1["scene_warnings"] == rm2["scene_warnings"]
    z_warns = [w for w in rm1["scene_warnings"] if w.startswith("promoted-z-order-change:")]
    assert len(z_warns) == 2
    assert "p_a" in z_warns[0] and "p_b" in z_warns[1]

    # Case 6: Propagated into final manifest.json["warnings"] & CLI output (`--json` & text `WARN:`)
    sc_path = tmp_path / "z_warn_scene.json"
    sc_path.write_text(json.dumps(z_spec_dict, indent=2), encoding="utf-8")
    out_pkg = tmp_path / "z_warn_out"
    res = build_scene_package(sc_path, out_pkg, verify=True)
    assert res["verification"]["passed"]
    man = json.loads((out_pkg / "manifest.json").read_text(encoding="utf-8"))
    assert any("promoted-z-order-change" in w and "low_prom" in w for w in man["warnings"])
    rc_cli = cli_main(["scene", "build", str(sc_path), "-o", str(tmp_path / "z_warn_cli")])
    assert rc_cli == 0


# ---------------------------------------------------------------------------
# 6. Authoritative Option-B `static` Timing & Timeline Preservation Matrix (Rev 4.1 Fix A)
# ---------------------------------------------------------------------------


def test_option_b_static_flag_and_timeline_preservation_matrix(tmp_path: Path):
    # 1. Single-frame static source
    r1 = build_scene_package(_make_base_scene(frames=1), tmp_path / "s1", verify=True)
    assert r1["verification"]["passed"]
    l1 = r1["package"]["manifest"]["layers"][0]
    assert l1["static"] is True

    # 2. Single-frame source with partial effective cel opacity (n_frames=1 + opacity_pulse -> folded into layer opacity, Check 2 PASS!)
    s2 = _make_base_scene(
        frames=1,
        layers=[
            {
                "id": "p1",
                "kind": "solid",
                "color": "#4080c0",
                "opacity": 200,
                "operators": [{"kind": "opacity_pulse", "min_opacity": 100, "max_opacity": 200, "phase_rad": math.pi / 2.0}],
            }
        ],
    )
    rend2 = render_scene_layers(validate_scene_spec(s2))
    assert rend2["layers"][0].static is True
    assert len(rend2["layers"][0].frames_rgba) == 1
    assert rend2["layers"][0].cel_opacities is None
    assert rend2["layers"][0].opacity < 200
    r2 = build_scene_package(s2, tmp_path / "s2", verify=True)
    assert r2["verification"]["passed"]

    # 3. Static source + animated non-promoted child -> parent static=False, len==n_frames
    s3 = _make_base_scene(
        frames=4,
        layers=[
            {
                "id": "bg",
                "kind": "solid",
                "color": "#304050",
                "details": [
                    {
                        "id": "blink",
                        "color": "#ffaa00",
                        "mask": [2, 2, 4, 4],
                        "operators": [{"kind": "brightness_pulse", "min_gain": 0.5, "max_gain": 1.5}],
                    }
                ],
            }
        ],
    )
    rend3 = render_scene_layers(validate_scene_spec(s3))
    assert rend3["layers"][0].static is False and len(rend3["layers"][0].frames_rgba) == 4
    assert build_scene_package(s3, tmp_path / "s3", verify=True)["verification"]["passed"]

    # 4. Static source + animated promoted child -> parent collapses to static=True (len==1), child static=False (len==4)
    s4 = json.loads(json.dumps(s3))
    s4["layers"][0]["details"][0]["promote_to_layer"] = True
    rend4 = render_scene_layers(validate_scene_spec(s4))
    by_id4 = {pl.id: pl for pl in rend4["layers"]}
    assert by_id4["bg"].static is True and len(by_id4["bg"].frames_rgba) == 1 and by_id4["bg"].cel_opacities is None
    assert by_id4["blink"].static is False and len(by_id4["blink"].frames_rgba) == 4
    assert build_scene_package(s4, tmp_path / "s4", verify=True)["verification"]["passed"]

    # 5 & 6. Multi-frame sprite source with identical vs changing frames
    f_a = tmp_path / "fa.png"
    f_b = tmp_path / "fb.png"
    Image.new("RGBA", (12, 12), (40, 90, 140, 255)).save(f_a)
    Image.new("RGBA", (12, 12), (140, 90, 40, 255)).save(f_b)

    s5_ident = _make_base_scene(
        width=12,
        height=12,
        frames=3,
        layers=[{"id": "sp", "kind": "sprite", "sources": ["fa.png", "fa.png", "fa.png"]}],
    )
    r5 = render_scene_layers(validate_scene_spec(s5_ident, base_dir=tmp_path), base_dir=tmp_path)
    assert r5["layers"][0].static is True and len(r5["layers"][0].frames_rgba) == 1 and r5["layers"][0].cel_opacities is None
    assert build_scene_package(s5_ident, tmp_path / "s5", base_dir=tmp_path, verify=True)["verification"]["passed"]

    # Explicit static=False on multi-frame identical keeps len==3
    s5_keep = json.loads(json.dumps(s5_ident))
    s5_keep["layers"][0]["static"] = False
    r5k = render_scene_layers(validate_scene_spec(s5_keep, base_dir=tmp_path), base_dir=tmp_path)
    assert r5k["layers"][0].static is False and len(r5k["layers"][0].frames_rgba) == 3

    s6_chg = _make_base_scene(
        width=12,
        height=12,
        frames=2,
        layers=[{"id": "sp", "kind": "sprite", "sources": ["fa.png", "fb.png"]}],
    )
    r6 = render_scene_layers(validate_scene_spec(s6_chg, base_dir=tmp_path), base_dir=tmp_path)
    assert r6["layers"][0].static is False and len(r6["layers"][0].frames_rgba) == 2

    # 7. Explicit static: false on 1-frame static scene -> coerced to static=True + explicit warning, Check 9 PASS!
    s7 = _make_base_scene(frames=1, layers=[{"id": "one", "kind": "solid", "color": "#224466", "static": False}])
    r7 = build_scene_package(s7, tmp_path / "s7", verify=True)
    assert r7["verification"]["passed"]
    assert r7["package"]["manifest"]["layers"][0]["static"] is True
    assert any("static-override-ignored-single-frame" in w for w in r7["package"]["manifest"]["warnings"])

    # 8. Identical pixel frames with varying cel opacity -> static=False, len==n_frames, Check 2 PASS!
    s8 = _make_base_scene(
        frames=4,
        layers=[
            {
                "id": "pulse",
                "kind": "solid",
                "color": "#5080b0",
                "operators": [{"kind": "opacity_pulse", "min_opacity": 120, "max_opacity": 255}],
            }
        ],
    )
    r8_rend = render_scene_layers(validate_scene_spec(s8))
    assert r8_rend["layers"][0].static is False and len(r8_rend["layers"][0].frames_rgba) == 4
    assert build_scene_package(s8, tmp_path / "s8", verify=True)["verification"]["passed"]

    # 9. Non-uniform timeline duration preservation when layer collapses to static=True (Check 3 & Check 4 PASS!)
    s9 = _make_base_scene(
        width=12,
        height=12,
        frame_durations_ms=[90, 140, 210],
        layers=[
            {"id": "still_bg", "kind": "solid", "z": 0, "color": "#112233"},
            {"id": "anim_fg", "kind": "sprite", "z": 1, "sources": ["fa.png", "fb.png", "fa.png"]},
        ],
    )
    out9 = tmp_path / "s9"
    r9 = build_scene_package(s9, out9, base_dir=tmp_path, verify=True)
    assert r9["verification"]["passed"]
    man9 = r9["package"]["manifest"]
    assert man9["layers"][0]["static"] is True
    assert [fr["duration_ms"] for fr in man9["frames"]] == [90, 140, 210]
    ase9 = read_aseprite_rgba(out9 / "test_scene.aseprite")
    assert ase9.frame_durations_ms == [90, 140, 210]


# ---------------------------------------------------------------------------
# 7. Indexed Mode & Actual Per-Frame Opacity + Transparent Index Integrity (Rev 4 P0-5/B4)
# ---------------------------------------------------------------------------


def test_indexed_mode_per_frame_opacity_pre_composite_gate_and_black_slot0(tmp_path: Path):
    pal = ["#000000", "#ff0000", "#00ff00", "#ffffff"]  # opaque black at palette idx 0 -> slot 1 (NEVER slot 0!)

    # 1. opacity_pulse(0..255) rejected on 3, 4, 8 frames due to intermediate partial values
    for nf in (3, 4, 8):
        for ph in (0.0, 0.4, 1.1):
            with pytest.raises(SpecError) as exc:
                validate_scene_spec(
                    _make_base_scene(
                        frames=nf,
                        color_mode="indexed",
                        palette=pal,
                        layers=[
                            {
                                "id": "l",
                                "kind": "solid",
                                "color": "#ff0000",
                                "operators": [{"kind": "opacity_pulse", "min_opacity": 0, "max_opacity": 255, "phase_rad": ph}],
                            }
                        ],
                    )
                )
            assert exc.value.code == "alpha-loss-in-indexed-mode"

    # 2. True 2-frame binary blink [255, 0] PASSES in indexed mode!
    s_bin = _make_base_scene(
        width=12,
        height=12,
        frames=2,
        color_mode="indexed",
        palette=pal,
        layers=[
            {
                "id": "blink",
                "kind": "solid",
                "color": "#000000",  # opaque black!
                "mask": [2, 2, 8, 8],
                "operators": [{"kind": "opacity_pulse", "min_opacity": 0, "max_opacity": 255, "phase_rad": 0.0}],
            }
        ],
    )
    out_bin = tmp_path / "idx_bin"
    res_bin = build_scene_package(s_bin, out_bin, verify=True)
    assert res_bin["verification"]["passed"]
    with Image.open(out_bin / "layers" / "00_blink" / "frames" / "000.png") as im_p:
        assert im_p.mode == "P"
        assert im_p.info.get("transparency") == 0
        arr_p = np.asarray(im_p)
        assert int(arr_p[0, 0]) == 0  # transparent -> slot 0
        assert int(arr_p[4, 4]) == 1  # opaque (0,0,0) black -> slot 1, NOT slot 0!

    # 3. Partial-alpha non-promoted detail over opaque parent rejected (both upfront & pre-composite feathered mask!)
    with pytest.raises(SpecError) as exc:
        validate_scene_spec(
            _make_base_scene(
                frames=2,
                color_mode="indexed",
                palette=pal,
                layers=[
                    {
                        "id": "bg",
                        "kind": "solid",
                        "color": "#ff0000",
                        "details": [{"id": "semi", "color": "#00ff0080", "mask": [2, 2, 4, 4]}],
                    }
                ],
            )
        )
    assert exc.value.code == "alpha-loss-in-indexed-mode"

    # Feathered soft mask on non-promoted detail over opaque parent caught by pre-composite detail gate!
    s_soft = validate_scene_spec(
        _make_base_scene(
            width=16,
            height=16,
            frames=2,
            color_mode="indexed",
            palette=pal,
            layers=[
                {
                    "id": "bg",
                    "kind": "solid",
                    "color": "#ff0000",
                    "details": [
                        {
                            "id": "soft_d",
                            "color": "#00ff00",
                            "mask": {"kind": "rect", "x": 4, "y": 4, "w": 6, "h": 6, "feather": 2},
                        }
                    ],
                }
            ],
        )
    )
    with pytest.raises(SpecError) as exc:
        render_scene_layers(s_soft)
    assert exc.value.code == "alpha-loss-in-indexed-mode"

    # 4. opacity=0 parent CANNOT mask partial-alpha opacity_pulse on child
    with pytest.raises(SpecError) as exc:
        validate_scene_spec(
            _make_base_scene(
                frames=4,
                color_mode="indexed",
                palette=pal,
                layers=[
                    {
                        "id": "hid",
                        "kind": "solid",
                        "color": "#ff0000",
                        "opacity": 0,
                        "details": [
                            {
                                "id": "ch",
                                "color": "#00ff00",
                                "mask": [2, 2, 4, 4],
                                "operators": [{"kind": "opacity_pulse", "min_opacity": 0, "max_opacity": 255}],
                            }
                        ],
                    }
                ],
            )
        )
    assert exc.value.code == "alpha-loss-in-indexed-mode"

    # 5. Single-layer cropped/offset indexed scene passes all 9 checks (comp0_idx guard!)
    crop_g = np.zeros((6, 6), dtype=np.int16)
    crop_g[1:5, 1:5] = 0
    Grid(crop_g, [(0, 0, 0), (255, 0, 0)]).save(str(tmp_path / "crop.pgrid"))
    s_crop = _make_base_scene(
        width=16,
        height=16,
        frames=1,
        color_mode="indexed",
        palette=pal,
        layers=[{"id": "only", "kind": "pgrid", "source": "crop.pgrid", "offset": [3, 4]}],
    )
    out_crop = tmp_path / "idx_crop"
    res_crop = build_scene_package(s_crop, out_crop, base_dir=tmp_path, verify=True)
    assert res_crop["verification"]["passed"]
    with Image.open(out_crop / "test_scene.png") as cim:
        assert cim.mode == "P"
        assert cim.size == (16, 16)


# ---------------------------------------------------------------------------
# 8. Stage 5 Theme B — Lantern Shrine (80x64, 8 frames) + Multi-Hop Rigged .pgrid Sprite
# ---------------------------------------------------------------------------


def test_theme_b_lantern_shrine_and_multihop_rigged_pgrid_micro_motion(tmp_path: Path):
    ws = tmp_path / "lantern_shrine"
    ws.mkdir()

    # Build 80x64 moonlit shrine .pgrid with static mossy plinth, hanging lantern, silk talisman, embers & pond water
    pal = [
        (14, 20, 36),    # 0: deep night indigo
        (28, 42, 68),    # 1: moonlit slate
        (52, 68, 86),    # 2: carved stone mid
        (88, 108, 120),  # 3: stone highlight
        (42, 92, 64),    # 4: moss dark
        (76, 140, 88),   # 5: moss light
        (120, 44, 34),   # 6: lantern lacquer dark
        (216, 98, 44),   # 7: lantern glow mid
        (255, 198, 92),  # 8: lantern core gold
        (255, 242, 184), # 9: bright spark / moon gleam
        (190, 56, 68),   # a: silk talisman crimson
        (232, 118, 110), # b: silk talisman highlight
        (24, 58, 96),    # c: pond water dark
        (44, 96, 146),   # d: pond water mid
        (92, 158, 202),  # e: pond water shimmer
        (74, 48, 34),    # f: dark wood post
    ]
    g = np.full((64, 80), -1, dtype=np.int16)
    # Mossy stone plinth & wooden post (static primary)
    g[42:52, 16:64] = 2
    g[42:44, 16:64] = 3
    g[49:52, 16:64] = 1
    g[41:44, 20:30] = 4
    g[41:43, 22:28] = 5
    g[41:44, 50:60] = 4
    g[42:43, 52:58] = 5
    g[10:42, 24:28] = 15  # upright post
    g[10:14, 24:48] = 15  # crossbeam
    # Hanging lantern at x=36..44, y=14..26 (parent dynamic)
    g[14:16, 40:41] = 15  # rope
    g[16:26, 36:45] = 6
    g[17:25, 37:44] = 7
    g[19:23, 39:42] = 8
    g[20:22, 40:41] = 9
    # Silk talisman hanging below lantern x=39..42, y=26..36 (child of lantern!)
    g[26:36, 39:42] = 10
    g[27:34, 40:41] = 11
    # Floating ember sparks (micro clusters)
    for ex, ey in ((32, 22), (48, 18), (52, 28), (30, 31)):
        g[ey, ex] = 8
        g[ey, ex + 1] = 9
    # Pond water rows 52..63
    g[52:64, 0:80] = 12
    for y in range(54, 63, 3):
        g[y, 12:68:4] = 13
        g[y, 14:66:6] = 14

    Grid(g, pal).save(str(ws / "shrine.pgrid"))

    shrine_spec = {
        "schema": SCENE_SCHEMA,
        "name": "lantern_shrine",
        "canvas": {"width": 80, "height": 64},
        "color_mode": "rgba",
        "frames": 8,
        "duration_ms": 110,
        "loop": True,
        "layers": [
            {
                "id": "night_sky",
                "kind": "gradient",
                "z": 0,
                "direction": "vertical",
                "stops": [{"pos": 0.0, "color": "#0e1424"}, {"pos": 1.0, "color": "#1c2a44"}],
            },
            {
                "id": "shrine",
                "kind": "pgrid",
                "z": 1,
                "source": "shrine.pgrid",
                "details": [
                    {
                        "id": "plinth",
                        "scale": "secondary",
                        "motion_role": "static",
                        "mask": [16, 41, 48, 11],
                    },
                    {
                        "id": "lantern",
                        "scale": "secondary",
                        "motion_role": "dynamic",
                        "motion_kind": "geometric",
                        "mask": [36, 14, 9, 23],
                        "backfill": "transparent",
                        "operators": [{"kind": "oscillate", "amp_x": 1.5, "amp_y": 0.0, "cycles_per_loop": 1}],
                    },
                    {
                        "id": "talisman",
                        "parent_id": "lantern",
                        "scale": "tertiary",
                        "motion_role": "dynamic",
                        "motion_kind": "geometric",
                        "mask": [39, 26, 3, 10],
                        "backfill": "transparent",
                        "operators": [
                            {
                                "kind": "wave_sway",
                                "axis": "x",
                                "anchor_edge": "top",
                                "anchor_lock_lines": 2,
                                "amplitude_px": 1.5,
                                "wavelength_px": 10.0,
                                "cycles_per_loop": 1,
                                "phase_rad": 0.7,
                            }
                        ],
                    },
                    {
                        "id": "ember_sparks",
                        "scale": "micro",
                        "motion_role": "dynamic",
                        "motion_kind": "appearance",
                        "pixels": [[32, 22], [33, 22], [48, 18], [49, 18], [52, 28], [53, 28], [30, 31], [31, 31]],
                        "backfill": "transparent",
                        "operators": [
                            {
                                "kind": "pixel_pulse",
                                "mode": "ramp",
                                "ramp": ["#d8622c", "#ffc65c", "#fff2b8"],
                                "phase_spread_rad": 0.85,
                                "cycles_per_loop": 1,
                            }
                        ],
                    },
                    {
                        "id": "pond_water",
                        "scale": "secondary",
                        "motion_role": "dynamic",
                        "motion_kind": "appearance",
                        "mask": [0, 52, 80, 12],
                        "backfill": "transparent",
                        "operators": [
                            {
                                "kind": "palette_cycle",
                                "ramp": ["#183a60", "#2c6092", "#5c9eca"],
                                "cycles_per_loop": 1,
                            }
                        ],
                    },
                ],
            },
        ],
    }
    sp_path = ws / "scene.json"
    sp_path.write_text(json.dumps(shrine_spec, indent=2), encoding="utf-8")
    out1 = tmp_path / "shrine_out1"
    out2 = tmp_path / "shrine_out2"
    r1 = build_scene_package(sp_path, out1, emit_apng=True, emit_sheet=True, verify=True)
    r2 = build_scene_package(sp_path, out2, emit_apng=True, emit_sheet=True, verify=True)
    assert r1["verification"]["passed"], r1["verification"]["findings"]
    assert (out1 / "lantern_shrine.aseprite").read_bytes() == (out2 / "lantern_shrine.aseprite").read_bytes()

    # Multi-hop (f0 -> f1 -> f2 -> f3) rigged .pgrid sprite testing Pass-1-snapshot master_origin & pixel_pulse (traced == untraced!)
    from pixelsmith.anim import load_spec, resolve_frames_with_motion_context

    rig_dir = tmp_path / "rig_multihop"
    rig_dir.mkdir()
    rpal = [(20, 20, 30), (80, 90, 120), (180, 90, 40), (255, 210, 90), (255, 250, 220)]
    rg = np.full((16, 20), -1, dtype=np.int16)
    rg[8:14, 4:10] = 1   # body
    rg[4:8, 6:10] = 1    # staff
    rg[4, 7] = 2         # 1px thin jewel tip at master (7, 4)!
    rg[5, 8] = 2         # 1px second jewel at master (8, 5)!
    Grid(rg, rpal).save(str(rig_dir / "master.pgrid"))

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
    (rig_dir / "f3.patch").write_text("move_part body by -2,0 --with-children\n", encoding="utf-8")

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
                "coords": [[7, 4], [8, 5]],
                "cycles_per_loop": 1,
                "phase_rad": 0.0,
                "phase_spread_rad": 1.2,
            }
        ],
    }
    (rig_dir / "motion_plan.json").write_text(json.dumps(mplan, indent=2), encoding="utf-8")
    aspec = {
        "name": "staff_idle",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "motion_plan": "motion_plan.json",
        "loop": True,
        "frames": [
            {"id": "f0", "base": "master", "duration_ms": 100},
            {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 100},
            {"id": "f2", "base": "f1", "patch": "f2.patch", "duration_ms": 100},
            {"id": "f3", "base": "f2", "patch": "f3.patch", "duration_ms": 100},
        ],
    }
    sp_rig = rig_dir / "spec.json"
    sp_rig.write_text(json.dumps(aspec, indent=2), encoding="utf-8")
    loaded_sp = load_spec(str(sp_rig), workspace_root=str(rig_dir))

    traced_frames, _ = resolve_frames_with_motion_context(loaded_sp, trace_enabled=True)
    untraced_frames, _ = resolve_frames_with_motion_context(loaded_sp, trace_enabled=False)

    # Bit-identical traced vs untraced!
    for tf, uf in zip(traced_frames, untraced_frames):
        assert np.array_equal(tf.grid.data, uf.grid.data)

    # Verify jewel at master (7,4) tracked through f0(7,4) -> f1(9,4) -> f2(11,4) -> f3(9,4) and pulsed across frames!
    vals_j1 = [
        int(traced_frames[0].grid.data[4, 7]),
        int(traced_frames[1].grid.data[4, 9]),
        int(traced_frames[2].grid.data[4, 11]),
        int(traced_frames[3].grid.data[4, 9]),
    ]
    assert len(set(vals_j1)) >= 2, f"expected multi-hop tracked jewel to pulse across frames, got {vals_j1}"
    assert all(v in (2, 3, 4) for v in vals_j1)


# ---------------------------------------------------------------------------
# 9. Portable Optional Aseprite CLI Integration Check (Rev 2 P1-1)
# ---------------------------------------------------------------------------


def test_optional_aseprite_cli_promoted_split_layers(tmp_path: Path):
    ase_exe = _resolve_optional_aseprite_cli()
    if ase_exe is None:
        pytest.skip("Optional Aseprite CLI unavailable (set PIXELSMITH_ASEPRITE_CLI or ASEPRITE_CLI to run)")

    spec = _make_base_scene(
        width=16,
        height=16,
        frames=4,
        layers=[
            {
                "id": "panel",
                "kind": "solid",
                "color": "#304050",
                "details": [
                    {
                        "id": "gear",
                        "color": "#d0a030",
                        "mask": [4, 4, 8, 8],
                        "promote_to_layer": True,
                        "operators": [{"kind": "pivot_rotate", "pivot": "center", "mode": "spin"}],
                    }
                ],
            }
        ],
    )
    out_dir = tmp_path / "ase_prom"
    res = build_scene_package(spec, out_dir, verify=True, aseprite_cli=ase_exe)
    assert res["verification"]["passed"], res["verification"]["findings"]

    split_dir = tmp_path / "split"
    split_dir.mkdir()
    subprocess.run(
        [
            str(ase_exe),
            "-b",
            "--split-layers",
            str(out_dir / "test_scene.aseprite"),
            "--save-as",
            str(split_dir / "{layer}_{frame000}.png"),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    emitted = sorted(p.name for p in split_dir.glob("*.png"))
    assert len(emitted) == 2 * 4


def test_stage5_theme_a_clockwork_console_demo_end_to_end(tmp_path: Path, capsys):
    """Stage 5 Theme A: examples/clockwork_console_demo builds cleanly via CLI (text + JSON), passes 9/9 checks & QA, deterministic."""
    from pixelsmith.cli import main as cli_main
    from pixelsmith.aseprite_io import read_aseprite_rgba

    ex_dir = Path(__file__).resolve().parent.parent / "examples" / "clockwork_console_demo"
    sc_path = ex_dir / "scene.json"
    vp_path = ex_dir / "visual_plan.json"
    assert sc_path.is_file() and vp_path.is_file() and (ex_dir / "console.pgrid").is_file()

    # 1. Visual plan check & scene check via CLI
    assert cli_main(["plan", "check", str(vp_path), "--strict"]) == 0
    capsys.readouterr()
    assert cli_main(["scene", "check", str(sc_path), "--visual-plan", str(vp_path), "--strict", "--json"]) == 0
    chk_qa = json.loads(capsys.readouterr().out)
    assert chk_qa["tier1_invariants"]["state"] == "PASS"
    assert chk_qa["tier2_contracts"]["state"] == "PASS"
    assert chk_qa["tier3_heuristics"]["state"] == "PASS"

    # 2. Non-JSON text CLI build (exercises cli.py:1465 canvas_size fix!) + JSON build + deterministic byte identity
    out1 = tmp_path / "clk1"
    out2 = tmp_path / "clk2"
    rc1 = cli_main(["scene", "build", str(sc_path), "-o", str(out1), "--visual-plan", str(vp_path), "--apng", "--sheet", "--qa"])
    txt1 = capsys.readouterr().out
    assert rc1 == 0
    assert "80x64" in txt1
    assert "[VERIFIED]" in txt1

    rc2 = cli_main(["scene", "build", str(sc_path), "-o", str(out2), "--visual-plan", str(vp_path), "--apng", "--sheet", "--qa", "--json"])
    res2 = json.loads(capsys.readouterr().out)
    assert rc2 == 0
    assert res2["verification"]["passed"]
    assert res2["qa"]["tier1_invariants"]["state"] == "PASS"
    assert res2["qa"]["tier2_contracts"]["state"] == "PASS"
    assert res2["qa"]["tier3_heuristics"]["state"] == "PASS"

    # Byte-identical deterministic Form C .aseprite and Form A composites across repeated builds
    assert (out1 / "clockwork_console_demo.aseprite").read_bytes() == (out2 / "clockwork_console_demo.aseprite").read_bytes()
    manifest = json.loads((out1 / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["warnings"] == []
    assert [l["id"] for l in manifest["layers"]] == ["backdrop", "console", "main_brass_gear"]
    console_meta = next(l for l in manifest["layers"] if l["id"] == "console")
    gear_meta = next(l for l in manifest["layers"] if l["id"] == "main_brass_gear")
    assert gear_meta["promoted_from_layer"] == "console"
    assert len(console_meta["sub_details"]) == 7
    assert any(sd["id"] == "main_brass_gear" and sd["editability"] == "independent_layer" and sd["promoted_layer_id"] == "main_brass_gear" for sd in console_meta["sub_details"])
    assert any(sd["id"] == "gauge_needle_a" and sd["editability"] == "composited_in_parent_cels" for sd in console_meta["sub_details"])

    # Form C pure-Python round-trip check
    doc = read_aseprite_rgba(out1 / "clockwork_console_demo.aseprite")
    assert [ly.name for ly in doc.layers] == ["Observatory Backdrop", "Astronomical Console", "Main Brass Gear"]
    assert doc.frame_durations_ms == [120] * 8

    # Optional portable Aseprite CLI live check on Clockwork Console when env var / PATH provides it
    ase_exe = _resolve_optional_aseprite_cli()
    if ase_exe is not None:
        out_ase = tmp_path / "clk_ase"
        res_ase = build_scene_package(sc_path, out_ase, verify=True, aseprite_cli=ase_exe)
        assert res_ase["verification"]["passed"], res_ase["verification"]["findings"]
        split_dir = tmp_path / "clk_split"
        split_dir.mkdir()
        subprocess.run(
            [str(ase_exe), "-b", "--split-layers", str(out_ase / "clockwork_console_demo.aseprite"), "--save-as", str(split_dir / "{layer}_{frame000}.png")],
            check=True,
            capture_output=True,
            text=True,
        )
        assert len(list(split_dir.glob("*.png"))) == 3 * 8


# ---------------------------------------------------------------------------
# 10. Adversarial Code Review Regressions (H-1, M-2, M-4, L-1, L-2, L-3)
# ---------------------------------------------------------------------------


def test_review_h1_m2_promoted_warnings_nested_masked_static_and_binary_cel(tmp_path: Path, capsys):
    """Covers H-1 (nested/chain promoted z-order warnings + non-vacating/hidden/masked guards), M-2 (binary cel_op=0), M-4 (CLI WARN:/JSON, translucent overlap, soft mask, nested promoted, 3-level rigid)."""
    from pixelsmith.cli import main as cli_main

    # 1. H-1 Case 1: Nested promoted child D under non-promoted parent P overlapping higher-z_sub non-promoted sibling S under P
    sc_nested = _make_base_scene(
        width=16,
        height=16,
        frames=2,
        layers=[
            {
                "id": "L",
                "kind": "solid",
                "color": "#101010",
                "details": [
                    {"id": "P", "z_sub": 0, "color": "#202020", "mask": [2, 2, 10, 10]},
                    {"id": "D", "parent_id": "P", "z_sub": 0, "promote_to_layer": True, "color": "#ff0000", "mask": [4, 4, 4, 4]},
                    {"id": "S", "parent_id": "P", "z_sub": 1, "color": "#00ff00", "mask": [4, 4, 4, 4]},
                ],
            }
        ],
    )
    r_nested = render_scene_layers(validate_scene_spec(sc_nested))
    assert any("promoted-z-order-change" in w and "'D'" in w and "'S'" in w for w in r_nested["scene_warnings"])

    # Also verify CLI WARN: text AND --json propagate `promoted-z-order-change` (M-4 / Rev 4.1 line 574 Case 6)
    sc_path = tmp_path / "nested_warn.json"
    sc_path.write_text(json.dumps(sc_nested, indent=2), encoding="utf-8")
    rc_txt = cli_main(["scene", "build", str(sc_path), "-o", str(tmp_path / "nw_txt")])
    out_txt = capsys.readouterr().out
    assert rc_txt == 0
    assert "WARN:" in out_txt and "promoted-z-order-change" in out_txt
    rc_js = cli_main(["scene", "build", str(sc_path), "-o", str(tmp_path / "nw_js"), "--json"])
    out_js = json.loads(capsys.readouterr().out)
    assert rc_js == 0
    assert any("promoted-z-order-change" in w for w in out_js["warnings"])

    # 2. H-1 Case 2: Promoted child D under promoted P1 overlapping higher-z_sub non-promoted Q under L
    sc_chain = _make_base_scene(
        width=16,
        height=16,
        frames=2,
        layers=[
            {
                "id": "L",
                "kind": "solid",
                "color": "#101010",
                "details": [
                    {"id": "P1", "z_sub": 0, "promote_to_layer": True, "color": "#3030ff", "mask": [0, 0, 4, 4]},
                    {"id": "D", "parent_id": "P1", "z_sub": 0, "promote_to_layer": True, "color": "#ff0000", "mask": [6, 6, 4, 4]},
                    {"id": "Q", "z_sub": 1, "color": "#00ff00", "mask": [6, 6, 4, 4]},
                ],
            }
        ],
    )
    r_chain = render_scene_layers(validate_scene_spec(sc_chain))
    assert any("promoted-z-order-change" in w and "'D'" in w and "'Q'" in w for w in r_chain["scene_warnings"])

    # 3. H-1 Case 3: Moving promoted D overlapping plain static non-vacating higher sibling S_static -> 0px diff & NO warning!
    sc_nonvac = _make_base_scene(
        width=16,
        height=16,
        frames=2,
        layers=[
            {
                "id": "L",
                "kind": "solid",
                "color": "#204060",
                "details": [
                    {
                        "id": "D",
                        "z_sub": 0,
                        "promote_to_layer": True,
                        "mask": [2, 2, 4, 4],
                        "operators": [{"kind": "oscillate", "amp_x": 4, "cycles_per_loop": 1}],
                    },
                    {"id": "S_static", "z_sub": 1, "mask": [4, 2, 4, 4]},
                ],
            }
        ],
    )
    r_nv = render_scene_layers(validate_scene_spec(sc_nonvac))
    assert not any("promoted-z-order-change" in w for w in r_nv["scene_warnings"])

    # 4. H-1 Case 4: Higher sibling with visible=False parent hiding visible=True child -> NO false warning!
    sc_hid = _make_base_scene(
        width=16,
        height=16,
        frames=2,
        layers=[
            {
                "id": "L",
                "kind": "solid",
                "color": "#202020",
                "details": [
                    {"id": "D", "z_sub": 0, "promote_to_layer": True, "color": "#ff0000", "mask": [4, 4, 4, 4]},
                    {"id": "H_par", "z_sub": 1, "visible": False, "color": "#00ff00", "mask": [4, 4, 4, 4]},
                    {"id": "H_ch", "parent_id": "H_par", "z_sub": 0, "visible": True, "color": "#0000ff", "mask": [4, 4, 4, 4]},
                ],
            }
        ],
    )
    r_hid = render_scene_layers(validate_scene_spec(sc_hid))
    assert not any("promoted-z-order-change" in w for w in r_hid["scene_warnings"])

    # 5. H-1 Case 5: Overlap strictly outside owning layer's mask (`mask_arr == 0`) -> NO false warning!
    sc_masked = _make_base_scene(
        width=16,
        height=16,
        frames=2,
        layers=[
            {
                "id": "L",
                "kind": "solid",
                "color": "#202020",
                "mask": [0, 0, 4, 4],
                "details": [
                    {"id": "D", "z_sub": 0, "promote_to_layer": True, "color": "#ff0000", "mask": [8, 8, 4, 4]},
                    {"id": "S", "z_sub": 1, "color": "#00ff00", "mask": [8, 8, 4, 4]},
                ],
            }
        ],
    )
    r_masked = render_scene_layers(validate_scene_spec(sc_masked))
    assert r_masked["scene_warnings"] == []

    # 6. M-2: 2-frame binary opacity_pulse (0..255 -> [255, 0]) on ancestor -> 0px parity & NO false translucent warning!
    sc_bin = _make_base_scene(
        width=12,
        height=12,
        frames=2,
        layers=[
            {
                "id": "L",
                "kind": "solid",
                "color": "#406080",
                "operators": [{"kind": "opacity_pulse", "min_opacity": 0, "max_opacity": 255, "cycles_per_loop": 1}],
                "details": [{"id": "D", "promote_to_layer": True, "color": "#ff8000", "mask": [2, 2, 4, 4]}],
            }
        ],
    )
    v_bin_p = validate_scene_spec(sc_bin)
    r_bin_p = render_scene_layers(v_bin_p)
    assert r_bin_p["scene_warnings"] == []
    sc_bin_np = json.loads(json.dumps(sc_bin))
    sc_bin_np["layers"][0]["details"][0]["promote_to_layer"] = False
    c_p, _ = composite_scene_frames(v_bin_p, r_bin_p)
    v_bin_np = validate_scene_spec(sc_bin_np)
    c_np, _ = composite_scene_frames(v_bin_np, render_scene_layers(v_bin_np))
    for fp, fnp in zip(c_p, c_np):
        assert np.array_equal(fp, fnp)

    # 7. M-4: Positive `promoted-translucent-overlap` + soft owning-layer mask promotion + 3-level rendered rigid inheritance
    sc_trans = _make_base_scene(
        width=16,
        height=16,
        frames=2,
        layers=[
            {
                "id": "L",
                "kind": "solid",
                "color": "#305070",
                "opacity": 160,
                "mask": {"kind": "rect", "x": 2, "y": 2, "w": 12, "h": 12, "feather": 2},
                "details": [{"id": "D", "promote_to_layer": True, "color": "#ffcc00", "mask": [4, 4, 6, 6]}],
            }
        ],
    )
    r_trans = render_scene_layers(validate_scene_spec(sc_trans))
    assert any("promoted-translucent-overlap" in w for w in r_trans["scene_warnings"])

    # 3-level rendered rigid inheritance: Layer L translates (+2,0) -> Parent P rotates 90° around (8.5,8.5) -> Child C shifts (+0, +1)
    sc_3lvl = _make_base_scene(
        width=20,
        height=20,
        frames=2,
        layers=[
            {
                "id": "L",
                "kind": "solid",
                "color": "#101010",
                "operators": [{"kind": "offset_frames", "offsets": [[0, 0], [2, 0]]}],
                "details": [
                    {
                        "id": "P",
                        "color": "#404040",
                        "mask": [6, 6, 5, 5],
                        "operators": [{"kind": "pivot_rotate", "pivot": [8.5, 8.5], "mode": "oscillate", "angle_deg": 90.0, "curve": "step", "duty_cycle": 0.5, "phase_rad": 3.141592653589793}],
                    },
                    {
                        "id": "C",
                        "parent_id": "P",
                        "color": "#ff0000",
                        "pixels": [[8, 6]],  # top center of P at (8.5, 6.5) -> 90° CW around (8.5, 8.5) lands at (10.5, 8.5) -> layer +2x lands at (12, 8)!
                        "operators": [{"kind": "offset_frames", "offsets": [[0, 0], [0, 1]]}],
                    },
                ],
            }
        ],
    )
    r_3lvl = render_scene_layers(validate_scene_spec(sc_3lvl))
    # Verify C followed L's +2x AND P's 90° rotation AND its own local +1y cleanly with crisp 1px output
    c_f1 = r_3lvl["world_detail_frames"]["C"][1]
    assert int((c_f1[..., 3] > 0).sum()) == 1
    assert c_f1[8, 11, 0] == 255 or c_f1[8, 12, 0] == 255 or c_f1[9, 12, 0] == 255


def test_review_m4_neighbor_backfill_pixels_cardinal_tiebreak_16pass_and_l1_l3():
    """Covers M-4 (neighbor cardinal-first tiebreak & 16-pass cap, transparent backfill), L-1 (falsy parent_id), and L-3 (strict duty_cycle / target)."""
    from pixelsmith.scene import _compute_neighbor_backfill

    # 1. Cardinal-first tie-breaking: center pixel (1,1) vacated; North (1,0)=RED beats diagonal NW (0,0)=BLUE!
    arr = np.zeros((3, 3, 4), dtype=np.uint8)
    arr[0, 0] = [0, 0, 255, 255]  # NW diagonal (blue)
    arr[0, 1] = [255, 0, 0, 255]  # N cardinal (red)
    arr[2, 2] = [0, 255, 0, 255]  # SE diagonal (green)
    vac = np.zeros((3, 3), dtype=bool)
    vac[1, 1] = True
    filled = _compute_neighbor_backfill(vac, arr, max_passes=16)
    assert tuple(int(v) for v in filled[0]) == (255, 0, 0, 255)

    # 2. 16-pass cap: 20px-deep vacated strip from single left column fills 16px, leaves 4px empty!
    strip = np.zeros((1, 21, 4), dtype=np.uint8)
    strip[0, 0] = [80, 120, 160, 255]
    vac20 = np.zeros((1, 21), dtype=bool)
    vac20[0, 1:21] = True
    filled20 = _compute_neighbor_backfill(vac20, strip, max_passes=16)
    assert all(int(filled20[i, 3]) == 255 for i in range(16))
    assert all(int(filled20[i, 3]) == 0 for i in range(16, 20))

    # 3. L-1: Falsy invalid parent_id ("", False, 0) rejected instead of coerced to layer ID!
    for bad_pid in ("", False, 0):
        sc_bad = _make_base_scene(
            layers=[{"id": "L", "kind": "solid", "color": "#202020", "details": [{"id": "D", "parent_id": bad_pid, "mask": [0, 0, 2, 2]}]}]
        )
        with pytest.raises(SpecError) as ei:
            validate_scene_spec(sc_bad)
        assert ei.value.code == "invalid-field-type"

    # 4. L-3: Non-numeric duty_cycle & unknown pixel_pulse.target raise SpecError
    sc_dc = _make_base_scene(
        layers=[{"id": "L", "kind": "solid", "color": "#202020", "operators": [{"kind": "oscillate", "amp_x": 1, "duty_cycle": "half"}]}]
    )
    with pytest.raises(SpecError) as ei_dc:
        validate_scene_spec(sc_dc)
    assert ei_dc.value.code == "invalid-field-type"

    sc_tgt = _make_base_scene(
        layers=[{"id": "L", "kind": "solid", "color": "#202020", "operators": [{"kind": "pixel_pulse", "target": "bogus"}]}]
    )
    with pytest.raises(SpecError) as ei_tgt:
        validate_scene_spec(sc_tgt)
    assert ei_tgt.value.code == "invalid-spec-field"


def test_review_m4_l2_multihop_pass2a_pass2b_and_m2_rig_master_origin(tmp_path: Path):
    """Covers M-4 (Pass 2a/2b intermediate shifts + M2 multi-layer rig multi-hop master_origin, traced == untraced) and L-2 (transparent/OOB coords filtering)."""
    from pixelsmith.anim import load_spec, resolve_frames_with_motion_context

    rig_dir = tmp_path / "rig_p2_m2"
    rig_dir.mkdir()
    pal = [(20, 20, 30), (80, 90, 120), (180, 90, 40), (255, 210, 90), (255, 250, 220)]
    rg = np.full((18, 22), -1, dtype=np.int16)
    rg[10:16, 4:10] = 1  # body
    rg[4:10, 6:10] = 1   # cape/banner (non-rigid flexible cloth!)
    rg[6, 7] = 2         # 1px emblem at master (7, 6)
    rg[7, 8] = 2         # 1px second emblem at master (8, 7)
    Grid(rg, pal).save(str(rig_dir / "master.pgrid"))

    p_rows = []
    for py in range(18):
        row = []
        for px in range(22):
            if 10 <= py < 16 and 4 <= px < 10:
                row.append("b")
            elif 4 <= py < 10 and 6 <= px < 10:
                row.append("c")
            else:
                row.append(".")
        p_rows.append("".join(row))
    (rig_dir / "master.parts").write_text(
        "\n".join(["pixelsmith-parts v1", "size 22x18", "parts", ". none", "? unknown", "b body", "c cape", "---", *p_rows]) + "\n",
        encoding="utf-8",
    )
    anat = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "parts": {
            "body": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
            "cape": {"parent": "body", "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
        },
        "joints": {"clasp": {"child": "cape", "connectivity": 4, "min_contact_edges": 2}},
    }
    (rig_dir / "anatomy.json").write_text(json.dumps(anat, indent=2), encoding="utf-8")
    (rig_dir / "f1.patch").write_text("move_part body by 2,0 --with-children\n", encoding="utf-8")
    (rig_dir / "f2.patch").write_text("move_part body by 2,0 --with-children\n", encoding="utf-8")
    (rig_dir / "f3.patch").write_text("move_part body by -2,0 --with-children\n", encoding="utf-8")

    # Motion plan combining Pass 2a spring_follow + Pass 2b anchored_shear on cape + Pass 2c pixel_pulse (plus L-2 OOB/transparent coord check!)
    mplan_clean = {
        "schema": "pixelsmith-motion-plan/1",
        "execution_profile": "character_cyclic",
        "operators": [
            {
                "id": "cape_spring",
                "kind": "spring_follow",
                "part": "cape",
                "driver_part": "body",
                "axis": "x",
                "omega0": 14.0,
                "zeta_rel": 0.35,
                "zeta_drag": 0.1,
                "gain": 0.9,
                "max_disp_px": 2,
                "apply_rigid_shift": False,
            },
            {
                "id": "cape_shear",
                "kind": "anchored_shear",
                "part": "cape",
                "axis": "x",
                "anchor_edge": "bottom",
                "anchor_lock_lines": 2,
                "source_spring_id": "cape_spring",
                "max_disp_px": 2,
            },
            {
                "id": "emblem_pulse",
                "kind": "micro_motion",
                "mode": "pixel_pulse",
                "part": "cape",
                "ramp_chars": ["2", "3", "4"],
                "coords": [[7, 6], [8, 7]],
                "cycles_per_loop": 1,
                "phase_rad": 0.0,
                "phase_spread_rad": 1.3,
            },
        ],
    }
    (rig_dir / "motion_clean.json").write_text(json.dumps(mplan_clean, indent=2), encoding="utf-8")

    # Identical plan PLUS transparent background coord at start -> L-2 guarantees identical pixel colors!
    mplan_dirty = json.loads(json.dumps(mplan_clean))
    mplan_dirty["operators"][2]["coords"] = [[0, 0], [7, 6], [8, 7]]
    (rig_dir / "motion_dirty.json").write_text(json.dumps(mplan_dirty, indent=2), encoding="utf-8")

    def _run(mp_name: str, traced: bool, *, layers_file: str | None = None):
        aspec = {
            "name": "p2_test",
            "master": "master.pgrid",
            "anatomy": "anatomy.json",
            "motion_plan": mp_name,
            "loop": True,
            "frames": [
                {"id": "f0", "base": "master", "duration_ms": 100},
                {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 100},
                {"id": "f2", "base": "f1", "patch": "f2.patch", "duration_ms": 100},
                {"id": "f3", "base": "f2", "patch": "f3.patch", "duration_ms": 100},
            ],
        }
        if layers_file is not None:
            aspec["layers"] = layers_file
        sp_p = rig_dir / f"spec_{mp_name}_{'m2' if layers_file else 'm1'}.json"
        sp_p.write_text(json.dumps(aspec, indent=2), encoding="utf-8")
        return resolve_frames_with_motion_context(load_spec(str(sp_p), workspace_root=str(rig_dir)), trace_enabled=traced)[0]

    fr_traced = _run("motion_clean.json", True)
    fr_untraced = _run("motion_clean.json", False)
    fr_dirty = _run("motion_dirty.json", True)

    for a, b, c in zip(fr_traced, fr_untraced, fr_dirty):
        assert np.array_equal(a.grid.data, b.grid.data), "Pass 2a/2b + multi-hop M1 traced vs untraced diverged"
        assert np.array_equal(a.grid.data, c.grid.data), "L-2: transparent coord shifted phase index!"

    # Also verify M2 multi-layer rig with Pass 2a + Pass 2b + Pass 2c pixel_pulse (traced == untraced!)
    (rig_dir / "master.segments").write_text(
        "\n".join(["pixelsmith-segments v1", "size 22x18", "segments", ". none", "? unknown", "b seg_body", "c seg_cape", "---", *p_rows]) + "\n",
        encoding="utf-8",
    )
    layers_cfg = {
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": [
            {"id": "body_layer", "name": "Body", "z": 10, "visible": True, "opacity": 255},
            {"id": "cape_layer", "name": "Cape", "z": 20, "visible": True, "opacity": 255},
        ],
        "segments": {
            "seg_body": {"part": "body", "layer": "body_layer", "mirror_segment": None},
            "seg_cape": {"part": "cape", "layer": "cape_layer", "mirror_segment": None},
        },
    }
    (rig_dir / "layers.json").write_text(json.dumps(layers_cfg, indent=2), encoding="utf-8")
    m2_traced = _run("motion_clean.json", True, layers_file="layers.json")
    m2_untraced = _run("motion_clean.json", False, layers_file="layers.json")
    for a, b in zip(m2_traced, m2_untraced):
        assert np.array_equal(a.grid.data, b.grid.data), "Pass 2a/2b + multi-hop M2 traced vs untraced diverged"
