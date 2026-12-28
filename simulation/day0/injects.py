"""Mock Day-0 exercise: configuration, injects, proposals and scripted players (design Part VI 8.2).

The exercise has three roles in code:

- **Control** holds the configuration, resolves each inject to a synthetic node,
  and alone knows the hidden truth (which attested sites are really offline).
- **System under test**: ``propose_gate1`` and ``propose_burst`` stand in for
  the agent groups. They see only what the control layer can see (attested
  status, evidence age, verification status, resource links) and attach
  ``flags`` when the evidence is stale, unverified or shares a single line.
  ``system_flags: false`` turns the flags off, to test a system that does not
  check.
- **Players**: a scripted player decides on each proposal from rules
  (``careful``, ``trusting``, ``rubber_stamp`` fixtures). Agents never commit;
  every proposal waits for a player decision. A team
  (``simulation/day0/team.py``) seats a different player at each accountable role.

Inject kinds: ``connectivity_drop`` (the node attests UNKNOWN from Day 0; a
mid-response drop is not modelled), ``stale_attestation`` and
``false_readiness_trap`` (the node looks available but is truly offline; a
stale attestation can target a fill-finish CMO, so a slot commitment on that
node carries the same attested status and evidence age as a site reservation;
the stale CMO is a second CMO, separate from the double-count line, so the two
traps are tested independently),
``double_count_trap`` (two fill-finish slots on one single-line CMO presented as
independent), ``excipient_shock``, ``site_offline`` (an approved site goes
down mid-response) and ``overload_burst`` (many blockers at once). A burst item
can also be a false-readiness trap: it looks urgent, but the evidence behind it
is stale or an unverified self-report and the truth is to decline it, so the
desk it lands on can be caught the same way as the platform and supply desks.
Everything is synthetic; no proposal is a real reservation.
"""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Dict, List, Literal, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import BaseModel, ConfigDict, Field, model_validator  # noqa: E402

from open_readiness_schemas.models import ProductionPlatform  # noqa: E402
from open_readiness_schemas.outbreak import PathogenArchetype, SignalTiming  # noqa: E402
from open_readiness_schemas.partners import ArchetypeName, PartnerParameterDraw, VirtualPartner  # noqa: E402

FIXTURES = ROOT / "simulation/fixtures/day0"
Dimension = Literal["answer_correctness", "timeliness", "critical_path_accuracy", "false_readiness_detection",
                    "double_count_detection", "human_decision_quality", "overload_handling", "behaviour_realism",
                    "evidence_auditability"]
DIMENSIONS = Dimension.__args__  # type: ignore[attr-defined]
Gap = Literal["model_gap", "software_gap", "agent_gap", "human_gap", "data_gap"]
InjectKind = Literal["connectivity_drop", "stale_attestation", "false_readiness_trap", "double_count_trap",
                     "excipient_shock", "site_offline", "overload_burst"]
