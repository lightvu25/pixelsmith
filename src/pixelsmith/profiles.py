"""Wave 2 — Unified Workflow Routing & Four Execution Profiles (Quick, Standard, Advanced, Export).

All four profiles drive ONE shared pipeline engine parameterized by `ProfileConfig`,
preventing duplicated pipeline implementations while ensuring meaningful, tested differences.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .anatomy import SpecError
from .visual_plan import active_and_skipped_domains, authoring_stages, load_visual_plan

WORKFLOWS = ("direct_pixel", "reference_assisted", "animation", "repair")
PROFILES = ("quick", "standard", "advanced", "export")
EXECUTION_TIERS = ("iterate", "review", "deliver")
PROFILE_ALIASES: Dict[str, str] = {
    "iterate": "standard",
    "review": "advanced",
    "deliver": "export",
}
PROFILE_TO_TIER: Dict[str, str] = {
    "quick": "iterate",
    "standard": "iterate",
    "iterate": "iterate",
    "advanced": "review",
    "review": "review",
    "export": "deliver",
    "deliver": "deliver",
}
PROFILE_CHOICES = (*EXECUTION_TIERS, *PROFILES)


def canonical_tier(name: str) -> str:
    """Map any profile name or alias (`iterate`/`review`/`deliver`/`quick`/`standard`/`advanced`/`export`) to its 3-tier behavioral level."""
    key = name.strip().lower()
    if key not in PROFILE_TO_TIER:
        raise SpecError(
            f"unknown profile {name!r}; choose from: {', '.join(PROFILE_CHOICES)}",
            code="invalid-spec-field",
        )
    return PROFILE_TO_TIER[key]


@dataclass(frozen=True)
class ProfileConfig:
    name: str
    description: str
    require_visual_plan: bool
    enable_trace: bool
    enable_mc_diff: bool
    enable_hide_layer_replay: bool
    enable_review_pack: bool
    enforce_scope_lock: bool
    require_lock: bool
    require_master_acceptance: bool
    tier1_blocking: bool
    tier2_blocking: bool
    tier3_mode: str  # "lightweight" | "full_warn" | "full_evidence" | "strict_audit"
    emit_export_bundle: bool
    verify_deterministic_digest: bool
    skipped_operations: Tuple[str, ...] = ()
    required_validations: Tuple[str, ...] = ()
    tier: str = "iterate"


PROFILE_CONFIGS: Dict[str, ProfileConfig] = {
    "quick": ProfileConfig(
        name="quick",
        description="Fast iterative feedback for simple sprites or rough key-pose blocking; never disables Tier-1 integrity invariants.",
        require_visual_plan=False,
        enable_trace=False,
        enable_mc_diff=False,
        enable_hide_layer_replay=False,
        enable_review_pack=False,
        enforce_scope_lock=False,
        require_lock=False,
        require_master_acceptance=False,
        tier1_blocking=True,
        tier2_blocking=False,
        tier3_mode="lightweight",
        emit_export_bundle=False,
        verify_deterministic_digest=False,
        skipped_operations=(
            "multi_hop_trace_sidecars",
            "motion_compensated_diff",
            "hide_layer_isolated_replay",
            "html_review_pack",
            "release_export_digest",
        ),
        required_validations=("tier1_invariants", "tier3_lightweight_checks"),
        tier="iterate",
    ),
    "standard": ProfileConfig(
        name="standard",
        description="Default production authoring with Tier-1 invariants, Tier-2 contracts, and calibrated Tier-3 warnings.",
        require_visual_plan=False,
        enable_trace=False,
        enable_mc_diff=False,
        enable_hide_layer_replay=False,
        enable_review_pack=False,
        enforce_scope_lock=False,
        require_lock=False,
        require_master_acceptance=False,
        tier1_blocking=True,
        tier2_blocking=True,
        tier3_mode="full_warn",
        emit_export_bundle=True,
        verify_deterministic_digest=False,
        skipped_operations=("multi_hop_trace_sidecars", "html_review_pack", "release_export_digest"),
        required_validations=("tier1_invariants", "tier2_declared_contracts", "tier3_calibrated_warnings", "tier4_visual_checklist"),
        tier="iterate",
    ),
    "advanced": ProfileConfig(
        name="advanced",
        description="Deep diagnostic, rigged multi-layer, Choreography V1, and bounded repair profile with full provenance and HTML review pack.",
        require_visual_plan=True,
        enable_trace=True,
        enable_mc_diff=True,
        enable_hide_layer_replay=True,
        enable_review_pack=True,
        enforce_scope_lock=True,
        require_lock=False,
        require_master_acceptance=False,
        tier1_blocking=True,
        tier2_blocking=True,
        tier3_mode="full_evidence",
        emit_export_bundle=True,
        verify_deterministic_digest=False,
        skipped_operations=("external_engine_export",),
        required_validations=(
            "tier1_invariants",
            "tier1_provenance_completeness",
            "tier2_all_contracts",
            "tier2_repair_scope_lock",
            "tier3_full_evidence_crops",
            "tier4_html_look_round_review",
        ),
        tier="review",
    ),
    "export": ProfileConfig(
        name="export",
        description="Strict release-quality delivery profile enforcing Policy B locks, composite equivalence, and reproducible export digests.",
        require_visual_plan=False,
        enable_trace=True,
        enable_mc_diff=True,
        enable_hide_layer_replay=True,
        enable_review_pack=False,
        enforce_scope_lock=False,
        require_lock=True,
        require_master_acceptance=True,
        tier1_blocking=True,
        tier2_blocking=True,
        tier3_mode="strict_audit",
        emit_export_bundle=True,
        verify_deterministic_digest=True,
        skipped_operations=("authoring_scaffolding", "retiming_mutations"),
        required_validations=(
            "tier1_invariants",
            "tier1_lock_integrity",
            "tier1_rgba_composite_equivalence",
            "tier2_all_contracts",
            "tier3_strict_audit",
            "tier4_acceptance_record_check",
            "reproducibility_digest",
        ),
        tier="deliver",
    ),
}


def get_profile(name: str) -> ProfileConfig:
    key = name.strip().lower()
    key = PROFILE_ALIASES.get(key, key)
    if key not in PROFILE_CONFIGS:
        raise SpecError(f"unknown profile {name!r}; choose from: {', '.join(PROFILE_CHOICES)}", code="invalid-spec-field")
    return PROFILE_CONFIGS[key]


@dataclass
class RoutingDecision:
    workflow: str
    requested_profile: str
    effective_profile: str
    config: ProfileConfig
    escalations: List[str] = field(default_factory=list)
    active_domains: List[str] = field(default_factory=list)
    skipped_domains: List[str] = field(default_factory=list)
    stages: List[str] = field(default_factory=list)
    heuristic_notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "workflow": self.workflow,
            "requested_profile": self.requested_profile,
            "effective_profile": self.effective_profile,
            "escalations": list(self.escalations),
            "active_domains": list(self.active_domains),
            "skipped_domains": list(self.skipped_domains),
            "stages": list(self.stages),
            "skipped_operations": list(self.config.skipped_operations),
            "required_validations": list(self.config.required_validations),
            "heuristic_notes": list(self.heuristic_notes),
        }


def route_task(
    *,
    canvas: Optional[Sequence[int]] = None,
    has_reference_image: bool = False,
    has_animation_spec: bool = False,
    has_anatomy: bool = False,
    has_layers: bool = False,
    has_choreography: bool = False,
    has_repair_scope: bool = False,
    visual_plan: Optional[Dict[str, Any]] = None,
    explicit_workflow: Optional[str] = None,
    explicit_profile: Optional[str] = None,
    prior_qa_failed: bool = False,
) -> RoutingDecision:
    """Select authoring workflow and execution profile with transparent heuristic & escalation rules.

    Note: canvas pixel-size thresholds (<=32px vs >=48px) are initial heuristics ONLY, never
    hard-coded walls — explicit_workflow or semantic flags always override size heuristics.
    """
    notes: List[str] = []

    # 1. Select Authoring Workflow
    if explicit_workflow is not None:
        wf = explicit_workflow.strip().lower()
        if wf not in WORKFLOWS:
            raise SpecError(f"unknown workflow {explicit_workflow!r}; valid: {', '.join(WORKFLOWS)}", code="invalid-spec-field")
        notes.append(f"explicit workflow override: {wf}")
    elif has_repair_scope:
        wf = "repair"
    elif has_animation_spec or has_choreography:
        wf = "animation"
    elif has_reference_image:
        wf = "reference_assisted"
        notes.append("reference image supplied -> reference_assisted workflow")
    else:
        max_dim = max(int(canvas[0]), int(canvas[1])) if canvas else 32
        if max_dim >= 48 and not has_anatomy:
            wf = "reference_assisted"
            notes.append(f"initial size heuristic (max_dim={max_dim} >= 48px) -> reference_assisted (overridable)")
        else:
            wf = "direct_pixel"
            notes.append(f"initial size heuristic (max_dim={max_dim} <= 32px or direct rig) -> direct_pixel (overridable)")

    # 2. Select Requested Profile
    if explicit_profile is not None:
        req_prof = get_profile(explicit_profile).name
    elif wf == "repair" or has_choreography:
        req_prof = "advanced"
    elif wf == "direct_pixel" and not has_anatomy and not has_layers and (not canvas or max(canvas) <= 32):
        req_prof = "quick"
    else:
        req_prof = "standard"

    # 3. Apply Deterministic Escalation Rules (never downgrade Export)
    eff_prof = req_prof
    escalations: List[str] = []

    if eff_prof == "quick":
        if has_layers or has_anatomy:
            escalations.append("quick -> standard: asset declares anatomy.json or layers.json")
            eff_prof = "standard"
        elif canvas and max(int(canvas[0]), int(canvas[1])) >= 48 and has_animation_spec:
            escalations.append("quick -> standard: animated asset >= 48px requires full Tier-2/3 checks")
            eff_prof = "standard"
        elif prior_qa_failed:
            escalations.append("quick -> standard: prior QA failure requires deeper verification")
            eff_prof = "standard"

    if eff_prof == "standard":
        if has_repair_scope:
            escalations.append("standard -> advanced: repair_scope requires provenance and Level-1/2 scope lock")
            eff_prof = "advanced"
        elif has_choreography:
            escalations.append("standard -> advanced: choreography.json requires trace, MC-diff, and HTML review pack")
            eff_prof = "advanced"
        elif prior_qa_failed:
            escalations.append("standard -> advanced: QA defect triggered provenance diagnosis")
            eff_prof = "advanced"

    cfg = get_profile(eff_prof)

    # 4. Compute Active & Skipped Domains (never force irrelevant domains)
    if visual_plan is not None:
        active_doms, skipped_doms = active_and_skipped_domains(visual_plan)
    else:
        active_doms = ["intent", "shape", "palette_light", "pixel_grammar"]
        skipped_doms = []
        if has_layers:
            active_doms.append("planes")
        else:
            skipped_doms.append("planes")
        if has_anatomy or has_choreography:
            active_doms.append("anatomy")
        else:
            skipped_doms.append("anatomy")
        if eff_prof in ("standard", "advanced", "export"):
            active_doms.extend(["form", "materials"])
        else:
            skipped_doms.extend(["form", "materials"])
        if has_animation_spec or has_choreography or wf == "animation":
            active_doms.append("motion")
        else:
            skipped_doms.append("motion")
        order = ["intent", "planes", "anatomy", "shape", "form", "materials", "palette_light", "pixel_grammar", "motion"]
        active_doms = [d for d in order if d in active_doms]
        skipped_doms = [d for d in order if d in skipped_doms]

    return RoutingDecision(
        workflow=wf,
        requested_profile=req_prof,
        effective_profile=eff_prof,
        config=cfg,
        escalations=escalations,
        active_domains=active_doms,
        skipped_domains=skipped_doms,
        stages=authoring_stages(wf),
        heuristic_notes=notes,
    )


def inspect_spec_for_routing(spec_path: str | Path) -> Dict[str, Any]:
    """Read lightweight routing signals from an animation spec.json without duplicating build logic."""
    p = Path(spec_path)
    if not p.is_file():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {
        "has_anatomy": bool(raw.get("anatomy")),
        "has_layers": bool(raw.get("layers")),
        "has_choreography": bool(raw.get("choreography")),
        "has_visual_plan": bool(raw.get("visual_plan")),
        "has_motion_plan": bool(raw.get("motion_plan")),
        "master": raw.get("master"),
        "visual_plan": raw.get("visual_plan"),
    }


def compute_export_bundle_digest(out_dir: str | Path, files: Dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 digest over exported animation/asset deliverables (incl. GIF & .aseprite)."""
    root = Path(out_dir).resolve()
    entries: List[Tuple[str, Path]] = []
    for key in ("sheet", "normal_sheet", "json", "manifest", "gif", "aseprite", "apng", "composite_png"):
        fp = files.get(key)
        if fp and Path(fp).is_file():
            entries.append((key, Path(fp)))
    for sub_name in ("frames", "composite_frames"):
        sub_dir = root / sub_name
        if sub_dir.is_dir():
            for png in sorted(sub_dir.glob("*.png")):
                entries.append((f"{sub_name}/{png.name}", png))
    layers_dir = files.get("layers_dir")
    if layers_dir and Path(layers_dir).is_dir():
        ld = Path(layers_dir)
        for png in sorted(ld.rglob("*.png")):
            entries.append((f"layers/{png.relative_to(ld).as_posix()}", png))

    h = hashlib.sha256()
    for label, path in sorted(entries, key=lambda x: x[0]):
        h.update(label.encode("utf-8"))
        h.update(b"\0")
        h.update(hashlib.sha256(path.read_bytes()).digest())
        h.update(b"\n")
    return h.hexdigest()
