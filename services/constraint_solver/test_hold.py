"""Stated drug-substance hold steps in the strict fixed-window planner (synthetic only)."""

import json

import pytest
from pydantic import ValidationError

from open_readiness_schemas.planning import Plan
from services.constraint_solver.readiness import solve_plan
from simulation.readiness_benchmark.run_benchmark import FIXTURES, run_suite

EVIDENCE = {"digest": "a" * 64, "observed_at": "2026-12-01T00:00:00+00:00",
            "valid_until": "2027-03-12T00:00:00+00:00"}
PRODUCTION_END = "2027-02-09T00:00:00+00:00"
HOLD_END = "2027-02-10T00:00:00+00:00"          # 24 h hold
FORMULATION_END = "2027-02-12T00:00:00+00:00"
STORAGE_END = "2027-02-17T00:00:00+00:00"


def hold(before_step="formulation", start=PRODUCTION_END, end=HOLD_END, resource_id="ds_hold", **overrides):
    record = {"before_step": before_step, "start": start, "end": end, "resource_id": resource_id,
              "evidence": dict(EVIDENCE)}
    return record | overrides


def base_plan():
    return json.loads((FIXTURES / "06_successful_recovery.json").read_text())["checkpoints"][0]["plan"]


@pytest.fixture
def data():
    """Programme beta: its formulation line is free only a day after production ends, so the drug substance is held."""
    plan = base_plan()
    plan["resources"].append(
        {"resource_id": "form_b", "facility_id": "synthetic_site", "kind": "FORMULATION_LINE", "capacity_liters": 2500,
         "start": "2026-12-01T00:00:00+00:00", "end": "2027-03-11T00:00:00+00:00", "status": "AVAILABLE",
         "evidence": dict(EVIDENCE), "platforms": ["VIRAL_VECTOR"]})
    plan["resources"].append(
        {"resource_id": "ds_hold", "facility_id": "synthetic_site", "kind": "COLD_STORAGE", "capacity_liters": 150,
         "start": "2026-12-01T00:00:00+00:00", "end": "2027-03-11T00:00:00+00:00", "status": "AVAILABLE",
         "evidence": dict(EVIDENCE), "temperature_min_c": -90, "temperature_max_c": -60})
    plan["demands"][1] |= {"formulation_required": True, "formulation_hours": 48,
                           "hold_max_hours": 48, "hold_temp_c": -70, "hold_volume_liters": 100}
    plan["offers"][1] |= {"formulation_resource_id": "form_b",
                          "formulation_window": {"start": HOLD_END, "end": FORMULATION_END},
                          "cold_window": {"start": FORMULATION_END, "end": STORAGE_END},
                          "holds": [hold()]}
    return plan


def solve(plan):
    return solve_plan(Plan.model_validate(plan))


def codes(result, candidate="program_beta", slot="slot_beta"):
    return {reason["code"] for item in result["assessments"]
            if item["candidate_id"] == candidate and item["slot_id"] == slot
            for reason in item["reasons"]}


def res(plan, resource_id):
    return next(r for r in plan["resources"] if r["resource_id"] == resource_id)


def state(result, candidate="program_beta"):
    return next(u["state"] for u in result["unresolved"] if u["candidate_id"] == candidate)


def test_no_hold_leaves_fixtures_and_outputs_unchanged():
    parsed = Plan.model_validate(base_plan())
    assert all(o.holds == [] for o in parsed.offers)
    assert all(d.hold_max_hours is None for d in parsed.demands)
    assert len(solve_plan(parsed)["allocations"]) == 2
    report = run_suite()
    assert [[len(c["result"]["allocations"]) for c in case["checkpoints"]] for case in report["cases"]] == \
        [[1], [1], [1], [1], [1], [2, 1, 1, 2]]


def test_hold_makes_a_late_next_step_feasible(data):
    assert solve(data)["allocations"] == {"program_alpha": "slot_alpha", "program_beta": "slot_beta"}
    data["offers"][1]["holds"] = []                     # without the hold the line starts a day late
    result = solve(data)
    assert "FORMULATION_TIMING_MISMATCH" in codes(result) and state(result) == "BLOCKED"


def test_hold_before_storage(data):
    data["demands"][1]["formulation_required"] = False
    data["offers"][1] |= {"cold_window": {"start": HOLD_END, "end": STORAGE_END}, "holds": [hold("storage")]}
    assert "program_beta" in solve(data)["allocations"]
    data["offers"][1]["cold_window"]["start"] = PRODUCTION_END
    assert "COLD_TIMING_MISMATCH" in codes(solve(data))


def test_hold_must_start_at_previous_end_and_end_by_deadline(data):
    data["offers"][1]["holds"][0]["start"] = "2027-02-09T06:00:00+00:00"
    assert "HOLD_TIMING_MISMATCH" in codes(solve(data))
    data["offers"][1]["holds"][0]["start"] = PRODUCTION_END
    data["demands"][1]["latest_end"] = "2027-02-09T12:00:00+00:00"
    assert "HOLD_TIMING_MISMATCH" in codes(solve(data))


def test_next_step_must_start_at_hold_end(data):
    data["offers"][1]["holds"][0]["end"] = "2027-02-09T18:00:00+00:00"
    result = solve(data)
    assert "FORMULATION_TIMING_MISMATCH" in codes(result)
    assert "HOLD_TIMING_MISMATCH" not in codes(result)


