"""Negotiation between the host and one synthetic partner (design Part VI section 5.4).

The host (CEPI side, synthetic) negotiates inside a mandated envelope: at most
``max_rounds`` rounds, a fixed list of concessions it may make (a concrete
return, funding of the running cost, federation terms under which data stays on
site), an opening offer, and ``days_per_round`` of simulated time per round.

Each round the host sends an ``Ask``; the partner's policy answers; the harness
validator enforces the must-honour rules; the partner's rung becomes the
enforced ``rung_after``. The partner has joined when the enforced decision
satisfies the request. Otherwise the host adds every concession the partner's
conditions ask for that the envelope allows and it has not yet offered. The
loop stops early when nothing new can be offered and the partner did not
climb, since another identical round would get the same answer.

``reachable_capacity`` runs one negotiation per node with drug-substance or
fill-finish capacity and returns the share of illustrative drug-substance
capacity that joined within the agreement window, with the ids of the nodes
that joined (and the fill-finish counterparts). On its own it does not
restrict which sites the network model may use; a Monte-Carlo arm with
``negotiation_gates_sites`` uses ``joined_nodes`` and
``fill_finish_joined_nodes`` to do so. Everything is synthetic and deterministic; nothing here is a real
negotiation or a commitment.
"""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Dict, Iterable, List, Literal, Mapping, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import BaseModel, ConfigDict, Field, model_validator  # noqa: E402

from open_readiness_schemas.partners import PartnerParameterDraw, VirtualPartner  # noqa: E402
from simulation.behaviour.ladder import Ask, ConditionCode, RequestKind, Response, satisfies  # noqa: E402
from simulation.behaviour.policy import BehaviourPolicy, PolicyThresholds, RuleBasedPolicy  # noqa: E402
from simulation.behaviour.validator import Violation, enforce  # noqa: E402

DEFAULT_CONFIG = ROOT / "simulation/fixtures/behaviour_policy.json"

Concession = Literal["concrete_return", "running_cost_funding", "federation_terms"]
CONCESSION_ORDER: Tuple[str, ...] = ("concrete_return", "running_cost_funding", "federation_terms")
CONDITION_TO_CONCESSION: Dict[str, str] = {
    "needs_concrete_return": "concrete_return",
    "needs_running_cost_funded": "running_cost_funding",
    "needs_federation_terms": "federation_terms",
}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class NegotiationEnvelope(_Strict):
    """What the host is mandated to ask for and may concede."""

    max_rounds: int = Field(ge=1, le=10)
    concessions: Tuple[Concession, ...]
    opening: Tuple[Concession, ...] = ()
    days_per_round: float = Field(gt=0, le=60, allow_inf_nan=False)
    request: RequestKind = "attested_status"
    requires_bilateral_ip: bool = False

    @model_validator(mode="after")
    def _consistent(self) -> "NegotiationEnvelope":
        if len(set(self.concessions)) != len(self.concessions) or len(set(self.opening)) != len(self.opening):
            raise ValueError("concessions and opening must be unique")
        if not set(self.opening) <= set(self.concessions):
            raise ValueError("the opening offer may only use concessions the envelope allows")
        return self


class BehaviourConfig(_Strict):
    """The behaviour-policy fixture: thresholds, default envelope and agreement window."""

    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    assumptions_note: str = Field(min_length=1)
    thresholds: PolicyThresholds
    default_envelope: NegotiationEnvelope
    agreement_window_days: float = Field(gt=0, le=180, allow_inf_nan=False)


def load_behaviour_config(path: Path = DEFAULT_CONFIG) -> BehaviourConfig:
    return BehaviourConfig.model_validate_json(Path(path).read_text(encoding="utf-8"))


class RoundRecord(_Strict):
    round: int
    ask: Ask
    proposed: Response
    enforced: Response
    violations: Tuple[Violation, ...] = ()


class NegotiationOutcome(_Strict):
    partner_id: str
    under_disruption: bool
    joined: bool
    rung_start: int
    rung_reached: int
    conditions_unmet: Tuple[ConditionCode, ...]
    concessions_offered: Tuple[Concession, ...]
    rounds: int
    time_to_agreement_days: Optional[float]
    overrides: Tuple[Violation, ...]
    transcript: Tuple[RoundRecord, ...]


def _ordered(items: Iterable[str]) -> Tuple[str, ...]:
    chosen = set(items)
    return tuple(c for c in CONCESSION_ORDER if c in chosen)


