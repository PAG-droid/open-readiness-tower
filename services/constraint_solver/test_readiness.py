from copy import deepcopy
import json

import pytest
from pydantic import ValidationError

from open_readiness_schemas.planning import Plan
from services.constraint_solver.readiness import solve_plan
from simulation.readiness_benchmark.run_benchmark import FIXTURES, render, run_suite


@pytest.fixture
def data():
    return json.loads((FIXTURES / "06_successful_recovery.json").read_text())["checkpoints"][0]["plan"]


def solve(data):
    return solve_plan(Plan.model_validate(data))


def codes(result, candidate="program_beta", slot="slot_beta"):
    return {reason["code"] for item in result["assessments"]
            if item["candidate_id"] == candidate and item["slot_id"] == slot
            for reason in item["reasons"]}


def test_six_benchmarks_and_retained_proposal():
    report = run_suite()
    assert len(report["cases"]) == 6
    recovery = report["cases"][-1]["checkpoints"]
    assert [len(item["result"]["allocations"]) for item in recovery] == [2, 1, 1, 2]
    assert recovery[0]["proposals"] == []
    assert recovery[1]["proposals"] == recovery[-1]["proposals"]
    assert recovery[-1]["proposals"][0]["state"] == "PROPOSED"
    assert len([event for item in recovery for event in item["audit"]]) == 1
    assert all(not item["result"]["human_authorization"] for item in recovery)


def test_different_equipment_same_facility_is_allowed(data):
    assert len({r["facility_id"] for r in data["resources"]}) == 1
    assert len(solve(data)["allocations"]) == 2


def test_alias_slots_cannot_double_book_and_input_order_is_irrelevant(data):
    data["offers"][1]["resource_id"] = "reactor_a"
    result = solve(data)
    assert result["allocations"] == {"program_alpha": "slot_alpha"}
    assert "SHARED_EQUIPMENT_COLLISION" in codes(result)
    data["offers"].reverse(); data["demands"].reverse(); data["resources"].reverse()
    assert solve(data) == result


def test_adjacent_slots_can_share_equipment(data):
    a, b = data["offers"][:2]
    b["resource_id"] = a["resource_id"]
    b["start"], b["end"] = a["end"], "2027-02-19T00:00:00+00:00"
    b["cold_window"] = {"start": b["end"], "end": "2027-02-24T00:00:00+00:00"}
    assert len(solve(data)["allocations"]) == 2


@pytest.mark.parametrize("start,end,expected", [
    ("2027-02-01T00:00:00Z", "2027-02-02T00:00:00Z", 1),
    ("2027-02-09T00:00:00Z", "2027-02-10T00:00:00Z", 2),
])
def test_existing_reservations_and_half_open_boundary(data, start, end, expected):
    data["reservations"] = [{"reservation_id": "external", "resource_id": "reactor_b", "start": start, "end": end}]
    result = solve(data)
    assert len(result["allocations"]) == expected
    if expected == 1:
        assert "EXISTING_COMMITMENT" in codes(result)


def test_shared_cold_storage_is_cumulative_not_per_offer(data):
    data["offers"][1]["cold_resource_id"] = "cold_a"
    result = solve(data)
    assert len(result["allocations"]) == 1
    assert "COLD_CAPACITY_CONFLICT" in codes(result)
    data["resources"][3]["capacity_liters"] = 200
    assert len(solve(data)["allocations"]) == 2
    data["reservations"] = [{"reservation_id": "external_cold", "resource_id": "cold_a",
                             "start": data["offers"][0]["cold_window"]["start"],
                             "end": data["offers"][0]["cold_window"]["end"], "volume_liters": 50}]
    assert len(solve(data)["allocations"]) == 1


def test_existing_overload_is_reported_and_blocks_new_usage(data):
    window = data["offers"][1]["cold_window"]
    data["reservations"] = [{"reservation_id": "overload", "resource_id": "cold_b", **window, "volume_liters": 200}]
    result = solve(data)
    assert len(result["allocations"]) == 1
    assert result["warnings"]
    assert "COLD_CAPACITY_CONFLICT" in codes(result)


