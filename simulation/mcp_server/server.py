"""Simulation-mode MCP server: the tool layer the agent groups call (implementation plan step 3).

    python simulation/mcp_server/server.py --seed 7                # stdio transport
    claude mcp add openreadiness-sim -- python simulation/mcp_server/server.py --seed 7

In simulation mode this server stands in for what a real manufacturer's
systems would expose; a production adapter would implement the same tool
contracts against attested status from willing partners, behind a federation
gate, outside this public repository.

What the tools expose is only what the control layer could see:

- the public scenario (never ``ScenarioTruth``);
- the synthetic node list (archetype, region, platforms, data maturity), never
  a node's sampled parameters;
- each node's attested status and evidence age on a simulated day, and the
  strict planner's assessment of that attested view;
- the critical path and single points of failure of the reference activity
  graph under a resource state the caller describes;
- ``propose_action``: an agent group may append a PROPOSED action to the
  evidence record. No tool approves, accepts, executes or verifies anything;
  those transitions belong to accountable humans.

Every response carries ``provenance: simulated`` and
``rests_on_synthetic_nodes: true``. Nothing here moves a readiness metric.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Literal, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from mcp.server.fastmcp import FastMCP  # noqa: E402

from open_readiness_schemas.models import ActionRecord  # noqa: E402
from open_readiness_schemas.partners import FederationSpec  # noqa: E402
from open_readiness_schemas.simulation import RandomStreams  # noqa: E402
from services.constraint_solver.critical_path import (  # noqa: E402
    DEFAULT_WINDOW_DAYS,
    ResourceState,
    solve,
    spof_sweep,
)
from services.evidence_record.ledger import EvidenceLedger  # noqa: E402
from simulation.scenarios.generator import generate_scenario, load_axes  # noqa: E402
from simulation.twin.attestation import assess, attested_status, load_config  # noqa: E402
from simulation.twin.des import load_graph, load_twin_config  # noqa: E402
from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters  # noqa: E402

AgentGroup = Literal[
    "threat_intelligence", "vaccine_platform_readiness", "cmc_quality", "manufacturing_supply",
    "clinical_readiness", "regulatory_ethics", "financing_access", "mission_planning", "evidence_assurance",
]
AGENT_GROUPS = AgentGroup.__args__  # type: ignore[attr-defined]
DEFAULT_POPULATION = {"regional_mrna_dcvm": 2, "established_dcvm_highvolume": 1, "physics_informed_site": 1,
                      "paper_records_site": 1, "cmo_fillfinish": 1}
LABEL = {"provenance": "simulated", "rests_on_synthetic_nodes": True}


def _json(model) -> Any:
    return json.loads(model.model_dump_json())


class SimulationSession:
    """One simulated world: a synthetic federation, a public scenario and an evidence record."""

    def __init__(self, seed: int, population: Optional[Dict[str, int]] = None, replicate: int = 0,
                 ledger: Optional[EvidenceLedger] = None):
        self.seed, self.replicate = seed, replicate
        streams = RandomStreams(seed, replicate)
        spec = FederationSpec(population=population or DEFAULT_POPULATION)
        self.nodes = compose_federation(spec, load_archetypes(), streams)
        self._draws = {n.id: sample_parameters(n, streams) for n in self.nodes}  # hidden: never returned
        self.scenario, self._truth = generate_scenario(load_axes(), seed, replicate, [n.id for n in self.nodes])
        self.att = load_config()
        twin = load_twin_config()
        graph = load_graph(twin.graph)
        self.graph = graph.model_copy(update={"activities": [a.model_copy(update={"duration": None})
                                                             for a in graph.activities]})  # expected durations
        self.ledger = ledger or EvidenceLedger()
        self._proposals = 0

    def node(self, node_id: str):
        for n in self.nodes:
            if n.id == node_id:
                return n
        raise ValueError(f"unknown node {node_id!r}; call list_nodes")

    @staticmethod
    def check_day(day: int) -> None:
        if not 0 <= day < 100:
            raise ValueError("day must be within the 100-day reference window (0-99)")


def build_server(session: SimulationSession) -> FastMCP:
    mcp = FastMCP("openreadiness-sim", instructions=(
        "Simulation-mode tools over a synthetic federation. Every result is simulated and rests on synthetic "
        "nodes. You may read and propose; you can never approve, commit or verify. Humans decide."))

    @mcp.tool()
    def scenario_brief() -> Dict[str, Any]:
        """The public outbreak scenario: pathogen archetype, platform decision, network state, shocks, timing."""
        return dict(LABEL, scenario=_json(session.scenario))

    @mcp.tool()
    def list_nodes() -> Dict[str, Any]:
        """Synthetic nodes: id, label, archetype, region, platforms, data maturity. No sampled parameters."""
        return dict(LABEL, nodes=[{
            "id": n.id, "label": n.label, "archetype": n.archetype, "region": n.region,
            "platforms_installed": [p.value for p in n.capacity.platforms_installed],
            "has_drug_substance_capacity": n.capacity.drug_substance_capacity_per_run is not None,
            "has_fill_finish_capacity": n.capacity.fill_finish_capacity_per_day is not None,
            "data_maturity": n.data_maturity.state, "machine_readable": n.data_maturity.machine_readable,
        } for n in session.nodes])

    @mcp.tool()
    def get_attested_status(node_id: str, day: int = 0) -> Dict[str, Any]:
        """What one node attests on a simulated day: resources and offers with evidence and its timestamps."""
        session.check_day(day)
        node = session.node(node_id)
        resources, offers = attested_status(node, session._draws[node.id], session.scenario, day, session.att)
        return dict(LABEL, node_id=node_id, day=day, resources=[_json(r) for r in resources],
                    offers=[_json(o) for o in offers])

    @mcp.tool()
    def assess_readiness(day: int = 0) -> Dict[str, Any]:
        """Run the strict planner on the attested readiness view for a day: allocations and unresolved needs."""
        session.check_day(day)
        out = assess(session.scenario, session.nodes, session._draws, day, session.att)
        result = out["result"]
        return dict(LABEL, scenario_id=out["scenario_id"], day=day,
                    allocations=result["allocations"], unresolved=result["unresolved"],
                    feasible=result.get("feasible"))

    @mcp.tool()
    def critical_path(unavailable_resources: Optional[List[str]] = None,
                      resource_multipliers: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
        """Earliest milestone days and critical chains of the reference graph (expected durations) under a resource state."""
        state = ResourceState(unavailable=sorted(unavailable_resources or []),
                              multipliers=dict(resource_multipliers or {}))
        result = solve(session.graph, state)
        return dict(LABEL, graph_id=session.graph.graph_id, resources=session.graph.resources(),
                    milestones={k: _json(v) for k, v in result.milestones.items()},
                    blocked={a: r.blocked_by for a, r in result.activities.items() if not r.feasible})

    @mcp.tool()
    def single_points_of_failure(milestone: str = "days_to_first_gmp_lot",
                                 unavailable_resources: Optional[List[str]] = None,
                                 window_days: float = DEFAULT_WINDOW_DAYS) -> Dict[str, Any]:
        """Resources whose loss makes a milestone infeasible or pushes it beyond the window."""
        state = ResourceState(unavailable=sorted(unavailable_resources or []))
        found = spof_sweep(session.graph, state, milestone=milestone, window_days=window_days)
        return dict(LABEL, milestone=milestone, window_days=window_days, spofs=[_json(s) for s in found])

    @mcp.tool()
    def propose_action(agent_group: AgentGroup, title: str, rationale: str, executing_partner_id: str = "control",
                       evidence_refs: Optional[List[str]] = None) -> Dict[str, Any]:
        """Append a PROPOSED action to the evidence record. It waits for an accountable human; nothing is approved."""
        if not title.strip() or len(title) > 160:
            raise ValueError("title must be 1-160 characters")
        if executing_partner_id != "control":
            session.node(executing_partner_id)
        session._proposals += 1
        action = ActionRecord(
            action_id=f"{session.scenario.scenario_id}:P-{session._proposals:04d}", domain=agent_group.upper(),
            title=title, description=json.dumps({"rationale": rationale[:2000], "evidence_refs": evidence_refs or [],
                                                 "proposed_by": agent_group}, sort_keys=True),
            assigned_human_owner="synthetic_accountable_owner", executing_partner_id=executing_partner_id)
        session.ledger.record_proposal(action, "simulated", session.scenario.scenario_id)
        return dict(LABEL, action_id=action.action_id, state="PROPOSED",
                    note="Proposal recorded. Only an accountable human can approve it.")

    @mcp.tool()
    def evidence_record_summary() -> Dict[str, Any]:
        """Counts by kind and provenance, chain integrity, pending proposals, and the live readiness metric."""
        rows = session.ledger.rows()
        counts: Dict[str, int] = {}
        for r in rows:
            counts[f"{r.kind}:{r.provenance}"] = counts.get(f"{r.kind}:{r.provenance}", 0) + 1
        try:
            session.ledger.verify_chain()
            intact = True
        except ValueError:
            intact = False
        metric = session.ledger.readiness_metric()
        return dict(LABEL, rows=len(rows), counts=dict(sorted(counts.items())), chain_intact=intact,
                    proposals_pending=sum(1 for r in rows if r.kind == "proposal"),
                    readiness_metric={"verified_actions": metric.verified_actions,
                                      "note": "only operational, independently verified actions count; simulated never"})

    return mcp


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Simulation-mode MCP server over a synthetic federation")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--replicate", type=int, default=0)
    parser.add_argument("--ledger", type=Path, help="evidence record (SQLite) for proposals; default in-memory")
    args = parser.parse_args(argv)
    ledger = EvidenceLedger(args.ledger) if args.ledger else None
    build_server(SimulationSession(args.seed, replicate=args.replicate, ledger=ledger)).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
