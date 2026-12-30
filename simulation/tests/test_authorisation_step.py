"""Opt-in authorisation step (simulation/twin/authorisation.py): review time as a real milestone."""

import json
from pathlib import Path
import sys

import pytest
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from open_readiness_schemas.outbreak import NetworkState, PlatformDecision  # noqa: E402
from open_readiness_schemas.partners import FederationSpec  # noqa: E402
from open_readiness_schemas.simulation import Pinned, RandomStreams  # noqa: E402
from simulation.assumption_sets.overlay import apply_authorisation, load_assumption_set  # noqa: E402
from simulation.monte_carlo import compare_assumption_sets, run_mc  # noqa: E402
from simulation.register.check import RegisterError  # noqa: E402
from simulation.scenarios.generator import generate_scenario, load_axes  # noqa: E402
from simulation.twin.attestation import load_config  # noqa: E402
from simulation.twin.authorisation import (  # noqa: E402
    INDEPENDENT,
    MILESTONE,
    RELIANCE,
    AuthorisationConfig,
    load_authorisation_config,
    reference_stream,
)
from simulation.twin.des import load_graph, load_twin_config, simulate_programmes, simulate_response  # noqa: E402
from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters  # noqa: E402

ARM = ROOT / "simulation/fixtures/monte_carlo/arm_4_nodes.json"
DOSSIER = "days_to_eua_dossier"
POP = {"regional_mrna_dcvm": 2, "paper_records_site": 1}


@pytest.fixture(scope="module")
def config() -> AuthorisationConfig:
    return load_authorisation_config()


def build(seed=11):
    """A small forced-platform case on the deterministic reference graph (dossier on day 72)."""
    streams = RandomStreams(seed)
    nodes = compose_federation(FederationSpec(population=POP), load_archetypes(), streams)
    draws = {n.id: sample_parameters(n, streams).model_copy(update={"tech_transfer_speed": 1.0}) for n in nodes}
    base, _ = generate_scenario(load_axes(), seed, 0, [n.id for n in nodes])
    scenario = base.model_copy(update={
        "platform": PlatformDecision(selection_mode="forced", candidate_platforms=["MRNA"], forced_platform="MRNA"),
        "network_state": NetworkState(), "material_shocks": [], "data_maturity_overlay": {},
        "pathogen": base.pathogen.model_copy(update={"sequence_available_day": 0}),
    })
    twin = load_twin_config().model_copy(update={"graph": "reference_100d"})
    return streams, nodes, draws, scenario, twin


def run(case, **kw):
    streams, nodes, draws, scenario, twin = case
    return simulate_response(scenario, nodes, draws, load_graph(twin.graph), twin, load_config(), streams,
                             observe_planner=False, **kw)


def archetype_of(nodes, node_id):
    return next(n.archetype for n in nodes if n.id == node_id)


# -- off: nothing changes ----------------------------------------------------------
def test_off_leaves_the_timeline_byte_identical():
    plain = run(build())
    explicit = run(build(), authorisation=None)
    assert plain.model_dump_json() == explicit.model_dump_json()
    assert MILESTONE not in plain.milestones
    assert not any(e.type in ("authorisation", "reference_authorisation", "authorisation_review")
                   for e in plain.events)


def test_off_leaves_the_monte_carlo_report_byte_identical(config):
    arm = run_mc.load_arm(ARM)
    plain, _ = run_mc.run_experiment([arm], 7, 28)
    # an authorisation config passed without any arm switching the step on is ignored
    explicit, _ = run_mc.run_experiment([arm.model_copy(update={"authorisation_step": False})], 7, 28,
                                        authorisation=config)
    assert run_mc.report_bytes(plain) == run_mc.report_bytes(explicit)
    text = json.dumps(plain)
    assert "authorisation" not in text and MILESTONE not in text
    assert run_mc.render_html(plain) == run_mc.render_html(explicit)


# -- on: the milestone -------------------------------------------------------------
def test_independent_review_authorises_at_dossier_plus_the_sampled_review(config):
    case = build()
    off, on = run(case), run(build(), authorisation=config)
    _, nodes, draws, _, _ = case
    assert config.pathway(archetype_of(nodes, on.site_node)) == INDEPENDENT  # default: no reliance archetypes
    assert on.milestones[DOSSIER] == off.milestones[DOSSIER] == 72.0
    assert on.milestones[MILESTONE] == pytest.approx(72.0 + draws[on.site_node].review_time_days)
    # every other milestone, activity and binding is unchanged
    assert {k: v for k, v in on.milestones.items() if k != MILESTONE} == off.milestones
    assert on.activities == off.activities and on.site_node == off.site_node
    assert [e.type for e in on.events if e.type.startswith("authorisation")] == ["authorisation_review",
                                                                                   "authorisation"]


