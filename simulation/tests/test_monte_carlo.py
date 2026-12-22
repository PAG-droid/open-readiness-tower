import json
import math
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from open_readiness_schemas.simulation import RandomStreams  # noqa: E402
from simulation.monte_carlo import metrics  # noqa: E402
from simulation.monte_carlo.run_mc import (  # noqa: E402
    ArmConfig,
    build_strata,
    compose_arm,
    load_arm,
    main,
    render_html,
    report_bytes,
    report_sha256,
    run_experiment,
)
from simulation.behaviour.negotiation import NegotiationEnvelope  # noqa: E402
from simulation.scenarios.generator import generate_scenario, load_axes  # noqa: E402
from simulation.twin.federation import load_archetypes, sample_parameters  # noqa: E402

ARMS = ROOT / "simulation/fixtures/monte_carlo"
SMALL = load_arm(ARMS / "arm_4_nodes.json")
LARGE = load_arm(ARMS / "arm_4_plus_20_nodes.json")


@pytest.fixture(scope="module")
def two_arm_report():
    return run_experiment([SMALL, LARGE], base_seed=11, n=56, early_stop=False)


def test_same_seed_gives_identical_report_bytes(two_arm_report):
    report, _ = two_arm_report
    again, _ = run_experiment([SMALL, LARGE], base_seed=11, n=56, early_stop=False)
    assert report_sha256(report) == report_sha256(again)
    other, _ = run_experiment([SMALL, LARGE], base_seed=12, n=56, early_stop=False)
    assert report_sha256(other) != report_sha256(report)


def test_wall_clock_stays_out_of_the_report(two_arm_report):
    report, timing = two_arm_report
    assert b"seconds" not in report_bytes(report)
    assert set(timing["arms"]) == {"4 nodes", "4 + 20 nodes"}
    assert all(len(a["per_replicate_seconds"]) == 56 for a in timing["arms"].values())


def test_identical_arms_show_no_difference():
    twin_arm = SMALL.model_copy(update={"name": "4 nodes again"})
    report, _ = run_experiment([SMALL, twin_arm], base_seed=11, n=28)
    for diff in report["comparisons"][0]["milestones"].values():
        assert diff["replicates_differing"] == 0
        assert diff["mean_difference_days"] == 0.0
    assert report["arms"][0]["metrics"] == report["arms"][1]["metrics"]


def test_different_arms_differ_under_common_random_numbers(two_arm_report):
    report, _ = two_arm_report
    diff = report["comparisons"][0]["milestones"]["days_to_first_gmp_lot"]
    assert report["comparisons"][0]["common_random_numbers"] is True
    assert diff["replicates_differing"] > 0
    small, large = report["arms"]
    assert [r["scenario_id"] for r in small["replicates"]] == [r["scenario_id"] for r in large["replicates"]]
    assert [r["pathogen_archetype"] for r in small["replicates"]] == [r["pathogen_archetype"] for r in large["replicates"]]


def test_larger_arm_keeps_the_smaller_arms_nodes_and_draws():
    archetypes = load_archetypes()
    small = compose_arm(SMALL, archetypes, RandomStreams(3, 2))
    large = compose_arm(LARGE, archetypes, RandomStreams(3, 2))
    assert len(small) == 4 and len(large) == 24
    assert [n.model_dump() for n in small] == [n.model_dump() for n in large[:4]]
    assert [sample_parameters(n, RandomStreams(3, 2)) for n in small] == \
        [sample_parameters(n, RandomStreams(3, 2)) for n in large[:4]]
    assert [n.id for n in large] == [f"VP-{i:02d}" for i in range(1, 25)]


