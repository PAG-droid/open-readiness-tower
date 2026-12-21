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


def test_all_eight_metrics_present_and_unmodelled_ones_are_not_zero(two_arm_report):
    report, _ = two_arm_report
    m = report["arms"][0]["metrics"]
    assert {"days_to_first_gmp_lot", "days_to_eua_dossier", "doses_by_day_100", "bottleneck_frequency",
            "spof_frequency", "blocking_count", "true_attested_gap_incidents",
            "reachable_capacity_fraction"} <= set(m)
    assert m["doses_by_day_100"]["status"] == "not_modelled"
    assert set(m["doses_by_day_100"]) == {"label", "status", "reason", "confidence"}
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
    assert other["days_to_first_gmp_lot"] == base["days_to_first_gmp_lot"]  # does not yet restrict sites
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
        generate_scenario(axes, 9, 4, ids, force_archetype="smallpox_like")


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
