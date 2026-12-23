"""Opt-in site-licensure step (simulation/twin/site_licensure.py): approval of a new site before supply."""

import json
from pathlib import Path
import sys

import pytest
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from open_readiness_schemas.outbreak import NetworkState, PlatformDecision  # noqa: E402
from open_readiness_schemas.partners import FederationSpec  # noqa: E402
from open_readiness_schemas.simulation import RandomStreams  # noqa: E402
from simulation.assumption_sets.overlay import (  # noqa: E402
    apply_authorisation,
    apply_site_licensure,
    assumption_set_parameters,
    load_assumption_set,
)
from simulation.monte_carlo import run_mc  # noqa: E402
from simulation.register.check import RegisterError, default_parameters, load_register, require_registered  # noqa: E402
from simulation.scenarios.generator import generate_scenario, load_axes  # noqa: E402
from simulation.twin.attestation import load_config  # noqa: E402
from simulation.twin.authorisation import MILESTONE as AUTHORISATION, load_authorisation_config  # noqa: E402
from simulation.twin.des import load_graph, load_twin_config, simulate_programmes, simulate_response  # noqa: E402
from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters  # noqa: E402
from simulation.twin.site_licensure import (  # noqa: E402
    FIRST_LOT_MILESTONE,
    INDEPENDENT,
    LICENSURE_MILESTONE,
    RELIANCE,
    SUPPLY_MILESTONE,
    SiteLicensureConfig,
    first_supply_lot,
    licensure_stream,
    load_site_licensure_config,
    supply_doses,
)

ARM = ROOT / "simulation/fixtures/monte_carlo/arm_4_nodes.json"
POP = {"regional_mrna_dcvm": 2, "paper_records_site": 1}
SETUP_DONE, FIRST_LOT = 30.0, 67.0  # deterministic reference graph at transfer speed 1.0, sequence on day 0
EVENT_TYPES = ("site_licensure", "site_licensure_review")


@pytest.fixture(scope="module")
def config() -> SiteLicensureConfig:
    return load_site_licensure_config()


def build(seed=11):
    """A small forced-platform case on the deterministic reference graph (process set-up done day 30, lot day 67)."""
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


def sampled(dist, seed=11, programme=0):
    """The approval time the step draws for this programme (its own named stream)."""
    return dist.sample(RandomStreams(seed).stream(licensure_stream(programme)))


def archetype_of(nodes, node_id):
    return next(n.archetype for n in nodes if n.id == node_id)


def pinned(config, days, field="review_time_days"):
    data = json.loads(config.model_dump_json())
    data[field] = {"dist": "pinned", "value": days, "of": data[field]}
    return SiteLicensureConfig.model_validate(data)


# -- off: nothing changes ----------------------------------------------------------
def test_off_leaves_the_timeline_byte_identical():
    plain = run(build())
    explicit = run(build(), site_licensure=None)
    assert plain.model_dump_json() == explicit.model_dump_json()
    assert LICENSURE_MILESTONE not in plain.milestones and SUPPLY_MILESTONE not in plain.milestones
    assert not any(e.type in EVENT_TYPES for e in plain.events)


def test_off_leaves_the_monte_carlo_report_byte_identical(config):
    arm = run_mc.load_arm(ARM)
    plain, _ = run_mc.run_experiment([arm], 7, 28)
    # a site-licensure config passed without any arm switching the step on is ignored
    explicit, _ = run_mc.run_experiment([arm.model_copy(update={"site_licensure_step": False})], 7, 28,
                                        site_licensure=config)
    assert run_mc.report_bytes(plain) == run_mc.report_bytes(explicit)
    text = json.dumps(plain)
    assert "site_licensure" not in text and SUPPLY_MILESTONE not in text
    assert run_mc.render_html(plain) == run_mc.render_html(explicit)


# -- on: the milestones -------------------------------------------------------------
def test_licensure_starts_at_process_setup_and_gates_supply_only(config):
    off, on = run(build()), run(build(), site_licensure=config)
    review = sampled(config.review_time_days)
    assert config.start_activity == "process_setup"
    assert off.activities["process_setup"].finish_day == SETUP_DONE and off.milestones[FIRST_LOT_MILESTONE] == FIRST_LOT
    assert on.milestones[LICENSURE_MILESTONE] == pytest.approx(SETUP_DONE + review)
    assert on.milestones[SUPPLY_MILESTONE] == pytest.approx(max(FIRST_LOT, SETUP_DONE + review))
    # every existing milestone, activity, lot and binding is unchanged: the step gates supply only
    assert {k: v for k, v in on.milestones.items() if k not in (LICENSURE_MILESTONE, SUPPLY_MILESTONE)} == off.milestones
    assert on.activities == off.activities and on.lots == off.lots and on.site_node == off.site_node
    assert [e.type for e in on.events if e.type in EVENT_TYPES] == ["site_licensure_review", "site_licensure"]


