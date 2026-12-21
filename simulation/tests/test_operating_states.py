from pathlib import Path
import sys

import pytest
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from open_readiness_fsm.operating_state import OperatingState as S  # noqa: E402
from open_readiness_schemas.outbreak import ScenarioTiming  # noqa: E402
from services.evidence_record.ledger import EvidenceLedger  # noqa: E402
from simulation.scenarios.generator import generate_scenario, load_axes  # noqa: E402
from simulation.twin.operating_states import (  # noqa: E402
    OperatingPolicy,
    ledger_recorder,
    load_policy,
    plan_from_scenario,
)


def _scenario(signal, trigger=None):
    scenario, _ = generate_scenario(load_axes(), seed=7, replicate=0, node_ids=["VP-01"])
    return scenario.model_copy(update={"timing": ScenarioTiming(signal=signal, enhanced_assessment_trigger=trigger)})


def _path(transitions):
    return [(t.day, t.from_state, t.to_state) for t in transitions]


def test_enhanced_assessment_trigger_drives_routine_enhanced_standby_activated():
    plan = plan_from_scenario(_scenario("enhanced_assessment_14d", -14), load_policy())
    assert _path(plan) == [
        (-14.0, S.ROUTINE_READINESS, S.ENHANCED_ASSESSMENT),
        (-3.0, S.ENHANCED_ASSESSMENT, S.STANDBY),
        (0.0, S.STANDBY, S.ACTIVATED_RESPONSE),
    ]
    assert {t.authorised_by for t in plan} == {"synthetic_incident_director"}
    assert {t.proposed_by for t in plan} == {"synthetic_signal_agent"}


def test_cold_day0_escalates_in_order_on_day0_with_no_warning_reason():
    plan = plan_from_scenario(_scenario("cold_day0"))
    assert _path(plan) == [
        (0.0, S.ROUTINE_READINESS, S.ENHANCED_ASSESSMENT),
        (0.0, S.ENHANCED_ASSESSMENT, S.STANDBY),
        (0.0, S.STANDBY, S.ACTIVATED_RESPONSE),
    ]
    assert all("no prior warning" in t.reason for t in plan)


def test_standby_escalation_without_trigger_passes_through_enhanced_on_standby_day():
    plan = plan_from_scenario(_scenario("standby_escalation"))
    assert [t.day for t in plan] == [-3.0, -3.0, 0.0]
    assert [t.to_state for t in plan] == [S.ENHANCED_ASSESSMENT, S.STANDBY, S.ACTIVATED_RESPONSE]


def test_late_trigger_moves_standby_to_the_trigger_day():
    plan = plan_from_scenario(_scenario("enhanced_assessment_14d", -2))
    assert [t.day for t in plan] == [-2.0, -2.0, 0.0]


def test_response_end_day_adds_recovery_and_must_follow_day0():
    plan = plan_from_scenario(_scenario("cold_day0"), response_end_day=75)
    assert _path(plan)[-1] == (75.0, S.ACTIVATED_RESPONSE, S.RECOVERY)
    with pytest.raises(ValueError, match="after the Day 0"):
        plan_from_scenario(_scenario("cold_day0"), response_end_day=0)
    policy = load_policy().model_copy(update={"default_response_end_day": 90.0})
    assert plan_from_scenario(_scenario("cold_day0"), policy)[-1].day == 90.0


def test_cold_day0_with_a_trigger_is_refused():
    with pytest.raises(ValueError, match="cold_day0"):
        plan_from_scenario(_scenario("cold_day0", -14))


def test_policy_fixture_is_strict_and_synthetic():
    policy = load_policy()
    assert policy.synthetic_only is True and policy.standby_lead_days < 0
    data = policy.model_dump()
    with pytest.raises(ValidationError):
        OperatingPolicy(**dict(data, standby_lead_days=3))
    with pytest.raises(ValidationError):
        OperatingPolicy(**dict(data, authorised_by=""))
    with pytest.raises(ValidationError):
        OperatingPolicy(**dict(data, unexpected=1))


def test_transitions_recorded_as_simulated_rows_leave_readiness_at_zero():
    scenario = _scenario("enhanced_assessment_14d", -14)
    with EvidenceLedger() as ledger:
        plan = plan_from_scenario(scenario, on_transition=ledger_recorder(ledger, scenario.scenario_id),
                                  response_end_day=60)
        rows = ledger.rows("transition")
        assert len(rows) == len(plan) == 4
        assert {r.provenance for r in rows} == {"simulated"}
        assert {r.scenario_id for r in rows} == {scenario.scenario_id}
        assert all(r.body["machine"] == "operating_state" for r in rows)
        assert [r.body["to_state"] for r in rows] == [t.to_state.value for t in plan]
        assert ledger.verify_chain() == 4
        assert ledger.readiness_metric().verified_actions == 0
