"""Turn synthetic nodes into attested-status planner inputs and run the planner.

This is the "same ingest path" adapter: a virtual partner's attested status on
a simulated day becomes ``planning.Resource`` and ``planning.Offer`` records, a
``readiness_view`` assembles a ``Plan`` from the scenario, and the existing
``solve_plan`` evaluates it. There is no new allocation logic here.

Mapping (all choices are explicit and covered by tests):

- One bioreactor per node, sized ``drug_substance_capacity_per_run`` batches x
  ``reference_batch_liters``. Fill-finish-only nodes emit no bioreactor yet.
- A node offline on the day (scenario ``offline_schedule``) is ``UNAVAILABLE``;
  a node with degraded connectivity is ``UNKNOWN``.
- A node whose effective data maturity is ``paper_only``, or whose status is not
  machine-readable, attests no evidence, so the planner reports
  ``MISSING_EVIDENCE`` (unknown, never available).
- Otherwise evidence was observed ``attestation_latency_days`` before the day
  and is valid for ``evidence_validity_days``; staleness beyond validity yields
  the planner's ``EXPIRED_COMMITMENT``.
- Demands: the forced platform, or one candidate programme per candidate
  platform when the platform is left to choice.

Every output is simulated, rests on synthetic nodes, and authorizes nothing.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
from typing import Dict, List, Literal, Mapping, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import BaseModel, ConfigDict, Field, field_validator  # noqa: E402

from open_readiness_schemas.outbreak import OutbreakScenario  # noqa: E402
from open_readiness_schemas.partners import PartnerParameterDraw, VirtualPartner  # noqa: E402
from open_readiness_schemas.planning import Demand, Evidence, Offer, Plan, Resource  # noqa: E402
from open_readiness_schemas.timestamps import as_utc  # noqa: E402
from services.constraint_solver.readiness import solve_plan  # noqa: E402

DEFAULT_CONFIG = ROOT / "simulation/fixtures/attestation_config.json"
HORIZON_DAYS = 100
Status = Literal["AVAILABLE", "UNAVAILABLE", "UNKNOWN"]


class AttestationConfig(BaseModel):
    """Illustrative adapter assumptions. Not real process parameters."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    assumptions_note: str = Field(min_length=1)
    epoch: datetime
    reference_batch_liters: float = Field(gt=0, allow_inf_nan=False)
    evidence_validity_days: int = Field(ge=1, le=HORIZON_DAYS)
    slot_length_days: int = Field(ge=1, le=HORIZON_DAYS)
    production_days: float = Field(gt=0, le=HORIZON_DAYS, allow_inf_nan=False)
    human_owner: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")

    @field_validator("epoch")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        return as_utc(value)


def load_config(path: Path = DEFAULT_CONFIG) -> AttestationConfig:
    return AttestationConfig.model_validate_json(Path(path).read_text(encoding="utf-8"))


def _at(cfg: AttestationConfig, day: float) -> datetime:
    return cfg.epoch + timedelta(days=day)


def node_status(scenario: OutbreakScenario, node_id: str, day: int) -> Status:
    for window in scenario.network_state.offline_schedule:
        if window.node == node_id and window.from_day <= day and (window.to_day is None or day < window.to_day):
            return "UNAVAILABLE"
    if node_id in scenario.network_state.degraded_connectivity:
        return "UNKNOWN"
    return "AVAILABLE"


