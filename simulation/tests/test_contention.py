"""Several programmes competing for the same synthetic sites in the network model."""

import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from open_readiness_schemas.outbreak import NetworkState, OfflineWindow, PlatformDecision  # noqa: E402
from open_readiness_schemas.partners import FederationSpec  # noqa: E402
from open_readiness_schemas.simulation import RandomStreams  # noqa: E402
from simulation.scenarios.generator import generate_scenario, load_axes  # noqa: E402
from simulation.twin.attestation import load_config  # noqa: E402
from simulation.twin.des import (  # noqa: E402
    load_graph,
    load_twin_config,
    programme_platforms,
    simulate_programmes,
    simulate_response,
)
from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters  # noqa: E402


def world(mrna_sites: int, seed: int = 11):
    """``mrna_sites`` regional mRNA sites without fill-finish, plus one fill-finish-only CMO.

    Deterministic durations (``reference_100d``), tech-transfer speed 1, sequence on Day 0,
    no shocks: the design worked example gives a first GMP lot on day 67 for one programme.
    """
    streams = RandomStreams(seed)
    nodes = compose_federation(FederationSpec(population={"regional_mrna_dcvm": mrna_sites, "cmo_fillfinish": 1}),
                               load_archetypes(), streams)
    draws = {n.id: sample_parameters(n, streams).model_copy(update={"tech_transfer_speed": 1.0,
                                                                    "attestation_latency_days": 2.0})
             for n in nodes}
    sites = sorted(n.id for n in nodes if n.archetype == "regional_mrna_dcvm")
    cmo = next(n.id for n in nodes if n.archetype == "cmo_fillfinish")
    nodes = [n.model_copy(update={"capacity": n.capacity.model_copy(update={"fill_finish_capacity_per_day": None})})
             if n.id in sites else n for n in nodes]
    base, _ = generate_scenario(load_axes(), seed, 0, [n.id for n in nodes])
    scenario = base.model_copy(update={
        "platform": PlatformDecision(selection_mode="forced", candidate_platforms=["MRNA"], forced_platform="MRNA"),
        "network_state": NetworkState(), "material_shocks": [], "data_maturity_overlay": {},
        "pathogen": base.pathogen.model_copy(update={"sequence_available_day": 0}),
    })
    return nodes, draws, scenario, sites, cmo


@pytest.fixture(scope="module")
def twin():
    return load_twin_config().model_copy(update={"graph": "reference_100d"})


def run(nodes, draws, scenario, twin, programmes=2, **kw):
    return simulate_programmes(scenario, nodes, draws, load_graph(twin.graph), twin, load_config(), RandomStreams(11),
                               programmes=programmes, observe_planner=False, **kw)


def test_one_programme_is_the_single_programme_run(twin):
    for graph in ("reference_100d", "reference_100d_sampled"):
        t = twin.model_copy(update={"graph": graph})
        nodes, draws, scenario, _, _ = world(2)
        single = simulate_response(scenario, nodes, draws, load_graph(graph), t, load_config(), RandomStreams(11),
                                   observe_planner=False)
        network = run(nodes, draws, scenario, t, programmes=1)
        (prog,) = network.programmes
        assert prog.milestones == single.milestones and prog.lots == single.lots
        assert prog.activities == single.activities and prog.blockers == single.blockers
        assert prog.site_node == single.site_node and prog.fill_finish_node == single.fill_finish_node
        assert network.events == single.events and network.gap_incidents == single.gap_incidents
        assert prog.contention_wait_days == 0 and prog.lot_contention_wait_days == 0


