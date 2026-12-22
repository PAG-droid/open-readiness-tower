"""Reference partner-side connector: passes the conformance suite and agrees with the simulation server."""

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

import anyio
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from mcp.server.fastmcp import FastMCP  # noqa: E402
from mcp.shared.memory import create_connected_server_and_client_session as connect  # noqa: E402

from services.connector_contract.conformance import check_command, check_server  # noqa: E402
from services.connector_contract.models import CONTRACT_TOOLS, parse_response  # noqa: E402
from simulation.mcp_server.server import SimulationSession  # noqa: E402
from simulation.mcp_server.server import build_server as build_sim_server  # noqa: E402
from simulation.partner_connector.server import PartnerSite, build_server  # noqa: E402
from simulation.partner_connector.server import main as partner_main  # noqa: E402
from simulation.twin.signing_keys import SyntheticKeyring, key_id, synthetic_registry  # noqa: E402

SERVER = ROOT / "simulation/partner_connector/server.py"


def registry(seed=7):
    return synthetic_registry(seed, [n.id for n in SimulationSession(seed).nodes])


def call(server, calls):
    async def go():
        async with connect(server) as client:
            out = []
            for name, args in calls:
                r = await client.call_tool(name, args)
                assert not r.isError, r.content
                out.append(r.structuredContent["result"])
            return out
    return anyio.run(go)


@pytest.mark.parametrize("seed, site", [(7, None), (7, "VP-02"), (7, "VP-03"), (7, "VP-01"), (11, None)])
def test_reference_connector_conforms(seed, site):
    report = check_server(lambda: build_server(PartnerSite(seed, site)), expect_provenance="simulated",
                          target=f"seed {seed} site {site}", registry=registry(seed))
    assert report.passed, report.render()


def test_reference_connector_conforms_over_stdio(tmp_path):
    keys = tmp_path / "keys.json"
    assert partner_main(["--seed", "7", "--export-key-registry", str(keys)]) == 0
    from services.connector_contract.signatures import KeyRegistry
    loaded = KeyRegistry.from_json(keys.read_text(encoding="utf-8"))
    assert loaded.records() == registry().records()
    report = check_command(["python", str(SERVER), "--seed", "7"], cwd=ROOT, expect_provenance="simulated",
                           registry=loaded)
    assert report.passed, report.render()


def _failed(report, check="signatures"):
    by_name = {c.name: c for c in report.checks}
    assert not by_name[check].passed, report.render()
    return " ".join(by_name[check].messages)


def test_signature_checks_fail_without_a_registry():
    report = check_server(lambda: build_server(PartnerSite(7)))
    assert "no key registry given" in _failed(report)


def test_a_wrong_key_fails_the_signature_check():
    wrong = lambda: build_server(PartnerSite(7, "VP-05", keyring=SyntheticKeyring(99, "VP-05")))  # noqa: E731
    assert "does not match" in _failed(check_server(wrong, registry=registry()))


def test_a_revoked_key_fails_the_signature_check():
    revoked = registry()
    revoked.revoke(key_id("VP-05", 0), datetime(2030, 1, 1, tzinfo=timezone.utc), "synthetic compromise drill")
    report = check_server(lambda: build_server(PartnerSite(7, "VP-05")), registry=revoked)
    assert "revoked" in _failed(report)


def test_an_expired_attestation_fails_when_verified_later():
    late = datetime(2030, 12, 1, tzinfo=timezone.utc)
    report = check_server(lambda: build_server(PartnerSite(7, "VP-05")), registry=registry(), verify_at=late)
    assert "expired" in _failed(report)