class AttestedState(BaseModel):
    """A node's last attested status as the control layer holds it (may be stale)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Status
    observed_day: float | None = Field(default=None, description="day of the attestation; None means no evidence")


def attests(node: VirtualPartner, scenario: OutbreakScenario) -> bool:
    """Whether the node can emit machine-readable attested evidence at all."""
    maturity = scenario.data_maturity_overlay.get(node.id, node.data_maturity.state)
    return maturity != "paper_only" and node.data_maturity.machine_readable != "none"


def node_evidence(
    node: VirtualPartner, draw: PartnerParameterDraw, scenario: OutbreakScenario, day: int, cfg: AttestationConfig
) -> Evidence | None:
    return _evidence_observed(node, scenario, day - draw.attestation_latency_days, cfg)


def _evidence_observed(
    node: VirtualPartner, scenario: OutbreakScenario, observed_day: float, cfg: AttestationConfig
) -> Evidence | None:
    if not attests(node, scenario):
        return None
    observed = _at(cfg, observed_day)
    payload = json.dumps({"node": node.id, "scenario": scenario.scenario_id, "observed": observed.isoformat()},
                         sort_keys=True)
    return Evidence(
        digest=sha256(payload.encode("utf-8")).hexdigest(),
        observed_at=observed,
        valid_until=observed + timedelta(days=cfg.evidence_validity_days),
    )


def evidence_attestation(node_id: str, evidence: Evidence | None, keyring) -> Dict | None:
    """The adapter's evidence as a signed attestation, ``{"statement": ..., "signature": ...}``.

    The statement binds the site, the evidence digest and its validity window
    (``services.connector_contract.signatures.evidence_statement``); ``keyring``
    (a ``simulation.twin.signing_keys.SyntheticKeyring``) signs it with the key
    the site had active when the evidence was observed. The planner's
    ``Evidence`` itself is unchanged and the planner does not check signatures;
    the evidence record's verification gate does.
    """
    if evidence is None:
        return None
    if keyring.site_id != node_id:
        raise ValueError("keyring does not belong to this node")
    from services.connector_contract.signatures import evidence_statement

    statement = evidence_statement(node_id, evidence.digest, evidence.observed_at, evidence.valid_until)
    signature = keyring.sign(statement, evidence.observed_at)
    return {"statement": statement, "signature": json.loads(signature.model_dump_json())}


def attested_status(
    node: VirtualPartner,
    draw: PartnerParameterDraw,
    scenario: OutbreakScenario,
    day: int,
    cfg: AttestationConfig,
    attested: AttestedState | None = None,
    horizon_start_day: int = 0,
) -> Tuple[List[Resource], List[Offer]]:
    """What one synthetic node attests on a simulated day.

    Without ``attested``, status follows the scenario schedule and evidence is
    ``attestation_latency_days`` old. With ``attested`` (from a network model),
    the node's last attestation is used as-is, however stale.
    """
    if draw.partner_id != node.id:
        raise ValueError("parameter draw does not belong to this node")
    ds = node.capacity.drug_substance_capacity_per_run
    if ds is None:
        return [], []
    horizon_start = _at(cfg, horizon_start_day)
    horizon_end = _at(cfg, horizon_start_day + HORIZON_DAYS)
    if attested is None:
        status = node_status(scenario, node.id, day)
        evidence = node_evidence(node, draw, scenario, day, cfg)
    else:
        status = attested.status
        evidence = None if attested.observed_day is None else _evidence_observed(
            node, scenario, attested.observed_day, cfg)
    reactor = Resource(
        resource_id=f"{node.id}_reactor",
        facility_id=node.id,
        kind="BIOREACTOR",
        capacity_liters=ds.value * cfg.reference_batch_liters,
        start=horizon_start,
        end=horizon_end,
        status=status,
        evidence=evidence,
    )
    start = _at(cfg, day + math.ceil(draw.changeover_days))
    if start >= horizon_end:
        start = horizon_end - timedelta(hours=1)  # visible as a timing mismatch, not silently dropped
    offer = Offer(
        slot_id=f"{node.id}_slot",
        resource_id=reactor.resource_id,
        platforms=list(node.capacity.platforms_installed),
        start=start,
        end=min(start + timedelta(days=cfg.slot_length_days), horizon_end),
        status=status,
        evidence=evidence,
    )
    return [reactor], [offer]


def scenario_demands(
    scenario: OutbreakScenario, day: int, cfg: AttestationConfig, horizon_end_day: int = HORIZON_DAYS
) -> List[Demand]:
    decision = scenario.platform
    platforms = [decision.forced_platform] if decision.selection_mode == "forced" else decision.candidate_platforms
    return [
        Demand(
            candidate_id=f"program_{p.value.lower()}",
            platform=p,
            volume_liters=cfg.reference_batch_liters,
            earliest_start=_at(cfg, day),
            latest_end=_at(cfg, horizon_end_day),
            production_hours=cfg.production_days * 24,
            cold_chain_required=False,
        )
        for p in platforms
    ]


def readiness_view(
    scenario: OutbreakScenario,
    nodes: Sequence[VirtualPartner],
    draws: Mapping[str, PartnerParameterDraw],
    day: int,
    cfg: AttestationConfig,
    attested: Mapping[str, AttestedState] | None = None,
    horizon_start_day: int = 0,
) -> Plan:
    """Assemble a Plan over [horizon_start_day, horizon_start_day + 100).

    A network model passes a rolling ``horizon_start_day`` so simulated runs can
    extend past day 100 while every Plan keeps the 100-day reference window.
    """
    if horizon_start_day < 0 or not horizon_start_day <= day < horizon_start_day + HORIZON_DAYS:
        raise ValueError(f"day must be within [horizon_start_day, horizon_start_day + {HORIZON_DAYS})")
    resources: List[Resource] = []
    offers: List[Offer] = []
    for node in sorted(nodes, key=lambda n: n.id):
        node_resources, node_offers = attested_status(
            node, draws[node.id], scenario, day, cfg,
            attested=None if attested is None else attested[node.id],
            horizon_start_day=horizon_start_day,
        )
        resources += node_resources
        offers += node_offers
    horizon_end_day = horizon_start_day + HORIZON_DAYS
    return Plan(
        scenario_id=scenario.scenario_id,
        as_of=_at(cfg, day),
        horizon_start=_at(cfg, horizon_start_day),
        horizon_end=_at(cfg, horizon_end_day),
        human_owner=cfg.human_owner,
        reservation_inventory_complete=True,
        demands=scenario_demands(scenario, day, cfg, horizon_end_day),
        resources=resources,
        offers=offers,
    )


def assess(
    scenario: OutbreakScenario,
    nodes: Sequence[VirtualPartner],
    draws: Mapping[str, PartnerParameterDraw],
    day: int,
    cfg: AttestationConfig,
    attested: Mapping[str, AttestedState] | None = None,
    horizon_start_day: int = 0,
) -> Dict:
    """Run the existing planner on the simulated readiness view, labelled as simulated."""
    plan = readiness_view(scenario, nodes, draws, day, cfg, attested, horizon_start_day)
    return {
        "provenance": "simulated",
        "rests_on_synthetic_nodes": True,
        "scenario_id": scenario.scenario_id,
        "day": day,
        "plan": plan,
        "result": solve_plan(plan),
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Generate a scenario and a synthetic federation, then print the readiness view."""
    import argparse

    from open_readiness_schemas.partners import FederationSpec
    from open_readiness_schemas.simulation import RandomStreams
    from simulation.scenarios.generator import generate_scenario, load_axes
    from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters

    parser = argparse.ArgumentParser(description="Simulated readiness view over a synthetic federation")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--replicate", type=int, default=0)
    parser.add_argument("--day", type=int, default=0)
    parser.add_argument("--population", nargs="+", metavar="ARCHETYPE=COUNT",
                        default=["regional_mrna_dcvm=2", "established_dcvm_highvolume=1", "paper_records_site=1",
                                 "thin_data_site=1", "physics_informed_site=1", "reluctant_sharer=1"])
    args = parser.parse_args(argv)

    population = {k: int(v) for k, _, v in (item.partition("=") for item in args.population)}
    streams = RandomStreams(args.seed, args.replicate)
    nodes = compose_federation(FederationSpec(population=population), load_archetypes(), streams)
    draws = {n.id: sample_parameters(n, streams) for n in nodes}
    scenario, _truth = generate_scenario(load_axes(), args.seed, args.replicate, [n.id for n in nodes])
    out = assess(scenario, nodes, draws, args.day, load_config())
    result = out["result"]

    print(f"SIMULATED readiness view, synthetic nodes only. Scenario {scenario.scenario_id}, day {args.day}.")
    print(f"  {scenario.label}")
    for candidate, slot in result["allocations"].items():
        print(f"  ALLOCATED {candidate} -> {slot}")
    for item in result["unresolved"]:
        print(f"  {item['state']:<9} {item['candidate_id']}")
    for node in sorted(nodes, key=lambda n: n.id):
        reasons = sorted({r["code"] for a in result["assessments"] if a["slot_id"] == f"{node.id}_slot"
                          for r in a["reasons"]})
        print(f"  {node.id} {node.archetype:<28} {', '.join(reasons) or '-'}")
    print("No human authorization, no independent evidence verification, not real capacity.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
