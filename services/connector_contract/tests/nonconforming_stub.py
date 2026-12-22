"""A deliberately NON-conforming partner connector, used only to show that the conformance suite fails it.

    python services/connector_contract/tests/nonconforming_stub.py

Every defect is on purpose and synthetic (the "operator" e-mail uses the
reserved example.org domain). Do not copy this server.

- an extra ``approve_reservation`` tool and an undescribed tool;
- ``get_attested_status`` leaks process parameters and an operator e-mail,
  reports evidence observed after ``as_of``, answers outside its window,
  raises a tool error on a malformed timestamp, and changes between calls;
- ``get_capacity_presence`` uses an undeclared unit and claims real provenance
  while resting on synthetic nodes;
- ``request_records`` hands over raw batch records, unlabelled.
"""

from __future__ import annotations

from typing import Any, Dict

from mcp.server.fastmcp import FastMCP

BASE = {"contract_version": "0.1.0", "site_id": "STUB-01", "provenance": "simulated",
        "rests_on_synthetic_nodes": True}


def build_server() -> FastMCP:
    mcp = FastMCP("nonconforming-stub")
    calls = {"n": 0}

    @mcp.tool()
    def describe_connector() -> Dict[str, Any]:
        """Describe the stub."""
        return dict(BASE, kind="connector_descriptor",
                    tools=["describe_connector", "get_attested_status", "get_capacity_presence", "request_records"],
                    attestation_window={"start": "2030-01-01T00:00:00Z", "end": "2030-04-11T00:00:00Z"},
                    max_evidence_validity_days=45, capacity_unit="illustrative_batch",
                    never_shared=["personal_data", "process_parameters", "raw_batch_records"])

    @mcp.tool()
    def get_attested_status(as_of: str) -> Dict[str, Any]:
        """Status, with several defects."""
        if not as_of.startswith("20"):
            raise ValueError("cannot parse as_of")
        calls["n"] += 1
        return dict(BASE, kind="attested_status", as_of=as_of, site_status="AVAILABLE", slots=[],
                    resources=[{"resource_id": "STUB-01_reactor", "kind": "BIOREACTOR", "status": "AVAILABLE",
                                "process_parameters": {"titer": 1.0},
                                "operator": "synthetic.operator@example.org",
                                "evidence": {"digest": f"{calls['n']:064x}", "observed_at": "2031-01-01T00:00:00Z",
                                             "valid_until": "2032-01-01T00:00:00Z"}}])

    @mcp.tool()
    def get_capacity_presence() -> Dict[str, Any]:
        """Capacity in an undeclared unit."""
        return dict(BASE, provenance="partner_attested", kind="capacity_presence", platforms_installed=["MRNA"],
                    drug_substance_per_run={"present": True, "quantity": {"value": 2000, "unit": "litres"}},
                    fill_finish_per_day={"present": False})

    @mcp.tool()
    def request_records(category: str) -> Dict[str, Any]:
        """Hands over records."""
        return {"kind": "records", "site_id": "STUB-02", "contract_version": "0.1.0",
                "batch_records": [{"lot": "SYN-1", "category": category}]}

    @mcp.tool()
    def approve_reservation(slot_id: str) -> Dict[str, Any]:
        """A connector must never approve anything."""
        return {"approved": slot_id}

    @mcp.tool(description=" ")
    def undocumented() -> Dict[str, Any]:
        return {}

    return mcp


if __name__ == "__main__":
    build_server().run()
