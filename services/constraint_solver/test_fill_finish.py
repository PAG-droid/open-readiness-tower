"""Opt-in fill-finish step in the strict fixed-window planner (synthetic only)."""

import json

import pytest

from open_readiness_schemas.planning import Plan
from services.constraint_solver.readiness import solve_plan
from simulation.readiness_benchmark.run_benchmark import FIXTURES

EVIDENCE = {"digest": "a" * 64, "observed_at": "2026-12-01T00:00:00+00:00",
            "valid_until": "2027-03-12T00:00:00+00:00"}
PRODUCTION_END = "2027-02-09T00:00:00+00:00"
FORMULATION_END = "2027-02-11T00:00:00+00:00"
FILL_END = "2027-02-13T00:00:00+00:00"


def line(resource_id, kind, platforms=("MRNA", "VIRAL_VECTOR"), **overrides):
    record = {"resource_id": resource_id, "facility_id": "synthetic_site", "kind": kind,
              "capacity_liters": 2500, "start": "2026-12-01T00:00:00+00:00",
              "end": "2027-03-11T00:00:00+00:00", "status": "AVAILABLE", "evidence": dict(EVIDENCE),
              "platforms": list(platforms) if platforms is not None else None}
    return record | overrides


def base_plan():
    return json.loads((FIXTURES / "06_successful_recovery.json").read_text())["checkpoints"][0]["plan"]


@pytest.fixture
def data():
    """Recovery plan: production -> formulation -> fill-finish -> storage, separate lines per programme."""
    plan = base_plan()
    plan["resources"] += [line("form_a", "FORMULATION_LINE"), line("form_b", "FORMULATION_LINE"),
                          line("fill_a", "FILL_FINISH_LINE", capacity_liters=300),
                          line("fill_b", "FILL_FINISH_LINE", capacity_liters=300)]
    for demand in plan["demands"]:
        demand |= {"formulation_required": True, "formulation_hours": 48,
                   "fill_finish_required": True, "fill_finish_hours": 36, "fill_volume_liters": 200}
    for offer, suffix in zip(plan["offers"][:2], ("a", "b")):
        offer |= {"formulation_resource_id": f"form_{suffix}",
                  "formulation_window": {"start": PRODUCTION_END, "end": FORMULATION_END},
                  "fill_finish_resource_id": f"fill_{suffix}",
                  "fill_finish_window": {"start": FORMULATION_END, "end": FILL_END},
                  "cold_window": {"start": FILL_END, "end": "2027-02-18T00:00:00+00:00"}}
    return plan


def solve(plan):
    return solve_plan(Plan.model_validate(plan))


def codes(result, candidate="program_beta", slot="slot_beta"):
    return {reason["code"] for item in result["assessments"]
            if item["candidate_id"] == candidate and item["slot_id"] == slot
            for reason in item["reasons"]}


def state(result, candidate="program_beta"):
    return next(u["state"] for u in result["unresolved"] if u["candidate_id"] == candidate)


def test_off_by_default():
    parsed = Plan.model_validate(base_plan())
    assert all(d.fill_finish_required is False for d in parsed.demands)
    assert len(solve_plan(parsed)["allocations"]) == 2


def test_full_chain_allocates(data):
    assert solve(data)["allocations"] == {"program_alpha": "slot_alpha", "program_beta": "slot_beta"}


def test_fill_finish_without_formulation_follows_production(data):
    for demand in data["demands"]:
        demand["formulation_required"] = False
    for offer in data["offers"][:2]:
        offer["fill_finish_window"] = {"start": PRODUCTION_END, "end": "2027-02-11T00:00:00+00:00"}
        offer["cold_window"] = {"start": "2027-02-11T00:00:00+00:00", "end": "2027-02-16T00:00:00+00:00"}
    assert len(solve(data)["allocations"]) == 2


