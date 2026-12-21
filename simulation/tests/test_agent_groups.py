"""The nine agent groups: manifests enforced, propose-only, deterministic, re-qualified against a test set."""

import json
from pathlib import Path
import sys

import anyio
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from mcp.shared.memory import create_connected_server_and_client_session as connect  # noqa: E402

from simulation.agents import groups as groups_module  # noqa: E402
from simulation.agents.groups import ORDER, ToolClient, ToolNotPermitted, load_catalog  # noqa: E402
from simulation.agents.run_groups import check, reports_json, run_in_process, run_over_stdio  # noqa: E402
from simulation.mcp_server.server import SimulationSession, build_server  # noqa: E402

CATALOG = load_catalog()


@pytest.fixture(scope="module")
def seed7():
    return anyio.run(run_in_process, 7)


def test_catalog_holds_the_nine_groups_with_closed_tool_lists():
    async def tool_names():
        async with connect(build_server(SimulationSession(7))) as client:
            return {t.name for t in (await client.list_tools()).tools}
    server_tools = anyio.run(tool_names)
    specs = CATALOG.by_group()
    assert set(specs) == set(ORDER) and len(specs) == 9
    for spec in specs.values():
        m = spec.manifest
        assert m.model_temperature == 0.0 and m.accountable_human_owner.startswith("synthetic_")
        assert set(m.allowed_tools) <= server_tools
    assert "propose_action" not in specs["evidence_assurance"].manifest.allowed_tools
    assert specs["clinical_readiness"].manifest.allowed_tools == ["scenario_brief"]


def test_groups_stay_inside_their_manifests_and_only_propose(seed7):
    reports, session = seed7
    specs = CATALOG.by_group()
    assert [r.group for r in reports] == list(ORDER)
    for r in reports:
        assert set(r.tools_called) <= set(specs[r.group].manifest.allowed_tools)
        assert r.provenance == "simulated" and r.findings
    proposals = [p for r in reports for p in r.proposals]
    rows = {row.subject: row for row in session.ledger.rows("proposal")}
    assert proposals and set(proposals) == set(rows)
    assert all(rows[p].body["state"] == "PROPOSED" and rows[p].provenance == "simulated" for p in proposals)
    assert session.ledger.rows("transition") == []  # nothing moved past PROPOSED
    assert session.ledger.readiness_metric().verified_actions == 0
    audit = reports[-1].findings[0].summary
    assert f"{len(proposals)} proposals pending" in audit  # evidence assurance ran last and saw them


def test_a_tool_outside_the_manifest_is_refused_before_the_server():
    session = SimulationSession(7)

    async def go():
        async with connect(build_server(session)) as client:
            tools = ToolClient(client, CATALOG.by_group()["clinical_readiness"].manifest)
            with pytest.raises(ToolNotPermitted):
                await tools.propose("Book a trial site", "not this group's job", [])
            return tools.calls
    assert anyio.run(go) == []
    assert session.ledger.rows() == []


def test_groups_requalify_against_the_test_set():
    assert check() == []


def test_a_changed_group_fails_requalification(monkeypatch):
    original = groups_module.WORKERS["regulatory_ethics"]

    async def drifted(t, cat):
        findings, proposals = await original(t, cat)
        return findings[:0], proposals

    monkeypatch.setitem(groups_module.WORKERS, "regulatory_ethics", drifted)
    problems = check(seeds=(7,))
    assert problems == ["seed 7: regulatory_ethics changed"]


def test_stdio_transport_gives_the_same_reports(seed7):
    reports, _ = seed7
    assert reports_json(anyio.run(run_over_stdio, 7)) == reports_json(reports)


def test_mission_planning_reads_the_scenario_state():
    reports, _ = anyio.run(run_in_process, 23)
    answer = next(r for r in reports if r.group == "mission_planning").findings[0].summary
    assert "excipient_single_source" in answer and "sequence on day" in answer
    expected = json.loads((ROOT / "simulation/fixtures/agents/expected/seed-23.json").read_text(encoding="utf-8"))
    assert expected["synthetic_only"] is True and len(expected["reports"]) == 9