def test_the_step_delays_release_for_supply_by_exactly_the_sampled_duration(config):
    # constructed: the application starts when the first GMP lot is released, so supply = lot + approval time
    at_lot = config.model_copy(update={"start_activity": "gmp_lot_released"})
    off, on = run(build()), run(build(), site_licensure=at_lot)
    review = sampled(config.review_time_days)
    assert on.milestones[SUPPLY_MILESTONE] - off.milestones[FIRST_LOT_MILESTONE] == pytest.approx(review)
    assert on.milestones[LICENSURE_MILESTONE] == on.milestones[SUPPLY_MILESTONE]
    # and with a pinned approval time the delay is that exact number of days
    exact = run(build(), site_licensure=pinned(at_lot, 40.0))
    assert exact.milestones[SUPPLY_MILESTONE] == FIRST_LOT + 40.0


def test_a_fast_approval_leaves_the_first_supply_lot_on_the_first_gmp_lot(config):
    fast = run(build(), site_licensure=pinned(config, 10.0))
    assert fast.milestones[LICENSURE_MILESTONE] == SETUP_DONE + 10.0
    assert fast.milestones[SUPPLY_MILESTONE] == FIRST_LOT


def test_supply_doses_hold_lots_until_the_approval(config):
    t = run(build(), site_licensure=pinned(config, 80.0))  # approval day 110, after several lots
    licensed = t.milestones[LICENSURE_MILESTONE]
    assert licensed == SETUP_DONE + 80.0
    assert supply_doses(t.doses_by_day(100), licensed, 100) == 0.0  # lots released by QC but held
    assert t.doses_by_day(100) > 0
    assert supply_doses(t.doses_by_day(120), licensed, 120) == t.doses_by_day(120)  # held lots released at approval
    assert supply_doses(None, licensed, 100) is None
    assert first_supply_lot(None, 5.0) is None and first_supply_lot(67.0, None) is None


def test_reliance_draws_the_reliance_approval_time_from_the_same_stream(config):
    case = build()
    _, nodes, _, _, _ = case
    site = run(case).site_node
    archetype = archetype_of(nodes, site)
    reliance = config.model_copy(update={"reliance_archetypes": [archetype]})
    t = run(build(), site_licensure=reliance)
    assert config.pathway(archetype) == INDEPENDENT and reliance.pathway(archetype) == RELIANCE
    assert t.milestones[LICENSURE_MILESTONE] == pytest.approx(SETUP_DONE + sampled(config.reliance_review_time_days))
    assert any(e.type == "site_licensure_review" and e.detail.startswith(RELIANCE) for e in t.events)


def test_an_approval_after_the_horizon_is_not_reached(config):
    t = run(build(), site_licensure=pinned(config, 400.0))
    assert t.milestones[LICENSURE_MILESTONE] is None and t.milestones[SUPPLY_MILESTONE] is None
    assert t.milestones[FIRST_LOT_MILESTONE] == FIRST_LOT


def test_a_start_activity_outside_the_graph_is_refused(config):
    with pytest.raises(ValueError, match="not in graph"):
        run(build(), site_licensure=config.model_copy(update={"start_activity": "no_such_activity"}))


def test_one_programme_network_run_matches_and_each_programme_has_its_own_stream(config):
    streams, nodes, draws, scenario, twin = build()
    single = run(build(), site_licensure=config)
    network = simulate_programmes(scenario, nodes, draws, load_graph(twin.graph), twin, load_config(), streams,
                                  programmes=1, observe_planner=False, site_licensure=config)
    assert network.programmes[0].milestones == single.milestones
    streams, nodes, draws, scenario, twin = build()
    two = simulate_programmes(scenario, nodes, draws, load_graph(twin.graph), twin, load_config(), streams,
                              programmes=2, platforms=["MRNA", "MRNA"], observe_planner=False, site_licensure=config)
    for index, prog in enumerate(two.programmes):
        setup = prog.activities["process_setup"].finish_day
        expected = setup + sampled(config.review_time_days, programme=index)
        if expected <= twin.until_day:
            assert prog.milestones[LICENSURE_MILESTONE] == pytest.approx(expected)
            assert prog.milestones[SUPPLY_MILESTONE] == pytest.approx(
                max(prog.milestones[FIRST_LOT_MILESTONE], expected))


