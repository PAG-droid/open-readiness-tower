"""Opt-in fill-finish reservation: unreserved capacity waits an acquisition lead time before its first fill.

Reserved capacity is usable at once unless the opt-in activation lag is on.
"""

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
    fill_finish_activation_stream,
    fill_finish_activity_ids,
    fill_finish_lead_stream,
    load_fill_finish_reservation_config,
    fill_finish_reserved_common_cause_stream,
    fill_finish_reserved_failure_stream,
    load_graph,
    load_twin_config,
    reserved_fill_finish_node_fails,
    reserved_fill_finish_nodes,
    reserved_region_common_cause_fails,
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


def lag(node_id, dist=None):
    """The activation lag the run draws for reserved ``node_id`` (its own named stream)."""
    dist = dist or load_fill_finish_reservation_config().activation_lag_days
    return dist.sample(RandomStreams(SEED).stream(fill_finish_activation_stream(node_id)))


def reservation(reserved=(), clock="binding", dist=None, activation_lag=None, failure=0.0, backups=0,
                common_cause=0.0):
    return FillFinishReservation(reserved_nodes=list(reserved), clock=clock,
                                 lead_time=dist or load_fill_finish_reservation_config().acquisition_lead_time_days,
                                 activation_lag=activation_lag, reserved_failure_probability=failure,
                                 reserved_backups=backups,
                                 reserved_common_cause_probability=common_cause)


def test_fixture_is_the_documented_prior():
    cfg = load_fill_finish_reservation_config()
    assert cfg.acquisition_lead_time_days == Triangular(low=30, mode=60, high=150)
    assert cfg.activation_lag_days == Triangular(low=7, mode=30, high=60)
    assert cfg.reserved_failure_probability == 0.0  # registered default: lever off
    assert cfg.reserved_backups == 0  # registered default: mitigation off
    assert cfg.reserved_common_cause_probability == 0.0  # registered default: common cause off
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
    lag_pid = "fill_finish_reservation.activation_lag_days"
    fail_pid = "fill_finish_reservation.reserved_failure_probability"
    backup_pid = "fill_finish_reservation.reserved_backups"
    common_pid = "fill_finish_reservation.reserved_common_cause_probability"
    assert params[pid].kind == "fill_finish_reservation"
    assert params[lag_pid].kind == "fill_finish_reservation"
    assert params[fail_pid].kind == "fill_finish_reservation" and params[fail_pid].value == 0.0
    assert params[backup_pid].kind == "fill_finish_reservation" and params[backup_pid].value == 0
    assert params[common_pid].kind == "fill_finish_reservation" and params[common_pid].value == 0.0
    entry = load_register().by_id()[pid]
    lag_entry = load_register().by_id()[lag_pid]
    fail_entry = load_register().by_id()[fail_pid]
    backup_entry = load_register().by_id()[backup_pid]
    common_entry = load_register().by_id()[common_pid]
    assert entry.calibration == "uncalibrated" and "docs/literature-priors.md" in entry.source
    assert lag_entry.calibration == "uncalibrated" and "docs/literature-priors.md" in lag_entry.source
    assert fail_entry.calibration == "uncalibrated" and "docs/literature-priors.md" in fail_entry.source
    assert "what-if" in fail_entry.source and "not an estimate" in fail_entry.source
    assert backup_entry.calibration == "uncalibrated" and "docs/literature-priors.md" in backup_entry.source
    assert common_entry.calibration == "uncalibrated" and "docs/literature-priors.md" in common_entry.source
    assert "what-if" in common_entry.source and "not an estimate" in common_entry.source
    assert "illustrative region" in common_entry.source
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
    assert r1["register"]["parameters_used"] == r_off["register"]["parameters_used"] + 5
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


def test_activation_lag_off_leaves_a_reserved_node_unchanged(twin):
    nodes, draws, scenario, cmos = world()
    off = single(nodes, draws, scenario, twin)
    reserved = single(nodes, draws, scenario, twin, reservation(cmos))
    assert reserved.model_dump_json() == off.model_dump_json()
    from simulation.monte_carlo.run_mc import ArmConfig, load_arm, report_bytes, run_experiment

    base = load_arm(ARMS / "arm_4_nodes.json")
    assert base.fill_finish_activation_lag is False
    r_off, _ = run_experiment([base], base_seed=SEED, n=14)
    assert "fill_finish_activation_lag" not in report_bytes(r_off).decode("utf-8")
    full = ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_share=1.0,
                                         fill_finish_activation_lag=False))
    r_full, _ = run_experiment([full], base_seed=SEED, n=14, early_stop=False)
    r_off_all, _ = run_experiment([base], base_seed=SEED, n=14, early_stop=False)
    assert [r["milestones"] for r in r_full["arms"][0]["replicates"]] == \
        [r["milestones"] for r in r_off_all["arms"][0]["replicates"]]


def test_reserved_node_first_fill_moves_by_exactly_the_sampled_lag(twin):
    nodes, draws, scenario, (cmo,) = world()
    lag_dist = load_fill_finish_reservation_config().activation_lag_days
    off = single(nodes, draws, scenario, twin, reservation([cmo]))
    on = single(nodes, draws, scenario, twin, reservation([cmo], activation_lag=lag_dist))
    wait = lag(cmo)
    assert 7 <= wait <= 60
    assert on.fill_finish_node == cmo
    assert on.activities[FILL].start_day == pytest.approx(off.activities[FILL].start_day + wait)
    assert on.milestones["days_to_first_gmp_lot"] == pytest.approx(67.0 + wait)
    for aid, record in off.activities.items():
        if record.finish_day is not None and record.finish_day <= 61.0:
            assert on.activities[aid].finish_day == record.finish_day
    gaps = [b.release_day - a.release_day for a, b in zip(on.lots, on.lots[1:])]
    assert gaps == pytest.approx([b.release_day - a.release_day for a, b in zip(off.lots, off.lots[1:])][:len(gaps)])
    kinds = [e.type for e in on.events]
    assert "fill_finish_activation" in kinds and "fill_finish_ready" in kinds
    assert "fill_finish_acquisition" not in kinds


