"""The five operating states of the network, as a second deterministic state machine.

Design Part II.5: the network runs in one of five operating states, and the
state sets the tempo of everything else (data cadence, agent tempo, attention
thresholds, standing authorities). The permitted transitions are::

    ROUTINE_READINESS  -> ENHANCED_ASSESSMENT   threat signal or scheduled review
    ENHANCED_ASSESSMENT -> ROUTINE_READINESS    stand-down
    ENHANCED_ASSESSMENT -> STANDBY              credible, imminent threat
    STANDBY            -> ROUTINE_READINESS     false alarm or stand-down
    STANDBY            -> ACTIVATED_RESPONSE    Day 0 declared
    ACTIVATED_RESPONSE -> RECOVERY              response concludes
    RECOVERY           -> ROUTINE_READINESS     back to baseline

Nothing else is allowed; in particular there is no jump from routine readiness
straight to an activated response. A cold start escalates through every
intermediate state, each transition recorded separately.

Every transition names the human who authorised it and a reason. An agent may
be recorded as having proposed it (``proposed_by``); it never authorises. Time
is the simulated day relative to the Day 0 declaration (negative before it), as
a float, and may not go backwards within one machine. A rejected transition
changes neither the state nor the audit log, and does not call the hook.

In this repository every transition is driven by synthetic scenarios: the
authoriser ids are synthetic, and a recorded transition is a simulation, not a
real human authorisation.
"""

from __future__ import annotations

from enum import Enum
import math
from typing import Callable, Dict, List, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field, field_validator


class OperatingState(str, Enum):
    ROUTINE_READINESS = "ROUTINE_READINESS"
    ENHANCED_ASSESSMENT = "ENHANCED_ASSESSMENT"
    STANDBY = "STANDBY"
    ACTIVATED_RESPONSE = "ACTIVATED_RESPONSE"
    RECOVERY = "RECOVERY"


VALID_TRANSITIONS: Dict[OperatingState, Tuple[OperatingState, ...]] = {
    OperatingState.ROUTINE_READINESS: (OperatingState.ENHANCED_ASSESSMENT,),
    OperatingState.ENHANCED_ASSESSMENT: (OperatingState.ROUTINE_READINESS, OperatingState.STANDBY),
    OperatingState.STANDBY: (OperatingState.ROUTINE_READINESS, OperatingState.ACTIVATED_RESPONSE),
    OperatingState.ACTIVATED_RESPONSE: (OperatingState.RECOVERY,),
    OperatingState.RECOVERY: (OperatingState.ROUTINE_READINESS,),
}

TRIGGERS: Dict[Tuple[OperatingState, OperatingState], str] = {
    (OperatingState.ROUTINE_READINESS, OperatingState.ENHANCED_ASSESSMENT): "threat signal or scheduled review",
    (OperatingState.ENHANCED_ASSESSMENT, OperatingState.ROUTINE_READINESS): "stand-down",
    (OperatingState.ENHANCED_ASSESSMENT, OperatingState.STANDBY): "credible, imminent threat",
    (OperatingState.STANDBY, OperatingState.ROUTINE_READINESS): "false alarm or stand-down",
    (OperatingState.STANDBY, OperatingState.ACTIVATED_RESPONSE): "Day 0 declared",
    (OperatingState.ACTIVATED_RESPONSE, OperatingState.RECOVERY): "response concludes",
    (OperatingState.RECOVERY, OperatingState.ROUTINE_READINESS): "back to baseline",
}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class OperatingTransition(_Strict):
    """One accepted change of operating state, as kept in the audit log."""

    day: float = Field(allow_inf_nan=False)
    from_state: OperatingState
    to_state: OperatingState
    trigger: str = Field(min_length=1)
    authorised_by: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    proposed_by: Optional[str] = None

    @field_validator("authorised_by", "reason")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class StateParameters(_Strict):
    """How the network behaves in one operating state. Short labels only."""

    data_cadence: str = Field(min_length=1)
    agent_tempo: str = Field(min_length=1)
    attention_threshold: str = Field(min_length=1)
    standing_authorities: str = Field(min_length=1)
    dominant_service: str = Field(min_length=1)
    human_role: str = Field(min_length=1)


