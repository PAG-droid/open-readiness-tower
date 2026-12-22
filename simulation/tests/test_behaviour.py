from itertools import product
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from open_readiness_schemas.partners import FederationSpec  # noqa: E402
from open_readiness_schemas.simulation import RandomStreams  # noqa: E402
from simulation.behaviour.ladder import REQUIRED_RUNG, RUNG_CEILING, Ask, Response  # noqa: E402
from simulation.behaviour.negotiation import (  # noqa: E402
    BehaviourConfig,
    NegotiationEnvelope,
    load_behaviour_config,
    negotiate,
    reachable_capacity,
    rule_policy,
)
from simulation.behaviour.policy import BehaviourPolicy, RuleBasedPolicy  # noqa: E402
from simulation.behaviour.validator import enforce  # noqa: E402
from simulation.register.check import load_register  # noqa: E402
from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters  # noqa: E402

CONFIG = load_behaviour_config()
POLICY = rule_policy(CONFIG)
ARCHETYPES = load_archetypes()
REQUESTS = ("attested_status", "summary", "raw_records", "federated_query")


def nodes_of(archetype, count=1, seed=1, replicate=0):
    streams = RandomStreams(seed, replicate)
    nodes = compose_federation(FederationSpec(population={archetype: count}), ARCHETYPES, streams)
    return [(n, sample_parameters(n, streams)) for n in nodes]


def one(archetype, replicate=0):
    return nodes_of(archetype, replicate=replicate)[0]


def asks(**fixed):
    """Every combination of ask flags, with some fixed."""
    names = ("offers_return", "funds_running_cost", "federation_terms", "requires_bilateral_ip", "under_disruption")
    for request in REQUESTS:
        for values in product((False, True), repeat=len(names)):
            flags = dict(zip(names, values))
            if all(flags[k] == v for k, v in fixed.items()):
                yield Ask(request=request, **flags)


class Stub:
    """A policy that always returns the same response (an adversarial stand-in for a future policy)."""

    def __init__(self, decision="share_raw", climb=0, conditions=()):
        self.decision, self.climb, self.conditions = decision, climb, conditions
        self.calls = 0

    def respond(self, partner, draw, rung_before, ask):
        self.calls += 1
        return Response(decision=self.decision, rung_after=min(4, rung_before + self.climb),
                        conditions=self.conditions, rationale="stub")


def envelope(**update):
    return CONFIG.default_envelope.model_copy(update=update)


# -- interface ------------------------------------------------------------------------
def test_policies_share_one_interface():
    assert isinstance(POLICY, BehaviourPolicy)
    assert isinstance(Stub(), BehaviourPolicy)
    assert isinstance(POLICY, RuleBasedPolicy)


def test_ladder_ceilings_never_allow_raw():
    assert all("share_raw" not in allowed for allowed in RUNG_CEILING.values())
    assert RUNG_CEILING[1] == frozenset({"decline"})
    assert REQUIRED_RUNG["raw_records"] == 4


# -- must-honour rules ----------------------------------------------------------------
def test_reluctant_sharer_without_funded_running_cost_never_climbs():
    nodes = nodes_of("reluctant_sharer", count=40, seed=3) + nodes_of("reluctant_sharer", count=40, seed=4)
    for node, draw in nodes:
        assert node.behaviour.sharing_ladder_rung == 1
        for ask in asks(funds_running_cost=False):
            checked = enforce(node, 1, ask, POLICY.respond(node, draw, 1, ask))
            assert checked.response.rung_after == 1
            assert checked.response.decision == "decline"  # rung 1 shares nothing
        no_funding = envelope(concessions=("concrete_return", "federation_terms"), opening=("concrete_return",))
        outcome = negotiate(node, draw, no_funding, POLICY)
        assert outcome.rung_reached == 1 and not outcome.joined


def test_forced_share_raw_is_overridden_and_logged():
    node, draw = one("established_dcvm_highvolume")
    ask = Ask(request="raw_records", offers_return=True, funds_running_cost=True)
    stub = Stub("share_raw")
    checked = enforce(node, 3, ask, stub.respond(node, draw, 3, ask))
    assert checked.response.decision == "share_attested"
    assert [(v.code, v.field, v.proposed, v.enforced) for v in checked.violations] == [
        ("raw_records_left_node", "decision", "share_raw", "share_attested")]
    assert checked.violations[0].partner_id == node.id
    outcome = negotiate(node, draw, envelope(request="raw_records"), stub)
    assert outcome.overrides and all(v.code == "raw_records_left_node" for v in outcome.overrides)
    assert all(r.enforced.decision != "share_raw" for r in outcome.transcript)
    low, low_draw = one("regional_mrna_dcvm")  # rung 2: raw becomes at most a summary
    assert enforce(low, 2, ask, Response(decision="share_raw", rung_after=2)).response.decision == "share_summary"


