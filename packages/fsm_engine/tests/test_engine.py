from copy import deepcopy
import unittest
from datetime import UTC, datetime, timedelta
from open_readiness_schemas.models import ActionRecord, ActionState
from open_readiness_fsm.engine import ActionStateMachine, InvalidStateTransitionError


class TestActionStateMachine(unittest.TestCase):
    def test_valid_lifecycle(self):
        record = ActionRecord(
            action_id="act_001",
            domain="MANUFACTURING",
            title="Reserve Fill-Finish Slot",
            description="Reserve 2000L fill-finish line at Site B",
            assigned_human_owner="owner@ops.org",
            executing_partner_id="cmo_site_b"
        )
        fsm = ActionStateMachine(record)
        self.assertEqual(fsm.current_state, ActionState.PROPOSED)

        fsm.transition_to(ActionState.APPROVED, actor_id="lead@ops.org", reason="Funding secured")
        self.assertEqual(fsm.current_state, ActionState.APPROVED)

        fsm.transition_to(ActionState.ACCEPTED, actor_id="cmo_site_b", reason="Slot reserved in MES")
        self.assertEqual(fsm.current_state, ActionState.ACCEPTED)

        fsm.transition_to(ActionState.EXECUTING, actor_id="cmo_site_b", reason="Batch run initiated")
        self.assertEqual(fsm.current_state, ActionState.EXECUTING)

        fsm.transition_to(ActionState.COMPLETED, actor_id="cmo_site_b", reason="Fill finish complete")
        self.assertEqual(fsm.current_state, ActionState.COMPLETED)

        fsm.transition_to(
            ActionState.VERIFIED,
            actor_id="auditor_agent_09",
            reason="QA batch release signed",
            evidence_hash="sha256_mock_hash_abc123"
        )
        self.assertEqual(fsm.current_state, ActionState.VERIFIED)
        self.assertEqual(len(fsm.audit_log), 5)

    def test_illegal_transition_jump(self):
        record = ActionRecord(
            action_id="act_002",
            domain="CLINICAL",
            title="Deploy Phase 1 Trial",
            description="Protocol activation",
            assigned_human_owner="owner@ops.org",
            executing_partner_id="site_12"
        )
        fsm = ActionStateMachine(record)
        with self.assertRaises(InvalidStateTransitionError):
            fsm.transition_to(ActionState.VERIFIED, actor_id="auditor", reason="skip", evidence_hash="hash")

    def test_verified_requires_evidence(self):
        record = ActionRecord(
            action_id="act_003",
            domain="REGULATORY",
            state=ActionState.COMPLETED,
            title="File Rolling Submission",
            description="FDA pre-IND",
            assigned_human_owner="owner@ops.org",
            executing_partner_id="reg_office"
        )
        fsm = ActionStateMachine(record)
        with self.assertRaises(ValueError):
            fsm.transition_to(ActionState.VERIFIED, actor_id="agent", reason="No hash provided")


def _record(**overrides):
    fields = dict(
        action_id="act_sim", domain="MANUFACTURING", title="Reserve synthetic slot",
        description="Simulated reservation", assigned_human_owner="owner@ops.org",
        executing_partner_id="virtual_site_1",
    )
    fields.update(overrides)
    return ActionRecord(**fields)


class SimulatedClock:
    def __init__(self, start):
        self.now = start

    def __call__(self):
        return self.now


class TestInjectedClock(unittest.TestCase):
    def test_transitions_stamp_the_injected_time(self):
        clock = SimulatedClock(datetime(2031, 3, 1, tzinfo=UTC))
        fsm = ActionStateMachine(_record(), clock=clock)
        fsm.transition_to(ActionState.APPROVED, actor_id="lead@ops.org", reason="Simulated day 0")
        clock.now += timedelta(days=12)
        fsm.transition_to(ActionState.ACCEPTED, actor_id="virtual_site_1", reason="Simulated day 12")

        self.assertEqual(fsm.record.updated_at, datetime(2031, 3, 13, tzinfo=UTC))
        self.assertEqual(
            [entry["timestamp"] for entry in fsm.audit_log],
            ["2031-03-01T00:00:00+00:00", "2031-03-13T00:00:00+00:00"],
        )

    def test_equal_timestamps_are_allowed(self):
        clock = SimulatedClock(datetime(2031, 3, 1))
        fsm = ActionStateMachine(_record(), clock=clock)
        fsm.transition_to(ActionState.APPROVED, actor_id="lead", reason="same tick")
        fsm.transition_to(ActionState.ACCEPTED, actor_id="site", reason="same tick")
        self.assertEqual(fsm.current_state, ActionState.ACCEPTED)

    def test_time_going_backwards_is_rejected_without_side_effects(self):
        clock = SimulatedClock(datetime(2031, 3, 10, tzinfo=UTC))
        fsm = ActionStateMachine(_record(), clock=clock)
        fsm.transition_to(ActionState.APPROVED, actor_id="lead", reason="day 10")
        before = (fsm.record.model_copy(deep=True), list(fsm.audit_log))
        clock.now = datetime(2031, 3, 9, 23, 0)  # naive, compared as UTC: one hour earlier
        with self.assertRaises(InvalidStateTransitionError):
            fsm.transition_to(ActionState.ACCEPTED, actor_id="site", reason="stale clock")
        self.assertEqual((fsm.record, fsm.audit_log), before)

    def test_rejected_verification_does_not_append_evidence(self):
        clock = SimulatedClock(datetime(2031, 1, 2))
        fsm = ActionStateMachine(_record(state=ActionState.EXECUTING), clock=clock)
        fsm.transition_to(ActionState.COMPLETED, actor_id="site", reason="done")
        clock.now = datetime(2031, 1, 1)
        with self.assertRaises(InvalidStateTransitionError):
            fsm.transition_to(ActionState.VERIFIED, actor_id="auditor", reason="late", evidence_hash="h")
        self.assertEqual(fsm.record.evidence_hashes, [])
        self.assertEqual(fsm.current_state, ActionState.COMPLETED)

    def test_default_clock_keeps_naive_utc_timestamps(self):
        fsm = ActionStateMachine(_record())
        fsm.transition_to(ActionState.APPROVED, actor_id="lead", reason="wall clock")
        self.assertIsNone(fsm.record.updated_at.tzinfo)
        self.assertNotIn("+", fsm.audit_log[0]["timestamp"])


