import pytest
from pydantic import ValidationError

from open_readiness_fsm.operating_state import (
    ILLUSTRATIVE_STATE_PARAMETERS,
    InvalidOperatingTransitionError,
    OperatingState as S,
    OperatingStateMachine,
    OperatingTransition,
    VALID_TRANSITIONS,
)

AUTH = dict(authorised_by="synthetic_director", reason="test")


def test_transition_table_matches_the_design_diagram():
    edges = {(a, b) for a, nexts in VALID_TRANSITIONS.items() for b in nexts}
    assert edges == {
        (S.ROUTINE_READINESS, S.ENHANCED_ASSESSMENT),
        (S.ENHANCED_ASSESSMENT, S.ROUTINE_READINESS),
        (S.ENHANCED_ASSESSMENT, S.STANDBY),
        (S.STANDBY, S.ROUTINE_READINESS),
        (S.STANDBY, S.ACTIVATED_RESPONSE),
        (S.ACTIVATED_RESPONSE, S.RECOVERY),
        (S.RECOVERY, S.ROUTINE_READINESS),
    }


def test_full_cycle_is_logged_in_order():
    seen = []
    fsm = OperatingStateMachine(on_transition=seen.append)
    path = [S.ENHANCED_ASSESSMENT, S.STANDBY, S.ACTIVATED_RESPONSE, S.RECOVERY, S.ROUTINE_READINESS]
    for day, state in zip([-14, -3, 0, 60.5, 90], path):
        fsm.transition_to(state, day=day, authorised_by="synthetic_director", reason=f"to {state.value}",
                          proposed_by="synthetic_agent")
    assert fsm.current_state == S.ROUTINE_READINESS
    assert [e.to_state for e in fsm.audit_log] == path
    assert seen == fsm.audit_log
    assert fsm.audit_log[2].trigger == "Day 0 declared"
    assert all(e.proposed_by == "synthetic_agent" for e in fsm.audit_log)


def test_illegal_jump_names_permitted_states_and_has_no_side_effects():
    seen = []
    fsm = OperatingStateMachine(on_transition=seen.append)
    with pytest.raises(InvalidOperatingTransitionError, match="Permitted next states: \\['ENHANCED_ASSESSMENT'\\]"):
        fsm.transition_to(S.ACTIVATED_RESPONSE, day=0, **AUTH)
    assert fsm.current_state == S.ROUTINE_READINESS
    assert fsm.audit_log == [] and seen == []


@pytest.mark.parametrize("who", ["", "   ", None])
def test_missing_authoriser_is_rejected(who):
    fsm = OperatingStateMachine()
    with pytest.raises(ValueError, match="authorised_by"):
        fsm.transition_to(S.ENHANCED_ASSESSMENT, day=-14, authorised_by=who, reason="signal")
    assert fsm.current_state == S.ROUTINE_READINESS and fsm.audit_log == []


def test_missing_reason_is_rejected():
    fsm = OperatingStateMachine()
    with pytest.raises(ValueError, match="reason"):
        fsm.transition_to(S.ENHANCED_ASSESSMENT, day=-14, authorised_by="synthetic_director", reason=" ")
    assert fsm.audit_log == []


def test_time_may_not_go_backwards_and_rejection_has_no_side_effects():
    seen = []
    fsm = OperatingStateMachine(on_transition=seen.append)
    fsm.transition_to(S.ENHANCED_ASSESSMENT, day=-3, **AUTH)
    with pytest.raises(InvalidOperatingTransitionError, match="earlier than the previous"):
        fsm.transition_to(S.STANDBY, day=-3.5, **AUTH)
    assert fsm.current_state == S.ENHANCED_ASSESSMENT
    assert len(fsm.audit_log) == 1 and len(seen) == 1
    fsm.transition_to(S.STANDBY, day=-3, **AUTH)  # same day is allowed
    assert fsm.current_state == S.STANDBY


def test_non_finite_day_is_rejected():
    fsm = OperatingStateMachine()
    with pytest.raises(ValueError, match="finite"):
        fsm.transition_to(S.ENHANCED_ASSESSMENT, day=float("nan"), **AUTH)
    assert fsm.audit_log == []


@pytest.mark.parametrize("via", [S.ENHANCED_ASSESSMENT, S.STANDBY])
def test_stand_down_paths_are_logged_with_rationale(via):
    fsm = OperatingStateMachine()
    fsm.transition_to(S.ENHANCED_ASSESSMENT, day=-20, **AUTH)
    if via == S.STANDBY:
        fsm.transition_to(S.STANDBY, day=-10, **AUTH)
    fsm.transition_to(S.ROUTINE_READINESS, day=-5, authorised_by="synthetic_director",
                      reason="Signal not corroborated; false alarm.")
    last = fsm.audit_log[-1]
    assert fsm.current_state == S.ROUTINE_READINESS
    assert last.from_state == via and last.reason == "Signal not corroborated; false alarm."
    assert "stand-down" in last.trigger


def test_audit_log_is_a_copy_and_entries_are_frozen():
    fsm = OperatingStateMachine()
    fsm.transition_to(S.ENHANCED_ASSESSMENT, day=-1, **AUTH)
    fsm.audit_log.clear()
    assert len(fsm.audit_log) == 1
    with pytest.raises(ValidationError):
        fsm.audit_log[0].day = 5
    with pytest.raises(ValidationError):
        OperatingTransition(day=0, from_state=S.STANDBY, to_state=S.ACTIVATED_RESPONSE, trigger="t",
                            authorised_by="x", reason="r", extra_field=1)


def test_parameter_table_covers_every_state():
    assert set(ILLUSTRATIVE_STATE_PARAMETERS) == set(S)
    fsm = OperatingStateMachine()
    assert fsm.parameters == ILLUSTRATIVE_STATE_PARAMETERS[S.ROUTINE_READINESS]
    with pytest.raises(ValueError, match="parameters missing"):
        OperatingStateMachine(parameters={S.ROUTINE_READINESS: ILLUSTRATIVE_STATE_PARAMETERS[S.ROUTINE_READINESS]})