def test_ip_agreement_asks_are_always_declined():
    for archetype in sorted(ARCHETYPES):
        for node, draw in nodes_of(archetype, count=5):
            rung = node.behaviour.sharing_ladder_rung
            for ask in asks(requires_bilateral_ip=True):
                proposed = POLICY.respond(node, draw, rung, ask)
                assert proposed.decision == "decline" and proposed.rung_after == rung
                assert not enforce(node, rung, ask, proposed).violations
    node, draw = one("physics_informed_site")
    ask = Ask(request="summary", offers_return=True, funds_running_cost=True, requires_bilateral_ip=True)
    checked = enforce(node, 4, ask, Stub("share_attested").respond(node, draw, 4, ask))
    assert checked.response.decision == "decline"
    assert "drop_bilateral_ip_requirement" in checked.response.conditions
    assert [v.code for v in checked.violations] == ["bilateral_ip_required"]
    outcome = negotiate(node, draw, envelope(requires_bilateral_ip=True), POLICY)
    assert not outcome.joined and outcome.conditions_unmet == ("drop_bilateral_ip_requirement",)


def test_drops_out_partner_declines_under_disruption():
    for node, draw in nodes_of("reluctant_sharer", count=20):
        assert node.behaviour.responsiveness_under_disruption == "drops_out"
        for ask in asks(under_disruption=True, requires_bilateral_ip=False):
            assert POLICY.respond(node, draw, 1, ask).decision == "decline"
        ask = Ask(request="summary", offers_return=True, funds_running_cost=True, under_disruption=True)
        checked = enforce(node, 2, ask, Stub("share_summary", climb=1).respond(node, draw, 2, ask))
        assert checked.response.decision == "decline" and checked.response.rung_after == 2
        assert {v.code for v in checked.violations} == {"unresponsive_under_disruption"}
        outcome = negotiate(node, draw, CONFIG.default_envelope, POLICY, under_disruption=True)
        assert not outcome.joined and "unavailable_under_disruption" in outcome.conditions_unmet


def test_responsiveness_follows_the_archetype_under_disruption():
    degrading, d_draw = one("regional_mrna_dcvm")
    steady, s_draw = one("established_dcvm_highvolume")
    full = Ask(request="federated_query", offers_return=True, funds_running_cost=True, federation_terms=True,
               under_disruption=True)
    checked = enforce(degrading, 2, full, Stub("share_summary", climb=1).respond(degrading, d_draw, 2, full))
    assert checked.response.rung_after == 2 and [v.code for v in checked.violations] == ["climb_under_disruption"]
    for node, draw in nodes_of("regional_mrna_dcvm", count=20):
        assert POLICY.respond(node, draw, 2, full).rung_after == 2
    checked = enforce(steady, 3, full, Stub("share_attested", climb=1).respond(steady, s_draw, 3, full))
    assert checked.response.rung_after == 4 and not checked.violations


def test_climbs_are_clamped_and_logged():
    node, draw = one("thin_data_site")  # rung 2
    full = Ask(request="federated_query", offers_return=True, funds_running_cost=True)
    checked = enforce(node, 1, full, Response(decision="share_attested", rung_after=4))
    assert checked.response.rung_after == 2
    assert checked.response.decision == "share_summary"  # rung 2 ceiling
    assert [v.code for v in checked.violations] == ["climb_more_than_one_rung", "above_rung_ceiling"]
    for missing in ({"offers_return": False}, {"funds_running_cost": False}):
        ask = full.model_copy(update=missing)
        checked = enforce(node, 2, ask, Response(decision="share_attested", rung_after=3))
        assert checked.response.rung_after == 2 and checked.response.decision == "share_summary"
        assert [v.code for v in checked.violations] == ["climb_without_return_and_funding", "above_rung_ceiling"]


def test_rule_policy_is_compliant_and_climbs_at_most_one_rung():
    for archetype in sorted(ARCHETYPES):
        for node, draw in nodes_of(archetype, count=4, seed=9):
            for rung in range(1, 5):
                for ask in asks():
                    proposed = POLICY.respond(node, draw, rung, ask)
                    assert proposed.decision != "share_raw"
                    assert rung <= proposed.rung_after <= rung + 1
                    assert not enforce(node, rung, ask, proposed).violations, (archetype, rung, ask)


