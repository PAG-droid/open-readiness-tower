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
from services.connector_contract.signatures import evidence_statement  # noqa: E402
from services.evidence_record.ledger import (  # noqa: E402
    EvidenceLedger,
    SimulatedEvidenceError,
    VerificationRefused,
    readiness_metric,
)
from simulation.twin.signing_keys import SyntheticKeyring, key_id, synthetic_registry  # noqa: E402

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


# SYNTHETIC keys for tests only: derived from a public seed, never real.
OBSERVED = datetime(2029, 12, 1)
VALID_UNTIL = datetime(2030, 3, 1)


def _registry():
    return synthetic_registry(7, ["VP-01", "VP-02"])


def _attestation(digest: str, site: str = "VP-01", seed: int = 7, observed=OBSERVED, valid_until=VALID_UNTIL):
    statement = evidence_statement(site, digest, observed, valid_until)
    signature = SyntheticKeyring(seed, site).sign(statement, observed)
    return {"statement": statement, "signature": json.loads(signature.model_dump_json())}


def _drive(ledger: EvidenceLedger, action: ActionRecord, provenance: str, scenario_id, evidence: str) -> None:
    fsm = ActionStateMachine(action, clock=Clock(), verification_guard=ledger.verification_guard,
                             on_transition=ledger.transition_recorder(provenance, scenario_id))
    for state in STEPS:
        fsm.transition_to(state, "synthetic_officer", "advance")
    fsm.transition_to(ActionState.VERIFIED, "synthetic_auditor", "verify", evidence_hash=evidence)


def test_thousand_simulated_verification_attempts_leave_the_metric_unchanged(tmp_path):
    ledger = EvidenceLedger(tmp_path / "evidence.sqlite", allow_operational=True, clock=Clock(),
                            key_registry=_registry())
    real = _action(0)
    ledger.record_proposal(real, "operational")
    ledger.record_evidence("e" * 64, "operational", "independent verification record",
                           attestation=_attestation("e" * 64))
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
            # simulated evidence may be signed too; it still never counts
            ledger.record_evidence(evidence, "simulated", "simulated lot release", scenario,
                                   attestation=_attestation(evidence) if i % 100 == 0 else None)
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


def _operational_ledger(**kwargs):
    ledger = EvidenceLedger(allow_operational=True, clock=Clock(), **kwargs)
    action = _action(10)
    ledger.record_proposal(action, "operational")
    return ledger, action


@pytest.mark.parametrize("make_attestation, registry, message", [
    (lambda d: None, _registry, "no signed attestation"),
    (lambda d: _attestation(d), lambda: None, "no key registry"),
    (lambda d: dict(_attestation(d), statement=dict(_attestation(d)["statement"], valid_until="2031-01-01T00:00:00Z")),
     _registry, "signature does not match"),  # tampered payload
    (lambda d: _attestation(d, seed=99), _registry, "signature does not match"),  # wrong key
    (lambda d: _attestation(d, site="VP-02"), lambda: synthetic_registry(7, ["VP-01"]), "not in the key registry"),
    (lambda d: _attestation(d, valid_until=datetime(2029, 12, 31)), _registry, "expired"),
    (lambda d: _attestation("f" * 64), _registry, "does not cover this evidence hash"),
])
def test_operational_evidence_needs_a_verifying_signature(make_attestation, registry, message):
    ledger, action = _operational_ledger(key_registry=registry())
    digest = "d" * 64
    ledger.record_evidence(digest, "operational", "record", attestation=make_attestation(digest))
    with pytest.raises(VerificationRefused, match=message):
        _drive(ledger, action, "operational", None, digest)
    assert action.state == ActionState.COMPLETED and ledger.readiness_metric().verified_actions == 0
    assert ledger.rows("refused_verification")[-1].body["action_id"] == action.action_id


def test_a_revoked_key_fails_and_a_retired_key_still_verifies_what_it_signed_while_active():
    registry = _registry()
    registry.revoke(key_id("VP-01", 0), datetime(2029, 12, 15), "synthetic compromise drill")
    ledger, action = _operational_ledger(key_registry=registry)
    ledger.record_evidence("d" * 64, "operational", "record", attestation=_attestation("d" * 64))
    with pytest.raises(VerificationRefused, match="revoked"):
        _drive(ledger, action, "operational", None, "d" * 64)

    rotated = synthetic_registry(7, ["VP-01"], rotations={"VP-01": [datetime(2029, 12, 20)]})
    ledger, action = _operational_ledger(key_registry=rotated)
    ledger.record_evidence("d" * 64, "operational", "record", attestation=_attestation("d" * 64))  # gen-0 key
    _drive(ledger, action, "operational", None, "d" * 64)
    assert ledger.readiness_metric().verified_actions == 1


def test_a_signed_simulated_action_is_still_refused():
    ledger = EvidenceLedger(allow_operational=True, clock=Clock(), key_registry=_registry())
    action = _action(11)
    ledger.record_proposal(action, "simulated", "SCN-s")
    ledger.record_evidence("d" * 64, "simulated", "simulated", "SCN-s", attestation=_attestation("d" * 64))
    with pytest.raises(VerificationRefused, match="provenance is simulated"):
        _drive(ledger, action, "simulated", "SCN-s", "d" * 64)
    assert ledger.readiness_metric().verified_actions == 0