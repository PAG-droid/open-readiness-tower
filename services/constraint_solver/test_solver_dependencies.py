"""Opt-in strict-planner dependency checks in the original allocator (synthetic only)."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from open_readiness_schemas.models import CandidateIntervention, ManufacturingCapacitySlot, ProductionPlatform
from services.constraint_solver.solver import BioreactorAllocationSolver

AS_OF = datetime(2026, 12, 1, tzinfo=UTC)
EVIDENCE = {"digest": "a" * 64, "observed_at": "2026-12-01T00:00:00+00:00",
            "valid_until": "2027-03-12T00:00:00+00:00"}
PRODUCTION_END = "2027-02-09T00:00:00+00:00"
FORMULATION_END = "2027-02-11T00:00:00+00:00"
STORAGE_END = "2027-02-14T00:00:00+00:00"


def candidate(candidate_id):
    return CandidateIntervention(candidate_id=candidate_id, threat_pathogen_family="synthetic_family",
                                 platform=ProductionPlatform.MRNA, target_dose_count=1_000_000,
                                 bioreactor_volume_liters_required=1000.0, storage_temp_celsius=-80.0,
                                 regulatory_target_regions=["WHO"])


def slot(slot_id, facility="synthetic_site"):
    return ManufacturingCapacitySlot(slot_id=slot_id, facility_id=facility, facility_country="DE",
                                     supported_platforms=[ProductionPlatform.MRNA], bioreactor_capacity_liters=2000.0,
                                     window_start=datetime(2027, 1, 30, tzinfo=UTC),
                                     window_end=datetime(2027, 2, 9, tzinfo=UTC),
                                     evidence_hash="sha256_mock_synthetic",
                                     evidence_expires_at=datetime(2027, 3, 12, tzinfo=UTC))


def resource(resource_id, kind, **overrides):
    record = {"resource_id": resource_id, "facility_id": "synthetic_site", "kind": kind, "capacity_liters": 150,
              "start": "2026-12-01T00:00:00+00:00", "end": "2027-03-11T00:00:00+00:00", "status": "AVAILABLE",
              "evidence": dict(EVIDENCE)}
    if kind == "COLD_STORAGE":
        record |= {"temperature_min_c": -90, "temperature_max_c": -15}
    else:
        record |= {"capacity_liters": 2500, "platforms": ["MRNA"]}
    return record | overrides


CANDIDATES = [candidate("program_alpha"), candidate("program_beta")]
SLOTS = [slot("slot_alpha"), slot("slot_beta")]


@pytest.fixture
def deps():
    """Each programme stores 100 L at -80 C in its own cold room right after its slot ends."""
    return {
        "requirements": [{"candidate_id": c, "latest_end": "2027-03-11T00:00:00+00:00", "cold_chain_required": True,
                          "cold_volume_liters": 100} for c in ("program_alpha", "program_beta")],
        "slots": [{"slot_id": s, "cold_resource_id": cold,
                   "cold_window": {"start": PRODUCTION_END, "end": STORAGE_END}}
                  for s, cold in (("slot_alpha", "cold_a"), ("slot_beta", "cold_b"))],
        "resources": [resource("cold_a", "COLD_STORAGE"), resource("cold_b", "COLD_STORAGE")],
        "reservation_inventory_complete": True,
    }


def solve(deps, candidates=CANDIDATES, slots=SLOTS):
    return BioreactorAllocationSolver.solve(candidates, slots, as_of=AS_OF, dependencies=deps)


def codes(result, candidate_id="program_beta", slot_id="slot_beta"):
    return {reason["code"] for row in result.dependency_assessments
            if row["candidate_id"] == candidate_id and row["slot_id"] == slot_id for reason in row["reasons"]}


def conflict(result, candidate_id="program_beta"):
    return next(c for c in result.conflicts if f"'{candidate_id}'" in c)


def test_default_call_is_unchanged():
    without = BioreactorAllocationSolver.solve(CANDIDATES, SLOTS, as_of=AS_OF)
    explicit_none = BioreactorAllocationSolver.solve(CANDIDATES, SLOTS, as_of=AS_OF, dependencies=None)
    for result in (without, explicit_none):
        assert result.allocations == {"program_alpha": "slot_alpha", "program_beta": "slot_beta"}
        assert result.dependency_assessments is None
    single = BioreactorAllocationSolver.solve(CANDIDATES, SLOTS[:1], as_of=AS_OF)
    assert single.conflicts == ["Candidate 'program_beta' (MRNA, 1000.0L) has no allocation among available slots "
                                "with fresh evidence, compatible platforms, and sufficient capacity."]


def test_satisfied_dependencies_allocate(deps):
    result = solve(deps)
    assert result.allocations == {"program_alpha": "slot_alpha", "program_beta": "slot_beta"}
    assert result.is_feasible and result.conflicts == []
    assert {row["state"] for row in result.dependency_assessments} <= {"ALLOCATED", "BLOCKED"}


def test_no_requirements_and_no_dependencies_matches_default():
    deps = {"requirements": [{"candidate_id": c, "latest_end": "2027-03-11T00:00:00+00:00",
                              "cold_chain_required": False} for c in ("program_alpha", "program_beta")],
            "slots": [], "resources": []}
    assert solve(deps).allocations == BioreactorAllocationSolver.solve(CANDIDATES, SLOTS, as_of=AS_OF).allocations


def test_unknown_dependency_is_not_allocatable_and_named(deps):
    deps["slots"][1]["cold_resource_id"] = None
    result = solve(deps, CANDIDATES[1:], SLOTS[1:])
    assert result.allocations == {}
    assert "MISSING_COLD_CHAIN" in codes(result)
    text = conflict(result)
    assert "slot_beta [UNKNOWN]: MISSING_COLD_CHAIN" in text and "satisfied dependencies" in text


def test_blocked_dependency_is_named(deps):
    deps["resources"][1]["temperature_min_c"] = -25          # cold_b cannot reach -80 C
    result = solve(deps, CANDIDATES[1:], SLOTS[1:])
    assert result.allocations == {}
    assert "slot_beta [BLOCKED]: COLD_TEMPERATURE_MISMATCH" in conflict(result)


def test_never_falls_back_to_the_weaker_checks(deps):
    deps["slots"][1]["cold_window"]["start"] = "2027-02-10T00:00:00+00:00"   # a day's unstated gap
    with_deps = solve(deps, CANDIDATES[1:], SLOTS[1:])
    without = BioreactorAllocationSolver.solve(CANDIDATES[1:], SLOTS[1:], as_of=AS_OF)
    assert without.allocations == {"program_beta": "slot_beta"}
    assert with_deps.allocations == {}
    assert "COLD_TIMING_MISMATCH" in conflict(with_deps)


def test_missing_requirements_are_unknown(deps):
    deps["requirements"] = deps["requirements"][:1]
    result = solve(deps)
    assert "program_beta" not in result.allocations
    assert "MISSING_DEPENDENCY_REQUIREMENTS" in conflict(result)


def test_undeclared_reservation_inventory_is_unknown(deps):
    del deps["reservation_inventory_complete"]
    result = solve(deps)
    assert result.allocations == {}
    assert "UNKNOWN_RESERVATIONS" in conflict(result)


def test_shared_formulation_line_is_exclusive_across_candidates(deps):
    deps["resources"].append(resource("form_shared", "FORMULATION_LINE"))
    for requirement in deps["requirements"]:
        requirement |= {"formulation_required": True, "formulation_hours": 48}
    for offer in deps["slots"]:
        offer |= {"formulation_resource_id": "form_shared",
                  "formulation_window": {"start": PRODUCTION_END, "end": FORMULATION_END},
                  "cold_window": {"start": FORMULATION_END, "end": STORAGE_END}}
    result = solve(deps)
    assert len(result.allocations) == 1                          # one line, one programme at a time
    assert "SHARED_EQUIPMENT_COLLISION" in conflict(result, result.unallocated_candidates[0])
    # Without the argument the original allocator books both, unaware of the shared line.
    assert len(BioreactorAllocationSolver.solve(CANDIDATES, SLOTS, as_of=AS_OF).allocations) == 2


def test_cold_storage_is_cumulative_across_candidates(deps):
    deps["slots"][1]["cold_resource_id"] = "cold_a"          # 100 L + 100 L in a 150 L room
    result = solve(deps)
    assert len(result.allocations) == 1
    assert "COLD_CAPACITY_CONFLICT" in conflict(result, result.unallocated_candidates[0])
    deps["resources"][0]["capacity_liters"] = 200
    assert len(solve(deps).allocations) == 2


def test_existing_reservations_consume_dependency_capacity(deps):
    deps["reservations"] = [{"reservation_id": "external_cold", "resource_id": "cold_b",
                             "start": PRODUCTION_END, "end": STORAGE_END, "volume_liters": 100}]
    result = solve(deps, CANDIDATES[1:], SLOTS[1:])
    assert result.allocations == {}
    assert "COLD_CAPACITY_CONFLICT" in conflict(result)


def test_transit_between_facilities_is_required(deps):
    deps["resources"][1]["facility_id"] = "depot_site"
    result = solve(deps, CANDIDATES[1:], SLOTS[1:])
    assert "MISSING_TRANSIT" in conflict(result)
    deps["slots"][1]["transit_legs"] = [{"to_step": "storage", "start": PRODUCTION_END,
                                         "end": "2027-02-10T00:00:00+00:00", "min_hours": 24,
                                         "temperature_min_c": -90, "temperature_max_c": -60,
                                         "evidence": dict(EVIDENCE)}]
    deps["slots"][1]["cold_window"]["start"] = "2027-02-10T00:00:00+00:00"
    assert solve(deps, CANDIDATES[1:], SLOTS[1:]).allocations == {"program_beta": "slot_beta"}


def test_fill_finish_step(deps):
    deps["resources"].append(resource("fill_b", "FILL_FINISH_LINE"))
    deps["requirements"][1] |= {"fill_finish_required": True, "fill_finish_hours": 36}
    deps["slots"][1] |= {"fill_finish_resource_id": "fill_b",
                         "fill_finish_window": {"start": PRODUCTION_END, "end": FORMULATION_END},
                         "cold_window": {"start": FORMULATION_END, "end": STORAGE_END}}
    result = solve(deps, CANDIDATES[1:], SLOTS[1:])
    assert "MISSING_FILL_FINISH" in conflict(result)            # drug-product volume never inferred
    deps["requirements"][1]["fill_volume_liters"] = 200
    assert solve(deps, CANDIDATES[1:], SLOTS[1:]).allocations == {"program_beta": "slot_beta"}


def test_hold_before_storage(deps):
    deps["resources"].append(resource("ds_hold", "COLD_STORAGE"))
    deps["requirements"][1] |= {"hold_max_hours": 48, "hold_temp_c": -70, "hold_volume_liters": 100}
    deps["slots"][1] |= {"holds": [{"before_step": "storage", "start": PRODUCTION_END,
                                    "end": "2027-02-10T00:00:00+00:00", "resource_id": "ds_hold",
                                    "evidence": dict(EVIDENCE)}],
                         "cold_window": {"start": "2027-02-10T00:00:00+00:00", "end": STORAGE_END}}
    assert solve(deps, CANDIDATES[1:], SLOTS[1:]).allocations == {"program_beta": "slot_beta"}
    deps["requirements"][1]["hold_max_hours"] = 12
    assert "HOLD_TOO_LONG" in conflict(solve(deps, CANDIDATES[1:], SLOTS[1:]))
    deps["requirements"][1]["hold_max_hours"] = None
    assert "slot_beta [UNKNOWN]: MISSING_HOLD" in conflict(solve(deps, CANDIDATES[1:], SLOTS[1:]))


def test_no_eligible_slot_message(deps):
    result = solve(deps, CANDIDATES, [])
    assert all("no slot passed the platform, capacity, status and evidence filters" in c for c in result.conflicts)


def test_model_input_equals_dict_input_and_invalid_input_is_rejected(deps):
    from open_readiness_schemas.planning import AllocatorDependencies
    assert solve(AllocatorDependencies.model_validate(deps)).allocations == solve(deps).allocations
    deps["slots"].append(dict(deps["slots"][0]))
    with pytest.raises(ValidationError):
        solve(deps)
