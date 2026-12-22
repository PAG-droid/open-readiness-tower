import subprocess
import sys

import pytest
from pydantic import ValidationError

from open_readiness_schemas.outbreak import MaterialShock, NetworkState, OfflineWindow, PlatformDecision
from open_readiness_schemas.partners import FederationSpec
from open_readiness_schemas.simulation import RandomStreams
from simulation.scenarios.generator import generate_scenario, load_axes
from simulation.twin.attestation import load_config
from simulation.twin.des import ROOT, TwinConfig, load_graph, load_twin_config, simulate_response
from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters

POP = {"regional_mrna_dcvm": 2, "paper_records_site": 1}


def build(seed=11, latency=2.0, fits=None):
    streams = RandomStreams(seed)
    nodes = compose_federation(FederationSpec(population=POP), load_archetypes(), streams)
    draws = {}
    for n in nodes:
        d = sample_parameters(n, streams).model_copy(update={"tech_transfer_speed": 1.0, "attestation_latency_days": latency})
        if fits and n.id in fits:
            d = d.model_copy(update={"platform_fit": {**d.platform_fit, "MRNA": fits[n.id]}})
        draws[n.id] = d
    base, _ = generate_scenario(load_axes(), seed, 0, [n.id for n in nodes])
    # Sequence in hand on Day 0, so the hard-coded design-timeline days below
    # stay relative to the response start (seed 11 alone would draw day 1).
    scenario = base.model_copy(update={
        "platform": PlatformDecision(selection_mode="forced", candidate_platforms=["MRNA"], forced_platform="MRNA"),
        "network_state": NetworkState(), "material_shocks": [], "data_maturity_overlay": {},
        "pathogen": base.pathogen.model_copy(update={"sequence_available_day": 0}),
    })
    return streams, nodes, draws, scenario


@pytest.fixture(scope="module")
def deterministic_twin():
    return load_twin_config().model_copy(update={"graph": "reference_100d"})


def run(scenario, nodes, draws, streams, twin, **kw):
    return simulate_response(scenario, nodes, draws, load_graph(twin.graph), twin, load_config(), streams, **kw)


def mrna_ids(nodes):
    return sorted(n.id for n in nodes if n.archetype == "regional_mrna_dcvm")


def test_undisturbed_run_reproduces_the_critical_path_engine(deterministic_twin):
    streams, nodes, draws, scenario = build(fits=None)
    t = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False)
    assert t.milestones == {"days_to_eua_dossier": 72.0, "days_to_first_gmp_lot": 67.0}
    assert t.site_node in mrna_ids(nodes) and t.blockers == [] and t.gap_incidents == []
    assert t.provenance == "simulated" and t.rests_on_synthetic_nodes


def test_site_choice_prefers_higher_sampled_fit_among_available(deterministic_twin):
    a, b = None, None
    streams, nodes, draws, scenario = build()
    a, b = mrna_ids(nodes)
    streams, nodes, draws, scenario = build(fits={a: 0.2, b: 0.9})
    assert run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False).site_node == b


def test_in_flight_outage_adds_exactly_the_offline_span(deterministic_twin):
    streams, nodes, draws, scenario = build()
    site = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False).site_node
    t = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False,
            extra_shocks=[OfflineWindow(node=site, from_day=35, to_day=53)])
    ctm = t.activities["ctm_manufacture"]
    assert ctm.start_day == 30 and ctm.finish_day == 69 and ctm.paused_days == 18
    assert t.milestones["days_to_first_gmp_lot"] == 85


def test_same_day_finish_completes_before_the_shock(deterministic_twin):
    """Design timeline: process setup ends on day 30 as the site goes offline (30 to 48)."""
    streams, nodes, draws, scenario = build()
    site = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False).site_node
    t = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False,
            extra_shocks=[OfflineWindow(node=site, from_day=30, to_day=48)])
    assert t.activities["process_setup"].finish_day == 30 and t.activities["process_setup"].paused_days == 0
    assert t.activities["ctm_manufacture"].start_day == 48
    assert t.milestones["days_to_first_gmp_lot"] == 85  # +18 d