def test_arrival_clock_activation_lag_starts_at_day_0(twin):
    nodes, draws, scenario, (cmo,) = world()
    lag_dist = load_fill_finish_reservation_config().activation_lag_days
    off = single(nodes, draws, scenario, twin, reservation([cmo]))
    on = single(nodes, draws, scenario, twin, reservation([cmo], clock="arrival", activation_lag=lag_dist))
    wait = lag(cmo)
    ready = off.activities[FILL].start_day
    assert ready == 61.0 and wait <= 60
    # Switch-on runs from Day 0, in parallel with drug-substance work, so a lag
    # shorter than the fill's predecessors is absorbed by slack.
    assert on.activities[FILL].start_day == pytest.approx(ready)
    assert on.milestones["days_to_first_gmp_lot"] == pytest.approx(67.0)
    late = Triangular(low=70, mode=80, high=90)
    delayed = single(nodes, draws, scenario, twin, reservation([cmo], clock="arrival", activation_lag=late))
    late_wait = lag(cmo, late)
    assert delayed.activities[FILL].start_day == pytest.approx(late_wait)
    assert delayed.milestones["days_to_first_gmp_lot"] == pytest.approx(late_wait + 6.0)


def test_activation_lag_runs_once_across_programmes(twin):
    nodes, draws, scenario, (cmo,) = world()
    lag_dist = load_fill_finish_reservation_config().activation_lag_days
    run = simulate_programmes(scenario, nodes, draws, load_graph(twin.graph), twin, load_config(), RandomStreams(SEED),
                              programmes=2, observe_planner=False,
                              fill_finish_reservation=reservation([cmo], activation_lag=lag_dist))
    p1, p2 = run.programmes
    assert p1.fill_finish_node == p2.fill_finish_node == cmo
    assert p1.milestones["days_to_first_gmp_lot"] == pytest.approx(67.0 + lag(cmo))
    assert sum(1 for e in run.events if e.type == "fill_finish_activation") == 1


def test_unreserved_node_still_waits_the_acquisition_lead_time_when_lag_is_on(twin):
    nodes, draws, scenario, (cmo,) = world()
    lag_dist = load_fill_finish_reservation_config().activation_lag_days
    off = single(nodes, draws, scenario, twin)
    on = single(nodes, draws, scenario, twin, reservation(activation_lag=lag_dist))
    wait = lead(cmo)
    assert on.activities[FILL].start_day == pytest.approx(off.activities[FILL].start_day + wait)
    assert "fill_finish_acquisition" in [e.type for e in on.events]
    assert "fill_finish_activation" not in [e.type for e in on.events]


def test_activation_lag_beyond_the_horizon_is_named_in_a_blocker(twin):
    nodes, draws, scenario, (cmo,) = world()
    far = Triangular(low=200, mode=250, high=300)
    on = single(nodes, draws, scenario, twin, reservation([cmo], activation_lag=far))
    assert on.milestones["days_to_first_gmp_lot"] is None and not on.lots
    assert any(f"waiting for fill-finish node {cmo} (reserved: activation lag" in b for b in on.blockers)


def test_monte_carlo_activation_lag_is_recorded_and_off_by_default():
    from simulation.monte_carlo.run_mc import ArmConfig, load_arm, report_bytes, run_experiment

    base = load_arm(ARMS / "arm_4_nodes.json")
    assert base.fill_finish_activation_lag is False
    lagged = ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_share=1.0,
                                           fill_finish_activation_lag=True))
    r1, _ = run_experiment([lagged], base_seed=SEED, n=14)
    r2, _ = run_experiment([lagged], base_seed=SEED, n=14)
    assert report_bytes(r1) == report_bytes(r2)
    arm = r1["arms"][0]
    assert arm["fill_finish_activation_lag"] is True
    assert r1["config"]["fill_finish_reservation"]["activation_lag_days"]["mode"] == 30
    r_off, _ = run_experiment([base], base_seed=SEED, n=14)
    later = sum(1 for a, b in zip(r1["arms"][0]["replicates"], r_off["arms"][0]["replicates"])
                if a["milestones"]["days_to_first_gmp_lot"] != b["milestones"]["days_to_first_gmp_lot"])
    assert later > 0


def test_comparison_includes_activation_lag_rows():
    from simulation.monte_carlo.compare_fill_finish_reservation import compare, comparison_bytes, render_markdown
    from simulation.monte_carlo.run_mc import load_arm

    arms = [load_arm(ARMS / "arm_4_nodes.json")]
    variants = (("reserved 100%", 1.0, "binding", False),
                ("reserved 100%, activation lag", 1.0, "binding", True),
                ("reserved 50%, activation lag", 0.5, "binding", True),
                ("reserved 100%, activation lag, clock Day 0", 1.0, "arrival", True),
                ("reserved 50%, activation lag, clock Day 0", 0.5, "arrival", True))
    a = compare(arms, 5, 14, variants=variants)
    b = compare(arms, 5, 14, variants=variants)
    assert comparison_bytes(a) == comparison_bytes(b)
    res = a["results"]["4 nodes"]
    assert res["reserved 100%"]["versus_default"]["first_lot_mean_difference_days"] == 0
    binding = res["reserved 100%, activation lag"]["versus_default"]["first_lot_mean_difference_days"]
    arrival = res["reserved 100%, activation lag, clock Day 0"]["versus_default"]["first_lot_mean_difference_days"]
    assert binding > 0
    assert 0 <= arrival < binding  # Day-0 switch-on is partly absorbed by slack
    table = render_markdown(a)
    assert "| 4 nodes | reserved 100%, activation lag |" in table
    assert "| 4 nodes | reserved 50%, activation lag |" in table
    assert "| 4 nodes | reserved 100%, activation lag, clock Day 0 |" in table
    assert "| 4 nodes | reserved 50%, activation lag, clock Day 0 |" in table