def test_second_programme_waits_for_the_only_site_and_reports_contention(twin):
    nodes, draws, scenario, (site,), cmo = world(1)
    network = run(nodes, draws, scenario, twin)
    p1, p2 = network.programmes
    assert p1.site_node == p2.site_node == site
    assert p1.milestones["days_to_first_gmp_lot"] == 67.0  # programme 1 binds first: unchanged
    # Programme 1's set-up campaign (process set-up, fit-at-scale, CTM run) holds the site
    # from day 16 to day 51; programme 2 is ready on day 16 and waits 35 days.
    assert p2.activities["process_setup"].start_day == 51.0
    assert p2.contention_wait_days == 35.0
    assert p2.milestones["days_to_first_gmp_lot"] == 67.0 + 35.0
    # Programme 1's follow-on lots wait while programme 2 sets up on the site (day 67 to day 86);
    # then the site alternates lots, the programme with fewer lots first.
    assert [lot.release_day for lot in p1.lots] == [67.0, 100.0, 114.0, 156.0]
    assert [lot.release_day for lot in p2.lots] == [102.0, 128.0, 142.0, 170.0]
    assert p1.lot_contention_wait_days == 19.0 + 28.0 + 14.0  # days 67-86, 114-142, 156-170
    assert p2.lot_contention_wait_days == 12.0 + 14.0 + 10.0  # days 102-114, 142-156, 170-180 (open)
    assert "follow-on lots: waiting for site " + site + " (contention: held by programme P1)" in p2.blockers
    assert network.doses_by_day(100) == network.doses_by_day(100, 1) + network.doses_by_day(100, 2)
    # Before the site frees, programme 2 reports a contention blocker.
    short = run(nodes, draws, scenario, twin.model_copy(update={"until_day": 40}))
    blockers = short.programmes[1].blockers
    assert any(b.startswith("process_setup: waiting for a drug-substance site for MRNA (contention:") for b in blockers)
    assert short.programmes[1].contention_wait_days == 40.0 - 16.0  # an open wait counts to the horizon
    assert not any("contention" in b for b in short.programmes[0].blockers)


def test_two_eligible_sites_let_both_programmes_proceed_in_parallel(twin):
    nodes, draws, scenario, sites, cmo = world(2)
    network = run(nodes, draws, scenario, twin)
    p1, p2 = network.programmes
    assert {p1.site_node, p2.site_node} == set(sites)
    for p in (p1, p2):  # drug substance in parallel: set-up starts on day 16 at both sites
        assert p.activities["process_setup"].start_day == 16.0
        assert p.activities["analytical_release"].finish_day == 61.0
        assert p.lot_contention_wait_days == 0.0
    assert p1.milestones == {"days_to_eua_dossier": 72.0, "days_to_first_gmp_lot": 67.0}
    # The single fill-finish node is the only shared step (next test): 6 days for programme 2.
    assert p2.milestones == {"days_to_eua_dossier": 78.0, "days_to_first_gmp_lot": 73.0}
    assert p1.contention_wait_days == 0.0 and p2.contention_wait_days == 6.0
    assert not any("contention" in b for p in network.programmes for b in p.blockers)


def test_fill_finish_node_is_held_by_one_programme_at_a_time(twin):
    nodes, draws, scenario, sites, cmo = world(2)
    network = run(nodes, draws, scenario, twin)
    p1, p2 = network.programmes
    assert p1.fill_finish_node == p2.fill_finish_node == cmo  # the only fill-finish node
    # Both are ready on day 61; programme 1 fills first (6 d), programme 2 waits for the node.
    assert p1.activities["gmp_lot_released"].start_day == 61.0
    assert p2.activities["gmp_lot_released"].start_day == 67.0
    assert p2.contention_wait_days == 6.0


def test_gating_removes_contended_capacity_and_lengthens_the_wait(twin):
    from simulation.monte_carlo.run_mc import gate_sites

    nodes, draws, scenario, sites, cmo = world(2)
    everyone = {"joined_nodes": sites, "fill_finish_joined_nodes": [cmo]}
    reluctant = {"joined_nodes": sites[:1], "fill_finish_joined_nodes": [cmo]}
    ungated = run(gate_sites(nodes, everyone)[0], draws, scenario, twin)
    gated_nodes, out = gate_sites(nodes, reluctant)
    assert out == sites[1:]
    gated = run(gated_nodes, draws, scenario, twin)
    assert ungated.programmes[1].contention_wait_days == 6.0  # the shared fill-finish node only
    assert gated.programmes[1].contention_wait_days == 35.0  # the one joined site, held days 16 to 51
    assert gated.programmes[1].site_node == sites[0]  # the gated-out site is never bound
    assert (gated.programmes[1].milestones["days_to_first_gmp_lot"]
            > ungated.programmes[1].milestones["days_to_first_gmp_lot"])
    assert gated.doses_by_day(100) < ungated.doses_by_day(100)


