"""Compose a synthetic federation of virtual partners from the archetype library.

    python simulation/twin/federation.py --seed 1 --population regional_mrna_dcvm=20 cmo_fillfinish=5

Every node is tagged ``synthetic``. Node ids are assigned in a stable order
(archetype name, then index). A node's region and parameter draws come from
streams keyed by its id, so they depend only on the seed, the replicate and the
id, not on how many other nodes exist. Output is illustrative and is never real
capacity.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Dict, List, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from open_readiness_schemas.partners import (  # noqa: E402
    FederationSpec,
    PartnerArchetype,
    PartnerParameterDraw,
    VirtualPartner,
)
from open_readiness_schemas.simulation import RandomStreams  # noqa: E402

ARCHETYPES_DIR = ROOT / "simulation/fixtures/archetypes"


def load_archetypes(directory: Path = ARCHETYPES_DIR) -> Dict[str, PartnerArchetype]:
    library: Dict[str, PartnerArchetype] = {}
    for path in sorted(Path(directory).glob("*.json")):
        archetype = PartnerArchetype.model_validate_json(path.read_text(encoding="utf-8"))
        if archetype.archetype != path.stem:
            raise ValueError(f"{path.name}: archetype field must match the file name")
        library[archetype.archetype] = archetype
    return library


def _region(index: int) -> str:
    return f"illustrative_region_{chr(ord('A') + index)}"


def compose_federation(
    spec: FederationSpec,
    archetypes: Mapping[str, PartnerArchetype],
    streams: RandomStreams,
    *,
    first_index: int = 1,
    width: int | None = None,
) -> List[VirtualPartner]:
    """Compose nodes ``VP-<first_index>`` onward.

    ``first_index`` and ``width`` let a second tranche continue the numbering of
    a first, so a larger federation keeps the smaller one's node ids (and hence
    its per-node draws) unchanged.
    """
    missing = sorted(set(spec.population) - set(archetypes))
    if missing:
        raise ValueError(f"unknown archetypes: {missing}")
    if first_index < 1:
        raise ValueError("first_index must be at least 1")
    total = sum(spec.population.values())
    width = width or max(2, len(str(first_index + total - 1)))
    nodes: List[VirtualPartner] = []
    for name in sorted(spec.population):
        profile = archetypes[name].model_dump(exclude={"archetype"})
        for _ in range(spec.population[name]):
            node_id = f"VP-{first_index + len(nodes):0{width}d}"
            region = _region(streams.stream(f"region:{node_id}").randrange(spec.regions))
            nodes.append(VirtualPartner(id=node_id, archetype=name, region=region, **profile))
    return nodes


def sample_parameters(partner: VirtualPartner, streams: RandomStreams) -> PartnerParameterDraw:
    """Draw every distribution of one partner once, from that partner's own stream."""
    rng = streams.stream(f"partner:{partner.id}")
    cap, capab = partner.capacity, partner.capability
    data, beh = partner.data_maturity, partner.behaviour
    return PartnerParameterDraw(
        partner_id=partner.id,
        changeover_days=cap.changeover_days.sample(rng),
        surge_multiplier=cap.surge_multiplier.sample(rng),
        platform_fit={p: d.sample(rng) for p, d in sorted(capab.platform_fit.items())},
        process_yield={p: d.sample(rng) for p, d in sorted(capab.process_yield.items())},
        deviation_rate=capab.deviation_rate.sample(rng),
        tech_transfer_speed=capab.tech_transfer_speed.sample(rng),
        review_time_days=capab.regulatory_maturity.review_time_days.sample(rng),
        attestation_latency_days=data.attestation_latency_days.sample(rng),
        completeness_fraction=data.completeness_fraction.sample(rng),
        willingness_to_federate=beh.willingness_to_federate.sample(rng),
        trust_in_host=beh.trust_in_host.sample(rng),
    )


def _parse_population(items: Sequence[str]) -> Dict[str, int]:
    population: Dict[str, int] = {}
    for item in items:
        name, _, count = item.partition("=")
        if not count.isdigit():
            raise ValueError(f"expected archetype=count, got {item!r}")
        population[name] = int(count)
    return population


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--replicate", type=int, default=0)
    parser.add_argument("--regions", type=int, default=3)
    parser.add_argument("--population", nargs="+", required=True, metavar="ARCHETYPE=COUNT")
    parser.add_argument("--draws", action="store_true", help="also print one parameter draw per node")
    args = parser.parse_args(argv)
    try:
        spec = FederationSpec(population=_parse_population(args.population), regions=args.regions)
    except ValueError as exc:
        parser.error(str(exc))
    streams = RandomStreams(args.seed, args.replicate)
    nodes = compose_federation(spec, load_archetypes(), streams)
    out = {
        "provenance": "synthetic",
        "note": "Illustrative synthetic federation. Not real capacity; no site has committed.",
        "nodes": [dict(n.model_dump(mode="json"), label=n.label) for n in nodes],
    }
    if args.draws:
        out["draws"] = [sample_parameters(n, streams).model_dump(mode="json") for n in nodes]
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