def test_shock_between_attestations_logs_one_gap_incident(deterministic_twin):
    streams, nodes, draws, scenario = build(latency=2.0)  # first status update on day 3, then every 7 days
    site = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False).site_node
    t = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False,
            extra_shocks=[OfflineWindow(node=site, from_day=4, to_day=20)])
    gaps = [g for g in t.gap_incidents if g.node == site]
    assert len(gaps) == 1 and gaps[0].start_day == 4 and gaps[0].end_day == 10


def test_day_zero_outage_is_hidden_until_the_next_attestation(deterministic_twin):
    streams, nodes, draws, scenario = build(latency=2.0)
    a, _ = mrna_ids(nodes)
    scenario = scenario.model_copy(update={"network_state": NetworkState(
        offline_schedule=[OfflineWindow(node=a, from_day=0, to_day=40)])})
    t = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False)
    (gap,) = [g for g in t.gap_incidents if g.node == a]
    assert gap.start_day == 0 and gap.end_day == 3


def test_paper_only_nodes_never_attest_and_never_raise_gaps(deterministic_twin):
    streams, nodes, draws, scenario = build()
    paper = next(n.id for n in nodes if n.archetype == "paper_records_site")
    t = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=True,
            extra_shocks=[OfflineWindow(node=paper, from_day=0, to_day=None)])
    assert not [g for g in t.gap_incidents if g.node == paper]
    assert all(o.attested[paper] == "UNKNOWN" for o in t.observations)
    assert not [e for e in t.events if e.type == "status_update" and e.subject == paper]


def test_material_shock_scales_activities_that_need_it(deterministic_twin):
    streams, nodes, draws, scenario = build()
    scenario = scenario.model_copy(update={"material_shocks": [MaterialShock(material="excipient", lead_time_multiplier=2.0)]})
    t = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False)
    assert t.activities["ctm_manufacture"].sampled_duration_days == 42
    assert t.milestones["days_to_first_gmp_lot"] == 88


def with_sequence_day(scenario, day):
    return scenario.model_copy(update={"pathogen": scenario.pathogen.model_copy(update={"sequence_available_day": day})})


@pytest.mark.parametrize("graph", ["reference_100d", "reference_100d_sampled"])
def test_sequence_available_day_shifts_the_response_by_exactly_that_many_days(graph):
    twin = load_twin_config().model_copy(update={"graph": graph})
    assert twin.sequence_gated_activities == ["seq_available"]
    streams, nodes, draws, scenario = build()
    day0 = run(scenario, nodes, draws, streams, twin, observe_planner=False)
    streams, nodes, draws, scenario = build()  # fresh streams: same sampled durations, only the day differs
    day5 = run(with_sequence_day(scenario, 5), nodes, draws, streams, twin, observe_planner=False)
    assert day5.activities["seq_available"].start_day == 5 and day0.activities["seq_available"].start_day == 0
    for name, d0 in day0.milestones.items():
        assert day5.milestones[name] == pytest.approx(d0 + 5)
    assert [e.day for e in day5.events if e.type == "arrival"] == [0]  # the response clock still starts on Day 0


def test_ungated_config_ignores_the_sequence_day(deterministic_twin):
    twin = deterministic_twin.model_copy(update={"sequence_gated_activities": []})
    streams, nodes, draws, scenario = build()
    t = run(with_sequence_day(scenario, 5), nodes, draws, streams, twin, observe_planner=False)
    assert t.milestones["days_to_first_gmp_lot"] == 67.0


def test_sequence_after_the_horizon_leaves_work_waiting(deterministic_twin):
    streams, nodes, draws, scenario = build()
    twin = deterministic_twin.model_copy(update={"until_day": 50})
    t = run(with_sequence_day(scenario, 60), nodes, draws, streams, twin, observe_planner=False)
    assert t.milestones == {"days_to_eua_dossier": None, "days_to_first_gmp_lot": None}
    assert "seq_available: waiting for the pathogen sequence" in t.blockers


def test_site_down_for_good_leaves_milestones_unreached_with_blockers(deterministic_twin):
    streams, nodes, draws, scenario = build()
    site = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False).site_node
    t = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False,
            extra_shocks=[OfflineWindow(node=site, from_day=20, to_day=None)])
    assert t.milestones == {"days_to_eua_dossier": None, "days_to_first_gmp_lot": None}
    assert any(b.startswith("process_setup: paused at horizon") for b in t.blockers)


