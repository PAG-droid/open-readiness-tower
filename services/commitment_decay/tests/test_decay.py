import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from open_readiness_schemas.models import CandidateIntervention, ManufacturingCapacitySlot, SlotStatus
from services.commitment_decay.decay import SignedAttestation, decay_slots, main, result_bytes
from services.connector_contract.signatures import evidence_statement, iso
from services.constraint_solver.solver import BioreactorAllocationSolver
from simulation.twin.signing_keys import SyntheticKeyring, key_id, synthetic_registry

ROOT = Path(__file__).resolve().parents[3]
NOW = datetime(2027, 1, 20, tzinfo=UTC)


def slot(slot_id="slot", expires=NOW + timedelta(days=60), status=SlotStatus.AVAILABLE, **overrides):
    values = dict(slot_id=slot_id, facility_id="synthetic-facility", facility_country="DE",
                  supported_platforms=["MRNA"], bioreactor_capacity_liters=20,
                  window_start=NOW + timedelta(days=5), window_end=NOW + timedelta(days=30),
                  status=status, evidence_hash="synthetic-placeholder", evidence_expires_at=expires)
    return ManufacturingCapacitySlot(**(values | overrides))


def codes(result, slot_id="slot"):
    return {w.code for w in result.warnings if w.slot_id == slot_id}


@pytest.mark.parametrize("status", [SlotStatus.AVAILABLE, SlotStatus.RESERVED])
@pytest.mark.parametrize("delta,expired", [(-1, True), (0, True), (1, False)])
def test_live_commitments_expire_at_or_after_their_evidence_expiry(status, delta, expired):
    result = decay_slots([slot(expires=NOW + timedelta(microseconds=delta), status=status)], as_of=NOW)
    assert result.slots[0].status == (SlotStatus.EXPIRED if expired else status)
    assert len(result.transitions) == (1 if expired else 0)
    if expired:
        t = result.transitions[0]
        assert (t.from_status, t.to_status, t.reason_code, t.as_of) == (status, SlotStatus.EXPIRED, "EVIDENCE_EXPIRED", NOW)


def test_boundary_matches_the_allocator():
    """A slot the allocator refuses for lapsed evidence is exactly a slot decay expires."""
    candidate = CandidateIntervention(candidate_id="c", threat_pathogen_family="synthetic", platform="MRNA",
                                      target_dose_count=1, bioreactor_volume_liters_required=10,
                                      storage_temp_celsius=-80, regulatory_target_regions=["WHO"])
    for delta in (-1, 0, 1):
        s = slot(expires=NOW + timedelta(microseconds=delta))
        allocated = BioreactorAllocationSolver.solve([candidate], [s], as_of=NOW).is_feasible
        assert allocated == (decay_slots([s], as_of=NOW).slots[0].status == SlotStatus.AVAILABLE)


@pytest.mark.parametrize("status", [SlotStatus.MAINTENANCE, SlotStatus.CONFLICT_FLAGGED])
def test_human_set_statuses_are_never_overwritten(status):
    result = decay_slots([slot(expires=NOW - timedelta(days=1), status=status)], as_of=NOW)
    assert result.slots[0].status == status and result.transitions == []
    assert codes(result) == {"EXPIRED_EVIDENCE_STATUS_RETAINED"}


def test_expired_is_final_even_with_renewed_evidence():
    result = decay_slots([slot(status=SlotStatus.EXPIRED)], as_of=NOW)
    assert result.slots[0].status == SlotStatus.EXPIRED and result.transitions == []
    assert codes(result) == {"RENEWED_EVIDENCE_ON_EXPIRED_SLOT"}
    lapsed = decay_slots([slot(expires=NOW - timedelta(days=1), status=SlotStatus.EXPIRED)], as_of=NOW)
    assert lapsed.transitions == [] and lapsed.warnings == []