def test_hold_longer_than_stability_limit(data):
    data["demands"][1]["hold_max_hours"] = 12
    result = solve(data)
    assert "HOLD_TOO_LONG" in codes(result) and state(result) == "BLOCKED"
    data["demands"][1]["hold_max_hours"] = 24                 # equal to the limit is allowed
    assert "program_beta" in solve(data)["allocations"]


def test_hold_temperature(data):
    data["demands"][1]["hold_temp_c"] = 5
    result = solve(data)
    assert "HOLD_TEMPERATURE_MISMATCH" in codes(result) and state(result) == "BLOCKED"
    data["demands"][1]["hold_temp_c"] = -70
    res(data, "ds_hold")["temperature_max_c"] = None
    result = solve(data)
    assert "MISSING_TEMPERATURE" in codes(result) and state(result) == "UNKNOWN"


def test_hold_capacity(data):
    data["demands"][1]["hold_volume_liters"] = 200            # ds_hold holds 150 L
    result = solve(data)
    assert "HOLD_CAPACITY" in codes(result) and state(result) == "BLOCKED"


def test_hold_facility_must_match_previous_step(data):
    res(data, "ds_hold")["facility_id"] = "depot_site"        # the hold room is not at the reactor's site
    result = solve(data)
    assert "HOLD_FACILITY_MISMATCH" in codes(result) and state(result) == "BLOCKED"


def test_hold_must_reference_cold_storage(data):
    data["offers"][1]["holds"][0]["resource_id"] = "form_b"
    result = solve(data)
    assert "WRONG_RESOURCE_KIND" in codes(result) and state(result) == "BLOCKED"


@pytest.mark.parametrize("mutation", [
    lambda d: d["demands"][1].update(hold_max_hours=None),
    lambda d: d["demands"][1].update(hold_temp_c=None),
    lambda d: d["demands"][1].update(hold_volume_liters=None),
    lambda d: d["offers"][1]["holds"][0].update(resource_id="not_declared"),
])
def test_missing_hold_inputs_are_unknown(data, mutation):
    mutation(data)
    result = solve(data)
    assert "MISSING_HOLD" in codes(result) and state(result) == "UNKNOWN"
    assert "FORMULATION_TIMING_MISMATCH" not in codes(result)    # the stated hold end still times the next step


def test_hold_evidence_and_resource_status(data):
    data["offers"][1]["holds"][0]["evidence"] = None
    result = solve(data)
    assert "MISSING_EVIDENCE" in codes(result) and state(result) == "UNKNOWN"
    data["offers"][1]["holds"][0]["evidence"] = dict(EVIDENCE, valid_until="2027-02-09T12:00:00+00:00")
    assert "INSUFFICIENT_VALIDITY" in codes(solve(data))
    data["offers"][1]["holds"][0]["evidence"] = dict(EVIDENCE)
    res(data, "ds_hold")["status"] = "UNAVAILABLE"
    assert "RESOURCE_UNAVAILABLE" in codes(solve(data))


def test_hold_competes_for_cumulative_cold_storage(data):
    # Alpha stores 100 L in cold_a from production end; beta's 100 L hold in cold_a overlaps it.
    data["offers"][1]["holds"][0]["resource_id"] = "cold_a"
    result = solve(data)
    assert result["allocations"] == {"program_alpha": "slot_alpha"}
    assert "COLD_CAPACITY_CONFLICT" in codes(result)
    res(data, "cold_a")["capacity_liters"] = 200
    assert len(solve(data)["allocations"]) == 2
    data["reservations"] = [{"reservation_id": "external_cold", "resource_id": "cold_a",
                             "start": PRODUCTION_END, "end": HOLD_END, "volume_liters": 50}]
    assert len(solve(data)["allocations"]) == 1


def test_hold_then_transit_leg(data):
    # Formulation and storage at another site: hold at the reactor's site, then ship.
    res(data, "form_b")["facility_id"] = "form_site"
    res(data, "cold_b")["facility_id"] = "form_site"
    arrival = "2027-02-11T00:00:00+00:00"
    offer = data["offers"][1]
    offer["transit_legs"] = [{"to_step": "formulation", "start": HOLD_END, "end": arrival, "min_hours": 24,
                              "temperature_min_c": -90, "temperature_max_c": -60, "evidence": dict(EVIDENCE)}]
    offer["formulation_window"] = {"start": arrival, "end": "2027-02-13T00:00:00+00:00"}
    offer["cold_window"] = {"start": "2027-02-13T00:00:00+00:00", "end": STORAGE_END}
    assert "program_beta" in solve(data)["allocations"]
    offer["transit_legs"][0]["start"] = PRODUCTION_END       # the leg must leave at the hold's end
    assert "TRANSIT_TIMING_MISMATCH" in codes(solve(data))


def test_input_order_is_irrelevant(data):
    result = solve(data)
    data["resources"].reverse(); data["offers"].reverse(); data["demands"].reverse()
    assert solve(data) == result


def test_schema_rejects_duplicate_holds_and_unknown_steps(data):
    data["offers"][1]["holds"].append(hold())
    with pytest.raises(ValidationError):
        Plan.model_validate(data)
    data["offers"][1]["holds"] = [hold(before_step="production")]
    with pytest.raises(ValidationError):
        Plan.model_validate(data)
    data["offers"][1]["holds"] = [hold(end=PRODUCTION_END)]
    with pytest.raises(ValidationError):
        Plan.model_validate(data)