def test_all_eight_metrics_present(two_arm_report):
    report, _ = two_arm_report
    m = report["arms"][0]["metrics"]
    assert {"days_to_first_gmp_lot", "days_to_eua_dossier", "doses_by_day_100", "bottleneck_frequency",
            "spof_frequency", "blocking_count", "true_attested_gap_incidents",
            "reachable_capacity_fraction"} <= set(m)
    for arm in report["arms"]:
        doses = arm["metrics"]["doses_by_day_100"]
        assert "status" not in doses and doses["unit"] == "illustrative_dose" and doses["window_day"] == 100
        assert 0.0 <= doses["p10"] <= doses["p50"] <= doses["p90"] <= doses["max"]
        assert 0.0 <= doses["share_zero"] <= 1.0 and doses["replicates"] == 56
        for row in arm["replicates"]:
            first = row["milestones"]["days_to_first_gmp_lot"]
            if first is None or first > 100:  # no lot by day 100: zero, never missing
                assert row["doses_by_day_100"] == 0.0 and row["lots_by_day_100"] == 0
            else:
                assert row["doses_by_day_100"] > 0 and row["lots_by_day_100"] >= 1
    assert report["comparisons"][0]["doses_by_day_100"]["unit"] == "illustrative_dose"
    for arm in report["arms"]:
        reach = arm["metrics"]["reachable_capacity_fraction"]
        assert "status" not in reach
        assert 0.0 <= reach["p10"] <= reach["p50"] <= reach["p90"] <= 1.0 and 0.0 <= reach["mean"] <= 1.0
        assert reach["replicates"] == 56 and reach["validator_overrides"]["total"] == 0
        assert all(0.0 <= r["negotiation"]["reachable_capacity_fraction"] <= 1.0 for r in arm["replicates"])
    assert report["config"]["behaviour"]["agreement_window_days"] > 0
    assert report["arms"][0]["envelope"] == report["config"]["behaviour"]["default_envelope"]


def test_arm_envelope_changes_reachable_capacity_only():
    stingy = SMALL.model_copy(update={"name": "4 nodes, no concessions", "envelope": NegotiationEnvelope(
        max_rounds=3, concessions=(), days_per_round=7)})
    report, _ = run_experiment([SMALL, stingy], base_seed=11, n=28)
    base, other = (a["metrics"] for a in report["arms"])
    assert other["reachable_capacity_fraction"]["mean"] < base["reachable_capacity_fraction"]["mean"]
    assert other["days_to_first_gmp_lot"] == base["days_to_first_gmp_lot"]  # ungated arms: sites not restricted
    assert report["arms"][1]["envelope"]["concessions"] == []


def test_every_table_carries_the_label(two_arm_report):
    report, _ = two_arm_report
    assert report["label"] == metrics.LABEL and report["provenance"] == "simulated"
    for arm in report["arms"]:
        for section in arm["metrics"].values():
            assert section["label"] == metrics.LABEL
    for comp in report["comparisons"]:
        assert all(d["label"] == metrics.LABEL for d in comp["milestones"].values())
    page = render_html(report)
    assert page.count("<table>") == page.count(metrics.LABEL) - 1  # plus the header banner
    assert page.count("<table>") > 0


def test_strata_cover_every_cell_and_weights_sum_to_one(two_arm_report):
    report, _ = two_arm_report
    strata = build_strata(load_axes())
    assert len(strata) == 7 * 4
    assert math.isclose(sum(s["probability"] for s in strata), 1.0, rel_tol=1e-9)
    assert all(s["replicates"] == 2 for s in report["strata"])
    for arm in report["arms"]:
        assert math.isclose(sum(r["weight"] for r in arm["replicates"]), 1.0, abs_tol=1e-6)
        for row in arm["replicates"]:
            archetype, offline = row["stratum"].split("|offline=")
            assert row["pathogen_archetype"] == archetype
            expected = int(offline.rstrip("+"))
            assert row["offline_on_day0"] >= expected if offline == "3+" else row["offline_on_day0"] == expected


def test_simple_sampling_uses_equal_weights():
    report, _ = run_experiment([SMALL], base_seed=5, n=10, sampling="simple", batch=5, early_stop=False)
    rows = report["arms"][0]["replicates"]
    assert len(rows) == 10 and report["strata"] == []
    assert all(r["stratum"] is None and r["weight"] == 0.1 for r in rows)


def test_convergence_stops_early_and_records_a_trace():
    report, _ = run_experiment([SMALL], base_seed=11, n=2800, tolerance_days=1000.0)
    cfg = report["config"]
    assert cfg["converged"] is True
    assert cfg["replicates_run"] == 56  # second batch already within the band
    assert [t["replicates"] for t in report["convergence_trace"]] == [28, 56]