def test_warnings_for_live_commitments():
    result = decay_slots([
        slot("soon", expires=NOW + timedelta(days=3), window_start=NOW + timedelta(days=1), window_end=NOW + timedelta(days=2)),
        slot("short", expires=NOW + timedelta(days=20)),          # window ends day 30
        slot("both", expires=NOW + timedelta(days=10)),
        slot("fine", expires=NOW + timedelta(days=60)),
    ], as_of=NOW)
    assert codes(result, "soon") == {"EXPIRING_SOON"}
    assert codes(result, "short") == {"VALIDITY_ENDS_BEFORE_WINDOW"}
    assert codes(result, "both") == {"EXPIRING_SOON", "VALIDITY_ENDS_BEFORE_WINDOW"}
    assert codes(result, "fine") == set()
    assert result.transitions == []
    no_horizon = decay_slots([slot(expires=NOW + timedelta(days=3))], as_of=NOW, warn_within=timedelta(0))
    assert codes(no_horizon) == {"VALIDITY_ENDS_BEFORE_WINDOW"}   # the window check does not depend on warn_within
    with pytest.raises(ValueError):
        decay_slots([slot()], as_of=NOW, warn_within=timedelta(days=-1))


def test_allocation_is_recorded_not_released():
    result = decay_slots([slot(expires=NOW, status=SlotStatus.RESERVED, allocated_candidate_id="cand_1")], as_of=NOW)
    assert result.transitions[0].allocated_candidate_id == "cand_1"
    assert result.slots[0].allocated_candidate_id == "cand_1"


def test_pure_deterministic_idempotent_and_labelled():
    inputs = [slot("b", expires=NOW - timedelta(days=1)), slot("a"), slot("c", expires=NOW)]
    snapshot = [s.model_dump() for s in inputs]
    first = decay_slots(inputs, as_of=NOW)
    assert [s.model_dump() for s in inputs] == snapshot                      # inputs untouched
    assert [s.slot_id for s in first.slots] == ["a", "b", "c"]
    assert [t.slot_id for t in first.transitions] == ["b", "c"]
    assert result_bytes(first) == result_bytes(decay_slots(list(reversed(inputs)), as_of=NOW))
    again = decay_slots(first.slots, as_of=NOW)
    assert again.transitions == [] and [s.status for s in again.slots] == [s.status for s in first.slots]
    assert first.human_authorization is False and first.independent_evidence_verification is False


def test_naive_as_of_is_utc_and_duplicates_are_rejected():
    naive = NOW.replace(tzinfo=None)
    assert decay_slots([slot(expires=NOW)], as_of=naive).as_of == NOW
    with pytest.raises(ValueError):
        decay_slots([slot("x"), slot("x")], as_of=NOW)