# -- negotiation ----------------------------------------------------------------------
def test_negotiation_is_deterministic_and_respects_rounds_and_envelope():
    for archetype in ("regional_mrna_dcvm", "thin_data_site", "paper_records_site", "reluctant_sharer"):
        for node, draw in nodes_of(archetype, count=10, seed=5):
            for env in (CONFIG.default_envelope, envelope(max_rounds=1), envelope(max_rounds=5),
                        envelope(concessions=("concrete_return",), opening=())):
                a = negotiate(node, draw, env, POLICY)
                assert a == negotiate(node, draw, env, POLICY)
                assert 1 <= a.rounds <= env.max_rounds
                assert set(a.concessions_offered) <= set(env.concessions)
                assert all(set(o for o, flag in (("concrete_return", r.ask.offers_return),
                                                 ("running_cost_funding", r.ask.funds_running_cost),
                                                 ("federation_terms", r.ask.federation_terms)) if flag)
                           <= set(env.concessions) for r in a.transcript)
                if a.joined:
                    assert a.time_to_agreement_days == a.rounds * env.days_per_round
                    assert not a.conditions_unmet
                else:
                    assert a.time_to_agreement_days is None


def test_host_adds_what_the_partner_asks_for():
    joined = [negotiate(n, d, CONFIG.default_envelope, POLICY) for n, d in nodes_of("regional_mrna_dcvm", 30, seed=2)]
    climbers = [o for o in joined if o.joined]
    assert climbers, "some regional nodes should join under the default envelope"
    for o in climbers:
        assert o.rung_start == 2 and o.rung_reached == 3
        assert "running_cost_funding" in o.concessions_offered  # a climb needs funding
        assert o.transcript[0].ask.funds_running_cost is False  # not in the opening offer
    stingy = envelope(concessions=("concrete_return",), opening=("concrete_return",))
    assert not any(negotiate(n, d, stingy, POLICY).joined for n, d in nodes_of("regional_mrna_dcvm", 30, seed=2))


def test_envelope_rejects_an_opening_outside_its_mandate():
    with pytest.raises(ValueError):
        NegotiationEnvelope(max_rounds=3, concessions=("concrete_return",), opening=("federation_terms",),
                            days_per_round=7)
    with pytest.raises(ValueError):
        NegotiationEnvelope(max_rounds=0, concessions=(), days_per_round=7)
    with pytest.raises(ValueError):
        BehaviourConfig.model_validate(dict(CONFIG.model_dump(), synthetic_only=False))


def test_reachable_capacity_counts_only_agreements_within_the_window():
    nodes = nodes_of("regional_mrna_dcvm", 6, seed=2) + nodes_of("cmo_fillfinish", 1, seed=2)
    partners = [n for n, _ in nodes]
    ids = [f"VP-{i:02d}" for i in range(1, 8)]
    partners = [p.model_copy(update={"id": i}) for p, i in zip(partners, ids)]
    draws = {i: d.model_copy(update={"partner_id": i}) for (_, d), i in zip(nodes, ids)}
    wide = reachable_capacity(partners, draws, [], CONFIG.default_envelope, POLICY, 1000)
    assert wide["nodes_with_capacity"] == 6  # the fill-finish node has no drug-substance capacity
    narrow = reachable_capacity(partners, draws, [], CONFIG.default_envelope, POLICY, 7)
    assert narrow["nodes_joined_in_window"] <= wide["nodes_joined_in_window"]
    assert narrow["reachable_capacity_fraction"] <= wide["reachable_capacity_fraction"]
    assert wide["validator_overrides"] == 0
    down = reachable_capacity(partners, draws, ids, CONFIG.default_envelope, POLICY, 1000)
    assert down["reachable_capacity_fraction"] <= wide["reachable_capacity_fraction"]
    # The fill-finish-only node negotiates too; its result shows only in the fill-finish fields.
    assert "VP-07" not in wide["joined_nodes"]
    assert set(wide["joined_nodes"]) <= set(wide["fill_finish_joined_nodes"])
    assert set(wide["fill_finish_joined_nodes"]) - set(wide["joined_nodes"]) <= {"VP-07"}
    assert 0.0 <= narrow["fill_finish_reachable_fraction"] <= wide["fill_finish_reachable_fraction"] <= 1.0


def test_behaviour_fixture_is_registered():
    ids = {e.id for e in load_register().entries}
    assert "behaviour.thresholds.climb_openness" in ids
    assert "behaviour.agreement_window_days" in ids
    assert {e.kind for e in load_register().entries if e.id.startswith("behaviour.")} == {"behaviour_policy"}