# -- together with the other opt-in steps --------------------------------------------
def test_works_with_the_authorisation_step_and_a_fill_finish_reserved_share(config):
    arm = run_mc.load_arm(ARM).model_copy(update={"authorisation_step": True, "fill_finish_reserved_share": 0.5})
    without, _ = run_mc.run_experiment([arm], 7, 28)
    both, _ = run_mc.run_experiment([arm.model_copy(update={"site_licensure_step": True})], 7, 28)
    for a, b in zip(without["arms"][0]["replicates"], both["arms"][0]["replicates"]):
        # the step adds its two milestones and changes nothing else, authorisation and reservation included
        assert {k: v for k, v in b["milestones"].items() if k not in (LICENSURE_MILESTONE, SUPPLY_MILESTONE)} \
            == a["milestones"]
        assert b["authorisation_pathway"] == a["authorisation_pathway"]
        assert b["fill_finish_reservation"] == a["fill_finish_reservation"]
        assert b["doses_by_day_100"] == a["doses_by_day_100"]
        assert AUTHORISATION in b["milestones"]
        lot, supply = b["milestones"][FIRST_LOT_MILESTONE], b["milestones"][SUPPLY_MILESTONE]
        if supply is not None:
            assert lot is not None and supply >= lot - 1e-9
    metrics = both["arms"][0]["metrics"]
    assert "authorisation" in metrics and "fill_finish_reservation" in metrics and "site_licensure" in metrics


# -- Monte-Carlo runner -----------------------------------------------------------
def test_runner_reports_both_milestones_and_supply_doses(config):
    arm = run_mc.load_arm(ARM)
    base, _ = run_mc.run_experiment([arm], 7, 28)
    report, _ = run_mc.run_experiment([arm.model_copy(update={"site_licensure_step": True})], 7, 28)
    assert report["config"]["site_licensure"] == json.loads(config.model_dump_json())
    (a,) = report["arms"]
    assert a["site_licensure_step"] is True
    block = a["metrics"]["site_licensure"]
    assert block["window_days"] == 100
    assert block["share_first_supply_lot_within_window"] == block[SUPPLY_MILESTONE]["fraction_within_window"]
    assert block["pathway_frequency"] == {INDEPENDENT: 1.0}
    assert block[SUPPLY_MILESTONE]["fraction_within_window"] <= a["metrics"][FIRST_LOT_MILESTONE]["fraction_within_window"]

    # every other metric is that of the run without the step (only the confidence note's parameter count grows,
    # by the four registered site-licensure inputs)
    def strip(m):
        return {k: {kk: vv for kk, vv in v.items() if kk != "confidence"} for k, v in m.items() if k != "site_licensure"}
    assert strip(a["metrics"]) == strip(base["arms"][0]["metrics"])
    assert report["register"]["parameters_used"] == base["register"]["parameters_used"] + 4
    for row in a["replicates"]:
        lot, licensed, supply = (row["milestones"][k] for k in (FIRST_LOT_MILESTONE, LICENSURE_MILESTONE,
                                                                 SUPPLY_MILESTONE))
        if lot is not None and licensed is not None:
            assert supply == pytest.approx(max(lot, licensed), abs=1e-3)
        else:
            assert supply is None
        assert row["supply_doses_by_day_100"] <= row["doses_by_day_100"]
        if licensed is None or licensed > 100:
            assert row["supply_doses_by_day_100"] == 0
        else:
            assert row["supply_doses_by_day_100"] == row["doses_by_day_100"]
    html = run_mc.render_html(report)
    assert "Site licensure (opt-in step" in html and "Illustrative supply doses by day 100" in html


def test_runner_compares_arms_that_both_use_the_step():
    arms = [run_mc.load_arm(ARM).model_copy(update={"site_licensure_step": True}),
            run_mc.load_arm(ROOT / "simulation/fixtures/monte_carlo/arm_4_plus_20_nodes.json").model_copy(
                update={"site_licensure_step": True})]
    report, _ = run_mc.run_experiment(arms, 7, 28)
    (comparison,) = report["comparisons"]
    assert set(comparison["site_licensure"]) == {LICENSURE_MILESTONE, SUPPLY_MILESTONE, "supply_doses_by_day_100"}
    assert "Paired difference, site-licensure step" in run_mc.render_html(report)