def test_reserved_failure_off_and_p0_leave_a_reserved_node_unchanged(twin):
    nodes, draws, scenario, cmos = world()
    off = single(nodes, draws, scenario, twin)
    for failure in (0.0,):
        on = single(nodes, draws, scenario, twin, reservation(cmos, failure=failure))
        assert on.model_dump_json() == off.model_dump_json()  # no draw, event or ordering change
    from simulation.monte_carlo.run_mc import ArmConfig, load_arm, report_bytes, run_experiment

    base = load_arm(ARMS / "arm_4_nodes.json")
    assert base.fill_finish_reserved_failure is None
    p0 = ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_share=1.0,
                                       fill_finish_reserved_failure=0.0))
    share_only = ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_share=1.0))
    r_p0, _ = run_experiment([p0], base_seed=SEED, n=14, early_stop=False)
    r_share, _ = run_experiment([share_only], base_seed=SEED, n=14, early_stop=False)
    assert report_bytes(r_p0) == report_bytes(r_share)  # P = 0 writes and draws nothing
    assert "fill_finish_reserved_failure" not in r_p0["arms"][0]


def test_reserved_failure_p1_equals_the_unreserved_run(twin):
    nodes, draws, scenario, (cmo,) = world()
    unreserved = single(nodes, draws, scenario, twin, reservation())
    failed = single(nodes, draws, scenario, twin, reservation([cmo], failure=1.0))
    assert failed.fill_finish_node == unreserved.fill_finish_node == cmo
    assert failed.milestones == unreserved.milestones
    assert failed.activities[FILL].start_day == pytest.approx(unreserved.activities[FILL].start_day)
    assert failed.milestones["days_to_first_gmp_lot"] == pytest.approx(67.0 + lead(cmo))
    kinds = [e.type for e in failed.events]
    assert "fill_finish_acquisition" in kinds and "fill_finish_activation" not in kinds
    assert any("reserved but failed to activate" in e.detail for e in failed.events)
    # Even with the activation lag on, a failed node waits the lead time, not the lag.
    lag_dist = load_fill_finish_reservation_config().activation_lag_days
    failed_lagged = single(nodes, draws, scenario, twin,
                           reservation([cmo], activation_lag=lag_dist, failure=1.0))
    assert failed_lagged.milestones == unreserved.milestones


def test_reserved_failure_draw_is_deterministic_nested_and_per_node():
    streams = RandomStreams(7)
    nodes = compose_federation(FederationSpec(population={"cmo_fillfinish": 6, "regional_mrna_dcvm": 6}),
                               load_archetypes(), streams)
    ff = sorted(n.id for n in nodes if n.capacity.fill_finish_capacity_per_day)
    for node in ff:
        assert not reserved_fill_finish_node_fails(node, 0.0, RandomStreams(7))
        assert reserved_fill_finish_node_fails(node, 1.0, RandomStreams(7))
        draw = RandomStreams(7).stream(fill_finish_reserved_failure_stream(node)).random()
        for p in (0.1, 0.25, 0.5):
            assert reserved_fill_finish_node_fails(node, p, RandomStreams(7)) == (draw < p)
    low = {n for n in ff if reserved_fill_finish_node_fails(n, 0.25, RandomStreams(7))}
    high = {n for n in ff if reserved_fill_finish_node_fails(n, 0.75, RandomStreams(7))}
    assert low <= high
    with pytest.raises(ValueError):
        reserved_fill_finish_node_fails(ff[0], 1.5, RandomStreams(7))


def test_reserved_failure_beyond_the_horizon_is_named_in_a_blocker(twin):
    nodes, draws, scenario, (cmo,) = world()
    far = Triangular(low=200, mode=250, high=300)
    on = single(nodes, draws, scenario, twin, reservation([cmo], dist=far, failure=1.0))
    assert on.milestones["days_to_first_gmp_lot"] is None and not on.lots
    assert any(f"waiting for fill-finish node {cmo} (reserved but failed to activate" in b for b in on.blockers)


def test_monte_carlo_reserved_failure_is_recorded_and_deterministic():
    from simulation.monte_carlo.run_mc import ArmConfig, load_arm, report_bytes, run_experiment

    base = load_arm(ARMS / "arm_4_nodes.json")
    failed = ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_share=1.0,
                                           fill_finish_reserved_failure=1.0))
    none = ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_share=0.0))
    r1, _ = run_experiment([failed], base_seed=SEED, n=14, early_stop=False)
    r2, _ = run_experiment([failed], base_seed=SEED, n=14, early_stop=False)
    r_none, _ = run_experiment([none], base_seed=SEED, n=14, early_stop=False)
    assert report_bytes(r1) == report_bytes(r2)  # same seed, same bytes
    # P = 1 at 100% reserved matches 0% reserved on milestones and the critical chain.
    assert [r["milestones"] for r in r1["arms"][0]["replicates"]] == \
        [r["milestones"] for r in r_none["arms"][0]["replicates"]]
    assert [r["critical_activities"] for r in r1["arms"][0]["replicates"]] == \
        [r["critical_activities"] for r in r_none["arms"][0]["replicates"]]
    arm = r1["arms"][0]
    assert arm["fill_finish_reserved_failure"] == 1.0
    assert arm["metrics"]["fill_finish_reservation"]["share_bound_node_failed_activation"] == 1.0
    assert r1["config"]["fill_finish_reservation"]["reserved_failure_probability"] == 0.0
    with pytest.raises(ValidationError):
        ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_failure=1.2))


