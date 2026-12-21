from datetime import datetime, timedelta
import json
from pathlib import Path
import sqlite3
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from open_readiness_fsm.engine import ActionStateMachine  # noqa: E402
from open_readiness_schemas.models import ActionRecord, ActionState  # noqa: E402
from services.evidence_record.ledger import (  # noqa: E402
    EvidenceLedger,
    SimulatedEvidenceError,
    VerificationRefused,
    readiness_metric,
)

STEPS = [ActionState.APPROVED, ActionState.ACCEPTED, ActionState.EXECUTING, ActionState.COMPLETED]


class Clock:
    def __init__(self):
        self.now = datetime(2030, 1, 1)

    def __call__(self):
        self.now += timedelta(minutes=1)
        return self.now


def _action(i: int, domain: str = "CMC") -> ActionRecord:
    return ActionRecord(action_id=f"ACT-{i:05d}", domain=domain, title="t", description="d",
                        assigned_human_owner="synthetic_officer", executing_partner_id="VP-01")


def _drive(ledger: EvidenceLedger, action: ActionRecord, provenance: str, scenario_id, evidence: str) -> None:
    fsm = ActionStateMachine(action, clock=Clock(), verification_guard=ledger.verification_guard,
                             on_transition=ledger.transition_recorder(provenance, scenario_id))
    for state in STEPS:
        fsm.transition_to(state, "synthetic_officer", "advance")
    fsm.transition_to(ActionState.VERIFIED, "synthetic_auditor", "verify", evidence_hash=evidence)


def test_thousand_simulated_verification_attempts_leave_the_metric_unchanged(tmp_path):
    ledger = EvidenceLedger(tmp_path / "evidence.sqlite", allow_operational=True)
    real = _action(0)
    ledger.record_proposal(real, "operational")
    ledger.record_evidence("e" * 64, "operational", "independent verification record")
    _drive(ledger, real, "operational", None, "e" * 64)
    before = ledger.readiness_metric()
    assert before.verified_actions == 1

    refused = 0
    with ledger.transaction():
        for i in range(1, 1001):
            action = _action(i)
            scenario = f"SCN-test-{i:04d}"
            ledger.record_proposal(action, "simulated", scenario)
            evidence = f"{i:064x}"
            ledger.record_evidence(evidence, "simulated", "simulated lot release", scenario)
            with pytest.raises(VerificationRefused, match="provenance is simulated"):
                _drive(ledger, action, "simulated", scenario, evidence)
            assert action.state == ActionState.COMPLETED and action.evidence_hashes == []
            refused += 1

    assert ledger.readiness_metric() == before
    attempts = ledger.rows("refused_verification")
    assert len(attempts) == refused == 1000
    assert all(a.provenance == "simulated" and a.scenario_id for a in attempts)
    assert ledger.verify_chain() == len(ledger.rows())


def test_metric_raises_when_handed_any_non_operational_row():
    ledger = EvidenceLedger()
    action = _action(1)
    ledger.record_proposal(action, "simulated", "SCN-x")
    ActionStateMachine(action, clock=Clock(), on_transition=ledger.transition_recorder("simulated", "SCN-x")) \
        .transition_to(ActionState.APPROVED, "o", "r")
    with pytest.raises(SimulatedEvidenceError, match="simulated"):
        readiness_metric(ledger.rows("transition"))
    assert ledger.readiness_metric().verified_actions == 0  # structural exclusion


def test_operational_evidence_on_a_simulated_action_is_still_refused(tmp_path):
    ledger = EvidenceLedger(allow_operational=True)
    action = _action(2)
    ledger.record_proposal(action, "simulated", "SCN-y")
    ledger.record_evidence("f" * 64, "operational", "real record")
    with pytest.raises(VerificationRefused, match="action provenance is simulated"):
        _drive(ledger, action, "simulated", "SCN-y", "f" * 64)
    unknown = _action(3)
    with pytest.raises(VerificationRefused, match="not in the evidence record"):
        _drive(ledger, unknown, "synthetic", None, "a" * 64)


def test_operational_rows_are_disabled_by_default():
    ledger = EvidenceLedger()
    with pytest.raises(PermissionError):
        ledger.record_evidence("e" * 64, "operational", "x")
    with pytest.raises(ValueError, match="scenario id"):
        ledger.record_evidence("e" * 64, "simulated", "x")


def test_ledger_is_append_only_and_chained(tmp_path):
    path = tmp_path / "evidence.sqlite"
    ledger = EvidenceLedger(path)
    for i in range(5):
        ledger.append("run", "synthetic", {"i": i})
    assert ledger.verify_chain() == 5
    for statement in ("UPDATE records SET body = '{}' WHERE seq = 2", "DELETE FROM records WHERE seq = 2"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            ledger.db.execute(statement)
    with pytest.raises(sqlite3.IntegrityError):
        ledger.db.execute("INSERT INTO records (kind, provenance, recorded_at, body, prev_sha256, row_sha256)"
                          " VALUES ('run','simulated','t','{}','x','y')")  # simulated without a scenario id
    ledger.close()

    # Tampering outside the triggers (dropping them first) is detected by the chain.
    raw = sqlite3.connect(path)
    raw.execute("DROP TRIGGER records_no_update")
    raw.execute("UPDATE records SET body = ? WHERE seq = 3", (json.dumps({"i": 99}),))
    raw.commit()
    raw.close()
    reopened = EvidenceLedger(path)
    with pytest.raises(ValueError, match="broken at row 3"):
        reopened.verify_chain()


def test_refused_transition_has_no_side_effects():
    ledger = EvidenceLedger()
    action = _action(4)
    ledger.record_proposal(action, "simulated", "SCN-z")
    fsm = ActionStateMachine(action, clock=Clock(), verification_guard=ledger.verification_guard)
    for state in STEPS:
        fsm.transition_to(state, "o", "r")
    stamp, log = action.updated_at, list(fsm.audit_log)
    with pytest.raises(VerificationRefused):
        fsm.transition_to(ActionState.VERIFIED, "a", "v", evidence_hash="b" * 64)
    assert action.state == ActionState.COMPLETED and action.updated_at == stamp and fsm.audit_log == log
