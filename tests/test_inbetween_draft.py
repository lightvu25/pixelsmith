"""TDD tests for eased key-to-key in-between drafter (`pixelsmith.inbetween` & `pixelsmith anim draft`)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from pixelsmith.anatomy import SpecError, save_parts_grid
from pixelsmith.anim import load_spec, resolve_frames
from pixelsmith.cli import main
from pixelsmith.grid import TRANSPARENT, Grid
from pixelsmith.inbetween import draft_inbetweens
from pixelsmith.layers import save_segments_grid
from pixelsmith.templates import scaffold

PAL = [(15, 15, 25), (235, 240, 255), (120, 140, 190), (200, 60, 60)]


def _make_m1_sword_rig(ws: Path, *, with_cape: bool = False) -> Path:
    """Create a 24x24 M1 rig inside workspace `ws` (torso -> arm -> sword[, cape])."""
    ws.mkdir(parents=True, exist_ok=True)
    if not (ws / "pyproject.toml").exists():
        (ws / "pyproject.toml").write_text('[project]\nname = "t"\n', encoding="utf-8")
    case = ws / "case"
    case.mkdir(parents=True, exist_ok=True)

    c = np.full((24, 24), TRANSPARENT, dtype=np.int16)
    p = np.full((24, 24), -1, dtype=np.int16)
    # torso = 0: x=8..11, y=10..18
    c[10:19, 8:12] = 0
    c[11:18, 9:11] = 3
    p[10:19, 8:12] = 0
    # arm = 1: x=12..14, y=11..13 (4-adjacent to torso)
    c[11:14, 12:15] = 0
    c[12, 12:14] = 2
    p[11:14, 12:15] = 1
    # sword = 2: x=15..16, y=6..11 (4-adjacent to arm at (14,11)<->(15,11))
    c[6:12, 15:17] = 0
    c[7:11, 15] = 1
    p[6:12, 15:17] = 2

    part_names = ["torso", "arm", "sword"]
    parts_def: dict = {
        "torso": {"parent": None, "topology": "single", "connectivity": 8, "area_tolerance": 0.25},
        "arm": {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.40},
        "sword": {
            "parent": "arm",
            "topology": "single",
            "connectivity": 8,
            "area_tolerance": 0.50,
            "is_attachment_unit": True,
        },
    }
    joints_def: dict = {
        "shoulder": {"child": "arm", "connectivity": 4, "min_contact_edges": 1},
        "wrist": {"child": "sword", "connectivity": 4, "min_contact_edges": 1},
    }

    if with_cape:
        # cape = 3: x=6..7, y=11..15 (4-adjacent to torso at (7,11..15)<->(8,11..15))
        c[11:16, 6:8] = 3
        p[11:16, 6:8] = 3
        part_names.append("cape")
        parts_def["cape"] = {"parent": "torso", "topology": "single", "connectivity": 8, "area_tolerance": 0.50}
        joints_def["cape_pin"] = {"child": "cape", "connectivity": 4, "min_contact_edges": 1}

    Grid(c, list(PAL)).save(str(case / "master.pgrid"))
    save_parts_grid(str(case / "master.parts"), p, part_names)

    anat_obj = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "none",
        "groups": {},
        "parts": parts_def,
        "joints": joints_def,
        "overlaps": [],
        "separations": [],
        "occlusions": [],
        "cavities": [],
    }
    (case / "anatomy.json").write_text(json.dumps(anat_obj, indent=2), encoding="utf-8")
    return case


def _scaffold_m1_12f_attack(case: Path, *, with_f2_to_f4: bool = True) -> Path:
    """Scaffold a 12+ frame attack spec inside `case` and attach `anatomy.json`."""
    scaffold("atk", "attack", str(case / "master.pgrid"), str(case), style="smooth")
    spec_p = case / "spec.json"
    raw = json.loads(spec_p.read_text(encoding="utf-8"))
    raw["anatomy"] = "anatomy.json"
    assert len(raw["frames"]) >= 12
    spec_p.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")

    # f1: arm moves (2, -1) with children and sword rotates 60 deg
    (case / "f1.patch").write_text(
        "move_part arm by 2,-1 --with-children --over\n"
        "rotate_part sword by 60 --self-only --over\n",
        encoding="utf-8",
    )
    if with_f2_to_f4:
        # f2 (base=f1): further swing (+1, 0) and +20 deg (total arm (3,-1), sword 80 deg)
        (case / "f2.patch").write_text(
            "move_part arm by 1,0 --with-children --over\n"
            "rotate_part sword by 20 --self-only --over\n",
            encoding="utf-8",
        )
        # f3 (base=f2): strike follow-through (-1, 1) and -35 deg
        (case / "f3.patch").write_text(
            "move_part arm by -1,1 --with-children --over\n"
            "rotate_part sword by -35 --self-only --over\n",
            encoding="utf-8",
        )
        # f4 (base=f3): recovery back toward neutral (-2, 0) and -45 deg
        (case / "f4.patch").write_text(
            "move_part arm by -2,0 --with-children --over\n"
            "rotate_part sword by -45 --self-only --over\n",
            encoding="utf-8",
        )
    return spec_p


def test_m1_12f_attack_preserves_manual_patch_and_eases_monotonic_angles(tmp_path: Path):
    case = _make_m1_sword_rig(tmp_path / "ws")
    spec_p = _scaffold_m1_12f_attack(case)

    # Pre-fill f0_1 manually; leave f0_2 (and remaining inbetweens) as comment-only stubs
    f0_1_p = case / "f0_1.patch"
    manual_txt = "# manual key-adjacent tweak\nmove_part arm by 0,-1 --with-children --over\nrotate_part sword by 10 --self-only --over\n"
    f0_1_p.write_text(manual_txt, encoding="utf-8")
    manual_bytes = f0_1_p.read_bytes()

    f0_2_p = case / "f0_2.patch"
    assert not f0_2_p.read_text(encoding="utf-8").strip().startswith("rotate_part")

    rep = draft_inbetweens(spec_p, curve="ease-in-out", arc_lift_px=1, overwrite=False)
    assert rep["skipped_nonempty"] == 1
    assert rep["drafted_count"] >= 1
    assert rep["curve"] == "ease-in-out"
    assert rep["arc_lift_px"] == 1
    assert isinstance(rep["frames"], list)
    assert isinstance(rep["diagnostics"], list)

    # Byte-identical preservation of manual f0_1.patch
    assert f0_1_p.read_bytes() == manual_bytes

    # Resolved frames have strictly monotonic eased intermediate angles across f0 -> f0_1 -> f0_2 -> f1
    frames = resolve_frames(load_spec(str(spec_p)))
    assert frames[0].spec.id == "f0"
    assert frames[1].spec.id == "f0_1"
    assert frames[2].spec.id == "f0_2"
    assert frames[3].spec.id == "f1"

    th1 = frames[1].m1_state.rotations["sword"].theta_deg
    th2 = frames[2].m1_state.rotations["sword"].theta_deg
    th3 = frames[3].m1_state.rotations["sword"].theta_deg
    assert th1 == pytest.approx(10.0)
    assert 0.0 < th2 < 60.0
    assert 0.0 < th1 < th2 < th3
    # Eased ease-in-out at t=2/3 has u = 20/27 ~ 0.7407 (> linear 2/3), so th2 > 40.0
    assert th2 > 40.0
    # Arm in f0_2 received arc lift (-1px) on top of interpolated y (-1px -> -2px total)
    assert frames[2].m1_state.transforms["arm"].ty <= -1


def test_overwrite_mode_and_cli_anim_draft(tmp_path: Path, capsys):
    case = _make_m1_sword_rig(tmp_path / "ws_cli")
    spec_p = _scaffold_m1_12f_attack(case)

    # Pre-fill f0_1 with a distinct manual angle (5 deg)
    f0_1_p = case / "f0_1.patch"
    f0_1_p.write_text("# manual\nrotate_part sword by 5 --self-only --over\n", encoding="utf-8")

    # Run CLI with --overwrite --json
    rc_json = main([
        "anim", "draft", str(spec_p),
        "--curve", "ease-in-out",
        "--arc-lift", "1",
        "--overwrite",
        "--json",
    ])
    assert rc_json == 0
    out_json = json.loads(capsys.readouterr().out)
    assert out_json["skipped_nonempty"] == 0
    assert out_json["drafted_count"] >= 2

    frames = resolve_frames(load_spec(str(spec_p)))
    th1 = frames[1].m1_state.rotations["sword"].theta_deg
    th2 = frames[2].m1_state.rotations["sword"].theta_deg
    # Overwritten f0_1 now holds ease-in-out at t=1/3: 60 * 7/27 ~ 15.5556 (not 5.0!)
    assert th1 == pytest.approx(60.0 * (7.0 / 27.0), abs=1e-2)
    assert th2 == pytest.approx(60.0 * (20.0 / 27.0), abs=1e-2)
    assert 0.0 < th1 < th2 < 60.0

    # Compact summary CLI call (without --overwrite: all non-empty skipped)
    rc_txt = main(["anim", "draft", str(spec_p), "--curve", "linear"])
    assert rc_txt == 0
    txt_out = capsys.readouterr().out.strip()
    assert "drafted" in txt_out.lower()
    assert len(txt_out.splitlines()) <= 5


def test_negative_invalid_curve_cyclic_unfilled_and_path_escapes(tmp_path: Path, block_master: Path, monkeypatch):
    case = _make_m1_sword_rig(tmp_path / "ws_neg")
    spec_p = _scaffold_m1_12f_attack(case)

    # 1. Invalid curve -> ValueError
    with pytest.raises(ValueError, match="curve"):
        draft_inbetweens(spec_p, curve="bouncy")

    # 2. Cyclic (loop=True) spec with unfilled closing key -> explicit diagnostic rather than crashing
    cyc_dir = tmp_path / "cyc"
    scaffold("cyc_idle", "idle", str(block_master), str(cyc_dir), style="smooth")
    # Fill f1 only, leave closing key f3 unfilled
    (cyc_dir / "f1.patch").write_text("shift 0,-1\n", encoding="utf-8")
    rep_cyc = draft_inbetweens(cyc_dir / "spec.json")
    assert len(rep_cyc["diagnostics"]) >= 1
    assert any("closing" in (d.get("code", "") + d.get("message", "")).lower() for d in rep_cyc["diagnostics"])

    # 3a. Escaping ../ patch path in flat standalone spec -> fails closed with SpecError
    flat_dir = tmp_path / "flat_esc"
    flat_dir.mkdir()
    (flat_dir / "master.pgrid").write_text(block_master.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "outside.patch").write_text("# stub\n", encoding="utf-8")
    (flat_dir / "spec.json").write_text(
        json.dumps({
            "name": "esc",
            "master": "master.pgrid",
            "loop": False,
            "frames": [
                {"id": "f0", "kind": "key", "base": "master", "duration_ms": 100},
                {"id": "f0_1", "kind": "inbetween", "between": ["f0", "f1"], "base": "f0", "patch": "../outside.patch", "duration_ms": 80},
                {"id": "f1", "kind": "key", "base": "f0", "patch": "f1.patch", "duration_ms": 100},
            ],
        }),
        encoding="utf-8",
    )
    (flat_dir / "f1.patch").write_text("shift 1,0\n", encoding="utf-8")
    with pytest.raises(SpecError):
        draft_inbetweens(flat_dir / "spec.json")

    # 3b. Symlinked patch path -> fails closed with SpecError
    sym_dir = tmp_path / "flat_sym"
    sym_dir.mkdir()
    (sym_dir / "master.pgrid").write_text(block_master.read_text(encoding="utf-8"), encoding="utf-8")
    (sym_dir / "f0_1.patch").write_text("# stub\n", encoding="utf-8")
    (sym_dir / "f1.patch").write_text("shift 1,0\n", encoding="utf-8")
    (sym_dir / "spec.json").write_text(
        json.dumps({
            "name": "sym",
            "master": "master.pgrid",
            "loop": False,
            "frames": [
                {"id": "f0", "kind": "key", "base": "master", "duration_ms": 100},
                {"id": "f0_1", "kind": "inbetween", "between": ["f0", "f1"], "base": "f0", "patch": "f0_1.patch", "duration_ms": 80},
                {"id": "f1", "kind": "key", "base": "f0", "patch": "f1.patch", "duration_ms": 100},
            ],
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "f0_1.patch")
    with pytest.raises(SpecError) as exc_sym:
        draft_inbetweens(sym_dir / "spec.json")
    assert exc_sym.value.code == "path-escapes-trusted-root"
    monkeypatch.undo()


def test_choreo_secondary_lag_and_m2_and_flat_modes(tmp_path: Path, block_master: Path):
    # 1. Choreography secondary_lag causes cape to trail primary driver sword without exceeding [0, 1]
    ws_ch = tmp_path / "ws_ch"
    case = _make_m1_sword_rig(ws_ch, with_cape=True)
    spec_p = case / "spec.json"
    (case / "f0_1.patch").write_text("# stub\n", encoding="utf-8")
    (case / "f0_2.patch").write_text("# stub\n", encoding="utf-8")
    (case / "f1.patch").write_text(
        "rotate_part sword by 60 --self-only --over\n"
        "rotate_part cape by 60 --self-only --over\n",
        encoding="utf-8",
    )
    choreo_obj = {
        "schema": "pixelsmith-choreography/1",
        "spec": "spec.json",
        "anatomy": "anatomy.json",
        "action_class": "slash",
        "motion_mode": "hybrid_discrete",
        "motion_contract": {"trajectory_kind": "arc"},
        "part_roles": {
            "torso": "pinned_anchor",
            "arm": "supporting",
            "sword": "primary_driver",
            "cape": "secondary_lag",
        },
        "beats": [
            {"frame_id": "f0", "phase": "neutral"},
            {"frame_id": "f1", "phase": "strike", "drivers": ["sword"], "secondary_lag": ["cape"]},
        ],
    }
    (case / "choreography.json").write_text(json.dumps(choreo_obj, indent=2), encoding="utf-8")
    (case / "spec.json").write_text(
        json.dumps({
            "name": "lag_test",
            "master": "master.pgrid",
            "anatomy": "anatomy.json",
            "choreography": "choreography.json",
            "loop": False,
            "frames": [
                {"id": "f0", "kind": "key", "base": "master", "duration_ms": 100},
                {"id": "f0_1", "kind": "inbetween", "between": ["f0", "f1"], "base": "f0", "patch": "f0_1.patch", "duration_ms": 60},
                {"id": "f0_2", "kind": "inbetween", "between": ["f0", "f1"], "base": "f0", "patch": "f0_2.patch", "duration_ms": 60},
                {"id": "f1", "kind": "key", "base": "f0", "patch": "f1.patch", "duration_ms": 100},
            ],
        }),
        encoding="utf-8",
    )
    rep_ch = draft_inbetweens(spec_p, curve="linear")
    assert rep_ch["drafted_count"] == 2
    fr_ch = resolve_frames(load_spec(str(spec_p)))
    cape_1 = fr_ch[1].m1_state.rotations["cape"].theta_deg
    sword_1 = fr_ch[1].m1_state.rotations["sword"].theta_deg
    cape_2 = fr_ch[2].m1_state.rotations["cape"].theta_deg
    sword_2 = fr_ch[2].m1_state.rotations["sword"].theta_deg
    assert 0.0 < cape_1 < sword_1 < 60.0
    assert 0.0 < cape_2 < sword_2 < 60.0
    assert cape_1 < cape_2

    # 2. M2 multi-layer mode (including both rotate_part and rotate_segment)
    ws_m2 = tmp_path / "ws_m2"
    m2_case = _make_m1_sword_rig(ws_m2)
    seg = np.full((24, 24), -1, dtype=np.int16)
    from pixelsmith.anatomy import load_parts_grid
    p_arr, _ = load_parts_grid(str(m2_case / "master.parts"))
    seg[p_arr == 0] = 0
    seg[p_arr == 1] = 1
    seg[p_arr == 2] = 2
    save_segments_grid(str(m2_case / "master.segments"), seg, ["torso_s", "arm_s", "sword_s"])
    (m2_case / "layers.json").write_text(
        json.dumps({
            "schema": "pixelsmith-layers/1",
            "anatomy": "anatomy.json",
            "flip_x_policy": "forbidden",
            "segments_grid": "master.segments",
            "layers": [
                {"id": "body_l", "name": "Body", "z": 0, "visible": True, "opacity": 255},
                {"id": "wpn_l", "name": "Weapon", "z": 1, "visible": True, "opacity": 255},
            ],
            "segments": {
                "torso_s": {"part": "torso", "layer": "body_l", "mirror_segment": None},
                "arm_s": {"part": "arm", "layer": "body_l", "mirror_segment": None},
                "sword_s": {"part": "sword", "layer": "wpn_l", "mirror_segment": None},
            },
            "underpaint_contracts": [],
        }),
        encoding="utf-8",
    )
    (m2_case / "f0_1.patch").write_text("# stub\n", encoding="utf-8")
    (m2_case / "f1.patch").write_text("rotate_part sword by 50 --self-only --over\n", encoding="utf-8")
    m2_spec_p = m2_case / "spec.json"
    m2_spec_p.write_text(
        json.dumps({
            "name": "m2_slash",
            "master": "master.pgrid",
            "anatomy": "anatomy.json",
            "layers": "layers.json",
            "loop": False,
            "frames": [
                {"id": "f0", "kind": "key", "base": "master", "duration_ms": 100},
                {"id": "f0_1", "kind": "inbetween", "between": ["f0", "f1"], "base": "f0", "patch": "f0_1.patch", "duration_ms": 60},
                {"id": "f1", "kind": "key", "base": "f0", "patch": "f1.patch", "duration_ms": 100},
            ],
        }),
        encoding="utf-8",
    )
    rep_m2 = draft_inbetweens(m2_spec_p, curve="ease-in-out")
    assert rep_m2["drafted_count"] == 1
    fr_m2 = resolve_frames(load_spec(str(m2_spec_p)))
    assert fr_m2[1].m2_state.rotations["sword"].theta_deg == pytest.approx(25.0)

    # 3. Flat standalone mode with parabolic arc_lift_px
    flat_ok = tmp_path / "flat_ok"
    flat_ok.mkdir()
    (flat_ok / "master.pgrid").write_text(block_master.read_text(encoding="utf-8"), encoding="utf-8")
    (flat_ok / "f0_1.patch").write_text("# empty\n", encoding="utf-8")
    (flat_ok / "f1.patch").write_text("move 5,9,6,6 by 4,0\n", encoding="utf-8")
    flat_sp = flat_ok / "spec.json"
    flat_sp.write_text(
        json.dumps({
            "name": "flat_hop",
            "master": "master.pgrid",
            "loop": False,
            "anchor": "none",
            "root_motion": True,
            "frames": [
                {"id": "f0", "kind": "key", "base": "master", "duration_ms": 100},
                {"id": "f0_1", "kind": "inbetween", "between": ["f0", "f1"], "base": "f0", "patch": "f0_1.patch", "duration_ms": 60},
                {"id": "f1", "kind": "key", "base": "f0", "patch": "f1.patch", "duration_ms": 100},
            ],
        }),
        encoding="utf-8",
    )
    rep_fl = draft_inbetweens(flat_sp, curve="linear", arc_lift_px=2)
    assert rep_fl["drafted_count"] == 1
    fr_fl = resolve_frames(load_spec(str(flat_sp)))
    ys0, xs0 = np.nonzero(fr_fl[0].grid.data >= 0)
    ys1, xs1 = np.nonzero(fr_fl[1].grid.data >= 0)
    assert float(xs1.mean()) - float(xs0.mean()) == pytest.approx(2.0)
    assert float(ys1.mean()) - float(ys0.mean()) == pytest.approx(-2.0)


def test_curves_chained_base_and_cyclic_closing_gap(tmp_path: Path, block_master: Path):
    # 1. ease-in vs ease-out curves & chained base (f0_2 base=f0_1)
    for cv, expected_1_3 in (("ease-in", 60.0 / 9.0), ("ease-out", 60.0 * (5.0 / 9.0))):
        ws = tmp_path / f"ws_{cv}"
        case = _make_m1_sword_rig(ws)
        (case / "f0_1.patch").write_text("# stub\n", encoding="utf-8")
        (case / "f0_2.patch").write_text("# stub\n", encoding="utf-8")
        (case / "f1.patch").write_text("rotate_part sword by 60 --self-only --over\n", encoding="utf-8")
        sp = case / "spec.json"
        sp.write_text(
            json.dumps({
                "name": cv,
                "master": "master.pgrid",
                "anatomy": "anatomy.json",
                "loop": False,
                "frames": [
                    {"id": "f0", "kind": "key", "base": "master", "duration_ms": 100},
                    {"id": "f0_1", "kind": "inbetween", "between": ["f0", "f1"], "base": "f0", "patch": "f0_1.patch", "duration_ms": 60},
                    {"id": "f0_2", "kind": "inbetween", "between": ["f0", "f1"], "base": "f0_1", "patch": "f0_2.patch", "duration_ms": 60},
                    {"id": "f1", "kind": "key", "base": "f0", "patch": "f1.patch", "duration_ms": 100},
                ],
            }),
            encoding="utf-8",
        )
        rep = draft_inbetweens(sp, curve=cv)
        assert rep["drafted_count"] == 2
        fr = resolve_frames(load_spec(str(sp)))
        th1 = fr[1].m1_state.rotations["sword"].theta_deg
        th2 = fr[2].m1_state.rotations["sword"].theta_deg
        assert th1 == pytest.approx(expected_1_3, abs=1e-2)
        assert 0.0 < th1 < th2 < 60.0

    # 2. Cyclic loop with filled closing key & closing inbetween f1_1 -> f0 drafts cleanly with 0 diagnostics
    cyc_ok = tmp_path / "cyc_ok"
    cyc_ok.mkdir()
    (cyc_ok / "master.pgrid").write_text(block_master.read_text(encoding="utf-8"), encoding="utf-8")
    (cyc_ok / "f0_1.patch").write_text("# stub\n", encoding="utf-8")
    (cyc_ok / "f1.patch").write_text("move 5,9,6,6 by 4,0\n", encoding="utf-8")
    (cyc_ok / "f1_1.patch").write_text("# stub\n", encoding="utf-8")
    cyc_sp = cyc_ok / "spec.json"
    cyc_sp.write_text(
        json.dumps({
            "name": "cyc_ok",
            "master": "master.pgrid",
            "loop": True,
            "anchor": "none",
            "root_motion": True,
            "frames": [
                {"id": "f0", "kind": "key", "base": "master", "duration_ms": 100},
                {"id": "f0_1", "kind": "inbetween", "between": ["f0", "f1"], "base": "f0", "patch": "f0_1.patch", "duration_ms": 60},
                {"id": "f1", "kind": "key", "base": "f0", "patch": "f1.patch", "duration_ms": 100},
                {"id": "f1_1", "kind": "inbetween", "base": "f1", "patch": "f1_1.patch", "duration_ms": 60},
            ],
        }),
        encoding="utf-8",
    )
    rep_ok = draft_inbetweens(cyc_sp, curve="linear")
    assert rep_ok["drafted_count"] == 2
    assert rep_ok["diagnostics"] == []
    fr_ok = resolve_frames(load_spec(str(cyc_sp)))
    _, xs0 = np.nonzero(fr_ok[0].grid.data >= 0)
    _, xs1 = np.nonzero(fr_ok[1].grid.data >= 0)
    _, xs2 = np.nonzero(fr_ok[2].grid.data >= 0)
    _, xs3 = np.nonzero(fr_ok[3].grid.data >= 0)
    assert float(xs1.mean()) - float(xs0.mean()) == pytest.approx(2.0)
    assert float(xs2.mean()) - float(xs0.mean()) == pytest.approx(4.0)
    assert float(xs3.mean()) - float(xs0.mean()) == pytest.approx(2.0)

    # 3. Cyclic loop with filled closing key != f0 and NO closing inbetween emits missing-closing-gap diagnostic
    cyc_gap = tmp_path / "cyc_gap"
    cyc_gap.mkdir()
    (cyc_gap / "master.pgrid").write_text(block_master.read_text(encoding="utf-8"), encoding="utf-8")
    (cyc_gap / "f0_1.patch").write_text("# stub\n", encoding="utf-8")
    (cyc_gap / "f1.patch").write_text("move 5,9,6,6 by 4,0\n", encoding="utf-8")
    cyc_gap_sp = cyc_gap / "spec.json"
    cyc_gap_sp.write_text(
        json.dumps({
            "name": "cyc_gap",
            "master": "master.pgrid",
            "loop": True,
            "anchor": "none",
            "root_motion": True,
            "frames": [
                {"id": "f0", "kind": "key", "base": "master", "duration_ms": 100},
                {"id": "f0_1", "kind": "inbetween", "between": ["f0", "f1"], "base": "f0", "patch": "f0_1.patch", "duration_ms": 60},
                {"id": "f1", "kind": "key", "base": "f0", "patch": "f1.patch", "duration_ms": 100},
            ],
        }),
        encoding="utf-8",
    )
    rep_gap = draft_inbetweens(cyc_gap_sp, curve="linear")
    assert rep_gap["drafted_count"] == 1
    assert any(d["code"] == "missing-closing-gap" for d in rep_gap["diagnostics"])