def test_comparison_includes_the_reserved_failure_sweep():
    from simulation.monte_carlo.compare_fill_finish_reservation import compare, comparison_bytes, render_markdown
    from simulation.monte_carlo.run_mc import load_arm

    arms = [load_arm(ARMS / "arm_4_nodes.json")]
    variants = (("reserved 100%, failure P=0 (what-if)", 1.0, "binding", False, 0.0),
                ("reserved 100%, failure P=0.1 (what-if)", 1.0, "binding", False, 0.1),
                ("reserved 100%, failure P=0.25 (what-if)", 1.0, "binding", False, 0.25))
    a = compare(arms, 5, 14, variants=variants)
    b = compare(arms, 5, 14, variants=variants)
    assert comparison_bytes(a) == comparison_bytes(b)
    res = a["results"]["4 nodes"]
    assert res["reserved 100%, failure P=0 (what-if)"]["versus_default"]["first_lot_mean_difference_days"] == 0
    p10 = res["reserved 100%, failure P=0.1 (what-if)"]
    p25 = res["reserved 100%, failure P=0.25 (what-if)"]
    assert 0 <= p10["share_bound_node_failed_activation"] <= p25["share_bound_node_failed_activation"] <= 1
    assert p25["versus_default"]["first_lot_mean_difference_days"] >= \
        p10["versus_default"]["first_lot_mean_difference_days"] >= 0
    assert [v["fill_finish_reserved_failure"] for v in a["config"]["variants"]] == [0.0, 0.1, 0.25]
    table = render_markdown(a)
    assert "| 4 nodes | reserved 100%, failure P=0.25 (what-if) |" in table


def test_reserved_backups_off_and_p0_leave_the_run_unchanged(twin):
    nodes, draws, scenario, cmos = world(fill_finish_nodes=4)
    off = single(nodes, draws, scenario, twin)
    # N = 0 is exactly the failure lever alone; backups with P = 0 draw nothing.
    failed = single(nodes, draws, scenario, twin, reservation(cmos, failure=1.0))
    no_backup = single(nodes, draws, scenario, twin, reservation(cmos, failure=1.0, backups=0))
    assert no_backup.model_dump_json() == failed.model_dump_json()
    p0 = single(nodes, draws, scenario, twin, reservation(cmos, failure=0.0, backups=2))
    assert p0.model_dump_json() == off.model_dump_json()
    assert not any(e.type.startswith("fill_finish_backup") for e in p0.events)


def test_reserved_backup_rebinds_to_the_first_node_that_activates(twin):
    # Seed 11 failure draws: VP-01 0.938, VP-02 0.851, VP-03 0.219, VP-04 0.972,
    # so at P = 0.95 the bound node and two backups fail and the third activates.
    nodes, draws, scenario, cmos = world(fill_finish_nodes=4)
    off = single(nodes, draws, scenario, twin)
    assert off.fill_finish_node == cmos[0]
    exhausted = single(nodes, draws, scenario, twin, reservation(cmos, failure=0.95, backups=2))
    assert exhausted.fill_finish_node == cmos[0]  # no backup left: lead-time wait as before
    assert exhausted.milestones["days_to_first_gmp_lot"] == pytest.approx(67.0 + lead(cmos[0]))
    assert [e.type for e in exhausted.events if e.type.startswith("fill_finish_backup")] == \
        ["fill_finish_backup_failed", "fill_finish_backup_failed"]
    rescued = single(nodes, draws, scenario, twin, reservation(cmos, failure=0.95, backups=3))
    assert rescued.fill_finish_node == cmos[3]
    assert rescued.milestones == off.milestones  # the failure wait is eliminated, not shortened
    kinds = [e.type for e in rescued.events]
    assert kinds.count("fill_finish_backup_failed") == 2 and kinds.count("fill_finish_backup") == 1
    assert "fill_finish_acquisition" not in kinds
    # Deterministic per seed: the same run again is byte-identical.
    again = single(nodes, draws, scenario, twin, reservation(cmos, failure=0.95, backups=3))
    assert again.model_dump_json() == rescued.model_dump_json()


def test_reserved_backup_waits_its_activation_lag_when_that_lever_is_on(twin):
    nodes, draws, scenario, cmos = world(fill_finish_nodes=4)
    lag_dist = load_fill_finish_reservation_config().activation_lag_days
    on = single(nodes, draws, scenario, twin,
                reservation(cmos, activation_lag=lag_dist, failure=0.95, backups=3))
    assert on.fill_finish_node == cmos[3]
    assert on.milestones["days_to_first_gmp_lot"] == pytest.approx(67.0 + lag(cmos[3]))
    kinds = [e.type for e in on.events]
    assert "fill_finish_backup" in kinds and "fill_finish_activation" in kinds
    assert "fill_finish_acquisition" not in kinds


def test_reserved_backup_needs_a_reserved_node_to_try(twin):
    # Only the bound node is reserved, so there is no backup to try at any N.
    nodes, draws, scenario, cmos = world(fill_finish_nodes=2)
    on = single(nodes, draws, scenario, twin, reservation([cmos[0]], failure=1.0, backups=2))
    assert on.fill_finish_node == cmos[0]
    assert on.milestones["days_to_first_gmp_lot"] == pytest.approx(67.0 + lead(cmos[0]))
    assert not any(e.type.startswith("fill_finish_backup") for e in on.events)


