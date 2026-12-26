import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from open_readiness_schemas.models import CandidateIntervention, ManufacturingCapacitySlot, SlotStatus
from services.commitment_decay.decay import decay_slots, main, result_bytes
from services.constraint_solver.solver import BioreactorAllocationSolver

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
