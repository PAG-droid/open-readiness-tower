from datetime import datetime
from typing import Callable, Dict, List, Optional
from open_readiness_schemas.models import ActionRecord, ActionState
from open_readiness_schemas.timestamps import as_utc, naive_utc_now


Clock = Callable[[], datetime]
VerificationGuard = Callable[[ActionRecord, str], None]
TransitionHook = Callable[[ActionRecord, Dict[str, str]], None]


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

    def __init__(
        self,
        record: ActionRecord,
        clock: Optional[Clock] = None,
        verification_guard: Optional[VerificationGuard] = None,
        on_transition: Optional[TransitionHook] = None,
    ):
        """``clock`` supplies transition timestamps; a simulation passes its own.

        Omitted, the wall clock is used. Timestamps within one machine may not go
        backwards; naive values are compared as UTC.

        ``verification_guard(record, evidence_hash)`` runs before a transition to
        VERIFIED and may raise to refuse it; a refused transition has no side
        effects. ``on_transition(record, audit_entry)`` runs after each accepted
        transition, e.g. to append it to the evidence record.
        """
        self.record = record
        self.audit_log: List[Dict[str, str]] = []
        self._clock: Clock = clock or naive_utc_now
        self._guard = verification_guard
        self._on_transition = on_transition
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

        if new_state == ActionState.VERIFIED and self._guard is not None:
            self._guard(self.record, evidence_hash)

        if new_state == ActionState.VERIFIED:
            self.record.evidence_hashes.append(evidence_hash)

        previous_state = self.record.state
        self.record.state = new_state
        self.record.updated_at = now
        self._last_transition_at = now

        entry = {
            "timestamp": self.record.updated_at.isoformat(),
            "from_state": previous_state.value,
            "to_state": new_state.value,
            "actor": actor_id,
            "reason": reason,
            "evidence_hash": evidence_hash or ""
        }
        self.audit_log.append(entry)
        if self._on_transition is not None:
            self._on_transition(self.record, dict(entry))

        return self.record