def test_forced_stratum_keeps_other_streams_and_marks_the_id():
    axes = load_axes()
    ids = [f"VP-{i:02d}" for i in range(1, 7)]
    free, _ = generate_scenario(axes, 9, 4, ids)
    forced, _ = generate_scenario(axes, 9, 4, ids, force_archetype="novel_no_family", force_offline_count=9)
    assert forced.pathogen.archetype == "novel_no_family" and forced.pathogen.novelty == "unknown"
    assert len(forced.network_state.offline_schedule) == 6  # capped at the node count
    assert forced.platform == free.platform and forced.material_shocks == free.material_shocks
    assert forced.scenario_id == free.scenario_id + "-S-novel_no_family-off9"
    with pytest.raises(ValueError):
        generate_scenario(axes, 9, 4, ids, force_archetype="unlisted_label_like")


def test_weighted_quantiles_respect_censoring():
    summary = metrics.duration_summary([50.0, 60.0, None, None], [0.25] * 4, horizon=180, window_days=100)
    assert summary["p10"] == 50.0 and summary["p50"] == 60.0
    assert summary["p90"] is None and summary["censored_quantiles"] == ["p90"]
    assert summary["fraction_within_window"] == 0.5
    assert summary["histogram"]["weighted_share"][">180"] == 0.5
    assert metrics.stable((70.0, math.inf), (71.0, math.inf), 2.0)
    assert not metrics.stable((70.0, 120.0), (70.0, math.inf), 2.0)