def test_no_eligible_site_is_reported(deterministic_twin):
    streams, nodes, draws, scenario = build()
    scenario = scenario.model_copy(update={"platform": PlatformDecision(
        selection_mode="forced", candidate_platforms=["VIRAL_VECTOR"], forced_platform="VIRAL_VECTOR")})
    t = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False)
    assert t.site_node is None
    assert "process_setup: no eligible site for VIRAL_VECTOR" in t.blockers


def test_run_stops_at_the_horizon(deterministic_twin):
    streams, nodes, draws, scenario = build()
    twin = deterministic_twin.model_copy(update={"until_day": 50})
    t = run(scenario, nodes, draws, streams, twin, observe_planner=False)
    assert t.milestones["days_to_first_gmp_lot"] is None
    assert max(e.day for e in t.events) <= 50
    assert any("in progress at horizon" in b for b in t.blockers)


def test_rolling_window_observations_run_past_day_100(deterministic_twin):
    streams, nodes, draws, scenario = build()
    t = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=True)
    days = [o.day for o in t.observations]
    assert days == list(range(0, 181, 7))
    assert t.observations[0].allocations  # the planner allocates on day 0 from attested states
    assert all(isinstance(o.unresolved, list) for o in t.observations if o.day > 100)


def test_same_seed_gives_identical_timeline_and_sampled_durations_vary():
    twin = load_twin_config()
    assert twin.graph == "reference_100d_sampled"
    streams, nodes, draws, scenario = build(seed=5)
    a = run(scenario, nodes, draws, streams, twin, observe_planner=False)
    streams2, nodes2, draws2, scenario2 = build(seed=5)
    b = run(scenario2, nodes2, draws2, streams2, twin, observe_planner=False)
    assert a.model_dump_json() == b.model_dump_json()
    streams3, nodes3, draws3, scenario3 = build(seed=6)
    c = run(scenario3, nodes3, draws3, streams3, twin, observe_planner=False)
    assert c.activities["ctm_manufacture"].sampled_duration_days != a.activities["ctm_manufacture"].sampled_duration_days


def test_inputs_are_validated(deterministic_twin):
    streams, nodes, draws, scenario = build()
    with pytest.raises(ValueError):
        run(scenario, nodes, draws, streams, deterministic_twin,
            extra_shocks=[OfflineWindow(node="VP-99", from_day=1, to_day=2)])
    with pytest.raises(ValueError):
        run(scenario, nodes, {k: v for k, v in list(draws.items())[1:]}, streams, deterministic_twin)
    with pytest.raises(ValidationError):
        TwinConfig.model_validate({**deterministic_twin.model_dump(), "synthetic_only": False})
    for gated in (["no_such_activity"], ["antigen_design"]):  # unknown, or not a root activity
        with pytest.raises(ValueError):
            run(scenario, nodes, draws, streams, deterministic_twin.model_copy(update={"sequence_gated_activities": gated}))


# -- fill-finish binding, lots and doses -------------------------------------------
def with_capacity(nodes, ids, **fields):
    """Copy of ``nodes`` with capacity fields replaced on ``ids`` (synthetic test edits)."""
    from open_readiness_schemas.partners import IllustrativeQuantity
    def q(v):
        return None if v is None else IllustrativeQuantity(value=v)
    return [n.model_copy(update={"capacity": n.capacity.model_copy(update={k: q(v) for k, v in fields.items()})})
            if n.id in ids else n for n in nodes]


def single_fill_finish_world():
    """One mRNA site without fill-finish, plus one fill-finish-only CMO (VP-01)."""
    streams = RandomStreams(11)
    nodes = compose_federation(FederationSpec(population={"regional_mrna_dcvm": 1, "cmo_fillfinish": 1}),
                               load_archetypes(), streams)
    draws = {n.id: sample_parameters(n, streams).model_copy(update={"tech_transfer_speed": 1.0,
                                                                    "attestation_latency_days": 2.0})
             for n in nodes}
    cmo = next(n.id for n in nodes if n.archetype == "cmo_fillfinish")
    site = next(n.id for n in nodes if n.archetype == "regional_mrna_dcvm")
    nodes = with_capacity(nodes, {site}, fill_finish_capacity_per_day=None)
    _, _, _, scenario = build()
    scenario = scenario.model_copy(update={"scenario_id": scenario.scenario_id + "-ff"})
    return streams, nodes, draws, scenario, site, cmo


