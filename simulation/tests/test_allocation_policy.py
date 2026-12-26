"""Explicit allocation policies: who binds a contested site or fill-finish node first."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from open_readiness_schemas.models import ProductionPlatform  # noqa: E402
from open_readiness_schemas.outbreak import NetworkState, OfflineWindow, PlatformDecision  # noqa: E402
from open_readiness_schemas.partners import FederationSpec  # noqa: E402
from open_readiness_schemas.simulation import RandomStreams  # noqa: E402
from simulation.register.check import RegisterError  # noqa: E402
from simulation.scenarios.generator import generate_scenario, load_axes  # noqa: E402
from simulation.twin.attestation import load_config  # noqa: E402
from simulation.twin.des import (  # noqa: E402
    ALLOCATION_POLICIES,
    AllocationConfig,
    load_allocation_config,
    load_graph,
    load_twin_config,
    simulate_programmes,
    simulate_response,
)
from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters  # noqa: E402

ARMS = ROOT / "simulation/fixtures/monte_carlo"
FIRST = "days_to_first_gmp_lot"


def world(speeds=(1.0, 1.0), fits=(0.9, 0.5), dual_platform_site=False, seed=11):
    """Two regional mRNA sites ``a`` and ``b`` (no fill-finish) and one fill-finish-only CMO.

    Deterministic durations (``reference_100d``), sequence on Day 0, no shocks:
    one programme alone reaches its first GMP lot on day 67. ``speeds`` and
    ``fits`` set each site's tech-transfer speed and mRNA fit (site ``a`` is
    preferred on fit). ``dual_platform_site`` also installs viral vector at ``a``.
    """
    streams = RandomStreams(seed)
    nodes = compose_federation(FederationSpec(population={"regional_mrna_dcvm": 2, "cmo_fillfinish": 1}),
                               load_archetypes(), streams)
    sites = sorted(n.id for n in nodes if n.archetype == "regional_mrna_dcvm")
    cmo = next(n.id for n in nodes if n.archetype == "cmo_fillfinish")
    draws = {}
    for n in nodes:
        d = sample_parameters(n, streams).model_copy(update={"tech_transfer_speed": 1.0,
                                                              "attestation_latency_days": 2.0})
        if n.id in sites:
            i = sites.index(n.id)
            fit = dict(d.platform_fit, MRNA=fits[i])
            if dual_platform_site and i == 0:
                fit["VIRAL_VECTOR"] = 0.5
            d = d.model_copy(update={"tech_transfer_speed": speeds[i], "platform_fit": fit})
        draws[n.id] = d
    out = []
    for n in nodes:
        if n.id in sites:
            update = {"fill_finish_capacity_per_day": None}
            if dual_platform_site and n.id == sites[0]:
                update["platforms_installed"] = ["MRNA", "VIRAL_VECTOR"]
            n = n.model_copy(update={"capacity": n.capacity.model_copy(update=update)})
        out.append(n)
    base, _ = generate_scenario(load_axes(), seed, 0, [n.id for n in out])
    scenario = base.model_copy(update={
        "platform": PlatformDecision(selection_mode="forced", candidate_platforms=["MRNA"], forced_platform="MRNA"),
        "network_state": NetworkState(), "material_shocks": [], "data_maturity_overlay": {},
        "pathogen": base.pathogen.model_copy(update={"sequence_available_day": 0}),
    })
    return out, draws, scenario, sites, cmo


@pytest.fixture(scope="module")
def twin():
    return load_twin_config().model_copy(update={"graph": "reference_100d"})


def run(nodes, draws, scenario, twin, programmes=2, **kw):
    return simulate_programmes(scenario, nodes, draws, load_graph(twin.graph), twin, load_config(), RandomStreams(11),
                               programmes=programmes, observe_planner=False, **kw)


def binding_order(network, kind="site_binding"):
    """Programmes in the order they bound a node of ``kind`` (from the event log)."""
    return [e.detail.split(":")[0] for e in network.events if e.type == kind and e.subject != "-"]


# -- the default is the original rule -------------------------------------------------
def test_default_policy_is_fixed_priority_and_one_programme_ignores_the_policy(twin):
    nodes, draws, scenario, _, _ = world()
    default = run(nodes, draws, scenario, twin, programmes=3)
    explicit = run(nodes, draws, scenario, twin, programmes=3, allocation_policy="fixed_priority")
    assert default.model_dump_json() == explicit.model_dump_json()
    single = simulate_response(scenario, nodes, draws, load_graph(twin.graph), twin, load_config(), RandomStreams(11),
                               observe_planner=False)
    for policy in ALLOCATION_POLICIES:
        (prog,) = run(nodes, draws, scenario, twin, programmes=1, allocation_policy=policy).programmes
        assert prog.milestones == single.milestones and prog.activities == single.activities
        assert prog.lots == single.lots and prog.site_node == single.site_node


def test_unknown_policy_and_bad_weights_are_refused(twin):
    nodes, draws, scenario, _, _ = world()
    with pytest.raises(ValueError, match="unknown allocation policy"):
        run(nodes, draws, scenario, twin, allocation_policy="lottery")
    weights = load_allocation_config().model_dump()
    with pytest.raises(ValidationError):
        AllocationConfig.model_validate(dict(weights, mission_priority_weights={"1": 1.0, "2": 2.0}))
    with pytest.raises(ValidationError):
        AllocationConfig.model_validate(dict(weights, mission_priority_weights={str(i): 0.0 for i in range(1, 6)}))


# -- a constructed two-programme case -------------------------------------------------------
def test_two_programmes_ready_together_bind_in_the_order_each_policy_sets(twin):
    """P1 (mRNA) may use site a or b and prefers a; P2 (viral vector) can use only site a.

    Both request a site on day 16 and the one fill-finish node on day 61 (when
    they run in parallel). Each policy's binding order and its consequence:
    """
    nodes, draws, scenario, (a, b), cmo = world(dual_platform_site=True)
    platforms = [ProductionPlatform.MRNA, ProductionPlatform.VIRAL_VECTOR]
    out = {policy: run(nodes, draws, scenario, twin, platforms=platforms, allocation_policy=policy)
           for policy in ALLOCATION_POLICIES}

    def summary(policy):
        p1, p2 = out[policy].programmes
        return (binding_order(out[policy]), p1.site_node, p2.site_node,
                binding_order(out[policy], "fill_finish_binding"),
                p1.milestones[FIRST], p2.milestones[FIRST], p1.contention_wait_days, p2.contention_wait_days)

    # Columns: site-binding order, P1 site, P2 site, fill-finish binding order, P1 and P2 first GMP lot,
    # P1 and P2 set-up contention wait.
    # fixed_priority: P1 binds first and takes a; P2's only site is held for P1's set-up campaign (days 16-51).
    assert summary("fixed_priority") == (["P1", "P2"], a, a, ["P1", "P2"], 67.0, 102.0, 0.0, 35.0)
    # first_ready: both asked on day 16, a tie, so programme order decides: identical to fixed_priority.
    # With two programmes first_ready always equals fixed_priority: a queue of two needs a third holder.
    assert summary("first_ready") == summary("fixed_priority")
    # mission_priority (illustrative weight 2 for programme 2): P2 binds a first, P1 falls back to b;
    # both reach fill-finish on day 61 and P2 fills first.
    assert summary("mission_priority") == (["P2", "P1"], b, a, ["P2", "P1"], 73.0, 67.0, 6.0, 0.0)
    # fewest_options: P2 has one free site, P1 two, so P2 binds a and P1 takes b; at fill-finish both have
    # one option and asked the same day, so programme order decides: P1 fills first.
    assert summary("fewest_options") == (["P2", "P1"], b, a, ["P1", "P2"], 67.0, 73.0, 0.0, 6.0)
    # most_delayed: nobody has lost a contention day on day 16, so programme order decides; on day 51 P2
    # has lost 35 days, but nobody else is asking. Identical to fixed_priority here.
    assert summary("most_delayed") == summary("fixed_priority")
    # Total output: keeping both programmes in parallel releases more illustrative doses by day 100.
    assert out["fixed_priority"].doses_by_day(100) == 2000.0
    assert out["fewest_options"].doses_by_day(100) == out["mission_priority"].doses_by_day(100) == 5000.0


def test_mission_weights_decide_and_come_from_the_config(twin):
    nodes, draws, scenario, (a, b), cmo = world(dual_platform_site=True)
    platforms = [ProductionPlatform.MRNA, ProductionPlatform.VIRAL_VECTOR]
    favour_p1 = load_allocation_config().model_copy(update={"mission_priority_weights": {
        "1": 3.0, "2": 2.0, "3": 1.0, "4": 1.0, "5": 1.0}})
    network = run(nodes, draws, scenario, twin, platforms=platforms, allocation_policy="mission_priority",
                  allocation=favour_p1)
    assert binding_order(network) == ["P1", "P2"]
    assert network.programmes[1].contention_wait_days == 35.0


# -- a constructed three-programme case: two programmes queue for one node ----------------------
def queue_world():
    """Three mRNA programmes, site a slow (speed 1.5), site b fast (0.5), the only fill-finish node down days 40-100.

    Day 16: P1 binds a, P2 binds b, P3 waits for a site. P2 finishes its set-up on
    day 33.5 and P3 takes b; P2 binds the fill-finish node on day 43.5 (down) and
    fills on days 100-106. P3 asks for it on day 61, P1 on day 78.5: both queue.
    """
    nodes, draws, scenario, sites, cmo = world(speeds=(1.5, 0.5))
    down = scenario.model_copy(update={"network_state": NetworkState(
        offline_schedule=[OfflineWindow(node=cmo, from_day=40, to_day=100)])})
    return nodes, draws, down, sites, cmo


def test_who_fills_first_when_two_programmes_queue(twin):
    nodes, draws, scenario, (a, b), cmo = queue_world()
    out = {policy: run(nodes, draws, scenario, twin, programmes=3, allocation_policy=policy)
           for policy in ALLOCATION_POLICIES}
    fixed = out["fixed_priority"]
    p1, p2, p3 = fixed.programmes
    assert (p1.site_node, p2.site_node, p3.site_node) == (a, b, b)
    assert p3.activities["process_setup"].start_day == 33.5
    binds = [e for e in fixed.events if e.type == "fill_finish_binding"]
    assert (binds[0].day, binds[0].detail.split(":")[0]) == (43.5, "P2")  # bound while down
    assert p2.activities["gmp_lot_released"].start_day == 100.0  # starts once the node recovers
    assert p2.milestones[FIRST] == 106.0
    # fixed_priority: programme 1 fills first although programme 3 has queued since day 61.
    assert binding_order(fixed, "fill_finish_binding") == ["P2", "P1", "P3"]
    assert (p1.milestones[FIRST], p3.milestones[FIRST]) == (112.0, 118.0)
    # first_ready: programme 3 asked first (day 61 against 78.5).
    first = out["first_ready"].programmes
    assert binding_order(out["first_ready"], "fill_finish_binding") == ["P2", "P3", "P1"]
    assert (first[0].milestones[FIRST], first[2].milestones[FIRST]) == (118.0, 112.0)
    # most_delayed: programme 3 has lost 17.5 set-up days waiting for a site plus 45 at fill-finish,
    # programme 1 has lost 27.5: programme 3 first.
    assert binding_order(out["most_delayed"], "fill_finish_binding") == ["P2", "P3", "P1"]
    # fewest_options: both have the one node, both held: a tie on options, so earliest request.
    assert binding_order(out["fewest_options"], "fill_finish_binding") == ["P2", "P3", "P1"]
    # mission_priority (programme 2 weighted): programme 2 binds the better site a on day 16, programme 1
    # takes b, and at the fill-finish queue programme 2 (weight 2) goes ahead of programme 3, which asked first.
    mission = out["mission_priority"]
    m1, m2, m3 = mission.programmes
    assert (m1.site_node, m2.site_node, m3.site_node) == (b, a, b)
    assert binding_order(mission, "fill_finish_binding") == ["P1", "P2", "P3"]
    assert m2.activities["gmp_lot_released"].start_day < m3.activities["gmp_lot_released"].start_day
    assert m3.milestones[FIRST] == 118.0


def test_most_delayed_compensates_the_programme_that_already_waited(twin):
    """Site a slow (1.5), site b normal (1.0), the only fill-finish node down days 55-110.

    P1 binds a and P2 binds b on day 16; P3 waits 35 days for b (days 16-51).
    P2 binds the fill-finish node on day 61 and fills on days 110-116. P1 asks
    for it on day 78.5, P3 on day 96. On day 116 P1 asked first, but P3 has
    lost 35 + 20 = 55 contention days against P1's 37.5.
    """
    nodes, draws, scenario, (a, b), cmo = world(speeds=(1.5, 1.0))
    down = scenario.model_copy(update={"network_state": NetworkState(
        offline_schedule=[OfflineWindow(node=cmo, from_day=55, to_day=110)])})
    out = {policy: run(nodes, draws, down, twin, programmes=3, allocation_policy=policy)
           for policy in ALLOCATION_POLICIES}
    p1, p2, p3 = out["first_ready"].programmes
    assert (p1.site_node, p2.site_node, p3.site_node) == (a, b, b)
    assert p3.activities["process_setup"].start_day == 51.0
    for policy in ("fixed_priority", "first_ready", "fewest_options"):
        assert binding_order(out[policy], "fill_finish_binding") == ["P2", "P1", "P3"], policy
    assert (p1.milestones[FIRST], p3.milestones[FIRST]) == (122.0, 128.0)
    delayed = out["most_delayed"].programmes
    assert binding_order(out["most_delayed"], "fill_finish_binding") == ["P2", "P3", "P1"]
    assert (delayed[0].milestones[FIRST], delayed[2].milestones[FIRST]) == (128.0, 122.0)


# -- determinism and common random numbers ---------------------------------------------------
def test_each_policy_is_deterministic_and_shares_random_numbers():
    t = load_twin_config()  # sampled durations
    nodes, draws, scenario, _, _ = world()
    runs = {}
    for policy in ALLOCATION_POLICIES:
        first = run(nodes, draws, scenario, t, programmes=3, allocation_policy=policy)
        again = run(nodes, draws, scenario, t, programmes=3, allocation_policy=policy)
        assert first.model_dump_json() == again.model_dump_json()
        runs[policy] = first
    # Steps before any site binding draw the same durations whatever the policy.
    for i in range(3):
        for aid in ("seq_available", "antigen_design", "platform_selection", "analytical_release"):
            values = {runs[p].programmes[i].activities[aid].sampled_duration_days for p in ALLOCATION_POLICIES}
            assert len(values) == 1, (i, aid, values)


@pytest.fixture(scope="module")
def mc_runs(tmp_path_factory):
    from services.evidence_record.ledger import EvidenceLedger
    from simulation.monte_carlo.run_mc import load_arm, run_experiment

    arm = load_arm(ARMS / "arm_4_nodes.json")
    out = {}
    path = tmp_path_factory.mktemp("alloc") / "evidence.sqlite"
    with EvidenceLedger(path) as ledger:
        for policy in ("fixed_priority", "mission_priority"):
            variant = arm.model_copy(update={"programmes": 3, "allocation_policy": policy})
            out[policy] = (variant, run_experiment([variant], base_seed=7, n=14, early_stop=False, ledger=ledger,
                                                   run_id=f"run-{policy}")[0])
    return out, path


def test_monte_carlo_policy_runs_replay_and_share_replicates(mc_runs):
    from services.evidence_record.ledger import EvidenceLedger
    from simulation.monte_carlo.run_mc import render_html, replay_report, report_bytes, run_experiment

    out, path = mc_runs
    fixed, mission = out["fixed_priority"][1], out["mission_priority"][1]
    variant = out["mission_priority"][0]
    assert report_bytes(run_experiment([variant], base_seed=7, n=14, early_stop=False)[0]) == report_bytes(mission)
    with EvidenceLedger(path) as ledger:
        for policy, (_, report) in out.items():
            assert report_bytes(replay_report(ledger, f"run-{policy}")) == report_bytes(report)
    # The default policy writes nothing new; mission_priority records itself and its registered weights.
    assert "allocation_policy" not in fixed["arms"][0] and "allocation" not in fixed["config"]
    assert mission["arms"][0]["allocation_policy"] == "mission_priority"
    assert mission["config"]["allocation"]["mission_priority_weights"]["2"] == 2.0
    assert "mission_priority allocation policy" in mission["arms"][0]["metrics"]["programmes"]["definition"]
    assert "allocation policy mission_priority" in render_html(mission)
    # Common random numbers: the same scenarios, strata and federations under both policies.
    for f, m in zip(fixed["arms"][0]["replicates"], mission["arms"][0]["replicates"]):
        assert (f["scenario_id"], f["stratum"], f["offline_on_day0"], f["negotiation"]) == \
            (m["scenario_id"], m["stratum"], m["offline_on_day0"], m["negotiation"])


def test_changed_mission_weights_must_be_registered():
    from simulation.monte_carlo.run_mc import load_arm, run_experiment

    arm = load_arm(ARMS / "arm_4_nodes.json").model_copy(update={"programmes": 2,
                                                                   "allocation_policy": "mission_priority"})
    edited = load_allocation_config().model_copy(update={"mission_priority_weights": {
        "1": 5.0, "2": 1.0, "3": 1.0, "4": 1.0, "5": 1.0}})
    with pytest.raises(RegisterError, match="allocation.mission_priority_weights"):
        run_experiment([arm], base_seed=7, n=1, allocation=edited)
    # A run that does not read the weights does not need them registered (a register without the entry works).
    from simulation.register.check import Register, load_register

    full = load_register()
    without = Register(note=full.note, entries=[e for e in full.entries if not e.id.startswith("allocation.")])
    plain = arm.model_copy(update={"allocation_policy": "first_ready"})
    run_experiment([plain], base_seed=7, n=1, register=without)
    with pytest.raises(RegisterError, match="unregistered parameter"):
        run_experiment([arm], base_seed=7, n=1, register=without)


def test_weights_are_in_the_register():
    from simulation.register.check import default_parameters, load_register

    params = default_parameters()
    entry = load_register().by_id()["allocation.mission_priority_weights"]
    assert entry.kind == "allocation_policy" and entry.calibration == "uncalibrated"
    assert entry.value_sha256 == params["allocation.mission_priority_weights"].value_sha256


# -- comparison script --------------------------------------------------------------------
def test_compare_policies_is_deterministic_and_labelled():
    from simulation.monte_carlo.compare_policies import compare, comparison_bytes, render_markdown
    from simulation.monte_carlo.run_mc import load_arm

    arms = [load_arm(ARMS / "arm_4_nodes.json")]
    one = compare(arms, base_seed=7, n=14, programmes=3)
    two = compare(arms, base_seed=7, n=14, programmes=3)
    assert comparison_bytes(one) == comparison_bytes(two)
    assert one["provenance"] == "simulated" and "not a recommendation" in one["notice"]
    assert one["config"]["policies"] == list(ALLOCATION_POLICIES) and one["config"]["common_random_numbers"]
    for policy in ALLOCATION_POLICIES:
        entry = one["results"][policy]["4 nodes"]
        assert len(entry["per_programme"]) == 3
        fair = entry["fairness"]
        assert 0 <= fair["worst_programme_share_within_window"] <= fair["best_programme_share_within_window"] <= 1
        assert fair["first_lot_spread_days_mean"] >= 0
        assert ("versus_fixed_priority" in entry) == (policy != "fixed_priority")
    table = render_markdown(one)
    assert "| 4 nodes | mission_priority |" in table and "not a recommendation" in table
    with pytest.raises(ValueError):
        compare(arms, base_seed=7, n=14, programmes=1)


def test_seed_sweep_has_one_row_per_seed_and_leaves_the_default_output_unchanged(tmp_path):
    from simulation.monte_carlo.compare_policies import compare, comparison_bytes, main
    from simulation.monte_carlo.run_mc import load_arm

    arm = ARMS / "arm_4_nodes.json"
    arms = [load_arm(arm)]
    default_out, sweep_out = tmp_path / "default", tmp_path / "sweep"
    assert main(["--n", "14", "--base-seed", "7", "--programmes", "3", "--arm", str(arm), "--out", str(default_out)]) == 0
    assert (default_out / "comparison.json").read_bytes() == comparison_bytes(compare(arms, base_seed=7, n=14, programmes=3))
    assert not (default_out / "seeds.json").exists() and not (default_out / "seeds.md").exists()
    assert main(["--n", "14", "--seeds", "7", "11", "13", "--programmes", "3", "--arm", str(arm),
                 "--out", str(sweep_out)]) == 0
    assert not (sweep_out / "comparison.json").exists()
    sweep = json.loads((sweep_out / "seeds.json").read_text(encoding="utf-8"))
    assert sweep["provenance"] == "simulated" and "not a recommendation" in sweep["notice"]
    assert sweep["config"]["base_seeds"] == [7, 11, 13] and sweep["config"]["policies"] == list(ALLOCATION_POLICIES)
    rows = sweep["rows"]
    assert len(rows) == 3 * len(ALLOCATION_POLICIES) and {r["seed"] for r in rows} == {7, 11, 13}
    for seed in (7, 11, 13):
        seeded = [r for r in rows if r["seed"] == seed]
        assert [r["policy"] for r in seeded] == list(ALLOCATION_POLICIES)
        groups = sweep["rank_by_seed"]["4 nodes"][str(seed)]
        assert [p for group in groups for p in group] == sorted(
            ALLOCATION_POLICIES,
            key=lambda p: next(
                (-r["share_of_programmes_within_window"], -r["worst_programme_share_within_window"])
                for r in seeded if r["policy"] == p
            ),
        )
        expected_ranks = {}
        pos = 1
        for group in groups:
            for p in group:
                expected_ranks[p] = pos
            pos += len(group)
        assert {r["policy"]: r["rank"] for r in seeded} == expected_ranks
        for r in seeded:
            assert 0 <= r["worst_programme_share_within_window"] <= r["share_of_programmes_within_window"] <= 1
    table = (sweep_out / "seeds.md").read_text(encoding="utf-8")
    assert table.count("| 4 nodes |") == len(rows) and "seed 7:" in table and "seed 13:" in table
    with pytest.raises(ValueError):
        from simulation.monte_carlo.compare_policies import compare_seeds
        compare_seeds(arms, [], n=14, programmes=3)


def test_tied_policies_share_competition_rank_in_seed_sweep(monkeypatch):
    from simulation.monte_carlo import compare_policies

    policies = list(ALLOCATION_POLICIES)

    def make_comparison(seed, scores):
        return {
            "label": "SYNTHETIC",
            "confidence": {"level": "low"},
            "config": {
                "base_seed": seed, "replicates_per_arm": 14, "sampling": "stratified",
                "programmes": 3, "policies": policies, "arms": ["arm_a", "arm_b"],
                "primary_milestone": FIRST, "window_days": 100, "horizon_day": 180,
                "register_sha256": "abc",
            },
            "results": {
                p: {
                    arm: {
                        "share_of_programmes_within_window": scores[arm][p][0],
                        "fairness": {"worst_programme_share_within_window": scores[arm][p][1]},
                    }
                    for arm in ("arm_a", "arm_b")
                }
                for p in policies
            },
        }

    # arm_a keeps the exact same competition ranking (1, 2, 2, 2, 5) on both seeds;
    # arm_b ties first_ready and fewest_options on seed 1, then breaks the tie on seed 2.
    by_seed = {
        1: make_comparison(1, {
            "arm_a": {
                "fixed_priority": (0.4, 0.3), "first_ready": (0.6, 0.5), "mission_priority": (0.8, 0.7),
                "fewest_options": (0.6, 0.5), "most_delayed": (0.6, 0.5),
            },
            "arm_b": {
                "fixed_priority": (0.5, 0.4), "first_ready": (0.7, 0.6), "mission_priority": (0.7, 0.6),
                "fewest_options": (0.3, 0.2), "most_delayed": (0.3, 0.2),
            },
        }),
        2: make_comparison(2, {
            "arm_a": {
                "fixed_priority": (0.5, 0.4), "first_ready": (0.7, 0.6), "mission_priority": (0.9, 0.8),
                "fewest_options": (0.7, 0.6), "most_delayed": (0.7, 0.6),
            },
            "arm_b": {
                "fixed_priority": (0.5, 0.4), "first_ready": (0.7, 0.6), "mission_priority": (0.8, 0.6),
                "fewest_options": (0.3, 0.2), "most_delayed": (0.3, 0.2),
            },
        }),
    }
    monkeypatch.setattr(compare_policies, "compare", lambda arms, seed, *a, **kw: by_seed[seed])

    sweep = compare_policies.compare_seeds([], [1, 2], n=14, programmes=3, policies=policies)
    arm_a_s1 = {r["policy"]: r["rank"] for r in sweep["rows"] if r["arm"] == "arm_a" and r["seed"] == 1}
    assert arm_a_s1 == {
        "mission_priority": 1, "first_ready": 2, "fewest_options": 2, "most_delayed": 2, "fixed_priority": 5,
    }
    arm_b_s1 = {r["policy"]: r["rank"] for r in sweep["rows"] if r["arm"] == "arm_b" and r["seed"] == 1}
    assert arm_b_s1 == {
        "first_ready": 1, "mission_priority": 1, "fixed_priority": 3, "fewest_options": 4, "most_delayed": 4,
    }
    assert sweep["rank_by_seed"]["arm_a"]["1"] == [
        ["mission_priority"], ["first_ready", "fewest_options", "most_delayed"], ["fixed_priority"],
    ]
    assert sweep["rank_same_on_every_seed"] == {"arm_a": True, "arm_b": False}
    md = compare_policies.render_seeds_markdown(sweep)
    assert "mission_priority > first_ready = fewest_options = most_delayed > fixed_priority" in md
    assert "(same on every seed)" in md and "(differs between seeds)" in md


def test_cli_accepts_an_allocation_policy(tmp_path):
    result = subprocess.run([sys.executable, str(ROOT / "simulation/twin/des.py"), "--seed", "7", "--programmes", "3",
                             "--allocation-policy", "first_ready"], text=True, capture_output=True, timeout=180)
    assert result.returncode == 0, result.stderr
    assert "allocation policy first_ready" in result.stdout and "not a forecast" in result.stdout
    fixture = json.loads((ROOT / "simulation/fixtures/allocation_policy.json").read_text(encoding="utf-8"))
    assert fixture["synthetic_only"] is True


def test_allocation_policy_orders_waiting_followon_lots_at_fill_finish(twin):
    """When lot_fill_finish_contention is on, waiting follow-on lots follow the active policy."""
    nodes, draws, scenario, _, cmo = world()

    fixed = run(nodes, draws, scenario, twin, allocation_policy="fixed_priority",
                lot_fill_finish_contention=True)
    # Under fixed_priority, P1 keeps winning the freed fill-finish node ahead of P2.
    assert len(fixed.programmes[0].lots) > len(fixed.programmes[1].lots)
    assert fixed.programmes[1].lot_contention_wait_days == 180.0 - 73.0

    first_ready = run(nodes, draws, scenario, twin, allocation_policy="first_ready",
                      lot_fill_finish_contention=True)
    # Under first_ready, P1 and P2 alternate follow-on lots by earliest request day.
    assert [lot.release_day for lot in first_ready.programmes[0].lots] == [67.0, 87.0, 115.0, 143.0, 171.0]
    assert [lot.release_day for lot in first_ready.programmes[1].lots] == [73.0, 101.0, 129.0, 157.0]

    mission = run(nodes, draws, scenario, twin, allocation_policy="mission_priority",
                  lot_fill_finish_contention=True)
    # Under mission_priority (P2 weighted 2 vs P1 weighted 1), P2 wins follow-on lots ahead of P1.
    assert len(mission.programmes[1].lots) > len(mission.programmes[0].lots)
    assert mission.programmes[0].lot_contention_wait_days > mission.programmes[1].lot_contention_wait_days

    delayed = run(nodes, draws, scenario, twin, allocation_policy="most_delayed",
                  lot_fill_finish_contention=True)
    # Under most_delayed, P2 (having waited 6 d setup + 14 d lot = 20 d by day 87) takes lot 2 ahead of P1.
    assert [lot.release_day for lot in delayed.programmes[1].lots[:2]] == [73.0, 101.0]
    assert delayed.programmes[0].fill_finish_node == delayed.programmes[1].fill_finish_node == cmo

    # fewest_options: P1 (MRNA, 2 eligible fill-finish nodes: cmo_a and cmo_b) and P2 (VIRAL_VECTOR,
    # 1 eligible fill-finish node: cmo_a) both bind cmo_a because P3 holds cmo_b. P1 finishes lot 1
    # earlier (asks for lot 2 first) and has lower programme index, so fixed_priority and first_ready
    # give P1 lot 2 first; fewest_options gives P2 lot 2 first because P2 has fewer eligible nodes.
    streams = RandomStreams(11)
    ff2_nodes = compose_federation(
        FederationSpec(population={"regional_mrna_dcvm": 3, "cmo_fillfinish": 2}),
        load_archetypes(), streams,
    )
    ff2_sites = sorted(n.id for n in ff2_nodes if n.archetype == "regional_mrna_dcvm")
    cmo_a, cmo_b = sorted(n.id for n in ff2_nodes if n.archetype == "cmo_fillfinish")
    speeds = {ff2_sites[0]: 0.9, ff2_sites[1]: 1.0, ff2_sites[2]: 0.5}
    ff2_draws = {}
    for n in ff2_nodes:
        d = sample_parameters(n, streams).model_copy(update={
            "tech_transfer_speed": speeds.get(n.id, 1.0),
            "attestation_latency_days": 2.0,
        })
        if n.id == ff2_sites[1]:
            d = d.model_copy(update={"platform_fit": dict(d.platform_fit, VIRAL_VECTOR=0.9)})
        ff2_draws[n.id] = d
    updated = []
    for n in ff2_nodes:
        if n.id == ff2_sites[1]:
            n = n.model_copy(update={"capacity": n.capacity.model_copy(
                update={"fill_finish_capacity_per_day": None, "platforms_installed": ["VIRAL_VECTOR"]})})
        elif n.id in ff2_sites:
            n = n.model_copy(update={"capacity": n.capacity.model_copy(update={"fill_finish_capacity_per_day": None})})
        elif n.id == cmo_b:
            n = n.model_copy(update={"capacity": n.capacity.model_copy(update={"platforms_installed": ["MRNA"]})})
        updated.append(n)
    # cmo_a is down days 0-50 so P3 (ready day 43.5) binds cmo_b; cmo_b then goes down days 45-95 so
    # P3 holds cmo_b while P1 (ready ~57.5) and P2 (ready 61) both bind cmo_a.
    shocks = scenario.model_copy(update={"network_state": NetworkState(offline_schedule=[
        OfflineWindow(node=cmo_a, from_day=0, to_day=50),
        OfflineWindow(node=cmo_b, from_day=45, to_day=95),
    ])})
    plats = [ProductionPlatform.MRNA, ProductionPlatform.VIRAL_VECTOR, ProductionPlatform.MRNA]
    as_first = run(updated, ff2_draws, shocks, twin, programmes=3, platforms=plats,
                   allocation_policy="first_ready", lot_fill_finish_contention=True)
    as_fewest = run(updated, ff2_draws, shocks, twin, programmes=3, platforms=plats,
                    allocation_policy="fewest_options", lot_fill_finish_contention=True)
    assert as_first.programmes[0].fill_finish_node == as_first.programmes[1].fill_finish_node == cmo_a
    assert as_fewest.programmes[0].fill_finish_node == as_fewest.programmes[1].fill_finish_node == cmo_a
    # P1 asked for lot 2 before P2, so first_ready runs P1's lot 2 first; fewest_options runs P2's
    # follow-on lots ahead of P1 because P2 has only 1 eligible fill-finish node vs P1's 2.
    assert as_first.programmes[0].lots[1].release_day < as_first.programmes[1].lots[1].release_day
    assert as_fewest.programmes[1].lots[1].release_day < as_first.programmes[1].lots[1].release_day
    assert len(as_fewest.programmes[1].lots) > len(as_fewest.programmes[0].lots)
    assert as_fewest.programmes[0].lot_contention_wait_days > as_fewest.programmes[1].lot_contention_wait_days


def test_followon_lot_fill_finish_tradeoff_on_four_node_arm():
    """Pin the documented seed-7 n=56 trade-off in docs/allocation-policies.md."""
    from simulation.monte_carlo.run_mc import load_arm, run_experiment

    base = load_arm(ARMS / "arm_4_nodes.json").model_copy(update={"programmes": 2})
    off_report, _ = run_experiment([base], base_seed=7, n=56, early_stop=False)
    fixed_report, _ = run_experiment(
        [base.model_copy(update={"lot_fill_finish_contention": True, "allocation_policy": "fixed_priority"})],
        base_seed=7, n=56, early_stop=False,
    )
    first_report, _ = run_experiment(
        [base.model_copy(update={"lot_fill_finish_contention": True, "allocation_policy": "first_ready"})],
        base_seed=7, n=56, early_stop=False,
    )

    off_doses = off_report["arms"][0]["metrics"]["programmes"]["aggregate"]["doses_by_day_100_total"]["mean"]
    fixed_progs = fixed_report["arms"][0]["metrics"]["programmes"]
    first_progs = first_report["arms"][0]["metrics"]["programmes"]

    fixed_p1 = fixed_progs["per_programme"][0]["lot_contention_wait_days"]["mean"]
    fixed_p2 = fixed_progs["per_programme"][1]["lot_contention_wait_days"]["mean"]
    first_p1 = first_progs["per_programme"][0]["lot_contention_wait_days"]["mean"]
    first_p2 = first_progs["per_programme"][1]["lot_contention_wait_days"]["mean"]
    on_doses = fixed_progs["aggregate"]["doses_by_day_100_total"]["mean"]

    # Under fixed_priority, P2 carries most of the follow-on lot wait (~29 d vs ~7 d for P1).
    assert fixed_p2 > 25.0 and fixed_p1 < 10.0
    # Under first_ready, follow-on lot wait is split much more evenly across programmes.
    assert abs(first_p1 - first_p2) < 5.0 < abs(fixed_p2 - fixed_p1)
    # Total illustrative doses by day 100 drop ~3% compared to lot_fill_finish_contention off.
    drop_fraction = (off_doses - on_doses) / off_doses
    assert 0.02 < drop_fraction < 0.04