@pytest.mark.parametrize("field,value", [("earliest_start", "2027-02-01T00:00:00Z"),
                                         ("latest_end", "2027-02-01T00:00:00Z"),
                                         ("production_hours", 500)])
def test_demand_timing_is_enforced(data, field, value):
    data["demands"][1][field] = value
    assert "TIMING_MISMATCH" in codes(solve(data))


def test_started_slots_are_not_new_allocations(data):
    data["as_of"] = "2027-02-01T00:00:00Z"
    assert not solve(data)["allocations"]


@pytest.mark.parametrize("mutation,expected", [
    (lambda d: d["offers"][1].update(resource_id=None), "MISSING_RESOURCE"),
    (lambda d: d["offers"][1].update(evidence=None), "MISSING_EVIDENCE"),
    (lambda d: d["offers"][1].update(cold_resource_id=None), "MISSING_COLD_CHAIN"),
    (lambda d: d["demands"][1].update(cold_volume_liters=None), "MISSING_COLD_CHAIN"),
    (lambda d: d["resources"][4].update(temperature_min_c=None), "MISSING_TEMPERATURE"),
    (lambda d: d["offers"][1]["evidence"].update(observed_at="2026-12-02T00:00:00Z"), "FUTURE_EVIDENCE"),
])
def test_unknowns_never_become_available(data, mutation, expected):
    mutation(data)
    result = solve(data)
    assert result["unresolved"] == [{"candidate_id": "program_beta", "state": "UNKNOWN"}]
    assert expected in codes(result)


def test_storage_temperature_and_immediate_transfer(data):
    data["resources"][4]["temperature_min_c"] = -25
    assert "COLD_TEMPERATURE_MISMATCH" in codes(solve(data))
    data["offers"][1]["cold_window"]["start"] = "2027-02-10T00:00:00Z"
    assert "COLD_TIMING_MISMATCH" in codes(solve(data))


def test_evidence_must_cover_use_and_expiry_equality_is_expired(data):
    evidence = data["offers"][1]["evidence"]
    evidence["valid_until"] = data["as_of"]
    assert "EXPIRED_COMMITMENT" in codes(solve(data))
    evidence["valid_until"] = data["offers"][1]["start"]
    assert "INSUFFICIENT_VALIDITY" in codes(solve(data))
    evidence["valid_until"] = data["offers"][1]["end"]
    assert len(solve(data)["allocations"]) == 2


@pytest.mark.parametrize("mutation", [
    lambda d: d["resources"].append(deepcopy(d["resources"][0])),
    lambda d: d["demands"][0].update(volume_liters=float("nan")),
    lambda d: d["offers"][0].update(end=d["offers"][0]["start"]),
    lambda d: d["resources"][3].update(temperature_min_c=10, temperature_max_c=-10),
    lambda d: d.update(undeclared="ignore me"),
    lambda d: d["reservations"].append({"reservation_id": "bad", "resource_id": "missing", "start": d["horizon_start"], "end": d["horizon_end"]}),
])
def test_invalid_inputs_are_rejected(data, mutation):
    mutation(data)
    with pytest.raises(ValidationError):
        Plan.model_validate(data)


def test_empty_offers_and_resources_are_unknown(data):
    data["offers"] = []; data["resources"] = []
    result = solve(data)
    assert len(result["unresolved"]) == 2
    assert all(row["state"] == "UNKNOWN" for row in result["unresolved"])


def test_missing_reservation_inventory_is_not_assumed_empty(data):
    del data["reservation_inventory_complete"]
    result = solve(data)
    assert not result["allocations"]
    assert "UNKNOWN_RESERVATIONS" in codes(result)


def test_timestamp_offsets_normalize(data):
    original = solve(data)
    data["offers"][1]["start"] = "2027-01-30T01:00:00+01:00"
    assert solve(data) == original


def test_report_escapes_html_script_breakout():
    html = render({"cases": [], "note": "</script><script>alert('x')</script>"})
    assert "</script><script>alert" not in html
    assert "\\u003c/script\\u003e" in html