def test_fill_finish_step_needs_an_online_fill_finish_node(deterministic_twin):
    streams, nodes, draws, scenario, site, cmo = single_fill_finish_world()
    online = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False)
    assert online.site_node == site and online.fill_finish_node == cmo
    assert online.milestones["days_to_first_gmp_lot"] == 67.0 and online.lots[0].release_day == 67.0
    assert online.activities["gmp_lot_released"].node == cmo

    down = scenario.model_copy(update={"network_state": NetworkState(
        offline_schedule=[OfflineWindow(node=cmo, from_day=0, to_day=None)])})
    t = run(down, nodes, draws, RandomStreams(11), deterministic_twin, observe_planner=False)
    assert t.milestones == {"days_to_eua_dossier": None, "days_to_first_gmp_lot": None}
    assert t.fill_finish_node == cmo and t.lots == [] and t.doses_by_day(100) == 0.0
    assert f"gmp_lot_released: waiting for fill-finish node {cmo} (offline)" in t.blockers
    assert t.activities["analytical_release"].finish_day == 61.0  # everything upstream still ran


def test_fill_finish_outage_pauses_the_step_and_no_node_is_reported(deterministic_twin):
    streams, nodes, draws, scenario, site, cmo = single_fill_finish_world()
    t = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False,
            extra_shocks=[OfflineWindow(node=cmo, from_day=63, to_day=70)])
    assert t.activities["gmp_lot_released"].paused_days == 7
    assert t.milestones["days_to_first_gmp_lot"] == 74.0
    none = with_capacity(nodes, {cmo}, fill_finish_capacity_per_day=None)
    t = run(scenario, none, draws, RandomStreams(11), deterministic_twin, observe_planner=False)
    assert t.fill_finish_node is None and t.milestones["days_to_first_gmp_lot"] is None
    assert "gmp_lot_released: no eligible fill-finish node for MRNA" in t.blockers


def test_fill_finish_node_is_chosen_on_attested_status_then_id(deterministic_twin):
    _, nodes, _, _ = build()
    a, b = mrna_ids(nodes)
    streams, nodes, draws, scenario = build(latency=2.0, fits={a: 0.2, b: 0.9})  # drug substance at b
    t = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False)
    assert t.site_node == b and t.fill_finish_node == a  # fill-finish ignores fit: status, then id
    late = scenario.model_copy(update={"network_state": NetworkState(
        offline_schedule=[OfflineWindow(node=a, from_day=50, to_day=None)])})
    t = run(late, nodes, draws, RandomStreams(11), deterministic_twin, observe_planner=False)
    assert t.fill_finish_node == b  # a attested UNAVAILABLE by the time the step is ready
    assert t.milestones["days_to_first_gmp_lot"] == 67.0


def test_lots_follow_the_drug_substance_cadence_and_count_doses_by_day_100(deterministic_twin):
    streams, nodes, draws, scenario = build()
    t = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False)
    assert deterministic_twin.drug_substance_run_days == 14 and deterministic_twin.doses_per_illustrative_batch == 1000
    assert t.lot_interval_days == 14 and [lot.release_day for lot in t.lots][:3] == [67.0, 81.0, 95.0]
    assert all(lot.illustrative_batches == 1.0 for lot in t.lots)  # regional site: 1 illustrative batch per run
    assert t.doses_by_day(100) == 3000.0 and t.doses_by_day(66) == 0.0
    assert max(lot.release_day for lot in t.lots) <= deterministic_twin.until_day


def test_fill_finish_can_be_the_bottleneck(deterministic_twin):
    streams, nodes, draws, scenario = build()
    slow = with_capacity(nodes, set(mrna_ids(nodes)), fill_finish_capacity_per_day=0.05)  # 20 d per batch
    t = run(scenario, slow, draws, streams, deterministic_twin, observe_planner=False)
    assert t.lot_interval_days == pytest.approx(20.0)
    assert t.doses_by_day(100) == 2000.0  # lots on days 67 and 87