def test_reliance_waits_for_a_reference_authorisation_and_shortens_a_long_review(config):
    case = build()
    _, nodes, draws, _, _ = case
    site = run(case).site_node
    archetype = archetype_of(nodes, site)
    reliance = config.model_copy(update={"reliance_archetypes": [archetype]})
    # the site's own review is long when it reviews independently, short when it relies (constructed draws)
    long_draws = {k: (d.model_copy(update={"review_time_days": 60.0}) if k == site else d) for k, d in draws.items()}
    short_draws = {k: (d.model_copy(update={"review_time_days": 7.0}) if k == site else d) for k, d in draws.items()}
    independent = run(case[:2] + (long_draws,) + case[3:], authorisation=config)
    relied = run(build()[:2] + (short_draws,) + case[3:], authorisation=reliance)
    reference = config.reference_review_time_days.sample(RandomStreams(11).stream(reference_stream(0)))
    assert reliance.pathway(archetype) == RELIANCE
    assert independent.milestones[MILESTONE] == pytest.approx(72.0 + 60.0)
    assert relied.milestones[MILESTONE] == pytest.approx(72.0 + reference + 7.0)  # reference first, then reliance
    assert relied.milestones[MILESTONE] < independent.milestones[MILESTONE]
    types = [e.type for e in relied.events if "authorisation" in e.type]
    assert types == ["authorisation_review", "reference_authorisation", "authorisation"]
    # the reference review never starts before the dossier, so reliance is never earlier than dossier + reference
    assert relied.milestones[MILESTONE] >= 72.0 + config.reference_review_time_days.low + 7.0 - 1e-9


def test_an_authorisation_after_the_horizon_is_not_reached(config):
    case = build()
    site = run(case).site_node
    _, _, draws, _, twin = case
    late = {k: (d.model_copy(update={"review_time_days": 200.0}) if k == site else d) for k, d in draws.items()}
    t = run(case[:2] + (late,) + case[3:], authorisation=config)
    assert t.milestones[DOSSIER] == 72.0 and t.milestones[MILESTONE] is None and t.until_day == twin.until_day


# -- on, still pending at the horizon: one blocker line naming the stage (#106) -----
def authorisation_blockers(timeline):
    return [b for b in timeline.blockers if b.startswith("authorisation:")]


def with_review(case, site, days):
    _, _, draws, _, _ = case
    return {k: (d.model_copy(update={"review_time_days": days}) if k == site else d) for k, d in draws.items()}


def test_pending_authorisation_blocker_names_the_dossier_not_ready(config):
    case = build()
    twin = case[4].model_copy(update={"until_day": 50})  # the dossier lands on day 72
    t = run(case[:4] + (twin,), authorisation=config)
    assert t.milestones[DOSSIER] is None and t.milestones[MILESTONE] is None
    assert authorisation_blockers(t) == ["authorisation: dossier not ready at horizon"]


def test_pending_authorisation_blocker_names_the_independent_review(config):
    case = build()
    site = run(case).site_node
    t = run(case[:2] + (with_review(case, site, 200.0),) + case[3:], authorisation=config)
    assert t.milestones[DOSSIER] == 72.0 and t.milestones[MILESTONE] is None
    assert authorisation_blockers(t) == [
        "authorisation: independent review running at horizon (expected day 272.0)"]
    # the same run with the step off carries no authorisation line
    off = run(build()[:2] + (with_review(case, site, 200.0),) + case[3:])
    assert authorisation_blockers(off) == []


def test_pending_authorisation_blocker_names_the_reference_review(config):
    case = build()
    _, nodes, _, _, _ = case
    site = run(case).site_node
    reliance = config.model_copy(update={
        "reliance_archetypes": [archetype_of(nodes, site)],
        "reference_review_time_days": Pinned(value=200.0, of=config.reference_review_time_days),
    })
    t = run(build(), authorisation=reliance)
    assert t.milestones[DOSSIER] == 72.0 and t.milestones[MILESTONE] is None
    assert authorisation_blockers(t) == [
        "authorisation: reference review running at horizon (expected day 272.0)"]


def test_pending_authorisation_blocker_names_the_reliance_review(config):
    case = build()
    _, nodes, _, _, _ = case
    site = run(case).site_node
    reliance = config.model_copy(update={
        "reliance_archetypes": [archetype_of(nodes, site)],
        "reference_review_time_days": Pinned(value=10.0, of=config.reference_review_time_days),
    })
    # reference authorisation on day 82, then a 200-day reliance review
    t = run(case[:2] + (with_review(case, site, 200.0),) + case[3:], authorisation=reliance)
    assert t.milestones[DOSSIER] == 72.0 and t.milestones[MILESTONE] is None
    assert authorisation_blockers(t) == [
        "authorisation: reliance review running at horizon (expected day 282.0)"]


