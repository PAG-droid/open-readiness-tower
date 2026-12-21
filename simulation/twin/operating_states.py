"""Derive the operating-state transitions a synthetic scenario's timing implies.

Rules (design Part II.5, Part VI sections 1.4 and 6.5), applied in day order:

- ``cold_day0``: no prior warning. On Day 0 the network escalates routine ->
  enhanced -> standby -> activated, each a separate transition whose reason
  says there was no prior warning.
- A warned scenario (``enhanced_assessment_14d`` or ``standby_escalation``):
  routine -> enhanced on the scenario's ``enhanced_assessment_trigger`` day (or
  on the standby day when the scenario has no trigger); enhanced -> standby on
  the policy's ``standby_lead_days``, or on the trigger day if that is later;
  standby -> activated on Day 0.
- activated -> recovery on ``response_end_day`` (argument, else the policy's
  default) when one is given; it must be after Day 0.

Every transition is applied through ``OperatingStateMachine``, so the machine's
rules, not this module, decide what is legal. The authoriser and proposer are
the policy's synthetic ids: each transition is a simulation, not a real human
authorisation.
"""

from __future__ import annotations

from pathlib import Path
import sys
from typing import List, Literal, Optional

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from pydantic import BaseModel, ConfigDict, Field  # noqa: E402

from open_readiness_fsm.operating_state import (  # noqa: E402
    OperatingState,
    OperatingStateMachine,
    OperatingTransition,
    TransitionHook,
)
from open_readiness_schemas.outbreak import OutbreakScenario  # noqa: E402

DEFAULT_POLICY = ROOT / "simulation/fixtures/operating_policy.json"
LEDGER_SUBJECT = "operating_state"

S = OperatingState


class OperatingPolicy(BaseModel):
    """Illustrative operating-state policy. Not a real escalation procedure."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    assumptions_note: str = Field(min_length=1)
    standby_lead_days: int = Field(lt=0, ge=-100)
    default_response_end_day: Optional[float] = Field(default=None, gt=0, allow_inf_nan=False)
    authorised_by: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    proposed_by: Optional[str] = Field(default=None, pattern=r"^[a-zA-Z0-9_-]+$")


def load_policy(path: Path = DEFAULT_POLICY) -> OperatingPolicy:
    return OperatingPolicy.model_validate_json(Path(path).read_text(encoding="utf-8"))


def plan_from_scenario(
    scenario: OutbreakScenario,
    policy: Optional[OperatingPolicy] = None,
    *,
    response_end_day: Optional[float] = None,
    on_transition: Optional[TransitionHook] = None,
) -> List[OperatingTransition]:
    """The transitions the scenario's timing implies, as accepted by the machine."""
    policy = policy or load_policy()
    timing = scenario.timing
    end = response_end_day if response_end_day is not None else policy.default_response_end_day
    if end is not None and not end > timing.declaration_day:
        raise ValueError("response_end_day must be after the Day 0 declaration")

    machine = OperatingStateMachine(on_transition=on_transition)

    def go(state: OperatingState, day: float, reason: str) -> None:
        machine.transition_to(state, day=day, authorised_by=policy.authorised_by, reason=reason,
                              proposed_by=policy.proposed_by)

    day0 = float(timing.declaration_day)
    if timing.signal == "cold_day0":
        if timing.enhanced_assessment_trigger is not None:
            raise ValueError("a cold_day0 scenario cannot carry an enhanced_assessment_trigger")
        go(S.ENHANCED_ASSESSMENT, day0, "Day 0 declared with no prior warning; enhanced assessment opened on Day 0.")
        go(S.STANDBY, day0, "Day 0 declared with no prior warning; standby entered on Day 0.")
        go(S.ACTIVATED_RESPONSE, day0, "Day 0 declared with no prior warning; response activated.")
    else:
        trigger = timing.enhanced_assessment_trigger
        standby_day = float(policy.standby_lead_days if trigger is None else max(trigger, policy.standby_lead_days))
        enhanced_day = standby_day if trigger is None else float(trigger)
        go(S.ENHANCED_ASSESSMENT, enhanced_day,
           f"Threat signal ({timing.signal}) on day {enhanced_day:g}; enhanced assessment opened.")
        go(S.STANDBY, standby_day,
           f"Threat judged credible and imminent on day {standby_day:g} (policy standby lead "
           f"{policy.standby_lead_days} days).")
        go(S.ACTIVATED_RESPONSE, day0, "Day 0 declared after prior warning; response activated.")
    if end is not None:
        go(S.RECOVERY, float(end), f"Response concluded on day {float(end):g}.")
    return machine.audit_log


def ledger_recorder(ledger, scenario_id: str) -> TransitionHook:
    """An ``on_transition`` hook appending each transition to an ``EvidenceLedger``.

    Rows are kind ``transition`` with provenance ``simulated``, the scenario id,
    subject ``operating_state`` and ``"machine": "operating_state"`` in the body,
    so they never move the live readiness metric.
    """
    def record(entry: OperatingTransition) -> None:
        body = dict(entry.model_dump(mode="json"), machine="operating_state")
        ledger.append("transition", "simulated", body, scenario_id=scenario_id, subject=LEDGER_SUBJECT)
    return record


__all__ = ["DEFAULT_POLICY", "OperatingPolicy", "ledger_recorder", "load_policy", "plan_from_scenario"]