def test_lots_pause_while_the_fill_finish_node_is_down(deterministic_twin):
    streams, nodes, draws, scenario = build()
    ff = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False).fill_finish_node
    t = run(scenario, nodes, draws, RandomStreams(11), deterministic_twin, observe_planner=False,
            extra_shocks=[OfflineWindow(node=ff, from_day=70, to_day=80)])
    assert [lot.release_day for lot in t.lots][:3] == [67.0, 91.0, 105.0]
    assert t.doses_by_day(100) == 2000.0


def test_doses_by_day_100_are_zero_when_the_first_lot_comes_later(deterministic_twin):
    streams, nodes, draws, scenario = build()
    t = run(with_sequence_day(scenario, 40), nodes, draws, streams, deterministic_twin, observe_planner=False)
    assert t.milestones["days_to_first_gmp_lot"] == 107.0
    assert t.lots and t.doses_by_day(100) == 0.0  # lots exist, none by day 100


def test_doses_by_day_100_increase_with_drug_substance_capacity(deterministic_twin):
    streams, nodes, draws, scenario = build()
    base = run(scenario, nodes, draws, streams, deterministic_twin, observe_planner=False)
    bigger = with_capacity(nodes, set(mrna_ids(nodes)), drug_substance_capacity_per_run=2.0)
    more = run(scenario, bigger, draws, RandomStreams(11), deterministic_twin, observe_planner=False)
    assert more.milestones == base.milestones and more.site_node == base.site_node
    assert more.doses_by_day(100) > base.doses_by_day(100) > 0
    assert more.doses_by_day(100) == 2 * base.doses_by_day(100)  # same cadence (14 d run still the bottleneck)


def test_lot_settings_are_validated(deterministic_twin):
    with pytest.raises(ValidationError):
        TwinConfig.model_validate({**deterministic_twin.model_dump(), "doses_per_illustrative_batch": None})
    with pytest.raises(ValidationError):
        TwinConfig.model_validate({**deterministic_twin.model_dump(), "fill_finish_resources": []})
    without = TwinConfig.model_validate({**deterministic_twin.model_dump(), "fill_finish_resources": [],
                                         "drug_substance_run_days": None, "doses_per_illustrative_batch": None})
    streams, nodes, draws, scenario = build()
    t = run(scenario, nodes, draws, streams, without, observe_planner=False)
    assert t.milestones["days_to_first_gmp_lot"] == 67.0  # unbound fill-finish, as before
    assert t.fill_finish_node is None and t.lots == [] and t.doses_by_day(100) is None


def test_cli_prints_a_labelled_simulated_response():
    result = subprocess.run([sys.executable, str(ROOT / "simulation/twin/des.py"), "--seed", "7"],
                            text=True, capture_output=True, timeout=180)
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("SIMULATED response, synthetic nodes only.")
    assert "not a forecast" in result.stdout


def test_activity_holds_push_back_critical_work_and_float_absorbs_off_path_holds(deterministic_twin):
    _, nodes, draws, scenario = build(fits=None)

    def held(holds=None):
        return run(scenario, nodes, draws, RandomStreams(11), deterministic_twin, observe_planner=False,
                   activity_holds=holds)

    base = held()
    assert held({}).model_dump() == base.model_dump()  # no hold: the run is unchanged
    gmp = base.activities["gmp_lot_released"].start_day
    late = held({"gmp_lot_released": gmp + 3})
    assert late.milestones["days_to_first_gmp_lot"] == base.milestones["days_to_first_gmp_lot"] + 3
    assert late.activities["gmp_lot_released"].start_day == gmp + 3
    assert any(e.type == "hold_release" for e in late.events)
    off = base.activities["tech_transfer_second_site"].start_day
    assert held({"tech_transfer_second_site": off + 3}).milestones == base.milestones  # float absorbs it
    stuck = held({"gmp_lot_released": 500})
    assert stuck.milestones["days_to_first_gmp_lot"] is None
    assert any("held until day 500 by a delayed decision" in b for b in stuck.blockers)
    with pytest.raises(ValueError, match="held activity"):
        held({"no_such_step": 10})
