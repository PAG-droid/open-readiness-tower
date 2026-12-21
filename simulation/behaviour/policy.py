"""Behaviour policies: how a synthetic partner answers an ask (design Part VI section 5.3).

A policy implements ``BehaviourPolicy.respond(partner, draw, rung_before, ask)``
and returns a ``Response``. This module provides one deterministic, rule-based
policy. A later policy (build increment 11) may sit behind the same interface;
whatever any policy returns passes through ``simulation.behaviour.validator``,
which enforces the must-honour rules outside the policy.

Rules of ``RuleBasedPolicy`` (thresholds from ``simulation/fixtures/behaviour_policy.json``):

1. An ask that requires a bilateral IP agreement is declined; the condition is
   ``drop_bilateral_ip_requirement``.
2. Under disruption, a ``drops_out`` partner declines
   (``unavailable_under_disruption``); a ``degrades`` partner does not climb and
   its openness drops by ``degraded_penalty``; a ``steady`` partner is unaffected.
3. Openness is the mean of the partner's sampled ``willingness_to_federate`` and
   ``trust_in_host``, plus ``federation_terms_bonus`` when the ask offers
   data-stays-on-site terms, minus ``unfunded_cost_penalty[running_cost_sensitivity]``
   when the running cost is not funded.
4. If the request needs a higher rung than the partner is on, it climbs one rung
   only when the ask offers a concrete return, funds the running cost, the
   partner is not degraded by disruption, and openness reaches
   ``climb_openness[negotiation_style]`` (computed as if the running cost were
   funded). Each unmet requirement becomes a condition.
5. The partner then shares the most its rung allows, up to what the request
   needs, if openness reaches ``share_openness[negotiation_style]``; otherwise it
   declines. A rung-1 partner shares nothing.
6. Whenever openness falls short of a threshold, the partner names the smallest
   set of host concessions that would close the gap (funding tried before
   federation terms), so it states everything it needs in one answer. If no
   concession closes the gap the condition is ``needs_more_trust``, which the
   host cannot concede.

The policy never proposes ``share_raw``. Everything here is synthetic: the
thresholds are uncalibrated planning assumptions and a decision is not a real
partner's decision.
"""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Dict, List, Optional, Protocol, runtime_checkable

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import BaseModel, ConfigDict, Field, model_validator  # noqa: E402

from open_readiness_schemas.partners import (  # noqa: E402
    CostSensitivity,
    NegotiationStyle,
    PartnerParameterDraw,
    VirtualPartner,
)
from simulation.behaviour.ladder import REQUIRED_RUNG, Ask, Response, best_allowed, target_decision  # noqa: E402

STYLES = ("eager", "pragmatic", "cautious", "reluctant")
SENSITIVITIES = ("low", "medium", "high")


