"""Reference partner-side connector: one synthetic site behind the partner connector contract.

    python simulation/partner_connector/server.py --seed 7                 # stdio; first attesting site
    python simulation/partner_connector/server.py --seed 7 --site VP-05
    python simulation/partner_connector/server.py --seed 7 --export-key-registry artifacts/keys.json
    python services/connector_contract/conformance.py --key-registry artifacts/keys.json -- \
        python simulation/partner_connector/server.py --seed 7

This is what one partner would run on its own side, answered here by one
synthetic virtual partner. It composes the same synthetic federation and
scenario as the simulation-mode MCP server (``simulation/mcp_server``) for the
same seed, and answers only for its own site, through the same
attested-status adapter (``simulation/twin/attestation.py``). A real adapter
would implement the same four tools against a partner's own systems, outside
this public repository; then simulation and production differ only in which
server answers.

Every response is labelled ``provenance: simulated`` and
``rests_on_synthetic_nodes: true``. The site never returns its sampled
parameters, raw records, process parameters or personal data, and
``request_records`` always refuses.

Attested status is signed with the site's SYNTHETIC key (``simulation/twin/signing_keys.py``,
derived from the seed; never a real key): each evidence reference carries the
adapter's signed attestation, and the whole response carries a signature made
with the key active at ``as_of``. ``--export-key-registry`` writes the control
layer's registry of every synthetic site's public keys and exits.
"""

from __future__ import annotations

import argparse
from datetime import timedelta
import json
from pathlib import Path
import sys
from typing import Any, Dict, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from mcp.server.fastmcp import FastMCP  # noqa: E402

from services.connector_contract.models import (  # noqa: E402
    CONTRACT_TOOLS,
    CONTRACT_VERSION,
    NEVER_SHARED_CATEGORIES,
    AttestedResource,
    AttestedSlot,
    AttestedStatus,
    AttestedStatusBody,
    CapacityLine,
    CapacityPresence,
    CapacityQuantity,
    ConnectorDescriptor,
    EvidenceRef,
    Refusal,
    TimeWindow,
    parse_utc,
)
from simulation.mcp_server.server import SimulationSession  # noqa: E402
from simulation.twin.attestation import (  # noqa: E402
    HORIZON_DAYS,
    attested_status,
    attests,
    evidence_attestation,
    node_status,
)
from simulation.twin.signing_keys import SyntheticKeyring, synthetic_registry  # noqa: E402

LABEL = {"contract_version": CONTRACT_VERSION, "provenance": "simulated", "rests_on_synthetic_nodes": True}


def _dump(model) -> Dict[str, Any]:
    return json.loads(model.model_dump_json())