class TestRejectedTransitionInvariants(unittest.TestCase):
    def _snapshot(self, fsm: ActionStateMachine):
        return (
            fsm.current_state,
            fsm.record.state,
            fsm.record.updated_at,
            deepcopy(fsm.record.evidence_hashes),
            deepcopy(fsm.audit_log),
        )

    def _assert_rejected_unchanged(self, fsm: ActionStateMachine, exc_type, *args, **kwargs):
        before = self._snapshot(fsm)
        with self.assertRaises(exc_type):
            fsm.transition_to(*args, **kwargs)
        self.assertEqual(self._snapshot(fsm), before)

    def test_illegal_forward_jump_leaves_state_and_audit_unchanged(self):
        clock = SimulatedClock(datetime(2031, 4, 1, tzinfo=UTC))
        fsm = ActionStateMachine(_record(), clock=clock)
        clock.now += timedelta(hours=2)
        self._assert_rejected_unchanged(
            fsm, InvalidStateTransitionError, ActionState.EXECUTING, actor_id="site", reason="jump"
        )
        self._assert_rejected_unchanged(
            fsm, InvalidStateTransitionError, ActionState.VERIFIED,
            actor_id="auditor", reason="skip all", evidence_hash="sha256_mock",
        )

    def test_backward_transition_leaves_state_and_audit_unchanged(self):
        clock = SimulatedClock(datetime(2031, 4, 1, tzinfo=UTC))
        fsm = ActionStateMachine(_record(), clock=clock)
        fsm.transition_to(ActionState.APPROVED, actor_id="lead", reason="ok")
        clock.now += timedelta(hours=1)
        fsm.transition_to(ActionState.ACCEPTED, actor_id="site", reason="ok")
        clock.now += timedelta(hours=1)
        self._assert_rejected_unchanged(
            fsm, InvalidStateTransitionError, ActionState.APPROVED, actor_id="lead", reason="rewind"
        )
        self._assert_rejected_unchanged(
            fsm, InvalidStateTransitionError, ActionState.PROPOSED, actor_id="lead", reason="reset"
        )

    def test_transition_out_of_verified_leaves_state_and_audit_unchanged(self):
        clock = SimulatedClock(datetime(2031, 4, 1, tzinfo=UTC))
        fsm = ActionStateMachine(_record(), clock=clock)
        for state in (ActionState.APPROVED, ActionState.ACCEPTED, ActionState.EXECUTING, ActionState.COMPLETED):
            clock.now += timedelta(hours=1)
            fsm.transition_to(state, actor_id="actor", reason="advance")
        clock.now += timedelta(hours=1)
        fsm.transition_to(ActionState.VERIFIED, actor_id="auditor", reason="verified", evidence_hash="sha256_proof")
        clock.now += timedelta(hours=1)
        self._assert_rejected_unchanged(
            fsm, InvalidStateTransitionError, ActionState.COMPLETED, actor_id="auditor", reason="reopen"
        )
        self._assert_rejected_unchanged(
            fsm, InvalidStateTransitionError, ActionState.EXECUTING, actor_id="site", reason="rerun"
        )

    def test_completed_to_verified_without_evidence_leaves_state_and_audit_unchanged(self):
        clock = SimulatedClock(datetime(2031, 4, 1, tzinfo=UTC))
        fsm = ActionStateMachine(_record(state=ActionState.EXECUTING), clock=clock)
        fsm.transition_to(ActionState.COMPLETED, actor_id="site", reason="done")
        clock.now += timedelta(hours=1)
        self._assert_rejected_unchanged(
            fsm, ValueError, ActionState.VERIFIED, actor_id="auditor", reason="missing evidence"
        )
        self._assert_rejected_unchanged(
            fsm, ValueError, ActionState.VERIFIED, actor_id="auditor", reason="empty evidence", evidence_hash=""
        )


if __name__ == "__main__":
    unittest.main()
