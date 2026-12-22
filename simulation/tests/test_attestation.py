import json

import pytest
from pydantic import ValidationError

from open_readiness_schemas.outbreak import NetworkState, OfflineWindow, PlatformDecision
from open_readiness_schemas.partners import FederationSpec
from open_readiness_schemas.planning import Plan
from open_readiness_schemas.simulation import RandomStreams
from simulation.scenarios.generator import generate_scenario, load_axes
from simulation.twin.attestation import (
    DEFAULT_CONFIG,
    AttestationConfig,
    assess,
    attested_status,
    load_config,
    readiness_view,
)
from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters

SIX = {
    "regional_mrna_dcvm": 1,
    "established_dcvm_highvolume": 1,
    "paper_records_site": 1,
    "cmo_fillfinish": 1,
    "physics_informed_site": 1,
    "reluctant_sharer": 1,
}


@pytest.fixture(scope="module")
def cfg():
    return load_config()


@pytest.fixture(scope="module")
def world():
    streams = RandomStreams(2030)
    nodes = compose_federation(FederationSpec(population=SIX), load_archetypes(), streams)
    draws = {n.id: sample_parameters(n, streams).model_copy(update={"attestation_latency_days": 1.0}) for n in nodes}
    base, _ = generate_scenario(load_axes(), 2030, 0, [n.id for n in nodes])
    scenario = base.model_copy(update={
        "platform": PlatformDecision(selection_mode="forced", candidate_platforms=["MRNA", "RECOMBINANT_PROTEIN"],
                                     forced_platform="MRNA"),
        "network_state": NetworkState(),
        "data_maturity_overlay": {},
    })
    return nodes, draws, scenario


def by_archetype(nodes, name):
    return next(n for n in nodes if n.archetype == name)


def assessments_for(result, node_id):
    return [a for a in result["result"]["assessments"] if a["slot_id"] == f"{node_id}_slot"]


def codes(assessments):
    return {r["code"] for a in assessments for r in a["reasons"]}


def test_six_node_federation_produces_a_valid_plan_and_an_allocation(world, cfg):
    nodes, draws, scenario = world
    out = assess(scenario, nodes, draws, 10, cfg)
    assert isinstance(out["plan"], Plan)
    Plan.model_validate(out["plan"].model_dump())
    result = out["result"]
    assert result["solver_status"] == "OPTIMAL"
    assert result["allocations"], result["assessments"]
    assert out["provenance"] == "simulated" and out["rests_on_synthetic_nodes"] is True
    assert result["human_authorization"] is False


def test_paper_only_node_is_unknown_never_available(world, cfg):
    nodes, draws, scenario = world
    paper = by_archetype(nodes, "paper_records_site")
    scenario = scenario.model_copy(update={"platform": PlatformDecision(
        selection_mode="forced", candidate_platforms=["RECOMBINANT_PROTEIN"], forced_platform="RECOMBINANT_PROTEIN")})
    result = assess(scenario, nodes, draws, 10, cfg)
    mine = assessments_for(result, paper.id)
    assert mine and "MISSING_EVIDENCE" in codes(mine)
    assert all(a["state"] == "UNKNOWN" for a in mine)
    assert result["result"]["allocations"].get("program_recombinant_protein") != f"{paper.id}_slot"


def test_scenario_overlay_can_make_a_ready_node_paper_only(world, cfg):
    nodes, draws, scenario = world
    physics = by_archetype(nodes, "physics_informed_site")
    scenario = scenario.model_copy(update={"data_maturity_overlay": {physics.id: "paper_only"}})
    (reactor,), (offer,) = attested_status(physics, draws[physics.id], scenario, 10, cfg)
    assert reactor.evidence is None and offer.evidence is None


def test_stale_attestation_beyond_validity_is_an_expired_commitment(world, cfg):
    nodes, draws, scenario = world
    regional = by_archetype(nodes, "regional_mrna_dcvm")
    stale = dict(draws, **{regional.id: draws[regional.id].model_copy(update={"attestation_latency_days": 60.0})})
    result = assess(scenario, nodes, stale, 70, cfg)
    assert "EXPIRED_COMMITMENT" in codes(assessments_for(result, regional.id))


def test_offline_node_is_unavailable_until_it_returns(world, cfg):
    nodes, draws, scenario = world
    regional = by_archetype(nodes, "regional_mrna_dcvm")
    scenario = scenario.model_copy(update={"network_state": NetworkState(
        offline_schedule=[OfflineWindow(node=regional.id, from_day=0, to_day=20)])})
    (reactor, ), (offer, ) = attested_status(regional, draws[regional.id], scenario, 5, cfg)
    assert reactor.status == offer.status == "UNAVAILABLE"
    assert "SLOT_UNAVAILABLE" in codes(assessments_for(assess(scenario, nodes, draws, 5, cfg), regional.id))
    (reactor, ), _ = attested_status(regional, draws[regional.id], scenario, 20, cfg)
    assert reactor.status == "AVAILABLE"


