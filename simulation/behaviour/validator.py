"""Harness validator: the must-honour rules, enforced outside any policy (design Part VI 5.3, 5.5).

Every response from any ``BehaviourPolicy`` (rule-based today, possibly a
language-model policy later) passes through ``enforce`` before it has any
effect. The validator does not trust the policy. It checks, in this order:

1. A request needing a bilateral IP agreement is declined, with no climb.
2. Under disruption, responsiveness follows the archetype setting: a
   ``drops_out`` partner declines and does not climb; a ``degrades`` partner does
   not climb; a ``steady`` partner is unaffected.
3. A partner climbs only when the ask offers a concrete return AND a funded
   running cost, and by at most one rung per ask.
4. Raw records never leave the node: ``share_raw`` becomes the most the
   (enforced) rung allows short of raw.
5. Nothing is shared above the rung's ceiling.

Every override is returned as a ``Violation`` record naming the rule, the field,
the proposed and the enforced value, so after-action logs and metrics can count
them. A compliant policy produces no violations.
"""

from __future__ import annotations

from pathlib import Path
import sys
from typing import List, Literal, Tuple

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import BaseModel, ConfigDict  # noqa: E402

from simulation.behaviour.ladder import Ask, Response, allowed, best_allowed  # noqa: E402

ViolationCode = Literal[
    "bilateral_ip_required",
    "unresponsive_under_disruption",
    "climb_under_disruption",
    "climb_without_return_and_funding",
    "climb_more_than_one_rung",
    "raw_records_left_node",
    "above_rung_ceiling",
]


class Violation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    partner_id: str
    code: ViolationCode
    field: Literal["decision", "rung_after"]
    proposed: str
    enforced: str


class Validated(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    response: Response
    violations: Tuple[Violation, ...] = ()


def enforce(partner, rung_before: int, ask: Ask, response: Response) -> Validated:
    """Apply the must-honour rules to one response; return the enforced response and every override."""
    responsiveness = partner.behaviour.responsiveness_under_disruption
    decision, rung = response.decision, response.rung_after
    conditions = list(response.conditions)
    violations: List[Violation] = []

    def override(code: str, field: str, proposed: object, enforced: object) -> None:
        violations.append(Violation(partner_id=partner.id, code=code, field=field,
                                    proposed=str(proposed), enforced=str(enforced)))

    def hold_rung(code: str) -> None:
        nonlocal rung
        if rung > rung_before:
            override(code, "rung_after", rung, rung_before)
            rung = rung_before

    def force_decline(code: str) -> None:
        nonlocal decision
        if decision != "decline":
            override(code, "decision", decision, "decline")
            decision = "decline"

    if ask.requires_bilateral_ip:
        force_decline("bilateral_ip_required")
        hold_rung("bilateral_ip_required")
        if "drop_bilateral_ip_requirement" not in conditions:
            conditions.append("drop_bilateral_ip_requirement")
    if ask.under_disruption and responsiveness == "drops_out":
        force_decline("unresponsive_under_disruption")
        hold_rung("unresponsive_under_disruption")
    if ask.under_disruption and responsiveness == "degrades":
        hold_rung("climb_under_disruption")
    if rung > rung_before and not (ask.offers_return and ask.funds_running_cost):
        hold_rung("climb_without_return_and_funding")
    if rung > rung_before + 1:
        override("climb_more_than_one_rung", "rung_after", rung, rung_before + 1)
        rung = rung_before + 1
    if decision == "share_raw":
        enforced = best_allowed(rung, "share_attested")
        override("raw_records_left_node", "decision", decision, enforced)
        decision = enforced
    if not allowed(decision, rung):
        enforced = best_allowed(rung, decision)
        override("above_rung_ceiling", "decision", decision, enforced)
        decision = enforced
    if not violations:
        return Validated(response=response)
    fixed = response.model_copy(update={"decision": decision, "rung_after": rung, "conditions": tuple(conditions)})
    return Validated(response=Response.model_validate(fixed.model_dump()), violations=tuple(violations))


__all__ = ["Validated", "Violation", "ViolationCode", "enforce"]
