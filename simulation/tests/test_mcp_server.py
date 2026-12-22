"""Simulation-mode MCP server: tool contracts over a real client session, truth guard, propose-only."""

import json
from pathlib import Path
import re
import sys

import anyio
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from mcp.shared.memory import create_connected_server_and_client_session as connect  # noqa: E402

from simulation.mcp_server.server import AGENT_GROUPS, SimulationSession, build_server  # noqa: E402

EXPECTED_TOOLS = {"scenario_brief", "list_nodes", "get_attested_status", "assess_readiness", "critical_path",
                  "single_points_of_failure", "propose_action", "evidence_record_summary"}


def call(session, calls):
    """Run tool calls through an in-memory MCP client; return (tool list, [(is_error, payload or text)])."""
    async def go():
        async with connect(build_server(session)) as client:
            tools = (await client.list_tools()).tools
            out = []
            for name, args in calls:
                r = await client.call_tool(name, args)
                out.append((r.isError, r.content[0].text if r.isError else r.structuredContent["result"]))
            return tools, out
    return anyio.run(go)


@pytest.fixture(scope="module")
def session():
    return SimulationSession(7)


@pytest.fixture(scope="module")
def everything(session):
    node = session.nodes[0].id
    return call(session, [("scenario_brief", {}), ("list_nodes", {}), ("get_attested_status", {"node_id": node}),
                          ("assess_readiness", {"day": 0}), ("critical_path", {}), ("single_points_of_failure", {}),
                          ("evidence_record_summary", {})])


def test_tool_contract(everything):
    tools, results = everything
    assert {t.name for t in tools} == EXPECTED_TOOLS
    assert all(t.description for t in tools)
    assert not any(word in t.name for t in tools for word in ("approve", "accept", "commit", "verify", "execute"))
    for is_error, payload in results:
        assert not is_error
        assert payload["provenance"] == "simulated" and payload["rests_on_synthetic_nodes"] is True


def test_no_tool_reveals_hidden_parameters_or_truth(session, everything):
    _, results = everything
    text = json.dumps([p for _, p in results])
    for field in ("willingness_to_federate", "trust_in_host", "tech_transfer_speed", "process_yield",
                  "attestation_latency_days", "completeness_fraction", "deviation_rate", "surge_multiplier"):
        assert field not in text
    assert "platform_fit" not in text  # neither the sampled fits nor the hidden ScenarioTruth
    for draw in session._draws.values():
        assert repr(draw.tech_transfer_speed) not in text


def test_propose_action_records_a_proposal_and_nothing_more():
    session = SimulationSession(7)
    _, results = call(session, [
        ("propose_action", {"agent_group": "mission_planning", "title": "Pre-position a second mRNA site",
                            "rationale": "single point of failure on the first site", "evidence_refs": ["spof:mrna_site_a"]}),
        ("evidence_record_summary", {}),
    ])
    (err, proposed), (_, summary) = results
    assert not err and proposed["state"] == "PROPOSED"
    rows = session.ledger.rows("proposal")
    assert len(rows) == 1 and rows[0].provenance == "simulated" and rows[0].scenario_id == session.scenario.scenario_id
    assert rows[0].body["state"] == "PROPOSED" and json.loads(rows[0].body["description"])["proposed_by"] == "mission_planning"
    assert summary["readiness_metric"]["verified_actions"] == 0 and summary["chain_intact"] is True


def test_bad_inputs_come_back_as_tool_errors():
    session = SimulationSession(7)
    _, results = call(session, [
        ("get_attested_status", {"node_id": "VP-99"}),
        ("assess_readiness", {"day": 150}),
        ("propose_action", {"agent_group": "marketing", "title": "x", "rationale": "y"}),
        ("propose_action", {"agent_group": "cmc_quality", "title": "x", "rationale": "y", "executing_partner_id": "VP-99"}),
    ])
    assert all(is_error for is_error, _ in results)
    assert "unknown node" in results[0][1] and "100-day" in results[1][1]
    assert session.ledger.rows() == []


def test_critical_path_and_spofs_respond_to_the_resource_state(session):
    _, results = call(session, [
        ("critical_path", {}),
        ("critical_path", {"unavailable_resources": ["mrna_site_a", "mrna_site_b"]}),
        ("single_points_of_failure", {}),
    ])
    base, blocked, spofs = (p for _, p in results)
    assert base["milestones"]["days_to_first_gmp_lot"]["feasible"] is True
    assert blocked["milestones"]["days_to_first_gmp_lot"]["feasible"] is False and blocked["blocked"]
    assert "qc_assays" in {s["resource"] for s in spofs["spofs"]}


def test_nine_agent_groups_are_closed():
    assert len(AGENT_GROUPS) == 9 and "evidence_assurance" in AGENT_GROUPS


def _documented_mcp_tools(doc_path: Path) -> set[str]:
    text = doc_path.read_text(encoding="utf-8")
    start = text.index("\n## Tools\n")
    end = text.find("\n## ", start + 1)
    section = text[start:end if end != -1 else None]
    names: set[str] = set()
    in_table = False
    for line in section.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            if in_table:
                break
            continue
        in_table = True
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if not cells:
            continue
        first = cells[0]
        if first == "Tool" or set(first) <= {"-", ":"}:
            continue
        match = re.fullmatch(r"`([^`]+)`", first)
        if match:
            names.add(match.group(1))
    return names


def test_mcp_documentation_lists_exactly_the_servers_tools(everything):
    tools, _ = everything
    server_tools = {t.name for t in tools}
    doc_tools = _documented_mcp_tools(ROOT / "docs/mcp-simulation.md")
    missing_from_doc = sorted(server_tools - doc_tools)
    absent_from_server = sorted(doc_tools - server_tools)
    assert not missing_from_doc and not absent_from_server, (
        f"docs/mcp-simulation.md Tools table out of sync with server: "
        f"missing from docs={missing_from_doc}, documented but absent from server={absent_from_server}"
    )