def test_degraded_connectivity_is_unknown(world, cfg):
    nodes, draws, scenario = world
    regional = by_archetype(nodes, "regional_mrna_dcvm")
    scenario = scenario.model_copy(update={"network_state": NetworkState(degraded_connectivity=[regional.id])})
    _, (offer,) = attested_status(regional, draws[regional.id], scenario, 5, cfg)
    assert offer.status == "UNKNOWN"


def test_fill_finish_only_node_emits_no_bioreactor(world, cfg):
    nodes, draws, scenario = world
    cmo = by_archetype(nodes, "cmo_fillfinish")
    assert attested_status(cmo, draws[cmo.id], scenario, 10, cfg) == ([], [])


def test_agent_choice_creates_one_programme_per_candidate_platform(world, cfg):
    nodes, draws, scenario = world
    scenario = scenario.model_copy(update={"platform": PlatformDecision(
        selection_mode="agent_choice", candidate_platforms=["MRNA", "VIRAL_VECTOR"])})
    plan = readiness_view(scenario, nodes, draws, 0, cfg)
    assert sorted(d.candidate_id for d in plan.demands) == ["program_mrna", "program_viral_vector"]


def test_late_day_slot_is_a_visible_timing_mismatch(world, cfg):
    nodes, draws, scenario = world
    result = assess(scenario, nodes, draws, 99, cfg)
    assert not result["result"]["allocations"]
    assert "TIMING_MISMATCH" in codes(result["result"]["assessments"])


def test_view_is_deterministic(world, cfg):
    nodes, draws, scenario = world
    a = readiness_view(scenario, nodes, draws, 12, cfg).model_dump_json()
    b = readiness_view(scenario, list(reversed(nodes)), draws, 12, cfg).model_dump_json()
    assert a == b


@pytest.mark.parametrize("day", [-1, 100])
def test_day_must_be_inside_the_reference_horizon(world, cfg, day):
    nodes, draws, scenario = world
    with pytest.raises(ValueError):
        readiness_view(scenario, nodes, draws, day, cfg)


def test_mismatched_draw_is_rejected(world, cfg):
    nodes, draws, scenario = world
    with pytest.raises(ValueError):
        attested_status(nodes[0], draws[nodes[1].id], scenario, 0, cfg)


def test_config_is_synthetic_and_validated():
    raw = json.loads(DEFAULT_CONFIG.read_text(encoding="utf-8"))
    for key, value in [("synthetic_only", False), ("reference_batch_liters", 0), ("evidence_validity_days", 0),
                       ("slot_length_days", 101), ("unexpected", 1)]:
        with pytest.raises(ValidationError):
            AttestationConfig.model_validate(dict(raw, **{key: value}))


def test_cli_prints_a_labelled_simulated_view():
    import subprocess
    import sys
    from simulation.twin.attestation import ROOT

    result = subprocess.run([sys.executable, str(ROOT / "simulation/twin/attestation.py"), "--seed", "7", "--day", "5"],
                            text=True, capture_output=True, timeout=120)
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("SIMULATED readiness view, synthetic nodes only.")
    assert "not real capacity" in result.stdout


def test_adapter_evidence_carries_a_verifying_signature_and_is_otherwise_unchanged(world, cfg):
    from services.connector_contract.signatures import verify_evidence
    from simulation.twin.attestation import evidence_attestation, node_evidence
    from simulation.twin.signing_keys import SyntheticKeyring, synthetic_registry

    nodes, draws, scenario = world
    node = next(n for n in nodes if n.archetype == "regional_mrna_dcvm")
    evidence = node_evidence(node, draws[node.id], scenario, 10, cfg)
    (reactor,), _ = attested_status(node, draws[node.id], scenario, 10, cfg)
    assert reactor.evidence == evidence  # the planner's Evidence keeps its digest and has no signature field
    signed = evidence_attestation(node.id, evidence, SyntheticKeyring(2030, node.id))
    assert signed == evidence_attestation(node.id, evidence, SyntheticKeyring(2030, node.id))  # deterministic
    assert signed["statement"]["digest"] == evidence.digest and signed["statement"]["site_id"] == node.id
    registry = synthetic_registry(2030, [n.id for n in nodes])
    assert verify_evidence(signed["statement"], signed["signature"], registry, evidence.observed_at) == []
    assert evidence_attestation(node.id, None, SyntheticKeyring(2030, node.id)) is None
    with pytest.raises(ValueError, match="keyring"):
        evidence_attestation(node.id, evidence, SyntheticKeyring(2030, "VP-99"))
