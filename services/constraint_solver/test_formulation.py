"""Opt-in formulation step in the strict fixed-window planner (synthetic only)."""

import json

import pytest
from pydantic import ValidationError

from open_readiness_schemas.planning import Plan
from services.constraint_solver.readiness import solve_plan
from simulation.readiness_benchmark.run_benchmark import FIXTURES

EVIDENCE = {"digest": "a" * 64, "observed_at": "2026-12-01T00:00:00+00:00",
            "valid_until": "2027-03-12T00:00:00+00:00"}
PRODUCTION_END = "2027-02-09T00:00:00+00:00"
FORMULATION_END = "2027-02-11T00:00:00+00:00"


def line(resource_id, platforms=("MRNA", "VIRAL_VECTOR"), **overrides):
    record = {"resource_id": resource_id, "facility_id": "synthetic_site", "kind": "FORMULATION_LINE",
              "capacity_liters": 2500, "start": "2026-12-01T00:00:00+00:00",
              "end": "2027-03-11T00:00:00+00:00", "status": "AVAILABLE", "evidence": dict(EVIDENCE),
              "platforms": list(platforms) if platforms is not None else None}
    return record | overrides


@pytest.fixture
def data():
    """Recovery plan with formulation required for both programmes on separate lines."""
    plan = json.loads((FIXTURES / "06_successful_recovery.json").read_text())["checkpoints"][0]["plan"]
    plan["resources"] += [line("form_a"), line("form_b")]
    for demand in plan["demands"]:
        demand |= {"formulation_required": True, "formulation_hours": 48}
    for offer, resource in zip(plan["offers"][:2], ("form_a", "form_b")):
        offer |= {"formulation_resource_id": resource,
                  "formulation_window": {"start": PRODUCTION_END, "end": FORMULATION_END}}
        offer["cold_window"] = {"start": FORMULATION_END, "end": "2027-02-16T00:00:00+00:00"}
    return plan


def solve(plan):
    return solve_plan(Plan.model_validate(plan))


def codes(result, candidate="program_beta", slot="slot_beta"):
    return {reason["code"] for item in result["assessments"]
            if item["candidate_id"] == candidate and item["slot_id"] == slot
            for reason in item["reasons"]}


def test_off_by_default_and_existing_plans_unchanged():
    plan = json.loads((FIXTURES / "06_successful_recovery.json").read_text())["checkpoints"][0]["plan"]
    parsed = Plan.model_validate(plan)
    assert all(d.formulation_required is False for d in parsed.demands)
    assert len(solve_plan(parsed)["allocations"]) == 2


def test_production_formulation_storage_chain_allocates(data):
    result = solve(data)
    assert result["allocations"] == {"program_alpha": "slot_alpha", "program_beta": "slot_beta"}


def test_storage_must_follow_formulation_not_production(data):
    data["offers"][1]["cold_window"] = {"start": PRODUCTION_END, "end": "2027-02-14T00:00:00+00:00"}
    result = solve(data)
    assert "program_beta" not in result["allocations"]
    assert "COLD_TIMING_MISMATCH" in codes(result)


@pytest.mark.parametrize("window", [
    {"start": "2027-02-10T00:00:00+00:00", "end": "2027-02-12T00:00:00+00:00"},  # gap after production
    {"start": PRODUCTION_END, "end": "2027-02-10T00:00:00+00:00"},              # shorter than 48 h
])
def test_formulation_timing(data, window):
    data["offers"][1]["formulation_window"] = window
    data["offers"][1]["cold_window"] = {"start": window["end"], "end": "2027-02-16T00:00:00+00:00"}
    result = solve(data)
    assert "program_beta" not in result["allocations"]
    assert "FORMULATION_TIMING_MISMATCH" in codes(result)


def test_shared_formulation_line_cannot_be_double_booked(data):
    data["offers"][1]["formulation_resource_id"] = "form_a"
    result = solve(data)
    assert len(result["allocations"]) == 1
    loser = next(c for c in ("program_alpha", "program_beta") if c not in result["allocations"])
    slot = {"program_alpha": "slot_alpha", "program_beta": "slot_beta"}[loser]
    assert "SHARED_EQUIPMENT_COLLISION" in codes(result, loser, slot)


def test_existing_reservation_on_formulation_line_blocks(data):
    data["reservations"] = [{"reservation_id": "held", "resource_id": "form_b",
                             "start": "2027-02-10T00:00:00+00:00", "end": "2027-02-12T00:00:00+00:00"}]
    result = solve(data)
    assert "program_beta" not in result["allocations"]
    assert "EXISTING_COMMITMENT" in codes(result)


def test_platform_mismatch_blocks_and_unknown_platforms_stay_unknown(data):
    data["resources"][-1]["platforms"] = ["MRNA"]
    result = solve(data)
    assert "FORMULATION_PLATFORM_MISMATCH" in codes(result)
    assert next(u for u in result["unresolved"] if u["candidate_id"] == "program_beta")["state"] == "BLOCKED"

    data["resources"][-1]["platforms"] = None
    result = solve(data)
    assert "MISSING_FORMULATION_PLATFORM" in codes(result)
    assert next(u for u in result["unresolved"] if u["candidate_id"] == "program_beta")["state"] == "UNKNOWN"


def test_missing_formulation_inputs_are_unknown_not_guessed(data):
    del data["offers"][1]["formulation_window"]
    result = solve(data)
    assert codes(result) >= {"MISSING_FORMULATION"}
    assert "COLD_TIMING_MISMATCH" not in codes(result)
    assert next(u for u in result["unresolved"] if u["candidate_id"] == "program_beta")["state"] == "UNKNOWN"


def test_capacity_kind_evidence_and_status_are_checked(data):
    form_b = data["resources"][-1]
    form_b["capacity_liters"] = 500
    assert "FORMULATION_CAPACITY" in codes(solve(data))
    form_b["capacity_liters"] = 2500
    form_b["evidence"]["valid_until"] = "2027-02-10T00:00:00+00:00"
    assert "INSUFFICIENT_VALIDITY" in codes(solve(data))
    form_b["evidence"]["valid_until"] = EVIDENCE["valid_until"]
    form_b["status"] = "UNAVAILABLE"
    assert "RESOURCE_UNAVAILABLE" in codes(solve(data))
    data["offers"][1]["formulation_resource_id"] = "cold_b"
    assert "WRONG_RESOURCE_KIND" in codes(solve(data))


def test_formulation_line_is_not_accepted_as_a_bioreactor(data):
    data["offers"][1]["resource_id"] = "form_b"
    assert "WRONG_RESOURCE_KIND" in codes(solve(data))


def test_input_order_is_irrelevant(data):
    result = solve(data)
    data["resources"].reverse(); data["offers"].reverse(); data["demands"].reverse()
    assert solve(data) == result


def test_formulation_reservation_needs_no_volume_and_unknown_kind_is_rejected(data):
    data["reservations"] = [{"reservation_id": "held", "resource_id": "form_a",
                             "start": "2027-01-01T00:00:00+00:00", "end": "2027-01-02T00:00:00+00:00"}]
    Plan.model_validate(data)
    data["resources"][-1]["kind"] = "FILL_LINE"
    with pytest.raises(ValidationError):
        Plan.model_validate(data)