def negotiate(partner: VirtualPartner, draw: PartnerParameterDraw, envelope: NegotiationEnvelope,
              policy: BehaviourPolicy, *, under_disruption: bool = False) -> NegotiationOutcome:
    """Run the host-partner loop for at most ``envelope.max_rounds`` rounds. Deterministic."""
    rung_start = rung = partner.behaviour.sharing_ladder_rung
    offer = set(envelope.opening)
    transcript: List[RoundRecord] = []
    overrides: List[Violation] = []
    joined = False
    last: Optional[Response] = None
    for number in range(1, envelope.max_rounds + 1):
        ask = Ask(request=envelope.request, offers_return="concrete_return" in offer,
                  funds_running_cost="running_cost_funding" in offer, federation_terms="federation_terms" in offer,
                  requires_bilateral_ip=envelope.requires_bilateral_ip, under_disruption=under_disruption)
        proposed = policy.respond(partner, draw, rung, ask)
        checked = enforce(partner, rung, ask, proposed)
        transcript.append(RoundRecord(round=number, ask=ask, proposed=proposed, enforced=checked.response,
                                      violations=checked.violations))
        overrides.extend(checked.violations)
        climbed = checked.response.rung_after > rung
        rung, last = checked.response.rung_after, checked.response
        if satisfies(envelope.request, last.decision):
            joined = True
            break
        wanted = {CONDITION_TO_CONCESSION[c] for c in last.conditions if c in CONDITION_TO_CONCESSION}
        new = (wanted & set(envelope.concessions)) - offer
        if not new and not climbed:
            break
        offer |= new
    rounds = len(transcript)
    unmet: Tuple[str, ...] = () if joined or last is None else last.conditions
    return NegotiationOutcome(
        partner_id=partner.id, under_disruption=under_disruption, joined=joined, rung_start=rung_start,
        rung_reached=rung, conditions_unmet=unmet, concessions_offered=_ordered(offer), rounds=rounds,
        time_to_agreement_days=rounds * envelope.days_per_round if joined else None,
        overrides=tuple(overrides), transcript=tuple(transcript),
    )


def reachable_capacity(nodes: Sequence[VirtualPartner], draws: Mapping[str, PartnerParameterDraw],
                       disrupted: Iterable[str], envelope: NegotiationEnvelope, policy: BehaviourPolicy,
                       agreement_window_days: float) -> dict:
    """Negotiate with every node that has drug-substance or fill-finish capacity; summarise for one replicate.

    ``reachable_capacity_fraction`` is the joined nodes' illustrative
    drug-substance capacity over the total, counting only agreements reached
    within the window; ``joined_nodes`` lists those drug-substance nodes. The
    same agreement covers a node's fill-finish capacity:
    ``fill_finish_reachable_fraction`` and ``fill_finish_joined_nodes`` are the
    fill-finish counterparts (fill-finish-only nodes negotiate too).
    """
    down = set(disrupted)
    total = reached = 0.0
    considered = joined_in_window = overrides = 0
    unmet: set = set()
    joined_nodes: List[str] = []
    ff_total = ff_reached = 0.0
    ff_joined: List[str] = []
    for node in sorted(nodes, key=lambda n: n.id):
        capacity = node.capacity.drug_substance_capacity_per_run
        ff = node.capacity.fill_finish_capacity_per_day
        if capacity is None and ff is None:
            continue
        outcome = negotiate(node, draws[node.id], envelope, policy, under_disruption=node.id in down)
        overrides += len(outcome.overrides)
        unmet.update(outcome.conditions_unmet)
        in_window = outcome.joined and outcome.time_to_agreement_days <= agreement_window_days + 1e-9
        if ff is not None:
            ff_total += ff.value
            if in_window:
                ff_reached += ff.value
                ff_joined.append(node.id)
        if capacity is None:
            continue
        considered += 1
        total += capacity.value
        if in_window:
            joined_in_window += 1
            reached += capacity.value
            joined_nodes.append(node.id)
    fraction = reached / total if total > 0 else None
    return {
        "reachable_capacity_fraction": None if fraction is None else round(fraction, 6),
        "nodes_with_capacity": considered,
        "nodes_joined_in_window": joined_in_window,
        "joined_nodes": joined_nodes,
        "fill_finish_reachable_fraction": round(ff_reached / ff_total, 6) if ff_total > 0 else None,
        "fill_finish_joined_nodes": ff_joined,
        "validator_overrides": overrides,
        "conditions_unmet": sorted(unmet),
    }


def rule_policy(config: BehaviourConfig) -> RuleBasedPolicy:
    return RuleBasedPolicy(config.thresholds)


__all__ = [
    "BehaviourConfig",
    "Concession",
    "NegotiationEnvelope",
    "NegotiationOutcome",
    "RoundRecord",
    "load_behaviour_config",
    "negotiate",
    "reachable_capacity",
    "rule_policy",
]
