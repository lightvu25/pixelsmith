"""Task 2 tests: variable-frame 12+ templates, new action blueprints, and additive choreography/1."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import ROOT, SLIME
from pixelsmith.anim import STYLE_CHECKS, load_spec, resolve_frames, resolve_frames_with_motion_context
from pixelsmith.choreo import (
    ACTION_CLASSES,
    V1_PHASES,
    ChoreoError,
    evaluate_choreo_qa,
    init_choreography,
    load_choreography,
    validate_choreography,
)
from pixelsmith.cli import main
from pixelsmith.motion_plan import MOTION_PLAN_SCHEMA, load_motion_plan
from pixelsmith.templates import (
    MOTION_LAYER_PROFILES,
    PRODUCTION_MIN_FRAMES,
    TEMPLATES,
    init_motion_plan_for_spec,
    scaffold,
)

ALL_10_TEMPLATES = (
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
)


def test_legacy_smooth_style_check_min_frames_preserved():
    assert STYLE_CHECKS["smooth"]["min_frames"] == 6


@pytest.mark.parametrize("tpl", ALL_10_TEMPLATES)
@pytest.mark.parametrize("style", ["smooth", "snappy"])
def test_all_templates_default_to_12plus_with_inbetweens_and_eased_timing(tmp_path: Path, block_master: Path, tpl: str, style: str):
    out = tmp_path / f"{tpl}_{style}"
    spec = scaffold(f"{tpl}_{style}", tpl, str(block_master), str(out), style=style)

    assert len(spec["frames"]) >= 12
    assert len(spec["frames"]) >= PRODUCTION_MIN_FRAMES[tpl]
    assert spec["checks"]["min_frames"] >= 12
    assert spec["checks"]["min_frames"] == max(12, len(spec["frames"]))
    assert any(f["kind"] == "inbetween" for f in spec["frames"])

    durs = [f["duration_ms"] for f in spec["frames"]]
    assert len(set(durs)) > 1

    if style == "snappy":
        event_frames = [f for f in spec["frames"] if f.get("events")]
        between_durs = [f["duration_ms"] for f in spec["frames"] if f["kind"] == "inbetween"]
        if event_frames and tpl != "death":
            max_ev = max(f["duration_ms"] for f in event_frames)
            non_ev_keys = [f["duration_ms"] for f in spec["frames"] if f["kind"] == "key" and not f.get("events")]
            assert max_ev > max(between_durs)
            assert max_ev > max(non_ev_keys)

    loaded = load_spec(str(out / "spec.json"))
    resolved = resolve_frames(loaded)
    assert len(resolved) == len(spec["frames"])


def test_jump_and_new_template_contracts():
    assert set(ALL_10_TEMPLATES) == set(TEMPLATES.keys())
    assert TEMPLATES["jump"]["anchor"] == "none"
    assert TEMPLATES["jump"]["root_motion"] is True
    assert PRODUCTION_MIN_FRAMES["attack_enemy"] == 16
    assert PRODUCTION_MIN_FRAMES["death"] == 14


def test_attack_with_enemy_or_boss_role_targets_16_frames(tmp_path: Path, block_master: Path):
    for role in ("enemy", "enemy_sprite", "boss"):
        out = tmp_path / f"atk_{role}"
        spec = scaffold("atk", "attack", str(block_master), str(out), style="smooth", role=role)
        assert len(spec["frames"]) >= 16
        assert spec["checks"]["min_frames"] >= 16


def test_variable_frames_exact_counts_and_cli(tmp_path: Path, block_master: Path):
    s_r12 = scaffold("r12", "run", str(block_master), str(tmp_path / "r12"), frames=12)
    assert len(s_r12["frames"]) == 12

    s_a20 = scaffold("a20", "attack_enemy", str(block_master), str(tmp_path / "a20"), frames=20, style="snappy")
    assert len(s_a20["frames"]) == 20
    assert any(f["kind"] == "inbetween" for f in s_a20["frames"])

    cli_out = tmp_path / "w14"
    rc = main(["anim", "new", "w14", "--template", "walk", "--master", str(block_master), "--out", str(cli_out), "--frames", "14"])
    assert rc == 0
    cli_spec = json.loads((cli_out / "spec.json").read_text(encoding="utf-8"))
    assert len(cli_spec["frames"]) == 14


def test_negative_too_few_frames_and_sketch_compact_and_forbidden_impact(tmp_path: Path, block_master: Path):
    with pytest.raises(ValueError):
        scaffold("bad_sm", "walk", str(block_master), str(tmp_path / "bad_sm"), frames=3, style="smooth")
    with pytest.raises(ValueError):
        scaffold("bad_sn", "walk", str(block_master), str(tmp_path / "bad_sn"), frames=3, style="snappy")

    sk = scaffold("sk", "run", str(block_master), str(tmp_path / "sk"), style="sketch")
    assert len(sk["frames"]) == len(TEMPLATES["run"]["frames"])
    assert not any(f["kind"] == "inbetween" for f in sk["frames"])

    sk3 = scaffold("sk3", "walk", str(block_master), str(tmp_path / "sk3"), frames=3, style="sketch")
    assert len(sk3["frames"]) == 3

    bad_choreo = {
        "schema": "pixelsmith-choreography/1",
        "spec": "spec.json",
        "anatomy": "body",
        "action_class": "jump",
        "motion_mode": "hybrid_discrete",
        "motion_contract": {"trajectory_kind": "arc"},
        "part_roles": {"body": "primary_driver"},
        "beats": [
            {"frame_id": "f0", "phase": "takeoff"},
            {"frame_id": "f1", "phase": "impact"},
        ],
    }
    with pytest.raises(ChoreoError) as exc:
        validate_choreography(bad_choreo)
    assert exc.value.code == "forbidden-impact-phase"


def test_choreo_new_actions_phases_apex_peak_and_motion_profiles(tmp_path: Path, block_master: Path):
    for ac in ("jump", "power_up", "attack_hero", "attack_enemy"):
        assert ac in ACTION_CLASSES
        assert ac in MOTION_LAYER_PROFILES
    for ph in ("takeoff", "apex", "fall", "land"):
        assert ph in V1_PHASES

    out = tmp_path / "jump_test"
    scaffold("j", "jump", str(block_master), str(out), style="smooth")
    sp = load_spec(str(out / "spec.json"))
    ch = init_choreography(spec=sp, anatomy_rel="body", action_class="jump")
    phases = {b["phase"] for b in ch["beats"]}
    assert {"takeoff", "apex", "fall", "land"}.issubset(phases)

    mp = init_motion_plan_for_spec(sp, preset="jump")
    assert mp["schema"] == MOTION_PLAN_SCHEMA

    # Verify apex is evaluated in peak_beats inside evaluate_choreo_qa
    b17_sp = load_spec(str(ROOT / "evals" / "benchmark_v3" / "pilot_12" / "B17" / "spec.json"), workspace_root=str(ROOT))
    b17_frames = resolve_frames(b17_sp)
    ch_apex = {
        "schema": "pixelsmith-choreography/1",
        "spec": "spec.json",
        "anatomy": "anatomy.json",
        "action_class": "jump",
        "motion_mode": "hybrid_discrete",
        "motion_contract": {"trajectory_kind": "minimal", "expected_key_iou_max": 0.90, "body_participation_min": 0.0},
        "part_roles": {"arm": "primary_driver", "body": "supporting", "head": "supporting"},
        "beats": [
            {"frame_id": "f0", "phase": "takeoff"},
            {"frame_id": "f1", "phase": "apex"},
        ],
    }
    rep = evaluate_choreo_qa(ch_apex, b17_sp, b17_frames)
    assert rep["metrics"]["min_active_iou_vs_f0"] == rep["metrics"]["silhouette_iou_vs_f0"]["f1"]


def test_with_contracts_writes_loadable_spec_choreo_and_motion_plan(tmp_path: Path, block_master: Path):
    out_py = tmp_path / "py_jump"
    spec = scaffold("hero_jump", "jump", str(block_master), str(out_py), with_contracts=True)
    assert spec["choreography"] == "choreography.json"
    assert spec["motion_plan"] == "motion_plan.json"
    assert "anatomy" not in spec

    sp_loaded = load_spec(str(out_py / "spec.json"))
    assert sp_loaded.choreography == "choreography.json"
    assert sp_loaded.motion_plan == "motion_plan.json"
    assert sp_loaded.motion_plan_spec is not None
    ch = load_choreography(out_py / "choreography.json", valid_frame_ids={f.id for f in sp_loaded.frames})
    assert ch["anatomy"] == "body"
    assert ch["action_class"] == "jump"
    mp = load_motion_plan(out_py / "motion_plan.json", spec=sp_loaded)
    assert mp["schema"] == MOTION_PLAN_SCHEMA
    frames, _ctx = resolve_frames_with_motion_context(sp_loaded)
    assert len(frames) == len(spec["frames"])

    # Also test CLI --with-contracts with cross-drive slime_master
    out_cli = tmp_path / "cli_atk"
    rc = main([
        "anim", "new", "slime_atk",
        "--template", "attack",
        "--master", str(SLIME / "master.pgrid"),
        "--out", str(out_cli),
        "--with-contracts",
    ])
    assert rc == 0
    sp_cli = load_spec(str(out_cli / "spec.json"))
    assert sp_cli.motion_plan_spec is not None
    ch_cli = load_choreography(out_cli / "choreography.json", valid_frame_ids={f.id for f in sp_cli.frames})
    assert ch_cli["action_class"] == "slash"
    assert main(["anim", "build", str(out_cli / "spec.json"), "-o", str(tmp_path / "cli_build")]) == 0

    # Standalone flat spec containment still blocks ../ traversal on motion_plan & choreography when workspace_root=None
    from pixelsmith.anim import SpecError

    raw = json.loads((out_py / "spec.json").read_text(encoding="utf-8"))
    raw["motion_plan"] = "../evil.json"
    (out_py / "spec.json").write_text(json.dumps(raw, indent=2), encoding="utf-8")
    with pytest.raises(SpecError) as exc_esc:
        load_spec(str(out_py / "spec.json"))
    assert exc_esc.value.code in ("path-escapes-trusted-root", "invalid-relative-path")


def test_flat_load_spec_containment_blocks_master_and_choreography_escapes(tmp_path: Path, block_master: Path, monkeypatch):
    from pixelsmith.anim import SpecError

    # 1. Inside a repo root (pyproject.toml present), workspace_root=None auto-discovers repo
    #    and MUST reject ../outside.pgrid on spec.master when contracts are present.
    outside_pgrid = tmp_path / "outside.pgrid"
    outside_pgrid.write_text(block_master.read_text(encoding="utf-8"), encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname = 'test'\n", encoding="utf-8")
    inner_master = repo / "master.pgrid"
    inner_master.write_text(block_master.read_text(encoding="utf-8"), encoding="utf-8")
    anim_dir = repo / "anim"
    scaffold("repo_run", "run", str(inner_master), str(anim_dir), with_contracts=True)

    # Valid inside repo with workspace_root=None
    assert load_spec(str(anim_dir / "spec.json")).choreography == "choreography.json"

    # Master escaping repo root with workspace_root=None -> MUST raise SpecError
    raw_repo = json.loads((anim_dir / "spec.json").read_text(encoding="utf-8"))
    raw_repo["master"] = "../../outside.pgrid"
    (anim_dir / "spec.json").write_text(json.dumps(raw_repo, indent=2), encoding="utf-8")
    with pytest.raises(SpecError) as exc_master:
        load_spec(str(anim_dir / "spec.json"))
    assert exc_master.value.code == "path-escapes-trusted-root"

    # Symlink escape on spec.master inside repo with workspace_root=None -> MUST raise SpecError
    raw_repo["master"] = "../master.pgrid"
    (anim_dir / "spec.json").write_text(json.dumps(raw_repo, indent=2), encoding="utf-8")
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "master.pgrid")
    with pytest.raises(SpecError) as exc_sym_repo:
        load_spec(str(anim_dir / "spec.json"))
    assert exc_sym_repo.value.code == "path-escapes-trusted-root"
    monkeypatch.undo()

    # Symlink escape on spec.master in standalone tmp_path (workspace_root=None) -> MUST raise SpecError
    st_dir = tmp_path / "standalone_sym"
    scaffold("st_run", "run", str(outside_pgrid), str(st_dir), with_contracts=True)
    monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "outside.pgrid")
    with pytest.raises(SpecError) as exc_sym_st:
        load_spec(str(st_dir / "spec.json"))
    assert exc_sym_st.value.code == "path-escapes-trusted-root"
    monkeypatch.undo()

    # 2. choreography: "../evil.json" (even without motion_plan) MUST be rejected in both
    #    explicit workspace_root and standalone workspace_root=None.
    (tmp_path / "evil.json").write_text("{}", encoding="utf-8")
    ws = tmp_path / "ws_choreo"
    ws.mkdir()
    ws_master = ws / "master.pgrid"
    ws_master.write_text(block_master.read_text(encoding="utf-8"), encoding="utf-8")
    scaffold("ch_esc", "idle", str(ws_master), str(ws), with_contracts=True)
    raw_ch = json.loads((ws / "spec.json").read_text(encoding="utf-8"))
    raw_ch.pop("motion_plan", None)
    raw_ch["choreography"] = "../evil.json"
    (ws / "spec.json").write_text(json.dumps(raw_ch, indent=2), encoding="utf-8")

    with pytest.raises(SpecError) as exc_ws:
        load_spec(str(ws / "spec.json"), workspace_root=str(ws))
    assert exc_ws.value.code in ("path-escapes-trusted-root", "invalid-relative-path")

    with pytest.raises(SpecError) as exc_st:
        load_spec(str(ws / "spec.json"))
    assert exc_st.value.code in ("path-escapes-trusted-root", "invalid-relative-path")


def test_custom_smooth_variable_frames_and_brief_inbetweens_preserved(tmp_path: Path, block_master: Path):
    sp_c12 = scaffold("c12", "custom", str(block_master), str(tmp_path / "c12"), frames=12, style="smooth")
    assert len(sp_c12["frames"]) == 12
    assert any(f["kind"] == "inbetween" for f in sp_c12["frames"])

    # Explicit brief animation.inbetweens=2 on 6-key walk yields 6*(1+2)=18 frames via CLI
    bf = tmp_path / "brief.json"
    assert main(["brief", "init", "--file", str(bf)]) == 0
    assert main(["brief", "set", "--file", str(bf), "description=knight", "size=16x16", "palette=sweetie16",
                 "type=walk", "style=smooth", "inbetweens=2"]) == 0
    out_b = tmp_path / "walk_b"
    assert main(["anim", "new", "wk", "--brief", str(bf), "--master", str(block_master), "--out", str(out_b)]) == 0
    sp_b = json.loads((out_b / "spec.json").read_text(encoding="utf-8"))
    assert len(sp_b["frames"]) == 18


def test_standalone_deep_same_drive_relpath_master_loads_cleanly(tmp_path: Path, block_master: Path):
    """Standalone flat specs outside a repo load valid non-symlink same-drive master >2 '..' levels up."""
    deep_out = tmp_path / "a" / "b" / "c" / "d" / "out"
    scaffold("deep_idle", "idle", str(block_master), str(deep_out), with_contracts=True)
    raw = json.loads((deep_out / "spec.json").read_text(encoding="utf-8"))
    assert str(raw["master"]).startswith("../../../../")
    sp = load_spec(str(deep_out / "spec.json"))
    assert sp.motion_plan_spec is not None