def test_same_seed_same_bytes_and_replay_from_the_evidence_record(tmp_path):
    from services.evidence_record.ledger import EvidenceLedger
    arm = run_mc.load_arm(ARM).model_copy(update={"site_licensure_step": True})
    first, _ = run_mc.run_experiment([arm], 7, 28)
    path = tmp_path / "evidence.sqlite"
    with EvidenceLedger(path) as ledger:
        second, _ = run_mc.run_experiment([arm], 7, 28, ledger=ledger, run_id="lic")
    assert run_mc.report_bytes(first) == run_mc.report_bytes(second)
    with EvidenceLedger(path) as ledger:
        assert run_mc.report_bytes(run_mc.replay_report(ledger, "lic")) == run_mc.report_bytes(first)


def test_cli_flag_switches_the_step_on(tmp_path, capsys):
    out = tmp_path / "out"
    assert run_mc.main(["--n", "28", "--base-seed", "7", "--arm", str(ARM), "--site-licensure-step",
                        "--out", str(out)]) == 0
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert "site_licensure" in report["arms"][0]["metrics"]
    assert f"{SUPPLY_MILESTONE} p50" in capsys.readouterr().out


# -- register ------------------------------------------------------------------------
def test_register_covers_every_site_licensure_parameter(config):
    params = default_parameters()
    ids = {p for p in params if p.startswith("site_licensure.")}
    assert ids == {"site_licensure.start_activity", "site_licensure.review_time_days",
                   "site_licensure.reliance_review_time_days", "site_licensure.reliance_archetypes"}
    assert "assumption_set.pandemic_observed.site_licensure.reliance_archetypes" in params
    register = load_register()
    require_registered(register, params)  # raises if any is missing or stale
    entries = {e.id: e for e in register.entries}
    for pid in ids:
        assert entries[pid].kind == "site_licensure_step" and entries[pid].calibration == "uncalibrated"
        assert "docs/literature-priors.md" in entries[pid].source  # source text points at the evidence


def test_runner_refuses_a_changed_unregistered_site_licensure_value(config):
    arm = run_mc.load_arm(ARM).model_copy(update={"site_licensure_step": True})
    edited = SiteLicensureConfig.model_validate(dict(json.loads(config.model_dump_json()),
                                                     review_time_days={"dist": "triangular", "low": 30, "mode": 76,
                                                                       "high": 180}))
    with pytest.raises(RegisterError, match="site_licensure.review_time_days"):
        run_mc.run_experiment([arm], 7, 28, site_licensure=edited)


# -- pandemic_observed ---------------------------------------------------------------
def test_the_set_puts_the_same_archetypes_on_reliance_for_licensure_and_authorisation(config):
    aset = load_assumption_set("pandemic_observed")
    patched = apply_site_licensure(aset, config)
    assert patched.reliance_archetypes == apply_authorisation(aset, load_authorisation_config()).reliance_archetypes
    assert patched.reliance_archetypes  # five archetypes
    assert config.reliance_archetypes == []  # the default is unchanged
    assert patched.review_time_days == config.review_time_days
    assert "assumption_set.pandemic_observed.site_licensure.reliance_archetypes" in assumption_set_parameters(aset)


def test_pandemic_observed_with_the_step_uses_the_reliance_pathway():
    aset = load_assumption_set("pandemic_observed")
    arm = run_mc.load_arm(ARM).model_copy(update={"site_licensure_step": True})
    report, _ = run_mc.run_experiment([arm], 7, 28, assumption_set=aset, early_stop=False)
    assert "assumption_set.pandemic_observed.site_licensure.reliance_archetypes" in (
        report["config"]["assumption_set"]["patched_parameters"])
    assert RELIANCE in report["arms"][0]["metrics"]["site_licensure"]["pathway_frequency"]


def test_config_validation(config):
    data = json.loads(config.model_dump_json())
    with pytest.raises(ValidationError, match="sorted"):
        SiteLicensureConfig.model_validate(dict(data, reliance_archetypes=["thin_data_site", "paper_records_site"]))
    with pytest.raises(ValidationError, match="repeat"):
        SiteLicensureConfig.model_validate(dict(data, reliance_archetypes=["thin_data_site", "thin_data_site"]))
    with pytest.raises(ValidationError):
        SiteLicensureConfig.model_validate(dict(data, reliance_archetypes=["not_an_archetype"]))
    with pytest.raises(ValidationError):
        SiteLicensureConfig.model_validate(dict(data, review_time_days=60))  # a bare number is not a distribution
    aset = load_assumption_set("pandemic_observed")
    bad = aset.model_copy(update={"patches": [p.model_copy(update={"target": "site_licensure.no_such_field"})
                                              if p.target.startswith("site_licensure.") else p
                                              for p in aset.patches]})
    with pytest.raises(ValueError, match="no such parameter"):
        apply_site_licensure(bad, config)