class PolicyThresholds(BaseModel):
    """Illustrative thresholds of the rule-based policy. Uncalibrated."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    climb_openness: Dict[NegotiationStyle, float]
    share_openness: Dict[NegotiationStyle, float]
    federation_terms_bonus: float = Field(ge=0, le=1)
    unfunded_cost_penalty: Dict[CostSensitivity, float]
    degraded_penalty: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _complete(self) -> "PolicyThresholds":
        for name, keys in (("climb_openness", STYLES), ("share_openness", STYLES),
                           ("unfunded_cost_penalty", SENSITIVITIES)):
            table = getattr(self, name)
            if set(table) != set(keys):
                raise ValueError(f"{name} must cover exactly {list(keys)}")
            if any(not 0 <= v <= 1 for v in table.values()):
                raise ValueError(f"{name} values must lie in [0, 1]")
        return self


@runtime_checkable
class BehaviourPolicy(Protocol):
    """Anything that answers an ask. Its output is always validated by the harness."""

    def respond(self, partner: VirtualPartner, draw: PartnerParameterDraw, rung_before: int, ask: Ask) -> Response:
        ...


class RuleBasedPolicy:
    """Deterministic policy: the same partner, draw, rung and ask give the same response."""

    def __init__(self, thresholds: PolicyThresholds) -> None:
        self.thresholds = thresholds

    def openness(self, partner: VirtualPartner, draw: PartnerParameterDraw, ask: Ask, *,
                 federation_terms: Optional[bool] = None, funds_running_cost: Optional[bool] = None) -> float:
        """Openness under the ask, or under the ask with the given concessions substituted."""
        t, b = self.thresholds, partner.behaviour
        federation = ask.federation_terms if federation_terms is None else federation_terms
        funded = ask.funds_running_cost if funds_running_cost is None else funds_running_cost
        value = (draw.willingness_to_federate + draw.trust_in_host) / 2
        if federation:
            value += t.federation_terms_bonus
        if not funded:
            value -= t.unfunded_cost_penalty[b.running_cost_sensitivity]
        if ask.under_disruption and b.responsiveness_under_disruption == "degrades":
            value -= t.degraded_penalty
        return value

    def _to_reach(self, partner: VirtualPartner, draw: PartnerParameterDraw, ask: Ask, threshold: float,
                  *, funding_required: bool) -> List[str]:
        """The smallest set of host concessions that lifts openness to ``threshold``, as conditions.

        Funding is tried before federation terms. If no concession closes the gap,
        the only condition is ``needs_more_trust`` (which the host cannot concede).
        """
        options = [(False, False), (True, False), (False, True), (True, True)]  # (fund, federate) added
        for add_fund, add_fed in options:
            if funding_required and not (ask.funds_running_cost or add_fund):
                continue
            if (add_fund and ask.funds_running_cost) or (add_fed and ask.federation_terms):
                continue
            if self.openness(partner, draw, ask, federation_terms=ask.federation_terms or add_fed,
                             funds_running_cost=ask.funds_running_cost or add_fund) >= threshold:
                return ((["needs_running_cost_funded"] if add_fund else [])
                        + (["needs_federation_terms"] if add_fed else []))
        return ["needs_more_trust"]

    def respond(self, partner: VirtualPartner, draw: PartnerParameterDraw, rung_before: int, ask: Ask) -> Response:
        t, b = self.thresholds, partner.behaviour
        if ask.requires_bilateral_ip:
            return Response(decision="decline", rung_after=rung_before, conditions=("drop_bilateral_ip_requirement",),
                            rationale="declines any ask that needs a bilateral IP agreement")
        if ask.under_disruption and b.responsiveness_under_disruption == "drops_out":
            return Response(decision="decline", rung_after=rung_before, conditions=("unavailable_under_disruption",),
                            rationale="drops out while disrupted")
        degraded = ask.under_disruption and b.responsiveness_under_disruption == "degrades"
        openness = self.openness(partner, draw, ask)
        conditions: List[str] = []

        def need(*codes: str) -> None:
            conditions.extend(c for c in codes if c not in conditions)

        rung = rung_before
        if rung < REQUIRED_RUNG[ask.request]:
            if not ask.offers_return:
                need("needs_concrete_return")
            need(*self._to_reach(partner, draw, ask, t.climb_openness[b.negotiation_style], funding_required=True))
            if degraded:
                need("unavailable_under_disruption")
            if not conditions:
                rung += 1
        if openness >= t.share_openness[b.negotiation_style]:
            decision = best_allowed(rung, target_decision(ask.request))
        else:
            decision = "decline"
            need(*self._to_reach(partner, draw, ask, t.share_openness[b.negotiation_style], funding_required=False))
        moved = "climbs one rung" if rung > rung_before else "stays on its rung"
        return Response(decision=decision, rung_after=rung, conditions=tuple(conditions),
                        rationale=f"{b.negotiation_style} partner {moved} (rung {rung}); openness {openness:.2f}")

__all__ = ["BehaviourPolicy", "PolicyThresholds", "RuleBasedPolicy"]
