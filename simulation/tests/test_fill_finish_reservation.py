"""Opt-in fill-finish reservation: unreserved capacity waits an acquisition lead time before its first fill."""

import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from open_readiness_schemas.outbreak import NetworkState, PlatformDecision  # noqa: E402
from open_readiness_schemas.partners import FederationSpec  # noqa: E402
from open_readiness_schemas.simulation import RandomStreams, Triangular  # noqa: E402
from services.constraint_solver.critical_path import ResourceState, solve, spof_sweep  # noqa: E402
from simulation.monte_carlo.run_mc import _chain_resources  # noqa: E402
from simulation.scenarios.generator import generate_scenario, load_axes  # noqa: E402
from simulation.twin.attestation import load_config  # noqa: E402
from simulation.twin.des import (  # noqa: E402
    FILL_FINISH_ACQUISITION,
    FillFinishReservation,
    apply_fill_finish_acquisition,
    fill_finish_activity_ids,
    fill_finish_lead_stream,
    load_fill_finish_reservation_config,
    load_graph,
    load_twin_config,
    reserved_fill_finish_nodes,
    simulate_programmes,
    simulate_response,
)
from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters  # noqa: E402

ARMS = ROOT / "simulation/fixtures/monte_carlo"
SEED = 11
FILL = "gmp_lot_released"


def world(fill_finish_nodes: int = 1, seed: int = SEED):
    """Two regional mRNA sites without fill-finish plus ``fill_finish_nodes`` fill-finish CMOs.

    Deterministic durations (``reference_100d``), tech-transfer speed 1, sequence on Day 0, no shocks:
    the fill step is ready on day 61 and the first GMP lot is released on day 67.
    """
    streams = RandomStreams(seed)
    nodes = compose_federation(
        FederationSpec(population={"regional_mrna_dcvm": 2, "cmo_fillfinish": fill_finish_nodes}),
        load_archetypes(), streams)
    draws = {n.id: sample_parameters(n, streams).model_copy(update={"tech_transfer_speed": 1.0,
                                                                    "attestation_latency_days": 2.0})
             for n in nodes}
    sites = sorted(n.id for n in nodes if n.archetype == "regional_mrna_dcvm")
    cmos = sorted(n.id for n in nodes if n.archetype == "cmo_fillfinish")
    nodes = [n.model_copy(update={"capacity": n.capacity.model_copy(update={"fill_finish_capacity_per_day": None})})
             if n.id in sites else n for n in nodes]
    base, _ = generate_scenario(load_axes(), seed, 0, [n.id for n in nodes])
    scenario = base.model_copy(update={
        "platform": PlatformDecision(selection_mode="forced", candidate_platforms=["MRNA"], forced_platform="MRNA"),
        "network_state": NetworkState(), "material_shocks": [], "data_maturity_overlay": {},
        "pathogen": base.pathogen.model_copy(update={"sequence_available_day": 0}),
    })
    return nodes, draws, scenario, cmos


@pytest.fixture(scope="module")
def twin():
    return load_twin_config().model_copy(update={"graph": "reference_100d"})


def single(nodes, draws, scenario, twin, reservation=None):
    return simulate_response(scenario, nodes, draws, load_graph(twin.graph), twin, load_config(), RandomStreams(SEED),
                             observe_planner=False, fill_finish_reservation=reservation)


def lead(node_id, dist=None):
    """The lead time the run draws for ``node_id`` (its own named stream)."""
    dist = dist or load_fill_finish_reservation_config().acquisition_lead_time_days
    return dist.sample(RandomStreams(SEED).stream(fill_finish_lead_stream(node_id)))


def reservation(reserved=(), clock="binding", dist=None):
    return FillFinishReservation(reserved_nodes=list(reserved), clock=clock,
                                 lead_time=dist or load_fill_finish_reservation_config().acquisition_lead_time_days)


def test_fixture_is_the_documented_prior():
    cfg = load_fill_finish_reservation_config()
    assert cfg.acquisition_lead_time_days == Triangular(low=30, mode=60, high=150)
    assert "docs/literature-priors.md" in cfg.assumptions_note


def test_off_and_fully_reserved_runs_are_identical(twin):
    nodes, draws, scenario, cmos = world()
    off = single(nodes, draws, scenario, twin)
    assert off.milestones["days_to_first_gmp_lot"] == 67.0
    reserved = single(nodes, draws, scenario, twin, reservation(cmos))
    assert reserved.model_dump_json() == off.model_dump_json()  # no draw, event or ordering change


