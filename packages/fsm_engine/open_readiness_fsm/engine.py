from datetime import datetime
from typing import Callable, Dict, List, Optional
from open_readiness_schemas.models import ActionRecord, ActionState
from open_readiness_schemas.timestamps import as_utc, naive_utc_now


Clock = Callable[[], datetime]


class InvalidStateTransitionError(Exception):
    pass


class ActionStateMachine:
    """
    Enforces the deterministic 6-Stage Action Lifecycle:
    PROPOSED -> APPROVED -> ACCEPTED -> EXECUTING -> COMPLETED -> VERIFIED
    """

    VALID_TRANSITIONS: Dict[ActionState, List[ActionState]] = {
        ActionState.PROPOSED: [ActionState.APPROVED],
        ActionState.APPROVED: [ActionState.ACCEPTED],
        ActionState.ACCEPTED: [ActionState.EXECUTING],
        ActionState.EXECUTING: [ActionState.COMPLETED],
        ActionState.COMPLETED: [ActionState.VERIFIED],
        ActionState.VERIFIED: [],  # Terminal state
    }

    def __init__(self, record: ActionRecord, clock: Optional[Clock] = None):
        """``clock`` supplies transition timestamps; a simulation passes its own.

        Omitted, the wall clock is used. Timestamps within one machine may not go
        backwards; naive values are compared as UTC.
        """
        self.record = record
        self.audit_log: List[Dict[str, str]] = []
        self._clock: Clock = clock or naive_utc_now
        self._last_transition_at: Optional[datetime] = None

    @property
    def current_state(self) -> ActionState:
        return self.record.state

    def transition_to(
        self,
        new_state: ActionState,
        actor_id: str,
        reason: str,
        evidence_hash: Optional[str] = None
    ) -> ActionRecord:
        allowed = self.VALID_TRANSITIONS.get(self.record.state, [])
        if new_state not in allowed:
            raise InvalidStateTransitionError(
                f"Illegal transition from {self.record.state} to {new_state}. "
                f"Permitted next states: {allowed}"
            )

        # Verification requires independent cryptographic evidence hash
        if new_state == ActionState.VERIFIED:
            if not evidence_hash:
                raise ValueError("Transition to VERIFIED requires a cryptographic evidence hash.")

        now = self._clock()
        if self._last_transition_at is not None and as_utc(now) < as_utc(self._last_transition_at):
            raise InvalidStateTransitionError(
                f"Transition time {now.isoformat()} is earlier than the previous "
                f"transition at {self._last_transition_at.isoformat()}."
            )

        if new_state == ActionState.VERIFIED:
            self.record.evidence_hashes.append(evidence_hash)

        previous_state = self.record.state
        self.record.state = new_state
        self.record.updated_at = now
        self._last_transition_at = now

        self.audit_log.append({
            "timestamp": self.record.updated_at.isoformat(),
            "from_state": previous_state.value,
            "to_state": new_state.value,
            "actor": actor_id,
            "reason": reason,
            "evidence_hash": evidence_hash or ""
        })

        return self.record