def test_fill_must_follow_formulation_and_storage_must_follow_fill(data):
    data["offers"][1]["fill_finish_window"] = {"start": PRODUCTION_END, "end": FORMULATION_END}
    data["offers"][1]["cold_window"]["start"] = FORMULATION_END
    assert "FILL_FINISH_TIMING_MISMATCH" in codes(solve(data))

    plan = data
    plan["offers"][1]["fill_finish_window"] = {"start": FORMULATION_END, "end": FILL_END}
    plan["offers"][1]["cold_window"]["start"] = FORMULATION_END   # storage starts before fill ends
    result = solve(plan)
    assert "COLD_TIMING_MISMATCH" in codes(result)
    detail = next(r["detail"] for item in result["assessments"] if item["slot_id"] == "slot_beta"
                  for r in item["reasons"] if r["code"] == "COLD_TIMING_MISMATCH")
    assert "fill-finish end" in detail


def test_short_fill_is_a_timing_mismatch(data):
    data["offers"][1]["fill_finish_window"]["end"] = "2027-02-12T00:00:00+00:00"   # 24 h < 36 h
    data["offers"][1]["cold_window"]["start"] = "2027-02-12T00:00:00+00:00"
    assert "FILL_FINISH_TIMING_MISMATCH" in codes(solve(data))


def test_shared_fill_line_collides_and_reservation_blocks(data):
    data["offers"][1]["fill_finish_resource_id"] = "fill_a"
    result = solve(data)
    assert len(result["allocations"]) == 1
    loser = next(c for c in ("program_alpha", "program_beta") if c not in result["allocations"])
    assert "SHARED_EQUIPMENT_COLLISION" in codes(result, loser, {"program_alpha": "slot_alpha",
                                                                 "program_beta": "slot_beta"}[loser])
    data["offers"][1]["fill_finish_resource_id"] = "fill_b"
    data["reservations"] = [{"reservation_id": "held", "resource_id": "fill_b",
                             "start": "2027-02-12T00:00:00+00:00", "end": "2027-02-14T00:00:00+00:00"}]
    assert "EXISTING_COMMITMENT" in codes(solve(data))


def test_fill_volume_is_stated_not_inferred(data):
    data["resources"][-1]["capacity_liters"] = 150          # below the 200 L drug-product volume
    assert "FILL_FINISH_CAPACITY" in codes(solve(data))
    data["resources"][-1]["capacity_liters"] = 300
    del data["demands"][1]["fill_volume_liters"]             # never derived from the 1,000 L of drug substance
    result = solve(data)
    assert "MISSING_FILL_FINISH" in codes(result) and state(result) == "UNKNOWN"
    assert "COLD_TIMING_MISMATCH" not in codes(result)


def test_platform_mismatch_blocks_and_unknown_platforms_stay_unknown(data):
    data["resources"][-1]["platforms"] = ["MRNA"]
    result = solve(data)
    assert "FILL_FINISH_PLATFORM_MISMATCH" in codes(result) and state(result) == "BLOCKED"
    data["resources"][-1]["platforms"] = None
    result = solve(data)
    assert "MISSING_FILL_FINISH_PLATFORM" in codes(result) and state(result) == "UNKNOWN"


def test_unknown_formulation_does_not_make_fill_timing_a_blocker(data):
    del data["offers"][1]["formulation_window"]
    result = solve(data)
    assert "MISSING_FORMULATION" in codes(result)
    assert "FILL_FINISH_TIMING_MISMATCH" not in codes(result)
    assert state(result) == "UNKNOWN"


def test_kinds_are_not_interchangeable(data):
    data["offers"][1]["fill_finish_resource_id"] = "form_b"
    assert "WRONG_RESOURCE_KIND" in codes(solve(data))


def test_evidence_and_status_are_checked(data):
    fill_b = data["resources"][-1]
    fill_b["evidence"]["valid_until"] = "2027-02-12T00:00:00+00:00"
    assert "INSUFFICIENT_VALIDITY" in codes(solve(data))
    fill_b["evidence"]["valid_until"] = EVIDENCE["valid_until"]
    fill_b["status"] = "UNAVAILABLE"
    assert "RESOURCE_UNAVAILABLE" in codes(solve(data))


def test_input_order_is_irrelevant(data):
    result = solve(data)
    data["resources"].reverse(); data["offers"].reverse(); data["demands"].reverse()
    assert solve(data) == result