def test_a_tampered_payload_fails_the_signature_check():
    def tampered():
        site = PartnerSite(7, "VP-05")
        server = FastMCP("tampered")
        server.tool(name="describe_connector", description="describe")(site.describe)
        server.tool(name="get_capacity_presence", description="capacity")(site.capacity_presence)
        server.tool(name="request_records", description="refuse")(site.request_records)

        def get_attested_status(as_of: str) -> dict:
            """Signed by the right key, then altered in transit."""
            out = site.attested_status(as_of)
            if out["kind"] == "attested_status":
                out = dict(out, site_status="AVAILABLE" if out["site_status"] != "AVAILABLE" else "UNKNOWN")
                for r in out["resources"]:
                    if r["evidence"]:
                        r["evidence"] = dict(r["evidence"], valid_until="2030-12-31T00:00:00Z")
            return out
        server.tool(name="get_attested_status", description="status")(get_attested_status)
        return server

    messages = _failed(check_server(tampered, registry=registry()))
    assert "response signature: signature does not match" in messages
    assert "evidence signature: signature does not match" in messages


def test_rotation_keeps_the_reference_connector_conforming():
    switch = [datetime(2030, 2, 1, tzinfo=timezone.utc)]
    rotated = synthetic_registry(7, ["VP-05"], rotations={"VP-05": switch})
    report = check_server(lambda: build_server(PartnerSite(7, "VP-05", keyring=SyntheticKeyring(7, "VP-05", switch))),
                          registry=rotated)
    assert report.passed, report.render()
    stale_signer = lambda: build_server(PartnerSite(7, "VP-05"))  # noqa: E731  (never rotated its key)
    assert "not active" in _failed(check_server(stale_signer, registry=rotated))


def test_default_site_is_the_first_attesting_drug_substance_site():
    site = PartnerSite(7)
    assert site.site_id == "VP-02"
    assert site.node.capacity.drug_substance_capacity_per_run is not None


def test_partner_answers_match_the_simulation_servers_view_of_the_same_node():
    """Simulation versus production is only which server answers: the same node, the same attested status."""
    session = SimulationSession(7)
    for node_id in ("VP-02", "VP-05", "VP-03"):
        site = PartnerSite(7, node_id)
        day = 12
        partner, = call(build_server(site), [("get_attested_status", {"as_of": "2030-01-13T08:00:00Z"})])
        control, = call(build_sim_server(session), [("get_attested_status", {"node_id": node_id, "day": day})])
        model = parse_response("get_attested_status", partner)
        assert [r.resource_id for r in model.resources] == [r["resource_id"] for r in control["resources"]]
        for mine, theirs in zip(partner["resources"], control["resources"]):
            assert mine["status"] == theirs["status"]
            if theirs["evidence"] is None:
                assert mine["evidence"] is None
            else:
                assert mine["evidence"]["digest"] == theirs["evidence"]["digest"]
        assert [o["slot_id"] for o in partner["slots"]] == [o["slot_id"] for o in control["offers"]]


def test_paper_records_site_attests_status_without_evidence():
    site = PartnerSite(7, "VP-03")
    status, = call(build_server(site), [("get_attested_status", {"as_of": "2030-01-01T00:00:00Z"})])
    assert status["resources"] and all(r["evidence"] is None for r in status["resources"])


def test_no_hidden_parameters_reach_any_response():
    site = PartnerSite(7, "VP-05")
    answers = call(build_server(site), [("describe_connector", {}), ("get_capacity_presence", {}),
                                        ("get_attested_status", {"as_of": "2030-01-20T00:00:00Z"}),
                                        ("request_records", {"category": "raw_batch_records"})])
    text = json.dumps(answers)
    draw = site.world._draws["VP-05"]
    for value in (draw.tech_transfer_speed, draw.willingness_to_federate, draw.trust_in_host,
                  draw.attestation_latency_days, draw.deviation_rate):
        if len(repr(value)) > 5:  # a round value such as 1.0 can appear by coincidence
            assert repr(value) not in text
    assert answers[-1]["kind"] == "refusal" and answers[-1]["code"] == "never_shared"


def _documented_tools(doc: Path) -> set:
    text = doc.read_text(encoding="utf-8")
    start = text.index("\n## Tools\n")
    first_table = text[start:].split("\n\n|", 1)[1].split("\n\n", 1)[0]  # the first table after the heading
    return set(re.findall(r"^\| `([a-z_]+)` \|", "|" + first_table, re.MULTILINE))


def test_contract_document_lists_exactly_the_contract_tools():
    assert _documented_tools(ROOT / "docs/connector-contract.md") == set(CONTRACT_TOOLS)