def test_cli_on_the_replay_fixture(tmp_path, capsys):
    fixture = ROOT / "simulation/fixtures/mock_data.json"
    slots = json.loads(fixture.read_text(encoding="utf-8"))["slots"]
    latest = max(datetime.fromisoformat(s["evidence_expires_at"]).replace(tzinfo=UTC) for s in slots)
    out = tmp_path / "decay.json"
    assert main(["--fixture", str(fixture), "--as-of", latest.isoformat(), "--out", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    live = [s for s in slots if s["status"] in ("AVAILABLE", "RESERVED")]
    assert len(report["transitions"]) == len(live)
    assert report["human_authorization"] is False
    assert main(["--fixture", str(fixture), "--as-of", latest.isoformat(), "--out", str(tmp_path / "again.json")]) == 0
    assert (tmp_path / "again.json").read_bytes() == out.read_bytes()


def test_cli_runs_as_a_script():
    result = subprocess.run([sys.executable, str(ROOT / "services/commitment_decay/decay.py")],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["independent_evidence_verification"] is False
    assert "no authorization" in result.stderr


# Captured from decay_slots before attestations existed. Same inputs as below.
# A serialization change on the no-attestation path fails this comparison.
_NO_ATTESTATION_BYTES = """\
{
  "as_of": "2027-01-20T00:00:00Z",
  "human_authorization": false,
  "independent_evidence_verification": false,
  "slots": [
    {
      "allocated_candidate_id": null,
      "bioreactor_capacity_liters": 20.0,
      "evidence_expires_at": "2027-03-21T00:00:00Z",
      "evidence_hash": "synthetic-placeholder",
      "facility_country": "DE",
      "facility_id": "synthetic-facility",
      "slot_id": "a",
      "status": "AVAILABLE",
      "supported_platforms": [
        "MRNA"
      ],
      "window_end": "2027-02-19T00:00:00Z",
      "window_start": "2027-01-25T00:00:00Z"
    },
    {
      "allocated_candidate_id": null,
      "bioreactor_capacity_liters": 20.0,
      "evidence_expires_at": "2027-01-19T00:00:00Z",
      "evidence_hash": "synthetic-placeholder",
      "facility_country": "DE",
      "facility_id": "synthetic-facility",
      "slot_id": "b",
      "status": "EXPIRED",
      "supported_platforms": [
        "MRNA"
      ],
      "window_end": "2027-02-19T00:00:00Z",
      "window_start": "2027-01-25T00:00:00Z"
    },
    {
      "allocated_candidate_id": "cand_1",
      "bioreactor_capacity_liters": 20.0,
      "evidence_expires_at": "2027-01-20T00:00:00Z",
      "evidence_hash": "synthetic-placeholder",
      "facility_country": "DE",
      "facility_id": "synthetic-facility",
      "slot_id": "c",
      "status": "EXPIRED",
      "supported_platforms": [
        "MRNA"
      ],
      "window_end": "2027-02-19T00:00:00Z",
      "window_start": "2027-01-25T00:00:00Z"
    },
    {
      "allocated_candidate_id": null,
      "bioreactor_capacity_liters": 20.0,
      "evidence_expires_at": "2027-01-19T00:00:00Z",
      "evidence_hash": "synthetic-placeholder",
      "facility_country": "DE",
      "facility_id": "synthetic-facility",
      "slot_id": "m",
      "status": "MAINTENANCE",
      "supported_platforms": [
        "MRNA"
      ],
      "window_end": "2027-02-19T00:00:00Z",
      "window_start": "2027-01-25T00:00:00Z"
    }
  ],
  "transitions": [
    {
      "allocated_candidate_id": null,
      "as_of": "2027-01-20T00:00:00Z",
      "evidence_expires_at": "2027-01-19T00:00:00Z",
      "evidence_hash": "synthetic-placeholder",
      "facility_id": "synthetic-facility",
      "from_status": "AVAILABLE",
      "reason_code": "EVIDENCE_EXPIRED",
      "slot_id": "b",
      "to_status": "EXPIRED"
    },
    {
      "allocated_candidate_id": "cand_1",
      "as_of": "2027-01-20T00:00:00Z",
      "evidence_expires_at": "2027-01-20T00:00:00Z",
      "evidence_hash": "synthetic-placeholder",
      "facility_id": "synthetic-facility",
      "from_status": "RESERVED",
      "reason_code": "EVIDENCE_EXPIRED",
      "slot_id": "c",
      "to_status": "EXPIRED"
    }
  ],
  "warn_within_days": 14.0,
  "warnings": [
    {
      "code": "EXPIRED_EVIDENCE_STATUS_RETAINED",
      "detail": "evidence lapsed at 2027-01-19T00:00:00+00:00; status MAINTENANCE is set by a person and is not overwritten",
      "slot_id": "m"
    }
  ]
}
""".encode("utf-8")

SITE = "VP-05"
SEED = 7
DIGEST = "ab" * 32
OBSERVED = NOW - timedelta(days=2)


def _baseline_slots():
    return [slot("b", expires=NOW - timedelta(days=1)),
            slot("a"),
            slot("c", expires=NOW, status=SlotStatus.RESERVED, allocated_candidate_id="cand_1"),
            slot("m", status=SlotStatus.MAINTENANCE, expires=NOW - timedelta(days=1))]


def test_no_attestations_match_the_evidence_only_bytes():
    """Omitted, None and empty attestations stay byte-identical to the evidence-only pass."""
    slots = _baseline_slots()
    omitted = result_bytes(decay_slots(slots, as_of=NOW))
    assert omitted == _NO_ATTESTATION_BYTES
    assert result_bytes(decay_slots(slots, as_of=NOW, attestations=None)) == omitted
    assert result_bytes(decay_slots(slots, as_of=NOW, attestations={})) == omitted
    assert result_bytes(decay_slots(slots, as_of=NOW, key_registry=synthetic_registry(SEED, [SITE]))) == omitted


def _attestation(valid_until, *, observed=OBSERVED, digest=DIGEST, site=SITE, seed=SEED, tamper=False):
    statement = evidence_statement(site, digest, observed, valid_until)
    signature = SyntheticKeyring(seed, site).sign(statement, observed)
    if tamper:
        statement = dict(statement, valid_until=iso(valid_until + timedelta(days=30)))
    return {"statement": statement, "signature": signature}


def _registry(*, revoked_at=None):
    registry = synthetic_registry(SEED, [SITE])
    if revoked_at is not None:
        registry.revoke(key_id(SITE, 0), revoked_at, "synthetic drill")
    return registry


def test_an_earlier_verified_attestation_expires_the_slot():
    evidence_end = NOW + timedelta(days=40)
    attestation_end = NOW - timedelta(days=1)
    subject = slot(expires=evidence_end, evidence_hash=DIGEST, status=SlotStatus.RESERVED,
                   allocated_candidate_id="cand_1")
    result = decay_slots([subject], as_of=NOW, attestations={subject.slot_id: _attestation(attestation_end)},
                         key_registry=_registry())
    assert result.slots[0].status == SlotStatus.EXPIRED
    assert result.slots[0].allocated_candidate_id == "cand_1"
    transition = result.transitions[0]
    assert transition.reason_code == "ATTESTATION_EXPIRED"
    assert transition.evidence_expires_at == evidence_end
    assert transition.attestation_valid_until == attestation_end
    assert transition.allocated_candidate_id == "cand_1"
    assert result.independent_evidence_verification is False
    dumped = transition.model_dump(mode="json")
    assert dumped["reason_code"] == "ATTESTATION_EXPIRED"
    assert dumped["attestation_valid_until"] == attestation_end.isoformat().replace("+00:00", "Z")
    # The same end, one microsecond after as_of, has not lapsed. Exactly as_of has.
    just_after = decay_slots([slot(expires=evidence_end, evidence_hash=DIGEST)], as_of=NOW,
                             attestations={"slot": _attestation(NOW + timedelta(microseconds=1))},
                             key_registry=_registry())
    assert just_after.transitions == [] and just_after.slots[0].status == SlotStatus.AVAILABLE
    exactly = decay_slots([slot(expires=evidence_end, evidence_hash=DIGEST)], as_of=NOW,
                          attestations={"slot": _attestation(NOW)}, key_registry=_registry())
    assert exactly.transitions[0].reason_code == "ATTESTATION_EXPIRED"
    # Equal ends keep the evidence reason: the attestation did not pull expiry earlier.
    tied = decay_slots([slot(expires=NOW, evidence_hash=DIGEST)], as_of=NOW,
                       attestations={"slot": _attestation(NOW)}, key_registry=_registry())
    assert tied.transitions[0].reason_code == "EVIDENCE_EXPIRED"
    assert "attestation_valid_until" not in tied.transitions[0].model_dump(mode="json")
    again = decay_slots(result.slots, as_of=NOW, attestations={subject.slot_id: _attestation(attestation_end)},
                        key_registry=_registry())
    assert again.transitions == [] and again.slots[0].status == SlotStatus.EXPIRED


def test_a_later_verified_attestation_does_not_extend_the_slot():
    subject = slot(expires=NOW, evidence_hash=DIGEST, status=SlotStatus.AVAILABLE)
    later = _attestation(NOW + timedelta(days=90))
    plain = decay_slots([subject], as_of=NOW)
    result = decay_slots([subject], as_of=NOW, attestations={subject.slot_id: SignedAttestation.model_validate(later)},
                         key_registry=_registry())
    assert result_bytes(result) == result_bytes(plain)
    assert result.transitions[0].reason_code == "EVIDENCE_EXPIRED"
    assert result.slots[0].status == SlotStatus.EXPIRED
    # Still inside the evidence window: a later attestation adds no warning and changes no byte.
    live = slot("live", expires=NOW + timedelta(days=40), evidence_hash=DIGEST)
    assert result_bytes(decay_slots([live], as_of=NOW, attestations={live.slot_id: later},
                                    key_registry=_registry())) == result_bytes(decay_slots([live], as_of=NOW))


def test_an_earlier_attestation_that_has_not_lapsed_warns_on_that_clock():
    subject = slot(expires=NOW + timedelta(days=40), evidence_hash=DIGEST)
    end = NOW + timedelta(days=10)
    result = decay_slots([subject], as_of=NOW, attestations={subject.slot_id: _attestation(end)},
                         key_registry=_registry())
    assert result.transitions == [] and result.slots[0].status == SlotStatus.AVAILABLE
    assert codes(result) == {"EXPIRING_SOON", "VALIDITY_ENDS_BEFORE_WINDOW"}
    assert all(end.isoformat() in w.detail and w.detail.startswith("signed attestation") for w in result.warnings)
    held = slot(expires=NOW + timedelta(days=40), evidence_hash=DIGEST, status=SlotStatus.MAINTENANCE)
    retained = decay_slots([held], as_of=NOW, attestations={held.slot_id: _attestation(NOW - timedelta(days=1))},
                           key_registry=_registry())
    assert retained.slots[0].status == SlotStatus.MAINTENANCE and retained.transitions == []
    assert codes(retained) == {"EXPIRED_EVIDENCE_STATUS_RETAINED"}
    assert "signed attestation lapsed" in retained.warnings[0].detail


@pytest.mark.parametrize("kind", ["unknown", "revoked", "tampered"])
def test_a_failed_attestation_does_not_extend_and_warns(kind):
    """A bad signature is ignored, so a later claimed end cannot keep a lapsed slot live."""
    lapsed = slot("lapsed", expires=NOW, evidence_hash=DIGEST)
    live = slot("live", expires=NOW + timedelta(days=40), evidence_hash=DIGEST)
    if kind == "unknown":
        attestation = _attestation(NOW + timedelta(days=90), site="VP-06")
        registry = _registry()
        expected = "not in the key registry"
    elif kind == "revoked":
        attestation = _attestation(NOW + timedelta(days=90))
        registry = _registry(revoked_at=NOW - timedelta(days=1))
        expected = "revoked"
    else:
        attestation = _attestation(NOW - timedelta(days=1), tamper=True)
        registry = _registry()
        expected = "does not match"
    plain = decay_slots([lapsed, live], as_of=NOW)
    result = decay_slots([lapsed, live], as_of=NOW,
                         attestations={lapsed.slot_id: attestation, live.slot_id: attestation},
                         key_registry=registry)
    assert [s.model_dump() for s in result.slots] == [s.model_dump() for s in plain.slots]
    assert [t.model_dump() for t in result.transitions] == [t.model_dump() for t in plain.transitions]
    assert result.transitions[0].reason_code == "EVIDENCE_EXPIRED"
    notes = [w for w in result.warnings if w.code == "ATTESTATION_NOT_VERIFIED"]
    assert [w.slot_id for w in notes] == ["lapsed", "live"]
    assert all(expected in w.detail and "evidence_expires_at is unchanged" in w.detail for w in notes)
    assert [w for w in result.warnings if w.code != "ATTESTATION_NOT_VERIFIED"] == [
        w for w in plain.warnings]


def test_unverified_attestations_are_warnings_and_do_not_move_expiry():
    subject = slot(expires=NOW + timedelta(days=40), evidence_hash=DIGEST)
    good = _attestation(NOW - timedelta(days=1))
    missing_registry = decay_slots([subject], as_of=NOW, attestations={subject.slot_id: good})
    assert missing_registry.transitions == [] and missing_registry.slots[0].status == SlotStatus.AVAILABLE
    assert "no key registry" in missing_registry.warnings[0].detail
    # Re-signed for a different digest, so the failure is the hash and not the signature.
    mismatched = _attestation(NOW - timedelta(days=1), digest="cd" * 32)
    mismatch = decay_slots([subject], as_of=NOW, attestations={subject.slot_id: mismatched},
                           key_registry=_registry())
    assert mismatch.transitions == [] and "does not match the slot evidence hash" in mismatch.warnings[0].detail
    early = _attestation(NOW + timedelta(days=10), observed=NOW + timedelta(days=1))
    not_yet = decay_slots([subject], as_of=NOW, attestations={subject.slot_id: early}, key_registry=_registry())
    assert not_yet.transitions == [] and "not valid before" in not_yet.warnings[0].detail
    unknown = decay_slots([subject], as_of=NOW, attestations={"other-slot": good}, key_registry=_registry())
    assert unknown.slots[0].status == SlotStatus.AVAILABLE
    assert codes(unknown, "other-slot") == {"ATTESTATION_NOT_VERIFIED"}
    assert "no slot with this id" in unknown.warnings[-1].detail
    malformed = decay_slots([subject], as_of=NOW, attestations={subject.slot_id: {"signature": {}}},
                            key_registry=_registry())
    assert malformed.transitions == [] and "missing or malformed" in malformed.warnings[0].detail
    with pytest.raises(ValueError):
        decay_slots([subject], as_of=NOW, attestations=["not-a-mapping"])