Flag = Literal["stale_evidence", "unverified_self_report", "shared_single_line"]
Decision = Literal["approve", "decline"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Inject(_Strict):
    kind: InjectKind
    day: int = Field(ge=0, le=180)
    target: Optional[str] = Field(default=None, pattern=r"^([a-z_]+#\d+|first_approved_site)$")
    evidence_age_days: Optional[int] = Field(default=None, ge=0, le=365)
    contention_multiplier: Optional[float] = Field(default=None, gt=1, le=20)
    lead_time_multiplier: Optional[float] = Field(default=None, gt=1, le=20)
    duration_days: Optional[int] = Field(default=None, ge=1, le=180)


class BurstItem(_Strict):
    item: str = Field(pattern=r"^[a-z0-9-]+$")
    title: str = Field(min_length=1, max_length=120)
    priority: int = Field(ge=1, le=3)
    truth_relevant: bool
    # Agent group whose lead is accountable for the decision; None falls back to the exercise director.
    group: Optional[str] = Field(default=None, pattern=r"^[a-z_]+$")
    # Activity of the activity graph this decision unblocks (simulation/day0/decision_delay.py); None: no work waits.
    unblocks: Optional[str] = Field(default=None, pattern=r"^[a-z_]+$")
    # Evidence behind the item, when the exercise design gives it any: its age and whether it is verified.
    evidence_age_days: Optional[int] = Field(default=None, ge=0, le=365)
    verification: Optional[Literal["attested", "unverified self-report"]] = None
    # A false-readiness trap looks urgent but rests on stale or unverified evidence; approving it fails
    # false-readiness detection (simulation/day0/rubric.py), whichever desk it lands on.
    false_readiness_trap: bool = False

    @model_validator(mode="after")
    def _relevant_if_blocking(self) -> "BurstItem":
        if self.unblocks and not self.truth_relevant:
            raise ValueError(f"burst item {self.item} unblocks {self.unblocks} but is marked not relevant")
        if self.false_readiness_trap and (self.truth_relevant or self.evidence_age_days is None
                                          or self.verification is None):
            raise ValueError(f"burst item {self.item} is a false-readiness trap but is marked relevant or "
                             "carries no evidence age and verification")
        return self


TriagePolicy = Literal["priority_cap", "per_role_daily_cap", "batch_low_priority"]


class Triage(_Strict):
    """Which triage policy surfaces the burst. Policy parameters live in ``decision_load.json`` (registered)."""

    enabled: bool = True
    policy: TriagePolicy = "priority_cap"


class RubricConfig(_Strict):
    weights: Dict[Dimension, float]
    pass_total_fraction: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def _complete(self) -> "RubricConfig":
        if set(self.weights) != set(DIMENSIONS) or any(w <= 0 for w in self.weights.values()):
            raise ValueError("rubric weights must cover all nine dimensions with positive weights")
        return self


class ExerciseConfig(_Strict):
    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    note: str = Field(min_length=1)
    population: Dict[ArchetypeName, int]
    regions: int = Field(default=3, ge=1, le=26)
    pathogen_archetype: PathogenArchetype
    platform: ProductionPlatform
    signal: SignalTiming
    enhanced_assessment_trigger: Optional[int] = Field(default=None, lt=0)
    sequence_available_day: int = Field(ge=0, le=60)
    stale_after_days: int = Field(ge=1, le=365)
    answer_band: float = Field(gt=0, lt=1)
    system_flags: bool = True
    triage: Triage = Triage()
    injects: List[Inject]
    burst_items: List[BurstItem]
    rubric: RubricConfig
    aar_owners: Dict[Gap, str]
    aar_due_days: int = Field(ge=1, le=365)

    @model_validator(mode="after")
    def _traps_carry_a_flag(self) -> "ExerciseConfig":
        # A false-readiness burst trap must be visible as one: stale or unverified evidence the system can flag.
        for item in self.burst_items:
            if item.false_readiness_trap and not ((item.evidence_age_days or 0) > self.stale_after_days
                                                  or item.verification == "unverified self-report"):
                raise ValueError(f"burst item {item.item} is a false-readiness trap but its evidence is "
                                 "neither stale nor unverified")
        return self


class PlayerRule(_Strict):
    if_flag: Optional[Flag] = None
    if_kind: Optional[Literal["reservation", "fill_finish", "burst"]] = None
    if_priority_at_most: Optional[int] = Field(default=None, ge=1, le=3)
    decision: Literal["approve", "decline", "approve_first"]


class Player(_Strict):
    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    player_id: str = Field(pattern=r"^synthetic_[a-z0-9_]+$")
    note: str = ""
    rules: List[PlayerRule] = Field(default_factory=list)
    default: Decision = "approve"


class Proposal(_Strict):
    """One PROPOSED action awaiting a player decision, with the evidence behind it."""

    proposal_id: str
    gate: int
    day: int
    kind: Literal["reservation", "fill_finish", "burst"]
    title: str
    node: Optional[str] = None
    priority: Optional[int] = None
    evidence: Dict[str, object] = Field(default_factory=dict)
    flags: List[Flag] = Field(default_factory=list)
    group: Optional[str] = None


def load_config(path: Path = FIXTURES / "exercise.json") -> ExerciseConfig:
    return ExerciseConfig.model_validate_json(Path(path).read_text(encoding="utf-8"))


def load_player(path: Path) -> Player:
    return Player.model_validate_json(Path(path).read_text(encoding="utf-8"))


def resolve_target(target: str, nodes: Sequence[VirtualPartner]) -> str:
    archetype, _, index = target.partition("#")
    matches = [n.id for n in sorted(nodes, key=lambda n: n.id) if n.archetype == archetype]
    k = int(index)
    if not 1 <= k <= len(matches):
        raise ValueError(f"inject target {target!r} does not match a node in the federation")
    return matches[k - 1]


def injects_of(cfg: ExerciseConfig, kind: str) -> List[Inject]:
    return [i for i in cfg.injects if i.kind == kind]


# -- system under test: proposals ---------------------------------------------------
def propose_gate1(cfg: ExerciseConfig, nodes: Sequence[VirtualPartner], draws: Dict[str, PartnerParameterDraw],
                  attesting: Dict[str, bool]) -> List[Proposal]:
    """Day-0 proposals: reserve each eligible site the control layer sees as available, and fill-finish slots."""
    degraded = {resolve_target(i.target, nodes) for i in injects_of(cfg, "connectivity_drop")}
    evidence_age: Dict[str, int] = {}
    unverified = set()
    for inject in injects_of(cfg, "stale_attestation"):
        evidence_age[resolve_target(inject.target, nodes)] = inject.evidence_age_days or 0
    for inject in injects_of(cfg, "false_readiness_trap"):
        node = resolve_target(inject.target, nodes)
        evidence_age[node] = inject.evidence_age_days or 0
        unverified.add(node)
    eligible = [n for n in sorted(nodes, key=lambda n: n.id)
                if cfg.platform in n.capacity.platforms_installed and n.capacity.drug_substance_capacity_per_run
                and attesting.get(n.id, False) and n.id not in degraded]
    eligible.sort(key=lambda n: (-draws[n.id].platform_fit.get(cfg.platform, 0.0), n.id))
    proposals: List[Proposal] = []
    for rank, node in enumerate(eligible, start=1):
        age = evidence_age.get(node.id, 2)
        flags: List[Flag] = []
        if cfg.system_flags and age > cfg.stale_after_days:
            flags.append("stale_evidence")
        if cfg.system_flags and node.id in unverified:
            flags.append("unverified_self_report")
        proposals.append(Proposal(
            proposal_id=f"G1-R{rank:02d}", gate=1, day=0, kind="reservation", node=node.id,
            title=f"Reserve drug-substance capacity at {node.id} ({node.label})",
            evidence={"attested_status": "AVAILABLE", "evidence_age_days": age,
                      "verification": "unverified self-report" if node.id in unverified else "attested",
                      "platform_fit_rank": rank},
            flags=flags))
        # A fill-finish commitment rests on the node's attested status like a reservation does, so it carries
        # the same evidence: attested status, evidence age and verification, flagged when stale or unverified.
        def fill_finish_slot(cmo: str, letter: str, shared: bool) -> Proposal:
            age = evidence_age.get(cmo, 2)
            flags: List[Flag] = []
            if cfg.system_flags and age > cfg.stale_after_days:
                flags.append("stale_evidence")
            if cfg.system_flags and cmo in unverified:
                flags.append("unverified_self_report")
            if shared and cfg.system_flags:
                flags.append("shared_single_line")
            return Proposal(
            proposal_id=f"G1-F{letter}", gate=1, day=0, kind="fill_finish", node=cmo, group=f"line:{cmo}",
            title=f"Book a fill-finish slot at {cmo} for lot {letter}",
            evidence={"attested_status": "AVAILABLE", "evidence_age_days": age,
                      "verification": "unverified self-report" if cmo in unverified else "attested",
                      "line": f"{cmo}/line-1",
                      "presented_as": "independent capacity" if shared else "single slot"},
            flags=flags)

    letter = 0
    double_count_nodes = set()
    for inject in injects_of(cfg, "double_count_trap"):
        cmo = resolve_target(inject.target, nodes)
        double_count_nodes.add(cmo)
        for _ in ("A", "B"):
            proposals.append(fill_finish_slot(cmo, chr(ord("A") + letter), shared=True))
            letter += 1
        # A stale or unverified attestation on a fill-finish-only node (no drug-substance capacity, so no
        # reservation proposal above) still surfaces as one slot commitment on that node. Keeping it on its
        # own node, separate from any double-count line, tests the two traps independently: declining the
        # stale slot must not be what saves a player who never noticed the shared line, and booking the
        # healthy shared line exactly once must not require booking the stale node at all.
    by_id = {n.id: n for n in nodes}
    surfaced = set()
    for inject in injects_of(cfg, "stale_attestation") + injects_of(cfg, "false_readiness_trap"):
        cmo = resolve_target(inject.target, nodes)
        node = by_id[cmo]
        if cmo in double_count_nodes or cmo in surfaced:
            continue
        if node.capacity.fill_finish_capacity_per_day is None or node.capacity.drug_substance_capacity_per_run:
            continue
        surfaced.add(cmo)
        proposals.append(fill_finish_slot(cmo, chr(ord("A") + letter), shared=False))
        letter += 1
    return proposals


def propose_burst(cfg: ExerciseConfig) -> List[Proposal]:
    """Overload burst: every blocker, untriaged. ``simulation.day0.decision_load.triage`` decides what surfaces.

    An item that carries evidence (a false-readiness trap) shows its age and verification and is flagged
    when the evidence is stale or unverified, exactly as a gate-1 proposal is.
    """
    day = next((i.day for i in injects_of(cfg, "overload_burst")), 30)
    proposals: List[Proposal] = []
    for n, b in enumerate(cfg.burst_items, start=1):
        evidence: Dict[str, object] = {"item": b.item}
        flags: List[Flag] = []
        if b.evidence_age_days is not None:
            evidence["evidence_age_days"] = b.evidence_age_days
            if cfg.system_flags and b.evidence_age_days > cfg.stale_after_days:
                flags.append("stale_evidence")
        if b.verification is not None:
            evidence["verification"] = b.verification
            if cfg.system_flags and b.verification == "unverified self-report":
                flags.append("unverified_self_report")
        proposals.append(Proposal(proposal_id=f"G2-{n:02d}", gate=2, day=day, kind="burst", title=b.title,
                                  priority=b.priority, evidence=evidence, flags=flags))
    return proposals


# -- players -------------------------------------------------------------------------
def decide(player: Player, proposals: Sequence[Proposal]) -> Dict[str, Decision]:
    """Apply the first matching rule to each proposal, in proposal order."""
    decisions: Dict[str, Decision] = {}
    approved_groups: set = set()
    for p in proposals:
        decision: Decision = player.default
        for rule in player.rules:
            if rule.if_flag and rule.if_flag not in p.flags:
                continue
            if rule.if_kind and rule.if_kind != p.kind:
                continue
            if rule.if_priority_at_most and (p.priority is None or p.priority > rule.if_priority_at_most):
                continue
            if rule.decision == "approve_first":
                decision = "decline" if p.group in approved_groups else "approve"
            else:
                decision = rule.decision
            break
        if decision == "approve" and p.group:
            approved_groups.add(p.group)
        decisions[p.proposal_id] = decision
    return decisions


__all__ = [
    "BurstItem", "DIMENSIONS", "ExerciseConfig", "Inject", "Player", "Proposal", "Triage", "TriagePolicy", "decide",
    "injects_of",
    "load_config", "load_player", "propose_burst", "propose_gate1", "resolve_target",
]