def test_arm_config_is_closed_and_synthetic():
    data = json.loads((ARMS / "arm_4_nodes.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError):
        ArmConfig.model_validate(dict(data, site_name="Real Plant"))
    with pytest.raises(ValueError):
        ArmConfig.model_validate(dict(data, synthetic_only=False))
    with pytest.raises(ValueError):
        ArmConfig.model_validate(dict(data, tranches=[{"real_site": 1}]))


def test_cli_writes_report_timing_and_html(tmp_path, capsys):
    out = tmp_path / "mc"
    assert main(["--n", "28", "--base-seed", "3", "--arm", str(ARMS / "arm_4_nodes.json"), "--out", str(out)]) == 0
    assert {p.name for p in out.iterdir()} == {"report.json", "timing.json", "report.html"}
    assert metrics.LABEL in capsys.readouterr().out
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["config"]["replicates_run"] == 28


def test_full_run_replays_from_the_evidence_record_alone(tmp_path):
    from services.evidence_record.ledger import EvidenceLedger
    from simulation.monte_carlo.replay import main as replay_main
    from simulation.monte_carlo.run_mc import replay_report

    path = tmp_path / "evidence.sqlite"
    with EvidenceLedger(path) as ledger:
        report, _ = run_experiment([SMALL, LARGE], base_seed=11, n=56, early_stop=False, ledger=ledger, run_id="run-a")
        rows = ledger.rows()
        assert {r.provenance for r in rows} == {"simulated"}
        assert all(r.scenario_id for r in rows)
        assert len(ledger.rows("replicate", subject="run-a")) == 2 * 56
        assert ledger.readiness_metric().verified_actions == 0
    with EvidenceLedger(path) as ledger:  # a fresh connection: nothing in memory
        replayed = replay_report(ledger, "run-a")
    assert report_bytes(replayed) == report_bytes(report)
    out = tmp_path / "replayed.json"
    assert replay_main(["--ledger", str(path), "--out", str(out)]) == 0
    assert out.read_bytes() == report_bytes(report)


# -- negotiation-gated sites -------------------------------------------------------
GATED = load_arm(ARMS / "arm_4_plus_20_gated.json")


@pytest.fixture(scope="module")
def gated_run(tmp_path_factory):
    from services.evidence_record.ledger import EvidenceLedger

    path = tmp_path_factory.mktemp("gated") / "evidence.sqlite"
    with EvidenceLedger(path) as ledger:
        report, _ = run_experiment([SMALL, LARGE, GATED], base_seed=11, n=28, ledger=ledger, run_id="run-g")
    return report, path


def test_gated_arm_fixture_matches_the_ungated_federation():
    assert GATED.negotiation_gates_sites is True and LARGE.negotiation_gates_sites is False
    assert GATED.tranches == LARGE.tranches and GATED.regions == LARGE.regions
    assert ArmConfig.model_validate(json.loads((ARMS / "arm_4_nodes.json").read_text(encoding="utf-8"))) \
        .negotiation_gates_sites is False


def test_gate_sites_keeps_every_node_and_strips_only_non_joiners():
    from simulation.monte_carlo.run_mc import gate_sites

    nodes = compose_arm(LARGE, load_archetypes(), RandomStreams(11, 0))
    with_capacity = [n.id for n in nodes if n.capacity.drug_substance_capacity_per_run is not None]
    with_ff = [n.id for n in nodes if n.capacity.fill_finish_capacity_per_day is not None]
    assert set(with_ff) - set(with_capacity)  # the fixture has a fill-finish-only node (the CMO)
    joined = with_capacity[::2]
    ff_joined = [n for n in with_ff if n in joined]  # the CMO did not join
    gated, out = gate_sites(nodes, {"joined_nodes": joined, "fill_finish_joined_nodes": ff_joined})
    assert [n.id for n in gated] == [n.id for n in nodes]
    assert out == sorted((set(with_capacity) - set(joined)) | (set(with_ff) - set(ff_joined)))
    for before, after in zip(nodes, gated):
        if before.id in out:
            assert after.capacity.drug_substance_capacity_per_run is None
            assert after.capacity.fill_finish_capacity_per_day is None  # both capacities go
            assert after.capacity.platforms_installed == before.capacity.platforms_installed
        else:
            assert after == before


def test_gated_arm_never_binds_a_node_that_did_not_join(gated_run):
    report, _ = gated_run
    small, large, gated = report["arms"]
    assert gated["negotiation_gates_sites"] is True
    assert "negotiation_gates_sites" not in large and "negotiation_gates_sites" not in small
    assert all("sites_gated_out" not in r for r in large["replicates"])
    some_gated_out = 0
    for row in gated["replicates"]:
        neg = row["negotiation"]
        joined = set(neg["joined_nodes"])
        ff_joined = set(neg["fill_finish_joined_nodes"])
        # Drug-substance non-joiners plus fill-finish-only non-joiners (the CMO, when it did not join).
        ff_only_out = {"VP-01"} - ff_joined
        assert row["sites_gated_out"] == neg["nodes_with_capacity"] - neg["nodes_joined_in_window"] + len(ff_only_out)
        assert row["sites_gated_out"] == len(row["gated_out_nodes"])
        assert not set(row["gated_out_nodes"]) & (joined | ff_joined)
        some_gated_out += bool(row["gated_out_nodes"])
        assert row["site_node"] is None or row["site_node"] in joined
        assert row["fill_finish_node"] is None or row["fill_finish_node"] in ff_joined
        assert row["site_node"] not in row["gated_out_nodes"]
        assert not set(row["site_slots"].values()) & set(row["gated_out_nodes"])
    assert some_gated_out > 0  # the fixture exercises the gate
    # The fill-finish-only CMO (VP-01) is negotiated with too: it is either joined or gated out.
    assert all("VP-01" in r["negotiation"]["fill_finish_joined_nodes"] or "VP-01" in r["gated_out_nodes"]
               for r in gated["replicates"])
    summary = gated["metrics"]["reachable_capacity_fraction"]["sites_gated_out"]
    assert summary["max"] == max(r["sites_gated_out"] for r in gated["replicates"])
    assert "sites_gated_out" not in large["metrics"]["reachable_capacity_fraction"]
    # The negotiation itself does not change with the gate: same replicates, same outcome.
    assert [r["negotiation"] for r in gated["replicates"]] == [r["negotiation"] for r in large["replicates"]]
    assert [r["scenario_id"] for r in gated["replicates"]] == [r["scenario_id"] for r in large["replicates"]]


def test_gate_removes_fill_finish_capacity_from_the_network_model():
    from open_readiness_schemas.outbreak import NetworkState
    from simulation.monte_carlo.run_mc import gate_sites
    from simulation.twin.attestation import load_config
    from simulation.twin.des import load_graph, load_twin_config, simulate_response

    streams = RandomStreams(11, 0)
    nodes = compose_arm(SMALL, load_archetypes(), streams)
    draws = {n.id: sample_parameters(n, streams) for n in nodes}
    scenario, _ = generate_scenario(load_axes(), 11, 0, [n.id for n in nodes])
    scenario = scenario.model_copy(update={"network_state": NetworkState(), "material_shocks": []})
    twin = load_twin_config()
    ds = [n.id for n in nodes if n.capacity.drug_substance_capacity_per_run is not None]
    ff = [n.id for n in nodes if n.capacity.fill_finish_capacity_per_day is not None]

    def timeline(negotiation):
        gated, _ = gate_sites(nodes, negotiation)
        return simulate_response(scenario, gated, draws, load_graph(twin.graph), twin, load_config(),
                                 RandomStreams(11, 0), observe_planner=False)

    everyone = timeline({"joined_nodes": ds, "fill_finish_joined_nodes": ff})
    assert everyone.fill_finish_node == "VP-01"  # the CMO: attested available, lowest id
    no_cmo = timeline({"joined_nodes": ds, "fill_finish_joined_nodes": [n for n in ff if n != "VP-01"]})
    assert no_cmo.fill_finish_node not in (None, "VP-01")
    nobody = timeline({"joined_nodes": ds, "fill_finish_joined_nodes": []})
    assert nobody.fill_finish_node is None and nobody.milestones["days_to_first_gmp_lot"] is None
    assert nobody.doses_by_day(100) == 0.0
    assert any(b.startswith("gmp_lot_released: no eligible fill-finish node") for b in nobody.blockers)


def test_gated_arm_differs_from_ungated_under_common_random_numbers():
    report, _ = run_experiment([LARGE, GATED], base_seed=11, n=28)
    comp = report["comparisons"][0]
    assert comp["common_random_numbers"] is True
    assert any(d["replicates_differing"] > 0 for d in comp["milestones"].values())
    ungated, gated = report["arms"]
    assert any(a["site_node"] != b["site_node"] for a, b in zip(ungated["replicates"], gated["replicates"]))
    twin_arm = GATED.model_copy(update={"name": "gated again"})
    same, _ = run_experiment([GATED, twin_arm], base_seed=11, n=28)
    for diff in same["comparisons"][0]["milestones"].values():
        assert diff["replicates_differing"] == 0 and diff["mean_difference_days"] == 0.0
    assert same["arms"][0]["metrics"] == same["arms"][1]["metrics"]


def test_adding_a_gated_arm_leaves_the_ungated_arms_unchanged(gated_run):
    report, _ = gated_run
    alone, _ = run_experiment([SMALL, LARGE], base_seed=11, n=28)
    assert report["arms"][:2] == alone["arms"]
    assert report["comparisons"][0] == alone["comparisons"][0]


def test_gated_arm_refuses_a_language_model_policy():
    from simulation.behaviour.llm_policy import LLMBehaviourPolicy, ResponseStore

    with pytest.raises(ValueError, match="rule-based behaviour policy"):
        run_experiment([LARGE, GATED], base_seed=11, n=28, behaviour_policy=LLMBehaviourPolicy(ResponseStore()))


def test_gated_run_replays_from_the_evidence_record(gated_run):
    from services.evidence_record.ledger import EvidenceLedger
    from simulation.monte_carlo.run_mc import replay_report

    report, path = gated_run
    with EvidenceLedger(path) as ledger:
        replayed = replay_report(ledger, "run-g")
    assert report_bytes(replayed) == report_bytes(report)
    page = render_html(report)
    assert "sites gated by the negotiation" in page
    assert page.count("<table>") == page.count(metrics.LABEL) - 1


def test_replay_refuses_an_incomplete_run(tmp_path):
    from services.evidence_record.ledger import EvidenceLedger
    from simulation.monte_carlo.run_mc import replay_report

    with EvidenceLedger() as ledger:
        with pytest.raises(ValueError, match="no run"):
            replay_report(ledger, "missing")
        ledger.append("run", "simulated", {"run_id": "x", "report_sha256": "0" * 64,
                                            "replicate_counts": {SMALL.name: 28}, "arms": [{"name": SMALL.name}]},
                      scenario_id="battery:x", subject="x", record_id="x")
        with pytest.raises(ValueError, match="replicates missing"):
            replay_report(ledger, "x")
