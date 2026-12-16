"""Task 8 TDD tests: strict gate --profile deliver anti-stiffness enforcement & TEMPLATE_FRAME_ROLES."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from pixelsmith.anatomy import _DEFORM_FRAME_ROLES, write_anatomy_lock
from pixelsmith.anim import build as anim_build, load_spec
from pixelsmith.gate import run_gate
from pixelsmith.mold import FRAME_ROLES
from pixelsmith.templates import TEMPLATES, scaffold

ROOT = Path(__file__).resolve().parents[1]
HELD_OUT_V16 = ROOT / "evals" / "corpus" / "held_out_v16"


def test_deliver_gate_blocks_stiff_rigid_cutout_without_mold_while_review_warns(tmp_path: Path):
    ws = tmp_path / "rigid_cutout_no_mold"
    shutil.copytree(HELD_OUT_V16 / "defect_era2_rigid_spine_and_detached_smear", ws)
    (ws / ".git").mkdir(exist_ok=True)

    # Remove mold.json so this is a rigid-cutout rigged attack without Mold
    mold_p = ws / "mold.json"
    if mold_p.is_file():
        mold_p.unlink()

    spec_raw = json.loads((ws / "spec.json").read_text(encoding="utf-8"))
    spec_raw.pop("mold", None)

    # Allow whole-body rigid shift without tripping unrelated pinned_anchor choreo fail
    choreo_raw = json.loads((ws / "choreography.json").read_text(encoding="utf-8"))
    choreo_raw["part_roles"]["leg_l"] = "supporting"
    (ws / "choreography.json").write_text(json.dumps(choreo_raw, indent=2), encoding="utf-8")

    # Apply simple rigid whole-body shift patches (0deg spine bend) + detached smear on f4
    shifts = {
        "f1": (-1, 0),
        "f2": (-2, 0),
        "f3": (-3, 0),
        "f4": (3, 0),
        "f5": (5, 2),
        "f6": (4, 1),
        "f7": (3, 1),
        "f8": (2, 0),
        "f9": (1, 0),
        "f10": (1, 0),
    }
    for fe in spec_raw["frames"]:
        fid = fe["id"]
        if fid in shifts:
            dx, dy = shifts[fid]
            lines = [f"move_part torso by {dx},{dy} --with-children --over"]
            if fid == "f4":
                lines.extend([
                    "layer vfx_fx",
                    "own vfx",
                    "vfx_smear_arc 6,8 r 5 from -60 to 60 thickness 3 style serrated colors b,4 layer vfx_fx part vfx segment seg_vfx",
                ])
            (ws / f"{fid}.patch").write_text("\n".join(lines) + "\n", encoding="utf-8")
            fe["patch"] = f"{fid}.patch"
    (ws / "spec.json").write_text(json.dumps(spec_raw, indent=2), encoding="utf-8")

    write_anatomy_lock(
        str(ws / "anatomy.json"),
        workspace_root=ws,
        layers_path=str(ws / "layers.json"),
    )
    anim_build(str(ws / "spec.json"), workspace_root=str(ws))

    rep_review = run_gate(ws / "spec.json", workspace_root=ws, profile="review", build_missing=False)
    d_rev = rep_review["deliverables"][0]
    assert d_rev["tier1_state"] == "PASS", f"review T1 failed unexpectedly: {d_rev}"
    assert d_rev["tier2_state"] == "PASS", f"review should keep Era-2 as Tier-3 warning, got T2={d_rev['tier2_state']} codes={d_rev['codes']}"
    assert "rigid-spine-in-dynamic-motion" not in d_rev["codes"]
    assert "disconnected-attack-smear" not in d_rev["codes"]
    assert "rigid-spine-in-dynamic-motion" in d_rev["tier3_warnings"]
    assert "disconnected-attack-smear" in d_rev["tier3_warnings"]

    rep_deliver = run_gate(ws / "spec.json", workspace_root=ws, profile="deliver", build_missing=False)
    assert rep_deliver["overall_passed"] is False
    d_del = rep_deliver["deliverables"][0]
    assert d_del["tier2_state"] == "FAIL", f"deliver should fail Tier-2 on Era-2 anti-stiffness: {d_del}"
    assert "rigid-spine-in-dynamic-motion" in d_del["codes"]
    assert "disconnected-attack-smear" in d_del["codes"]


def test_deliver_gate_passes_expressive_mold_polished_attack(tmp_path: Path):
    ws = tmp_path / "clean_expressive_attack"
    shutil.copytree(HELD_OUT_V16 / "clean_expressive_attack", ws)
    (ws / ".git").mkdir(exist_ok=True)

    # Fixture choreography marks leg_l pinned_anchor even though mold.json lunges root_offset_xy;
    # set leg_l to supporting in the temp copy to test the clean Mold attack under full gate.
    choreo_raw = json.loads((ws / "choreography.json").read_text(encoding="utf-8"))
    choreo_raw["part_roles"]["leg_l"] = "supporting"
    (ws / "choreography.json").write_text(json.dumps(choreo_raw, indent=2), encoding="utf-8")

    write_anatomy_lock(
        str(ws / "anatomy.json"),
        workspace_root=ws,
        layers_path=str(ws / "layers.json"),
        mold_rig_path=str(ws / "mold.json"),
    )
    rep = run_gate(ws / "spec.json", workspace_root=ws, profile="deliver", build_missing=True)
    d0 = rep["deliverables"][0]
    assert d0["tier1_state"] == "PASS", f"clean attack failed T1: {d0}"
    assert d0["tier2_state"] == "PASS", f"clean attack failed T2: {d0}"
    assert rep["overall_passed"] is True, f"clean expressive attack should pass deliver gate: {rep}"


def test_templates_scaffold_emits_valid_frame_roles_without_breaking_3tuple_unpacking(tmp_path: Path, block_master: Path):
    from pixelsmith.templates import TEMPLATE_FRAME_ROLES

    # 1. Existing 3-tuple unpacking in TEMPLATES[*]["frames"] must remain intact across ALL templates
    for tpl_name, tpl_def in TEMPLATES.items():
        assert all(isinstance(entry, tuple) and len(entry) == 3 for entry in tpl_def["frames"]), (
            f"TEMPLATES[{tpl_name!r}]['frames'] must remain 3-tuples"
        )

    expected_mapped = ("run", "jump", "attack", "attack_hero", "attack_enemy", "hurt")
    assert set(expected_mapped).issubset(set(TEMPLATE_FRAME_ROLES.keys()))
    for tpl_name, roles in TEMPLATE_FRAME_ROLES.items():
        assert tpl_name in TEMPLATES
        assert len(roles) == len(TEMPLATES[tpl_name]["frames"])
        assert all(r in FRAME_ROLES for r in roles)
        deform_cnt = sum(1 for r in roles if r in _DEFORM_FRAME_ROLES)
        assert deform_cnt / float(len(roles)) <= 0.40, (
            f"TEMPLATE_FRAME_ROLES[{tpl_name!r}] exceeds 40% deform ratio ({deform_cnt}/{len(roles)})"
        )

    # 2. scaffold("slash", "attack_hero", ..., frames=12) emits valid frame roles accepted by load_spec
    out_hero = tmp_path / "slash_hero"
    spec_dict = scaffold("slash", "attack_hero", str(block_master), str(out_hero), frames=12, style="smooth")
    assert len(spec_dict["frames"]) == 12
    emitted_roles = [f.get("role") for f in spec_dict["frames"]]
    assert all(r in FRAME_ROLES for r in emitted_roles), f"invalid or missing roles: {emitted_roles}"
    for req_role in ("anticipation", "breakdown_smear", "impact_squash", "recovery"):
        assert req_role in emitted_roles, f"missing expected key role {req_role!r} in {emitted_roles}"

    deform_count = sum(1 for r in emitted_roles if r in _DEFORM_FRAME_ROLES)
    assert deform_count / float(len(emitted_roles)) <= 0.40

    loaded = load_spec(str(out_hero / "spec.json"))
    assert [fs.role for fs in loaded.frames] == emitted_roles

    # 3. Verify sketch subsetting + character role="enemy"|"boss" remain intact across all mapped templates
    for tpl_name in expected_mapped:
        out_sk = tmp_path / f"{tpl_name}_sketch4"
        sk_spec = scaffold(f"{tpl_name}_sk", tpl_name, str(block_master), str(out_sk), frames=min(4, len(TEMPLATES[tpl_name]["frames"])), style="sketch")
        sk_roles = [f.get("role") for f in sk_spec["frames"]]
        assert all(r in FRAME_ROLES for r in sk_roles)
        assert sum(1 for r in sk_roles if r in _DEFORM_FRAME_ROLES) / float(len(sk_roles)) <= 0.40

    out_boss = tmp_path / "atk_boss"
    boss_spec = scaffold("boss_atk", "attack", str(block_master), str(out_boss), style="smooth", role="boss")
    assert len(boss_spec["frames"]) >= 16