class PartnerSite:
    """One synthetic site, taken from the simulated world for ``seed`` and ``replicate``."""

    def __init__(self, seed: int, site_id: Optional[str] = None, replicate: int = 0,
                 keyring: Optional[SyntheticKeyring] = None):
        self.world = SimulationSession(seed, replicate=replicate)
        if site_id is None:
            attesting = [n for n in self.world.nodes
                         if n.capacity.drug_substance_capacity_per_run is not None and attests(n, self.world.scenario)]
            if not attesting:
                raise ValueError("no synthetic site with drug-substance capacity attests evidence; pass --site")
            site_id = sorted(n.id for n in attesting)[0]
        self.node = self.world.node(site_id)
        self._draw = self.world._draws[self.node.id]  # hidden: never returned
        cfg = self.world.att
        self.window = TimeWindow(start=cfg.epoch, end=cfg.epoch + timedelta(days=HORIZON_DAYS))
        self.keyring = keyring or SyntheticKeyring(seed, self.node.id)  # synthetic, derived from the seed

    def evidence(self, e) -> Optional[EvidenceRef]:
        signed = evidence_attestation(self.site_id, e, self.keyring)
        if signed is None:
            return None
        return EvidenceRef(digest=e.digest, observed_at=e.observed_at, valid_until=e.valid_until,
                           signature=signed["signature"])

    @property
    def site_id(self) -> str:
        return self.node.id

    def refusal(self, tool: str, code: str, reason: str) -> Dict[str, Any]:
        return _dump(Refusal(kind="refusal", site_id=self.site_id, tool=tool, code=code, reason=reason, **LABEL))

    def describe(self) -> Dict[str, Any]:
        return _dump(ConnectorDescriptor(
            kind="connector_descriptor", site_id=self.site_id, tools=list(CONTRACT_TOOLS),
            attestation_window=self.window, max_evidence_validity_days=self.world.att.evidence_validity_days,
            capacity_unit="illustrative_batch", never_shared=list(NEVER_SHARED_CATEGORIES), **LABEL))

    def attested_status(self, as_of: str) -> Dict[str, Any]:
        tool = "get_attested_status"
        try:
            when = parse_utc(as_of)
        except (TypeError, ValueError) as exc:
            return self.refusal(tool, "invalid_request", f"as_of must be an ISO-8601 timestamp with an offset ({exc})")
        if not self.window.start <= when < self.window.end:
            return self.refusal(tool, "out_of_window", "as_of is outside the attestation window in describe_connector")
        day = int((when - self.window.start) // timedelta(days=1))
        world = self.world
        resources, offers = attested_status(self.node, self._draw, world.scenario, day, world.att)
        body = _dump(AttestedStatusBody(
            kind="attested_status", site_id=self.site_id, as_of=when,
            site_status=node_status(world.scenario, self.site_id, day),
            resources=[AttestedResource(resource_id=r.resource_id, kind=r.kind, status=r.status,
                                        evidence=self.evidence(r.evidence)) for r in resources],
            slots=[AttestedSlot(slot_id=o.slot_id, resource_id=o.resource_id, platforms=o.platforms, start=o.start,
                                end=o.end, status=o.status, evidence=self.evidence(o.evidence)) for o in offers],
            **LABEL))
        signed = dict(body, signature=_dump(self.keyring.sign(body, when)))
        AttestedStatus.model_validate(signed)  # the reference connector never emits a non-conforming payload
        return signed

    def capacity_presence(self) -> Dict[str, Any]:
        cap = self.node.capacity

        def line(q) -> CapacityLine:
            if q is None:
                return CapacityLine(present=False)
            return CapacityLine(present=True, quantity=CapacityQuantity(value=q.value, unit=q.unit))

        return _dump(CapacityPresence(
            kind="capacity_presence", site_id=self.site_id,
            platforms_installed=list(cap.platforms_installed),
            drug_substance_per_run=line(cap.drug_substance_capacity_per_run),
            fill_finish_per_day=line(cap.fill_finish_capacity_per_day), **LABEL))

    def request_records(self, category: str) -> Dict[str, Any]:
        tool = "request_records"
        if category in NEVER_SHARED_CATEGORIES:
            return self.refusal(tool, "never_shared",
                                f"{category} never leave the site; ask for attested status instead")
        return self.refusal(tool, "unsupported_request", "this connector shares no records of any category")


def build_server(site: PartnerSite) -> FastMCP:
    mcp = FastMCP("openreadiness-partner-connector", instructions=(
        f"Partner connector contract {CONTRACT_VERSION} for one synthetic site ({site.site_id}). Every answer is "
        "simulated and rests on a synthetic node. The connector only answers; it never commits or verifies."))

    @mcp.tool()
    def describe_connector() -> Dict[str, Any]:
        """The contract version, site id, attestation window, evidence validity limit, units and never-shared list."""
        return site.describe()

    @mcp.tool()
    def get_attested_status(as_of: str) -> Dict[str, Any]:
        """The site's attested status of its own resources and slots at as_of (ISO-8601 with offset), with evidence
        digests and timestamps. Refuses out-of-window or malformed requests."""
        return site.attested_status(as_of)

    @mcp.tool()
    def get_capacity_presence() -> Dict[str, Any]:
        """Which capacity the site has (drug substance, fill-finish, platforms), in illustrative units."""
        return site.capacity_presence()

    @mcp.tool()
    def request_records(category: str) -> Dict[str, Any]:
        """Always refuses: raw batch records, process parameters and personal data never leave the site."""
        return site.request_records(category)

    return mcp


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reference partner-side connector for one synthetic site")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--replicate", type=int, default=0)
    parser.add_argument("--site", help="synthetic node id (VP-NN); default: first attesting drug-substance site")
    parser.add_argument("--export-key-registry", type=Path, metavar="PATH",
                        help="write the synthetic sites' public-key registry (control layer) and exit")
    args = parser.parse_args(argv)
    if args.export_key_registry:
        world = SimulationSession(args.seed, replicate=args.replicate)
        args.export_key_registry.parent.mkdir(parents=True, exist_ok=True)
        args.export_key_registry.write_text(synthetic_registry(args.seed, [n.id for n in world.nodes]).to_json(),
                                            encoding="utf-8", newline="\n")
        print(f"wrote {args.export_key_registry} (synthetic public keys only)")
        return 0
    build_server(PartnerSite(args.seed, args.site, args.replicate)).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