def test_reached_authorisation_adds_no_blocker_line(config):
    case = build()
    site = run(case).site_node
    t = run(case[:2] + (with_review(case, site, 7.0),) + case[3:], authorisation=config)
    assert t.milestones[MILESTONE] == pytest.approx(79.0)
    assert authorisation_blockers(t) == []


def test_one_programme_network_run_matches_and_each_programme_is_authorised(config):
    streams, nodes, draws, scenario, twin = build()
    single = run(build(), authorisation=config)
    network = simulate_programmes(scenario, nodes, draws, load_graph(twin.graph), twin, load_config(), streams,
                                  programmes=1, observe_planner=False, authorisation=config)
    assert network.programmes[0].milestones == single.milestones
    streams, nodes, draws, scenario, twin = build()
    two = simulate_programmes(scenario, nodes, draws, load_graph(twin.graph), twin, load_config(), streams,
                              programmes=2, platforms=["MRNA", "MRNA"], observe_planner=False, authorisation=config)
    for prog in two.programmes:
        if prog.milestones[DOSSIER] is not None and prog.milestones[MILESTONE] is not None:
            assert prog.milestones[MILESTONE] == pytest.approx(
                prog.milestones[DOSSIER] + draws[prog.site_node].review_time_days)


# -- Monte-Carlo runner -----------------------------------------------------------
def test_runner_reports_the_milestone_and_matches_dossier_plus_review(config):
    arm = run_mc.load_arm(ARM)
    base, _ = run_mc.run_experiment([arm], 7, 28)
    report, _ = run_mc.run_experiment([arm.model_copy(update={"authorisation_step": True})], 7, 28)
    assert report["config"]["authorisation"] == json.loads(config.model_dump_json())
    (a,) = report["arms"]
    assert a["authorisation_step"] is True
    block = a["metrics"]["authorisation"]
    assert block["window_days"] == config.window_days == 120
    assert block["share_authorised_within_window"] == block[MILESTONE]["fraction_within_window"]
    assert block["pathway_frequency"] == {INDEPENDENT: 1.0}
    # convergence and every other metric are those of the run without the step (only the parameter count
    # in the confidence note grows, by the three registered authorisation inputs, and the blocker count
    # gains the pending-authorisation line of #106 in exactly the replicates not authorised by the horizon)
    def strip(m):
        return {k: {kk: vv for kk, vv in v.items() if kk != "confidence"}
                for k, v in m.items() if k not in ("authorisation", "blocking_count")}
    assert strip(a["metrics"]) == strip(base["arms"][0]["metrics"])
    for row, base_row in zip(a["replicates"], base["arms"][0]["replicates"]):
        assert row["blockers"] - base_row["blockers"] == (1 if row["milestones"][MILESTONE] is None else 0)
    assert report["register"]["parameters_used"] == base["register"]["parameters_used"] + 3
    assert report["config"]["replicates_run"] == base["config"]["replicates_run"]
    horizon = report["config"]["twin"]["until_day"]
    library = load_archetypes()
    expected = compare_assumption_sets.dossier_plus_review(arm, base["arms"][0], library, 7)
    for row, post_hoc in zip(a["replicates"], expected):
        got = row["milestones"][MILESTONE]
        if post_hoc is None or post_hoc > horizon:
            assert got is None
        else:  # the post-hoc figure adds the review to the rounded dossier day
            assert got == pytest.approx(post_hoc, abs=1e-3)
    assert "Authorisation (opt-in step" in run_mc.render_html(report)


def test_runner_refuses_a_changed_unregistered_authorisation_value(config):
    arm = run_mc.load_arm(ARM).model_copy(update={"authorisation_step": True})
    edited = config.model_copy(update={"window_days": 121})
    with pytest.raises(RegisterError, match="authorisation.window_days"):
        run_mc.run_experiment([arm], 7, 28, authorisation=edited)


def test_runner_with_the_step_replays_from_the_evidence_record(tmp_path):
    from services.evidence_record.ledger import EvidenceLedger
    arm = run_mc.load_arm(ARM).model_copy(update={"authorisation_step": True})
    path = tmp_path / "evidence.sqlite"
    with EvidenceLedger(path) as ledger:
        report, _ = run_mc.run_experiment([arm], 7, 28, ledger=ledger, run_id="auth")
    with EvidenceLedger(path) as ledger:
        assert run_mc.report_bytes(run_mc.replay_report(ledger, "auth")) == run_mc.report_bytes(report)