def test_monte_carlo_reserved_backups_are_recorded_deterministic_and_mitigate():
    from simulation.monte_carlo.run_mc import ArmConfig, load_arm, report_bytes, run_experiment

    base = load_arm(ARMS / "arm_4_nodes.json")
    assert base.fill_finish_reserved_backups == 0
    with pytest.raises(ValidationError):
        ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_backups=1))  # needs the lever
    with pytest.raises(ValidationError):
        ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_failure=0.25,
                                      fill_finish_reserved_backups=-1))
    plain = ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_share=1.0,
                                          fill_finish_reserved_failure=0.25))
    backed = ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_share=1.0,
                                           fill_finish_reserved_failure=0.25,
                                           fill_finish_reserved_backups=2))
    r_plain, _ = run_experiment([plain], base_seed=SEED, n=28, early_stop=False)
    r1, _ = run_experiment([backed], base_seed=SEED, n=28, early_stop=False)
    r2, _ = run_experiment([backed], base_seed=SEED, n=28, early_stop=False)
    assert report_bytes(r1) == report_bytes(r2)  # same seed, same bytes
    assert r1["arms"][0]["fill_finish_reserved_backups"] == 2
    assert "fill_finish_reserved_backups" not in r_plain["arms"][0]
    assert r1["config"]["fill_finish_reservation"]["reserved_backups"] == 0
    # Option D (#163): the spare reservations are counted, not priced, and
    # nothing new is registered. Absent at N = 0, so those reports keep bytes.
    backed_metrics = r1["arms"][0]["metrics"]["fill_finish_reservation"]
    assert backed_metrics["spare_reservations_held"] == 2
    assert backed_metrics["spare_reserved_node_days_unused"] >= 0
    assert "not modelled" in backed_metrics["spare_cost_definition"]
    assert "from day 0" in backed_metrics["spare_cost_definition"]  # held from the start, not binding
    assert "spare_reservations_held" not in r_plain["arms"][0]["metrics"]["fill_finish_reservation"]
    assert all(row["fill_finish_reservation"]["spare_reservations_held"] == 2
               for row in r1["arms"][0]["replicates"])
    assert all("spare_reservations_held" not in row["fill_finish_reservation"]
               for row in r_plain["arms"][0]["replicates"])
    failed_plain = r_plain["arms"][0]["metrics"]["fill_finish_reservation"][
        "share_bound_node_failed_activation"]
    failed_backed = r1["arms"][0]["metrics"]["fill_finish_reservation"][
        "share_bound_node_failed_activation"]
    assert failed_backed <= failed_plain  # a successful backup is the bound node, and it did not fail
    # No replicate is made later by trying a backup first (common random numbers).
    for backed_row, plain_row in zip(r1["arms"][0]["replicates"], r_plain["arms"][0]["replicates"]):
        b = backed_row["milestones"]["days_to_first_gmp_lot"]
        p = plain_row["milestones"]["days_to_first_gmp_lot"]
        assert b is not None or p is None
        if b is not None and p is not None:
            assert b <= p + 1e-9


def test_comparison_includes_the_reserved_backup_sweep():
    from simulation.monte_carlo.compare_fill_finish_reservation import (BACKUP_ROW_SUFFIX, compare,
                                                                        comparison_bytes, render_markdown, row_label)
    from simulation.monte_carlo.run_mc import load_arm

    arms = [load_arm(ARMS / "arm_4_nodes.json")]
    variants = (("reserved 100%, failure P=0.25 (what-if)", 1.0, "binding", False, 0.25, 0),
                (row_label(1.0, 0.25, 1), 1.0, "binding", False, 0.25, 1),
                (row_label(1.0, 0.25, 2), 1.0, "binding", False, 0.25, 2))
    a = compare(arms, 5, 14, variants=variants)
    b = compare(arms, 5, 14, variants=variants)
    assert comparison_bytes(a) == comparison_bytes(b)
    res = a["results"]["4 nodes"]
    slips = [res[label]["versus_default"]["first_lot_mean_difference_days"] for label, *_ in variants]
    assert slips[0] >= slips[1] >= slips[2] >= 0  # backups only recover slippage
    failed = [res[label]["share_bound_node_failed_activation"] for label, *_ in variants]
    assert failed[0] >= failed[1] >= failed[2]
    assert [v["fill_finish_reserved_backups"] for v in a["config"]["variants"]] == [0, 1, 2]
    assert row_label(1.0, 0.25, 2) == ("reserved 100%, failure P=0.25, backups 2 "
                                       "(what-if; independent failures; spare-reservation cost not modelled)")
    assert BACKUP_ROW_SUFFIX == "(what-if; independent failures; spare-reservation cost not modelled)"
    for n in (1, 2):  # option D counts on every backup row, in JSON and table alike
        row = res[row_label(1.0, 0.25, n)]
        assert row["spare_reservations_held"] == n
        assert row["spare_reserved_node_days_unused"] >= 0
    assert "spare_reservations_held" not in res["reserved 100%, failure P=0.25 (what-if)"]
    assert f"| 4 nodes | {row_label(1.0, 0.25, 2)} |" in render_markdown(a)