def test_unreserved_node_delays_the_first_fill_by_exactly_the_lead_time(twin):
    nodes, draws, scenario, (cmo,) = world()
    off = single(nodes, draws, scenario, twin)
    on = single(nodes, draws, scenario, twin, reservation())
    wait = lead(cmo)
    assert 30 <= wait <= 150
    assert on.fill_finish_node == cmo
    assert on.activities[FILL].start_day == pytest.approx(off.activities[FILL].start_day + wait)
    assert on.milestones["days_to_first_gmp_lot"] == pytest.approx(67.0 + wait)
    # Only the fill step and what follows it move; drug-substance work is untouched.
    for aid, record in off.activities.items():
        if record.finish_day is not None and record.finish_day <= 61.0:
            assert on.activities[aid].finish_day == record.finish_day
    # Follow-on lots keep the same cadence after the delayed first lot.
    gaps = [b.release_day - a.release_day for a, b in zip(on.lots, on.lots[1:])]
    assert gaps == pytest.approx([b.release_day - a.release_day for a, b in zip(off.lots, off.lots[1:])][:len(gaps)])
    kinds = [e.type for e in on.events]
    assert "fill_finish_acquisition" in kinds and "fill_finish_ready" in kinds


def test_arrival_clock_counts_the_lead_time_from_day_0(twin):
    nodes, draws, scenario, (cmo,) = world()
    on = single(nodes, draws, scenario, twin, reservation(clock="arrival"))
    assert on.activities[FILL].start_day == pytest.approx(max(61.0, lead(cmo)))
    assert on.milestones["days_to_first_gmp_lot"] == pytest.approx(max(61.0, lead(cmo)) + 6.0)


def test_binding_prefers_a_reserved_node_which_is_unaffected(twin):
    nodes, draws, scenario, cmos = world(fill_finish_nodes=2)
    off = single(nodes, draws, scenario, twin)
    assert off.fill_finish_node == cmos[0]  # default: attested status, then id
    on = single(nodes, draws, scenario, twin, reservation([cmos[1]]))
    assert on.fill_finish_node == cmos[1]  # the reserved node wins after attested status
    assert on.milestones == off.milestones
    assert not any(e.type == "fill_finish_acquisition" for e in on.events)


def test_lead_time_beyond_the_horizon_is_named_in_a_blocker(twin):
    nodes, draws, scenario, (cmo,) = world()
    far = Triangular(low=200, mode=250, high=300)
    on = single(nodes, draws, scenario, twin, reservation(dist=far))
    assert on.milestones["days_to_first_gmp_lot"] is None and not on.lots
    assert any(f"waiting for fill-finish node {cmo} (not pre-reserved" in b for b in on.blockers)


def test_a_node_lead_time_runs_once_across_programmes(twin):
    nodes, draws, scenario, (cmo,) = world()
    run = simulate_programmes(scenario, nodes, draws, load_graph(twin.graph), twin, load_config(), RandomStreams(SEED),
                              programmes=2, observe_planner=False, fill_finish_reservation=reservation())
    p1, p2 = run.programmes
    assert p1.fill_finish_node == p2.fill_finish_node == cmo
    assert p1.milestones["days_to_first_gmp_lot"] == pytest.approx(67.0 + lead(cmo))
    assert sum(1 for e in run.events if e.type == "fill_finish_acquisition") == 1


def test_reserved_share_selection_nests_and_spans_none_to_all():
    streams = RandomStreams(7)
    nodes = compose_federation(FederationSpec(population={"cmo_fillfinish": 6, "regional_mrna_dcvm": 6}),
                               load_archetypes(), streams)
    ff = sorted(n.id for n in nodes if n.capacity.fill_finish_capacity_per_day)
    assert reserved_fill_finish_nodes(nodes, 0.0, RandomStreams(7)) == []
    assert reserved_fill_finish_nodes(nodes, 1.0, RandomStreams(7)) == ff
    low = set(reserved_fill_finish_nodes(nodes, 0.3, RandomStreams(7)))
    high = set(reserved_fill_finish_nodes(nodes, 0.7, RandomStreams(7)))
    assert low <= high <= set(ff)
    with pytest.raises(ValueError):
        reserved_fill_finish_nodes(nodes, 1.5, RandomStreams(7))


def test_register_covers_the_new_parameter():
    from simulation.register.check import check, default_parameters, load_register

    params = default_parameters()
    pid = "fill_finish_reservation.acquisition_lead_time_days"
    assert params[pid].kind == "fill_finish_reservation"
    entry = load_register().by_id()[pid]
    assert entry.calibration == "uncalibrated" and "docs/literature-priors.md" in entry.source
    assert check(load_register(), params).ok