def test_cli_flag_switches_the_step_on(tmp_path, capsys):
    out = tmp_path / "out"
    assert run_mc.main(["--n", "28", "--base-seed", "7", "--arm", str(ARM), "--authorisation-step",
                        "--out", str(out)]) == 0
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert "authorisation" in report["arms"][0]["metrics"]
    assert f"{MILESTONE} p50" in capsys.readouterr().out


# -- pandemic_observed ---------------------------------------------------------------
def test_the_set_puts_the_same_archetypes_on_reliance_as_its_review_patches(config):
    aset = load_assumption_set("pandemic_observed")
    patched = apply_authorisation(aset, config)
    by_ref = {p.target.split(".")[1]: p.value_ref for p in aset.patches if p.target.endswith("review_time_days")}
    assert patched.reliance_archetypes == sorted(a for a, ref in by_ref.items() if ref == "review_reliance")
    assert config.reliance_archetypes == []  # the default is unchanged
    assert patched.reference_review_time_days == config.reference_review_time_days


def test_pandemic_observed_with_the_step_keeps_the_reported_direction():
    aset = load_assumption_set("pandemic_observed")
    comparison = compare_assumption_sets.compare([run_mc.load_arm(ARM)], 7, 28, aset, authorisation_step=True)
    again = compare_assumption_sets.compare([run_mc.load_arm(ARM)], 7, 28, aset, authorisation_step=True)
    assert compare_assumption_sets.comparison_bytes(comparison) == compare_assumption_sets.comparison_bytes(again)
    assert comparison["config"]["authorisation_step"] is True
    assert "dossier_plus_review_definition" not in comparison["config"]
    (arm,) = comparison["config"]["arms"]
    drivers = comparison["drivers"][arm]
    # the doc's direction: the pathway-keyed review shortens the review leg; slower transfer delays everything
    assert drivers["regulatory_pathway"]["authorisation_mean_difference_days"] < 0
    assert drivers["regulatory_pathway"]["first_lot_mean_difference_days"] == 0.0
    assert drivers["site_transfer_speed"]["authorisation_mean_difference_days"] > 0
    assert drivers["second_site_transfer"]["authorisation_mean_difference_days"] == 0.0
    result = comparison["results"][arm]["pandemic_observed"]
    assert "dossier_plus_review" not in result and set(result["authorisation"]) >= {"p50", "p90",
                                                                                      "share_within_window"}
    assert RELIANCE in result["authorisation"]["pathway_frequency"]
    md = compare_assumption_sets.render_markdown(comparison)
    assert "Share authorised within 120 d" in md and "Dossier + review" not in md


def test_reliance_rows_wait_at_least_the_shortest_reference_and_reliance_reviews(config):
    aset = load_assumption_set("pandemic_observed")
    arm = run_mc.load_arm(ARM).model_copy(update={"authorisation_step": True})
    report, _ = run_mc.run_experiment([arm], 7, 28, assumption_set=aset, early_stop=False)
    assert "assumption_set.pandemic_observed.authorisation.reliance_archetypes" in (
        report["config"]["assumption_set"]["patched_parameters"])
    floor = config.reference_review_time_days.low + aset.definitions["review_reliance"]["low"]
    rows = [r for r in report["arms"][0]["replicates"]
            if r["authorisation_pathway"] == RELIANCE and r["milestones"][MILESTONE] is not None]
    assert rows
    for r in rows:
        assert r["milestones"][MILESTONE] - r["milestones"][DOSSIER] >= floor - 2e-3


def test_config_validation(config, tmp_path):
    data = json.loads(config.model_dump_json())
    with pytest.raises(ValidationError, match="sorted"):
        AuthorisationConfig.model_validate(dict(data, reliance_archetypes=["thin_data_site", "paper_records_site"]))
    with pytest.raises(ValidationError, match="repeat"):
        AuthorisationConfig.model_validate(dict(data, reliance_archetypes=["thin_data_site", "thin_data_site"]))
    with pytest.raises(ValidationError):
        AuthorisationConfig.model_validate(dict(data, reliance_archetypes=["not_an_archetype"]))
    aset = load_assumption_set("pandemic_observed")
    bad = aset.model_copy(update={"patches": [p.model_copy(update={"target": "authorisation.no_such_field"})
                                              if p.target.startswith("authorisation.") else p
                                              for p in aset.patches]})
    with pytest.raises(ValueError, match="no such parameter"):
        apply_authorisation(bad, config)