def test_section_4_backup_rows_carry_the_exact_suffix():
    """Every backup row in docs/literature-priors.md section 4 ends its label
    with the exact suffix the one label function produces (#163, #166)."""
    from simulation.monte_carlo.compare_fill_finish_reservation import (BACKUP_ROW_SUFFIX,
                                                                        CONTENTION_ROW_SUFFIX,
                                                                        correlated_row_suffix, row_label)

    text = (ROOT / "docs/literature-priors.md").read_text(encoding="utf-8")
    section = text.split("## 4. Fill-finish lead time", 1)[1].split("\n## 5.", 1)[0]
    rows = [line for line in section.splitlines() if line.startswith("|") and ", backups " in line]
    independent = [line for line in rows if "independent failures" in line
                   and ", programmes " not in line]
    correlated = [line for line in rows if "correlated failures" in line]
    contention = [line for line in rows if ", programmes " in line]
    assert len(independent) == 12  # 3 arms x P = 0.1/0.25 x 1/2 backups
    assert len(correlated) == 12  # 3 arms x Q = 0/0.25/0.5/1 at P = 0.25, 2 backups
    assert len(contention) == 9  # 3 arms x 2/3/5 programmes at P = 0.25, 2 backups (#165)
    for line in independent:
        label = line.split("|")[2].strip()
        assert label.endswith(BACKUP_ROW_SUFFIX), label
        assert label in {row_label(1.0, p, n) for p in (0.1, 0.25) for n in (1, 2)}, label
    for line in contention:
        label = line.split("|")[2].strip()
        assert label.endswith(CONTENTION_ROW_SUFFIX), label
        assert label in {row_label(1.0, 0.25, 2, programmes=k) for k in (2, 3, 5)}, label
    for line in correlated:
        label = line.split("|")[2].strip()
        assert label in {row_label(1.0, 0.25, 2, q) for q in (0.0, 0.25, 0.5, 1.0)}, label
        assert any(label.endswith(correlated_row_suffix(q)) for q in (0.0, 0.25, 0.5, 1.0)), label


def _with_regions(nodes, regions):
    return [n.model_copy(update={"region": regions[n.id]}) if n.id in regions else n for n in nodes]


def test_common_cause_q0_leaves_the_run_unchanged(twin):
    nodes, draws, scenario, cmos = world(fill_finish_nodes=4)
    plain = single(nodes, draws, scenario, twin, reservation(cmos, failure=0.25, backups=2))
    q0 = single(nodes, draws, scenario, twin,
                reservation(cmos, failure=0.25, backups=2, common_cause=0.0))
    assert q0.model_dump_json() == plain.model_dump_json()  # Q = 0 draws and adds nothing
    from simulation.monte_carlo.run_mc import ArmConfig, load_arm, report_bytes, run_experiment

    base = load_arm(ARMS / "arm_4_nodes.json")
    assert base.fill_finish_reserved_common_cause is None
    arm_q0 = ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_share=1.0,
                                           fill_finish_reserved_failure=0.25,
                                           fill_finish_reserved_backups=2,
                                           fill_finish_reserved_common_cause=0.0))
    arm_plain = ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_share=1.0,
                                              fill_finish_reserved_failure=0.25,
                                              fill_finish_reserved_backups=2))
    r_q0, _ = run_experiment([arm_q0], base_seed=SEED, n=14, early_stop=False)
    r_plain, _ = run_experiment([arm_plain], base_seed=SEED, n=14, early_stop=False)
    assert report_bytes(r_q0) == report_bytes(r_plain)  # Q = 0 writes and draws nothing
    assert "fill_finish_reserved_common_cause" not in r_q0["arms"][0]


def test_common_cause_q1_same_region_backups_recover_nothing(twin):
    nodes, draws, scenario, cmos = world(fill_finish_nodes=4)
    nodes = _with_regions(nodes, {c: "illustrative_region_A" for c in cmos})
    # P = 0 isolates Q: at Q = 1 the primary and every same-region backup fail.
    on = single(nodes, draws, scenario, twin,
                reservation(cmos, failure=0.0, backups=3, common_cause=1.0))
    assert on.fill_finish_node == cmos[0]  # no backup left: lead-time wait as before
    assert on.milestones["days_to_first_gmp_lot"] == pytest.approx(67.0 + lead(cmos[0]))
    assert [e.type for e in on.events if e.type.startswith("fill_finish_backup")] == \
        ["fill_finish_backup_failed"] * 3


def test_common_cause_other_region_backup_recovers(twin):
    nodes, draws, scenario, cmos = world(fill_finish_nodes=4)
    # Seed 11 common-cause draws: region A 0.198, region C 0.839, so at Q = 0.5
    # region A fails together and region C does not.
    nodes = _with_regions(nodes, {cmos[0]: "illustrative_region_A", cmos[1]: "illustrative_region_A",
                                  cmos[2]: "illustrative_region_C", cmos[3]: "illustrative_region_C"})
    off = single(nodes, draws, scenario, twin)
    on = single(nodes, draws, scenario, twin,
                reservation(cmos, failure=0.0, backups=3, common_cause=0.5))
    # The same-region backup shares the common cause; the other-region one activates.
    assert on.fill_finish_node == cmos[2]
    assert on.milestones == off.milestones
    kinds = [e.type for e in on.events if e.type.startswith("fill_finish_backup")]
    assert kinds == ["fill_finish_backup_failed", "fill_finish_backup"]