def test_offline_site_is_still_held_and_attestation_still_drives_binding(twin):
    nodes, draws, scenario, sites, cmo = world(2)
    a, b = sites
    # Site a goes offline on day 0 but attests AVAILABLE until its first update (day 3):
    # nothing is bound before day 16, so both programmes see a as UNAVAILABLE then.
    down = scenario.model_copy(update={"network_state": NetworkState(
        offline_schedule=[OfflineWindow(node=a, from_day=0, to_day=None)])})
    network = run(nodes, draws, down, twin)
    p1, p2 = network.programmes
    assert p1.site_node == b  # attested AVAILABLE beats UNAVAILABLE
    assert p2.site_node == a  # the only free site, though attested UNAVAILABLE: bound, then waits offline
    assert p2.milestones["days_to_first_gmp_lot"] is None
    assert "process_setup: waiting for site " + a + " (offline)" in p2.blockers
    assert p2.contention_wait_days == 0.0  # waiting on an outage is not contention
    assert [g.node for g in network.gap_incidents] == [a]


def test_later_programmes_draw_from_their_own_streams():
    t = load_twin_config()
    assert t.graph == "reference_100d_sampled"
    nodes, draws, scenario, _, _ = world(2)
    single = simulate_response(scenario, nodes, draws, load_graph(t.graph), t, load_config(), RandomStreams(11),
                               observe_planner=False)
    network = run(nodes, draws, scenario, t, programmes=3)
    p1, p2, p3 = network.programmes
    for aid in ("seq_available", "antigen_design", "platform_selection"):
        assert p1.activities[aid].sampled_duration_days == single.activities[aid].sampled_duration_days
    assert p2.activities["antigen_design"].sampled_duration_days != p1.activities["antigen_design"].sampled_duration_days
    assert p3.activities["antigen_design"].sampled_duration_days != p2.activities["antigen_design"].sampled_duration_days
    again = run(nodes, draws, scenario, t, programmes=3)
    assert again.model_dump_json() == network.model_dump_json()


def test_programme_platforms_follow_the_scenario_or_an_explicit_list():
    nodes, _, scenario, _, _ = world(2)
    assert programme_platforms(scenario, nodes, 3) == ["MRNA"] * 3  # forced decision
    open_decision = scenario.model_copy(update={"platform": PlatformDecision(
        selection_mode="agent_choice", candidate_platforms=["VIRAL_VECTOR", "MRNA"])})
    # Ranked by eligible sites (two mRNA sites, no viral-vector site), then name; cycling past the end.
    assert [p.value for p in programme_platforms(open_decision, nodes, 3)] == ["MRNA", "VIRAL_VECTOR", "MRNA"]
    assert [p.value for p in programme_platforms(scenario, nodes, 2, ["VIRAL_VECTOR", "MRNA"])] == \
        ["VIRAL_VECTOR", "MRNA"]
    with pytest.raises(ValueError):
        programme_platforms(scenario, nodes, 2, ["MRNA"])
    with pytest.raises(ValueError):
        programme_platforms(scenario, nodes, 0)


def test_programme_without_an_eligible_site_is_reported_not_as_contention(twin):
    nodes, draws, scenario, _, _ = world(1)
    network = run(nodes, draws, scenario, twin, platforms=["MRNA", "VIRAL_VECTOR"])
    p2 = network.programmes[1]
    assert p2.site_node is None and "process_setup: no eligible site for VIRAL_VECTOR" in p2.blockers
    assert p2.contention_wait_days == 0.0
    with pytest.raises(ValueError):
        run(nodes, draws, scenario, twin, programmes=6)


def test_cli_runs_several_programmes():
    result = subprocess.run([sys.executable, str(ROOT / "simulation/twin/des.py"), "--seed", "7", "--programmes", "2"],
                            text=True, capture_output=True, timeout=180)
    assert result.returncode == 0, result.stderr
    assert "2 programmes competing for the same nodes" in result.stdout
    assert "P1:" in result.stdout and "P2:" in result.stdout and "not a forecast" in result.stdout


# -- Monte-Carlo integration ---------------------------------------------------------
ARMS = ROOT / "simulation/fixtures/monte_carlo"