def test_monte_carlo_opt_in_is_recorded_deterministic_and_off_by_default():
    from simulation.monte_carlo.run_mc import ArmConfig, load_arm, report_bytes, run_experiment

    base = load_arm(ARMS / "arm_4_nodes.json")
    assert base.fill_finish_reserved_share is None
    r_off, _ = run_experiment([base], base_seed=SEED, n=14)
    assert "fill_finish_reservation" not in report_bytes(r_off).decode("utf-8")

    full = ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_share=1.0))
    r_full, _ = run_experiment([full], base_seed=SEED, n=14, early_stop=False)
    r_off_all, _ = run_experiment([base], base_seed=SEED, n=14, early_stop=False)
    assert [r["milestones"] for r in r_full["arms"][0]["replicates"]] == \
        [r["milestones"] for r in r_off_all["arms"][0]["replicates"]]

    none = ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_share=0.0))
    r1, _ = run_experiment([none], base_seed=SEED, n=14)
    r2, _ = run_experiment([none], base_seed=SEED, n=14)
    assert report_bytes(r1) == report_bytes(r2)  # same seed, same bytes
    arm = r1["arms"][0]
    assert arm["fill_finish_reserved_share"] == 0.0 and arm["fill_finish_lead_time_clock"] == "binding"
    assert r1["config"]["fill_finish_reservation"]["acquisition_lead_time_days"]["mode"] == 60
    assert r1["register"]["parameters_used"] == r_off["register"]["parameters_used"] + 1
    assert arm["metrics"]["fill_finish_reservation"]["share_bound_node_reserved"] == 0.0
    later = sum(1 for a, b in zip(r1["arms"][0]["replicates"], r_off["arms"][0]["replicates"])
                if a["milestones"]["days_to_first_gmp_lot"] != b["milestones"]["days_to_first_gmp_lot"])
    assert later > 0


def test_arm_validation():
    from simulation.monte_carlo.run_mc import ArmConfig, load_arm

    base = load_arm(ARMS / "arm_4_nodes.json").model_dump()
    with pytest.raises(ValidationError):
        ArmConfig.model_validate(dict(base, fill_finish_reserved_share=1.2))
    with pytest.raises(ValidationError):
        ArmConfig.model_validate(dict(base, fill_finish_lead_time_clock="arrival"))  # needs a share
    ArmConfig.model_validate(dict(base, fill_finish_reserved_share=0.5, fill_finish_lead_time_clock="arrival"))


def test_comparison_is_deterministic_and_full_reservation_matches_the_default():
    from simulation.monte_carlo.compare_fill_finish_reservation import compare, comparison_bytes, render_markdown
    from simulation.monte_carlo.run_mc import load_arm

    arms = [load_arm(ARMS / "arm_4_nodes.json")]
    variants = (("reserved 0%", 0.0, "binding"), ("reserved 100%", 1.0, "binding"))
    a = compare(arms, 5, 14, variants=variants)
    b = compare(arms, 5, 14, variants=variants)
    assert comparison_bytes(a) == comparison_bytes(b)
    res = a["results"]["4 nodes"]
    full = res["reserved 100%"]
    assert full["versus_default"]["first_lot_mean_difference_days"] == 0
    assert full["first_lot_p50"] == res["default"]["first_lot_p50"]
    assert res["reserved 0%"]["share_bound_node_reserved"] == 0.0
    assert "| 4 nodes | reserved 0% |" in render_markdown(a)


def _reference_graph():
    graph = load_graph("reference_100d")
    ids = fill_finish_activity_ids(graph, load_twin_config().fill_finish_resources)
    assert ids == [FILL]
    return graph, ResourceState(), ids


