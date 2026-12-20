import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from services.constraint_solver.critical_path import (
    ActivityGraph,
    ResourceState,
    solve,
    spof_sweep,
)

FIXTURE = Path(__file__).resolve().parents[2] / "simulation/fixtures/activity_graphs/reference_100d.json"


@pytest.fixture(scope="module")
def graph():
    return ActivityGraph.model_validate_json(FIXTURE.read_text(encoding="utf-8"))


def raw():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_reference_example_gmp_lot_is_67_days_with_the_expected_chain(graph):
    gmp = solve(graph).milestones["days_to_first_gmp_lot"]
    assert gmp.feasible and gmp.days == 67
    assert gmp.critical_chain == [
        "seq_available", "antigen_design", "platform_selection", "process_setup",
        "ctm_manufacture", "analytical_release", "gmp_lot_released",
    ]


def test_reference_example_eua_is_max_of_branches_plus_review(graph):
    result = solve(graph)
    assert result.activities["regulatory_dossier_assembly"].finish_day == 61
    eua = result.milestones["days_to_eua_dossier"]
    assert eua.days == 72
    assert eua.critical_chain[-2:] == ["gmp_lot_released", "eua_dossier_ready"]


def test_redundant_site_is_not_a_spof_but_the_only_site_is(graph):
    both = spof_sweep(graph, milestone="days_to_first_gmp_lot")
    assert not [s for s in both if s.resource.startswith("mrna_site")]

    one_site = ResourceState(unavailable=["mrna_site_b"])
    spofs = spof_sweep(graph, one_site, milestone="days_to_first_gmp_lot")
    site = [s for s in spofs if s.resource == "mrna_site_a"]
    assert site and site[0].kind == "infeasible" and site[0].mode == "removed"


def test_single_source_resources_are_infeasibility_spofs(graph):
    resources = {s.resource for s in spof_sweep(graph, milestone="days_to_first_gmp_lot")}
    assert {"excipient_single_source", "qc_assays", "fill_finish_capacity", "design_capability"} <= resources
    # Off-path for the GMP lot: tech transfer and the dossier do not gate it.
    assert not {"tech_transfer_capacity", "regulatory_interaction", "nra_review"} & resources


def test_excipient_shock_is_late_spof_only_when_it_crosses_the_window(graph):
    mild = spof_sweep(graph, milestone="days_to_first_gmp_lot", degradations={"excipient_single_source": 2.5})
    assert not [s for s in mild if s.mode == "degraded"]  # CTM 52.5 d -> lot 98.5 d, inside 100

    severe = spof_sweep(graph, milestone="days_to_first_gmp_lot", degradations={"excipient_single_source": 3.0})
    (shock,) = [s for s in severe if s.mode == "degraded"]
    assert shock.kind == "late" and shock.alt_days == 109 and shock.delta_days == 42 and shock.factor == 3.0


def test_multiplier_uses_the_best_available_alternative(graph):
    state = ResourceState(multipliers={"mrna_site_a": 2.0})
    assert solve(graph, state).activities["process_setup"].effective_duration_days == 14
    slow_both = ResourceState(multipliers={"mrna_site_a": 2.0, "mrna_site_b": 1.5})
    assert solve(graph, slow_both).activities["process_setup"].effective_duration_days == 21


def test_infeasibility_propagates_and_is_explained(graph):
    result = solve(graph, ResourceState(unavailable=["qc_assays"]))
    assert not result.activities["analytical_release"].feasible
    assert result.activities["analytical_release"].blocked_by == ["requires one of: qc_assays"]
    assert result.activities["gmp_lot_released"].blocked_by == ["predecessor analytical_release infeasible"]
    assert not result.milestones["days_to_eua_dossier"].feasible
    assert result.milestones["days_to_eua_dossier"].critical_chain == []
    assert result.activities["regulatory_dossier_assembly"].feasible  # unaffected branch


def test_already_late_baseline_is_not_blamed_on_one_resource(graph):
    slow = ResourceState(multipliers={"qc_assays": 5.0})  # analytical release 50 d -> lot 107 d
    assert solve(graph, slow).milestones["days_to_first_gmp_lot"].days == 107
    assert spof_sweep(graph, slow, milestone="days_to_first_gmp_lot") == []


def test_solve_is_deterministic_and_order_independent(graph):
    shuffled = raw()
    shuffled["activities"] = list(reversed(shuffled["activities"]))
    other = ActivityGraph.model_validate(shuffled)
    assert solve(other).model_dump() == solve(graph).model_dump()


@pytest.mark.parametrize("mutate", [
    lambda g: g["activities"][0].update(depends_on=["eua_dossier_ready"]),
    lambda g: g["activities"][1].update(depends_on=["missing"]),
    lambda g: g["activities"].append(dict(g["activities"][0])),
    lambda g: g["milestones"].update(bad="missing"),
    lambda g: g.update(synthetic_only=False),
    lambda g: g["activities"][0].update(duration_days=-1),
    lambda g: g["activities"][2].update(depends_on=["platform_selection"]),
])
def test_malformed_graphs_are_rejected(mutate):
    g = raw()
    mutate(g)
    with pytest.raises(ValidationError):
        ActivityGraph.model_validate(g)


def test_invalid_states_and_degradations_are_rejected(graph):
    with pytest.raises(ValidationError):
        ResourceState(multipliers={"qc_assays": 0})
    with pytest.raises(ValueError):
        spof_sweep(graph, degradations={"qc_assays": 0.5})
    with pytest.raises(ValueError):
        spof_sweep(graph, milestone="days_to_nowhere")