@pytest.fixture(scope="module")
def multi_run(tmp_path_factory):
    from services.evidence_record.ledger import EvidenceLedger
    from simulation.monte_carlo.run_mc import load_arm, run_experiment

    small = load_arm(ARMS / "arm_4_nodes.json").model_copy(update={"programmes": 2})
    gated = load_arm(ARMS / "arm_4_plus_20_gated.json").model_copy(update={"programmes": 2})
    path = tmp_path_factory.mktemp("multi") / "evidence.sqlite"
    with EvidenceLedger(path) as ledger:
        report, _ = run_experiment([small, gated], base_seed=11, n=28, ledger=ledger, run_id="run-k2")
    return report, path, (small, gated)


def test_multi_programme_report_is_deterministic_and_replays(multi_run):
    from services.evidence_record.ledger import EvidenceLedger
    from simulation.monte_carlo.run_mc import render_html, replay_report, report_bytes, run_experiment

    report, path, arms = multi_run
    again, _ = run_experiment(list(arms), base_seed=11, n=28)
    assert report_bytes(again) == report_bytes(report)
    with EvidenceLedger(path) as ledger:
        assert report_bytes(replay_report(ledger, "run-k2")) == report_bytes(report)
    page = render_html(report)
    assert "2 competing programmes" in page and "Paired difference per programme" in page


def test_multi_programme_metrics_and_comparison(multi_run):
    report, _, _ = multi_run
    small, gated = report["arms"]
    assert small["programmes"] == 2 and gated["programmes"] == 2
    block = small["metrics"]["programmes"]
    assert block["count"] == 2 and [p["programme"] for p in block["per_programme"]] == [1, 2]
    agg = block["aggregate"]
    for key in ("share_of_programmes_within_window", "all_programmes_days_to_first_gmp_lot",
                "contention_wait_days_total", "lot_contention_wait_days_total", "doses_by_day_100_total"):
        assert key in agg
    # The arm's top-level metrics describe programme 1.
    assert small["metrics"]["days_to_first_gmp_lot"] == \
        dict(block["per_programme"][0]["milestones"]["days_to_first_gmp_lot"],
             confidence=small["metrics"]["days_to_first_gmp_lot"]["confidence"])
    for row in small["replicates"]:
        progs = row["programmes"]
        assert progs[0]["milestones"] == row["milestones"] and progs[0]["site_node"] == row["site_node"]
        assert all(p["contention_wait_days"] >= 0 for p in progs)
    assert any(p["contention_wait_days"] > 0 for r in small["replicates"] for p in r["programmes"])
    comp = report["comparisons"][0]["programmes"]
    assert comp["count"] == 2 and len(comp["per_programme"]) == 2 and "doses_by_day_100_total" in comp


def test_single_programme_arms_keep_their_report_shape():
    from simulation.monte_carlo.run_mc import ArmConfig, arm_record, load_arm
    from simulation.behaviour.negotiation import load_behaviour_config

    arm = load_arm(ARMS / "arm_4_nodes.json")
    assert arm.programmes == 1 and arm.programme_platforms is None
    assert arm.lot_fill_finish_contention is False
    rec = arm_record(arm, load_behaviour_config())
    assert "programmes" not in rec
    assert "lot_fill_finish_contention" not in rec
    with pytest.raises(ValidationError):
        ArmConfig.model_validate(dict(arm.model_dump(), programmes=2, programme_platforms=["MRNA"]))
    with pytest.raises(ValidationError):
        ArmConfig.model_validate(dict(arm.model_dump(), programmes=0))


def world_with_fill_finish(mrna_sites: int, fill_finish_nodes: int, seed: int = 11):
    """``mrna_sites`` regional mRNA sites (no fill-finish) plus ``fill_finish_nodes`` fill-finish CMOs."""
    streams = RandomStreams(seed)
    nodes = compose_federation(
        FederationSpec(population={"regional_mrna_dcvm": mrna_sites, "cmo_fillfinish": fill_finish_nodes}),
        load_archetypes(), streams,
    )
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
    return nodes, draws, scenario, sites, cmos