# Conceptual settings per state, following the design's Part II.5 table. The
# design marks exact values as a configuration decision for CEPI; these are
# labels, not calibrated settings, and nothing in the prototype reads them to
# change a calculation yet.
ILLUSTRATIVE_STATE_PARAMETERS: Dict[OperatingState, StateParameters] = {
    OperatingState.ROUTINE_READINESS: StateParameters(
        data_cadence="normal (e.g. weekly or monthly attestation)",
        agent_tempo="low; compile and watch for drift",
        attention_threshold="standard",
        standing_authorities="baseline",
        dominant_service="evidence",
        human_role="monitor; decide what to fund or fix"),
    OperatingState.ENHANCED_ASSESSMENT: StateParameters(
        data_cadence="increased for the relevant threat and sites",
        agent_tempo="focused scenario work",
        attention_threshold="tightened for the threat",
        standing_authorities="baseline",
        dominant_service="evidence and planning",
        human_role="decide what to assess harder"),
    OperatingState.STANDBY: StateParameters(
        data_cadence="high; relevant nodes on frequent attestation",
        agent_tempo="pre-positioning analysis",
        attention_threshold="tight",
        standing_authorities="selected delegations pre-armed",
        dominant_service="planning and activation (preparation)",
        human_role="decide what to pre-position"),
    OperatingState.ACTIVATED_RESPONSE: StateParameters(
        data_cadence="continuous",
        agent_tempo="maximum; lifecycle runs hot",
        attention_threshold="lowest (most surfaced)",
        standing_authorities="pre-armed authorities in force",
        dominant_service="activation",
        human_role="commit, approve, sign at tempo"),
    OperatingState.RECOVERY: StateParameters(
        data_cadence="return to normal, with re-baselining",
        agent_tempo="reflective; after-action",
        attention_threshold="standard, applied to re-verification",
        standing_authorities="reverting to baseline",
        dominant_service="assurance",
        human_role="decide what to correct; accept re-verification"),
}

TransitionHook = Callable[[OperatingTransition], None]


class InvalidOperatingTransitionError(Exception):
    """A requested operating-state change is not permitted."""


class OperatingStateMachine:
    """Deterministic machine over the five operating states, with an audit log."""

    def __init__(
        self,
        initial: OperatingState = OperatingState.ROUTINE_READINESS,
        on_transition: Optional[TransitionHook] = None,
        parameters: Optional[Dict[OperatingState, StateParameters]] = None,
    ):
        """``on_transition(entry)`` runs after each accepted transition, e.g. to
        append it to the evidence record. ``parameters`` defaults to the
        illustrative table and must cover all five states."""
        self._state = OperatingState(initial)
        self._on_transition = on_transition
        self._parameters = dict(parameters or ILLUSTRATIVE_STATE_PARAMETERS)
        missing = set(OperatingState) - set(self._parameters)
        if missing:
            raise ValueError(f"parameters missing for {sorted(s.value for s in missing)}")
        self._log: List[OperatingTransition] = []

    @property
    def current_state(self) -> OperatingState:
        return self._state

    @property
    def audit_log(self) -> List[OperatingTransition]:
        """A copy of the accepted transitions, oldest first."""
        return list(self._log)

    @property
    def parameters(self) -> StateParameters:
        """The parameter row for the current state."""
        return self._parameters[self._state]

    def permitted_next(self) -> Tuple[OperatingState, ...]:
        return VALID_TRANSITIONS[self._state]

    def transition_to(
        self,
        new_state: OperatingState,
        *,
        day: float,
        authorised_by: str,
        reason: str,
        proposed_by: Optional[str] = None,
    ) -> OperatingTransition:
        new_state = OperatingState(new_state)
        allowed = self.permitted_next()
        if new_state not in allowed:
            raise InvalidOperatingTransitionError(
                f"Illegal transition from {self._state.value} to {new_state.value}. "
                f"Permitted next states: {[s.value for s in allowed]}"
            )
        if not (authorised_by or "").strip():
            raise ValueError("An operating-state transition needs a named human in authorised_by.")
        if not (reason or "").strip():
            raise ValueError("An operating-state transition needs a reason.")
        day = float(day)
        if not math.isfinite(day):
            raise ValueError("day must be a finite number")
        if self._log and day < self._log[-1].day:
            raise InvalidOperatingTransitionError(
                f"Transition day {day} is earlier than the previous transition on day {self._log[-1].day}."
            )

        entry = OperatingTransition(
            day=day,
            from_state=self._state,
            to_state=new_state,
            trigger=TRIGGERS[(self._state, new_state)],
            authorised_by=authorised_by,
            reason=reason,
            proposed_by=proposed_by,
        )
        self._state = new_state
        self._log.append(entry)
        if self._on_transition is not None:
            self._on_transition(entry)
        return entry


__all__ = [
    "ILLUSTRATIVE_STATE_PARAMETERS",
    "InvalidOperatingTransitionError",
    "OperatingState",
    "OperatingStateMachine",
    "OperatingTransition",
    "StateParameters",
    "TRIGGERS",
    "VALID_TRANSITIONS",
]