def test_common_cause_draw_nests_across_q_and_combines_with_p():
    for region in ("illustrative_region_A", "illustrative_region_B", "illustrative_region_C"):
        assert not reserved_region_common_cause_fails(region, 0.0, RandomStreams(7))
        assert reserved_region_common_cause_fails(region, 1.0, RandomStreams(7))
        draw = RandomStreams(7).stream(fill_finish_reserved_common_cause_stream(region)).random()
        for q in (0.1, 0.25, 0.5):
            assert reserved_region_common_cause_fails(region, q, RandomStreams(7)) == (draw < q)
    shared = RandomStreams(7)  # one draw per region: repeated asks on one streams object agree
    assert reserved_region_common_cause_fails("illustrative_region_A", 0.5, shared) == \
        reserved_region_common_cause_fails("illustrative_region_A", 0.5, shared)
    low = {r for r in ("illustrative_region_A", "illustrative_region_B", "illustrative_region_C")
           if reserved_region_common_cause_fails(r, 0.25, RandomStreams(7))}
    high = {r for r in ("illustrative_region_A", "illustrative_region_B", "illustrative_region_C")
            if reserved_region_common_cause_fails(r, 0.75, RandomStreams(7))}
    assert low <= high
    with pytest.raises(ValueError):
        reserved_region_common_cause_fails("illustrative_region_A", 1.5, RandomStreams(7))
    # Q or P: either draw failing fails the node; neither failing leaves it up.
    node, region = "VP-01", "illustrative_region_A"
    assert reserved_fill_finish_node_fails(node, 0.0, RandomStreams(7),
                                           region=region, common_cause_probability=1.0)
    assert reserved_fill_finish_node_fails(node, 1.0, RandomStreams(7),
                                           region=region, common_cause_probability=0.0)
    assert not reserved_fill_finish_node_fails(node, 0.0, RandomStreams(7),
                                               region=region, common_cause_probability=0.0)
    with pytest.raises(ValueError):
        reserved_fill_finish_node_fails(node, 0.0, RandomStreams(7), common_cause_probability=0.5)


def test_monte_carlo_common_cause_is_recorded_deterministic_and_mitigates_less(twin):
    from simulation.monte_carlo.run_mc import ArmConfig, load_arm, report_bytes, run_experiment

    base = load_arm(ARMS / "arm_4_nodes.json")
    with pytest.raises(ValidationError):
        ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_common_cause=1.2))
    with pytest.raises(ValidationError):  # backups still need a failure lever, P or Q
        ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_backups=1,
                                      fill_finish_reserved_common_cause=0.0))
    backed_q = ArmConfig.model_validate(dict(base.model_dump(), fill_finish_reserved_share=1.0,
                                             fill_finish_reserved_backups=2,
                                             fill_finish_reserved_common_cause=1.0))
    r1, _ = run_experiment([backed_q], base_seed=SEED, n=28, early_stop=False)
    r2, _ = run_experiment([backed_q], base_seed=SEED, n=28, early_stop=False)
    assert report_bytes(r1) == report_bytes(r2)  # same seed, same bytes
    assert r1["arms"][0]["fill_finish_reserved_common_cause"] == 1.0
    assert r1["config"]["fill_finish_reservation"]["reserved_common_cause_probability"] == 0.0


def test_comparison_includes_the_common_cause_sweep():
    from simulation.monte_carlo.compare_fill_finish_reservation import (compare, comparison_bytes,
                                                                        correlated_row_suffix,
                                                                        render_markdown, row_label)
    from simulation.monte_carlo.run_mc import load_arm

    arms = [load_arm(ARMS / "arm_4_nodes.json")]
    variants = tuple((row_label(1.0, 0.25, 2, q), 1.0, "binding", False, 0.25, 2, q)
                     for q in (0.0, 0.25, 0.5, 1.0))
    a = compare(arms, 5, 14, variants=variants)
    b = compare(arms, 5, 14, variants=variants)
    assert comparison_bytes(a) == comparison_bytes(b)
    res = a["results"]["4 nodes"]
    slips = [res[row_label(1.0, 0.25, 2, q)]["versus_default"]["first_lot_mean_difference_days"]
             for q in (0.0, 0.25, 0.5, 1.0)]
    assert slips == sorted(slips)  # backup benefit only shrinks as Q rises (common random numbers)
    assert [v["fill_finish_reserved_common_cause"] for v in a["config"]["variants"]] == \
        [0.0, 0.25, 0.5, 1.0]
    assert row_label(1.0, 0.25, 2, 0.5) == ("reserved 100%, failure P=0.25, backups 2 "
                                            "(what-if; correlated failures Q=0.5; "
                                            "spare-reservation cost not modelled)")
    assert correlated_row_suffix(1.0) == \
        "(what-if; correlated failures Q=1; spare-reservation cost not modelled)"
    for q in (0.0, 0.25, 0.5, 1.0):  # option D counts stay on correlated rows too
        assert res[row_label(1.0, 0.25, 2, q)]["spare_reservations_held"] == 2
    assert f"| 4 nodes | {row_label(1.0, 0.25, 2, 1.0)} |" in render_markdown(a)


def _programmes(nodes, draws, scenario, twin, count, res):
    return simulate_programmes(scenario, nodes, draws, load_graph(twin.graph), twin, load_config(),
                               RandomStreams(SEED), programmes=count, fill_finish_reservation=res)


def test_spare_contention_off_at_one_programme_or_no_backups(twin):
    nodes, draws, scenario, cmos = world(fill_finish_nodes=3)
    one = _programmes(nodes, draws, scenario, twin, 1, reservation(cmos, backups=2))
    one_off = _programmes(nodes, draws, scenario, twin, 1, reservation(cmos, backups=0))
    assert one.model_dump_json() == one_off.model_dump_json()  # one programme: bytes unchanged
    two_off = _programmes(nodes, draws, scenario, twin, 2, reservation(cmos, backups=0))
    two_none = _programmes(nodes, draws, scenario, twin, 2, None)
    assert two_off.model_dump_json() == two_none.model_dump_json()  # N = 0: bytes unchanged
    assert not [e for e in two_off.events if "spare" in e.type]


