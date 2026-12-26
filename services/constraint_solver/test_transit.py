"""Stated transit legs between facilities in the strict fixed-window planner (synthetic only)."""

import json

import pytest
from pydantic import ValidationError

from open_readiness_schemas.planning import Plan
from services.constraint_solver.readiness import solve_plan
from simulation.readiness_benchmark.run_benchmark import FIXTURES

EVIDENCE = {"digest": "a" * 64, "observed_at": "2026-12-01T00:00:00+00:00",
            "valid_until": "2027-03-12T00:00:00+00:00"}
PRODUCTION_END = "2027-02-09T00:00:00+00:00"
ARRIVAL = "2027-02-11T00:00:00+00:00"
FILL_END = "2027-02-13T00:00:00+00:00"


def leg(to_step, start, end, **overrides):
    record = {"to_step": to_step, "start": start, "end": end, "min_hours": 36,
              "temperature_min_c": -90, "temperature_max_c": -60, "evidence": dict(EVIDENCE)}
    return record | overrides


def base_plan():
    return json.loads((FIXTURES / "06_successful_recovery.json").read_text())["checkpoints"][0]["plan"]


@pytest.fixture
def data():
    """Programme beta: drug substance at synthetic_site, fill-finish and storage at fill_site (shipped -80 C)."""
    plan = base_plan()
    plan["resources"] += [
        {"resource_id": "fill_b", "facility_id": "fill_site", "kind": "FILL_FINISH_LINE", "capacity_liters": 300,
         "start": "2026-12-01T00:00:00+00:00", "end": "2027-03-11T00:00:00+00:00", "status": "AVAILABLE",
         "evidence": dict(EVIDENCE), "platforms": ["VIRAL_VECTOR"]},
        {"resource_id": "cold_remote", "facility_id": "fill_site", "kind": "COLD_STORAGE", "capacity_liters": 150,
         "start": "2026-12-01T00:00:00+00:00", "end": "2027-03-11T00:00:00+00:00", "status": "AVAILABLE",
         "evidence": dict(EVIDENCE), "temperature_min_c": -90, "temperature_max_c": -15},
    ]
    beta = plan["demands"][1]
    beta |= {"fill_finish_required": True, "fill_finish_hours": 36, "fill_volume_liters": 200}
    offer = plan["offers"][1]
    offer |= {"fill_finish_resource_id": "fill_b",
              "fill_finish_window": {"start": ARRIVAL, "end": FILL_END},
              "cold_resource_id": "cold_remote",
              "cold_window": {"start": FILL_END, "end": "2027-02-18T00:00:00+00:00"},
              "transit_legs": [leg("fill_finish", PRODUCTION_END, ARRIVAL)]}
    return plan


def solve(plan):
    return solve_plan(Plan.model_validate(plan))


def codes(result, candidate="program_beta", slot="slot_beta"):
    return {reason["code"] for item in result["assessments"]
            if item["candidate_id"] == candidate and item["slot_id"] == slot
            for reason in item["reasons"]}


def state(result, candidate="program_beta"):
    return next(u["state"] for u in result["unresolved"] if u["candidate_id"] == candidate)


def test_same_site_plans_need_no_leg_and_are_unchanged():
    plan = Plan.model_validate(base_plan())
    assert all(o.transit_legs == [] for o in plan.offers)
    assert len(solve_plan(plan)["allocations"]) == 2


def test_cross_site_chain_with_a_stated_leg_allocates(data):
    assert solve(data)["allocations"] == {"program_alpha": "slot_alpha", "program_beta": "slot_beta"}


def test_missing_leg_between_facilities_is_unknown_not_guessed(data):
    data["offers"][1]["transit_legs"] = []
    result = solve(data)
    assert "MISSING_TRANSIT" in codes(result) and state(result) == "UNKNOWN"
    assert "FILL_FINISH_TIMING_MISMATCH" not in codes(result)    # start not judged against a guess


def test_storage_at_another_site_needs_its_own_leg(data):
    data["resources"][-1]["facility_id"] = "depot_site"            # storage moves away from fill_site
    result = solve(data)
    assert "MISSING_TRANSIT" in codes(result)
    data["offers"][1]["transit_legs"].append(leg("storage", FILL_END, "2027-02-15T00:00:00+00:00"))
    data["offers"][1]["cold_window"] = {"start": "2027-02-15T00:00:00+00:00", "end": "2027-02-20T00:00:00+00:00"}
    assert "program_beta" in solve(data)["allocations"]


@pytest.mark.parametrize("change", [
    {"start": "2027-02-09T12:00:00+00:00"},                       # leaves after production ends (a hold)
    {"end": "2027-02-10T00:00:00+00:00"},                         # 24 h < stated 36 h
])
def test_leg_timing(data, change):
    offer = data["offers"][1]
    offer["transit_legs"][0] |= change
    end = offer["transit_legs"][0]["end"]
    offer["fill_finish_window"] = {"start": end, "end": FILL_END}
    assert "TRANSIT_TIMING_MISMATCH" in codes(solve(data))


def test_next_step_must_start_on_arrival(data):
    data["offers"][1]["fill_finish_window"] = {"start": "2027-02-11T06:00:00+00:00", "end": FILL_END}
    assert "FILL_FINISH_TIMING_MISMATCH" in codes(solve(data))


def test_temperature_envelope(data):
    data["offers"][1]["transit_legs"][0] |= {"temperature_min_c": -25, "temperature_max_c": -15}   # product at -80
    result = solve(data)
    assert "TRANSIT_TEMPERATURE_MISMATCH" in codes(result) and state(result) == "BLOCKED"
    data["offers"][1]["transit_legs"][0] |= {"temperature_min_c": None, "temperature_max_c": None}
    result = solve(data)
    assert "MISSING_TRANSIT_TEMPERATURE" in codes(result) and state(result) == "UNKNOWN"


def test_leg_evidence_is_checked(data):
    data["offers"][1]["transit_legs"][0]["evidence"]["valid_until"] = "2027-02-10T00:00:00+00:00"
    assert "INSUFFICIENT_VALIDITY" in codes(solve(data))
    data["offers"][1]["transit_legs"][0]["evidence"] = None
    result = solve(data)
    assert "MISSING_EVIDENCE" in codes(result) and state(result) == "UNKNOWN"


def test_supplied_leg_within_one_site_is_still_checked():
    plan = base_plan()
    offer = plan["offers"][1]
    offer["transit_legs"] = [leg("storage", PRODUCTION_END, "2027-02-10T12:00:00+00:00")]
    offer["cold_window"] = {"start": "2027-02-10T12:00:00+00:00", "end": "2027-02-15T00:00:00+00:00"}
    assert "program_beta" in solve(plan)["allocations"]
    offer["transit_legs"][0]["min_hours"] = 48
    assert "TRANSIT_TIMING_MISMATCH" in codes(solve(plan))


def test_input_order_is_irrelevant(data):
    result = solve(data)
    data["resources"].reverse(); data["offers"].reverse(); data["demands"].reverse()
    assert solve(data) == result


def test_schema_rejects_duplicate_legs_and_inverted_envelopes(data):
    offer = data["offers"][1]
    offer["transit_legs"].append(leg("fill_finish", PRODUCTION_END, ARRIVAL))
    with pytest.raises(ValidationError):
        Plan.model_validate(data)
    offer["transit_legs"] = [leg("fill_finish", PRODUCTION_END, ARRIVAL, temperature_min_c=-10, temperature_max_c=-80)]
    with pytest.raises(ValidationError):
        Plan.model_validate(data)