def test_followon_lots_contend_for_single_fill_finish_node_and_clear_with_two(twin):
    # Two programmes on separate drug-substance sites sharing one fill-finish node.
    nodes1, draws1, scenario1, _, (cmo,) = world_with_fill_finish(mrna_sites=2, fill_finish_nodes=1)
    default = run(nodes1, draws1, scenario1, twin)
    assert all(p.lot_contention_wait_days == 0.0 for p in default.programmes)

    contended = run(nodes1, draws1, scenario1, twin, allocation_policy="first_ready",
                    lot_fill_finish_contention=True)
    p1, p2 = contended.programmes
    assert p1.fill_finish_node == p2.fill_finish_node == cmo
    # P1 finishes lot 1 on day 67 and waits 6 d while P2 finishes gmp_lot_released (days 67-73).
    # On day 73 P1 runs lot 2 (73-87) while P2 waits 14 d; then they alternate under first_ready.
    assert [lot.release_day for lot in p1.lots] == [67.0, 87.0, 115.0, 143.0, 171.0]
    assert [lot.release_day for lot in p2.lots] == [73.0, 101.0, 129.0, 157.0]
    assert p1.lot_contention_wait_days == 6.0 + 14.0 + 14.0 + 14.0 + 9.0  # open wait days 171-180
    assert p2.lot_contention_wait_days == 14.0 + 14.0 + 14.0 + 14.0
    assert any("follow-on lots: waiting for fill-finish node " + cmo in b for b in p1.blockers)
    # Contention reduces doses released by day 100 compared to the uncontended default.
    assert contended.doses_by_day(100) == 3000.0 < default.doses_by_day(100)

    # With two fill-finish nodes each programme binds its own node: zero lot contention wait.
    nodes2, draws2, scenario2, _, cmos2 = world_with_fill_finish(mrna_sites=2, fill_finish_nodes=2)
    two_ff = run(nodes2, draws2, scenario2, twin, allocation_policy="first_ready",
                 lot_fill_finish_contention=True)
    q1, q2 = two_ff.programmes
    assert {q1.fill_finish_node, q2.fill_finish_node} == set(cmos2)
    assert q1.lot_contention_wait_days == 0.0 and q2.lot_contention_wait_days == 0.0
    assert [lot.release_day for lot in q1.lots[:3]] == [67.0, 81.0, 95.0]
    assert [lot.release_day for lot in q2.lots[:3]] == [67.0, 81.0, 95.0]
    assert two_ff.doses_by_day(100) == 6000.0


def test_lot_fill_finish_contention_is_opt_in_in_single_and_monte_carlo_runs(twin):
    from simulation.monte_carlo.run_mc import arm_record, load_arm, report_bytes, run_experiment
    from simulation.behaviour.negotiation import load_behaviour_config

    nodes, draws, scenario, _, _ = world_with_fill_finish(mrna_sites=2, fill_finish_nodes=1)
    single = simulate_response(scenario, nodes, draws, load_graph(twin.graph), twin, load_config(),
                               RandomStreams(11), observe_planner=False)
    (prog,) = run(nodes, draws, scenario, twin, programmes=1, lot_fill_finish_contention=True).programmes
    assert prog.milestones == single.milestones and prog.lots == single.lots
    assert prog.lot_contention_wait_days == 0.0

    base = load_arm(ARMS / "arm_4_nodes.json").model_copy(update={"programmes": 2})
    explicit_off = base.model_copy(update={"lot_fill_finish_contention": False})
    r_base, _ = run_experiment([base], base_seed=11, n=14)
    r_off, _ = run_experiment([explicit_off], base_seed=11, n=14)
    assert report_bytes(r_base) == report_bytes(r_off)

    on_arm = base.model_copy(update={"lot_fill_finish_contention": True})
    assert arm_record(on_arm, load_behaviour_config())["lot_fill_finish_contention"] is True
    r_on, _ = run_experiment([on_arm], base_seed=11, n=14)
    assert r_on["arms"][0]["lot_fill_finish_contention"] is True
    mean_off = r_base["arms"][0]["metrics"]["programmes"]["aggregate"]["lot_contention_wait_days_total"]["mean"]
    mean_on = r_on["arms"][0]["metrics"]["programmes"]["aggregate"]["lot_contention_wait_days_total"]["mean"]
    assert mean_on > mean_off