def test_held_spares_leave_the_pool_and_release_at_first_fill(twin):
    nodes, draws, scenario, cmos = world(fill_finish_nodes=3)
    net = _programmes(nodes, draws, scenario, twin, 2, reservation(cmos, backups=2))
    p1, p2 = net.programmes
    # Spares come after the primary, as in #161: programme 1 leaves its
    # rank-1 node VP-01 free and holds ranks 2 and 3 (VP-02/VP-03) from
    # day 0, so programme 2's remaining order is VP-01 alone and it holds
    # no spare. Programme 1 binds VP-01; programme 2 binds VP-02 once
    # programme 1's spares are released at its first fill (day 61).
    assert (p1.spare_reservations_held, p2.spare_reservations_held) == (2, 0)
    assert (p1.fill_finish_node, p2.fill_finish_node) == ("VP-01", "VP-02")
    assert p1.milestones["days_to_first_gmp_lot"] == p2.milestones["days_to_first_gmp_lot"] == 67.0
    assert (p1.spare_reserved_node_days_unused, p2.spare_reserved_node_days_unused) == (122.0, 0.0)
    held = [(e.subject, e.detail) for e in net.events if e.type == "fill_finish_spares_held"]
    assert held == [("VP-02,VP-03", "P1:spare reservations held from day 0")]
    released = [(e.day, e.subject) for e in net.events if e.type == "fill_finish_spares_released"]
    assert released == [(61.0, "VP-02,VP-03")]


def test_spares_are_ranks_after_the_primary_on_the_four_node_arm(twin):
    nodes, draws, scenario, cmos = world(fill_finish_nodes=4)
    net = _programmes(nodes, draws, scenario, twin, 2, reservation(cmos, backups=2))
    p1, p2 = net.programmes
    # With 2 programmes on the 4-node arm and 2 backups, programme 1's
    # bound node is its rank-1 node and its spares are ranks 2 and 3;
    # rank 1 is not held at day 0, so no programme falls back to binding
    # one of its own spares as the primary.
    held = [(e.subject, e.detail) for e in net.events if e.type == "fill_finish_spares_held"]
    assert held[0] == ("VP-02,VP-03", "P1:spare reservations held from day 0")
    assert p1.fill_finish_node == "VP-01"
    assert p1.spare_reservations_held == 2
    assert p2.fill_finish_node not in ("VP-01", "VP-04")  # not programme 1's primary, not its own spare


def test_monte_carlo_spare_contention_rows_only_on_contention_arms(twin):
    from simulation.monte_carlo.run_mc import ArmConfig, load_arm, run_experiment

    base = load_arm(ARMS / "arm_4_plus_20_nodes.json")
    def arm(programmes, backups):
        return ArmConfig.model_validate(dict(base.model_dump(), programmes=programmes,
                                             fill_finish_reserved_share=1.0,
                                             fill_finish_reserved_failure=0.25,
                                             fill_finish_reserved_backups=backups))
    report, _ = run_experiment([arm(2, 2)], base_seed=7, n=14, early_stop=False)
    a = report["arms"][0]
    per = a["metrics"]["programmes"]["per_programme"]
    assert [e["programme"] for e in per] == [1, 2]
    for e in per:
        assert e["spare_reservations_held"]["mean"] > 0
        assert "spare_reserved_node_days_unused" in e and "spare_contention_wait_days" in e
    agg = a["metrics"]["programmes"]["aggregate"]
    assert agg["spare_reservations_held_total"]["mean"] == pytest.approx(
        sum(e["spare_reservations_held"]["mean"] for e in per), abs=0.01)
    assert "capacity cost to other programmes is modelled" in \
        a["metrics"]["fill_finish_reservation"]["spare_cost_definition"]
    assert "capacity cost to other programmes is modelled in their days" in \
        a["metrics"]["programmes"]["definition"]
    for programmes, backups in ((2, 0), (1, 2)):  # defaults keep their bytes: no spare fields added
        other, _ = run_experiment([arm(programmes, backups)], base_seed=7, n=14, early_stop=False)
        text = str(other["arms"][0]["metrics"])
        assert "spare_contention_wait_days" not in text
        if programmes == 2:
            assert "spare_reservations_held" not in text


def test_comparison_contention_rows_and_network_total():
    from simulation.monte_carlo.compare_fill_finish_reservation import (VARIANTS, compare,
                                                                        contention_row_suffix,
                                                                        render_markdown, row_label)
    from simulation.monte_carlo.run_mc import load_arm

    assert contention_row_suffix() == ("(what-if; independent failures; capacity cost to other "
                                       "programmes modelled, monetary cost not)")
    assert contention_row_suffix(0.5) == ("(what-if; correlated failures Q=0.5; capacity cost to "
                                          "other programmes modelled, monetary cost not)")
    assert row_label(1.0, 0.25, 2, programmes=3) == (
        "reserved 100%, failure P=0.25, backups 2, programmes 3 "
        "(what-if; independent failures; capacity cost to other programmes modelled, monetary cost not)")
    assert [v[7] for v in VARIANTS if len(v) == 8] == [2, 3, 5]  # the 2/3/5 sweep
    arms = [load_arm(ARMS / "arm_4_plus_20_nodes.json")]
    label = row_label(1.0, 0.25, 2, programmes=2)
    result = compare(arms, 7, 14, variants=((label, 1.0, "binding", False, 0.25, 2, None, 2),))
    row = result["results"]["4 + 20 nodes"][label]
    assert [e["programme"] for e in row["per_programme"]] == [1, 2]  # per-programme rows first
    total = row["network_total"]
    assert total["net_days_mean"] == pytest.approx(
        total["recovered_days_mean"] - total["lost_days_mean"], abs=0.01)
    assert total["recovered_days_mean"] >= 0 and total["lost_days_mean"] >= 0
    assert result["config"]["variants"][0]["programmes"] == 2
    assert f"| 4 + 20 nodes | {label} |" in render_markdown(result)