def test_acquisition_lead_time_is_on_the_critical_path_when_it_delays_the_fill():
    graph, state, fill_ids = _reference_graph()
    base = solve(graph, state)
    assert base.milestones["days_to_first_gmp_lot"].days == 67.0
    base_chain = base.milestones["days_to_first_gmp_lot"].critical_chain

    # Binding clock: acquisition starts when the fill is ready, so 20 days extends the chain
    # and, at 87 days, losing it breaks the 100-day window.
    binding = apply_fill_finish_acquisition(graph, state, 20, "binding", fill_ids)
    path = solve(binding, state)
    chain = path.milestones["days_to_first_gmp_lot"].critical_chain
    assert chain == [*base_chain[:-1], FILL_FINISH_ACQUISITION, FILL]
    assert path.milestones["days_to_first_gmp_lot"].days == pytest.approx(87.0)
    assert FILL_FINISH_ACQUISITION in _chain_resources(binding, state, chain)
    assert FILL_FINISH_ACQUISITION in path.milestones["days_to_eua_dossier"].critical_chain
    spofs = {s.resource for s in spof_sweep(binding, state, milestone="days_to_first_gmp_lot")}
    assert FILL_FINISH_ACQUISITION in spofs

    # The same wait pushed past the window stays on the chain and is not a single point of failure:
    # the base case is already late, so the sweep attributes it to no one resource.
    late = apply_fill_finish_acquisition(graph, state, 40, "binding", fill_ids)
    late_path = solve(late, state)
    assert late_path.milestones["days_to_first_gmp_lot"].days == pytest.approx(107.0)
    assert late_path.milestones["days_to_first_gmp_lot"].critical_chain[-2:] == [FILL_FINISH_ACQUISITION, FILL]
    assert FILL_FINISH_ACQUISITION in _chain_resources(
        late, state, late_path.milestones["days_to_first_gmp_lot"].critical_chain)
    assert FILL_FINISH_ACQUISITION not in {
        s.resource for s in spof_sweep(late, state, milestone="days_to_first_gmp_lot")}

    # Arrival clock, lead longer than the drug-substance path: the wait is the critical chain.
    arrival = apply_fill_finish_acquisition(graph, state, 80, "arrival", fill_ids)
    arrived = solve(arrival, state)
    assert arrived.milestones["days_to_first_gmp_lot"].critical_chain == [FILL_FINISH_ACQUISITION, FILL]
    assert arrived.milestones["days_to_first_gmp_lot"].days == pytest.approx(86.0)
    assert FILL_FINISH_ACQUISITION in _chain_resources(
        arrival, state, arrived.milestones["days_to_first_gmp_lot"].critical_chain)

    from simulation.monte_carlo.run_mc import ArmConfig, load_arm, run_experiment

    base_arm = load_arm(ARMS / "arm_4_nodes.json")
    none = ArmConfig.model_validate(dict(base_arm.model_dump(), fill_finish_reserved_share=0.0))
    report, _ = run_experiment([none], base_seed=SEED, n=14)
    arm = report["arms"][0]
    milestone = "days_to_first_gmp_lot"
    # Only a replicate that bound an unreserved node and whose static fill is feasible carries the wait.
    delayed = []
    for row in arm["replicates"]:
        chain = row["critical_activities"][milestone]
        if row["fill_finish_reservation"]["bound_node_reserved"] is False and chain:
            delayed.append(row)
            assert chain[-2:] == [FILL_FINISH_ACQUISITION, FILL]
            assert FILL_FINISH_ACQUISITION in row["bottlenecks"][milestone]
    assert delayed
    frequency = arm["metrics"]["bottleneck_frequency"]
    assert frequency["activities"][milestone][FILL_FINISH_ACQUISITION] > 0
    assert frequency["resources"][milestone][FILL_FINISH_ACQUISITION] > 0


def test_acquisition_lead_time_is_absorbed_when_slack_covers_it():
    graph, state, fill_ids = _reference_graph()
    base = solve(graph, state)
    ready = base.activities[FILL].start_day
    assert ready == 61.0
    # Arrival clock: a lead time that finishes with or before the fill's predecessors adds no activity.
    for lead_days in (ready - 1, ready):
        same = apply_fill_finish_acquisition(graph, state, lead_days, "arrival", fill_ids)
        assert same is graph
    path = solve(graph, state)
    for milestone in path.milestones:
        assert FILL_FINISH_ACQUISITION not in path.milestones[milestone].critical_chain
        assert FILL_FINISH_ACQUISITION not in _chain_resources(
            graph, state, path.milestones[milestone].critical_chain)
    assert all(s.resource != FILL_FINISH_ACQUISITION for s in spof_sweep(graph, state))


def test_critical_path_figures_match_when_reservation_is_off_or_complete():
    from simulation.monte_carlo.run_mc import ArmConfig, load_arm, report_bytes, run_experiment

    base = load_arm(ARMS / "arm_4_nodes.json")
    full = ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_share=1.0))
    off, _ = run_experiment([base], base_seed=SEED, n=14, early_stop=False)
    reserved, _ = run_experiment([full], base_seed=SEED, n=14, early_stop=False)
    figures = ("critical_activities", "bottlenecks", "spof")

    def rows(report):
        return [{k: r[k] for k in figures} for r in report["arms"][0]["replicates"]]

    assert rows(off) == rows(reserved)
    off_metrics = off["arms"][0]["metrics"]
    full_metrics = reserved["arms"][0]["metrics"]
    # The confidence stamp counts registered parameters and differs once a share is set.
    # The chain frequencies themselves stay equal.
    for key in ("resources", "activities"):
        assert off_metrics["bottleneck_frequency"][key] == full_metrics["bottleneck_frequency"][key]
    assert off_metrics["spof_frequency"]["resources"] == full_metrics["spof_frequency"]["resources"]
    assert off_metrics["spof_frequency"]["baseline_not_attributable_share"] == \
        full_metrics["spof_frequency"]["baseline_not_attributable_share"]
    assert b"fill_finish_acquisition" not in report_bytes(off)
    assert b"fill_finish_acquisition" not in report_bytes(reserved)
