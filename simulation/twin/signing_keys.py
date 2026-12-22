"""SYNTHETIC per-site signing keys, derived from the simulation seed. Never real keys.

Derivation (documented so anyone can reproduce it, which is also why these
keys prove nothing about who signed):

    seed32  = SHA-256( b"openreadiness/synthetic-signing-key/v1\\0" + f"{base_seed}:{site_id}:{generation}" )
    private = Ed25519PrivateKey.from_private_bytes(seed32)
    key_id  = f"{site_id}#k{generation}"

``generation`` counts rotations (0 is the first key). The derivation uses no
random stream, so adding keys shifts no existing draw, and Ed25519 signatures
are deterministic, so same-seed runs stay byte-identical. The replicate is
not part of the derivation: a site keeps its key identity across replicates.

A site signs each attestation when it is made, with the key active at that
moment under its rotation schedule. The control layer's registry is built
from the same schedule (``synthetic_registry``); revocation is a registry
action only.
"""

from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from pathlib import Path
import sys
from typing import Dict, Iterable, Mapping, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

from services.connector_contract.signatures import (  # noqa: E402
    KeyRegistry,
    Signature,
    public_key_hex,
    sign,
    utc,
)

DERIVATION_CONTEXT = b"openreadiness/synthetic-signing-key/v1\0"


def synthetic_private_key(base_seed: int, site_id: str, generation: int = 0) -> Ed25519PrivateKey:
    if generation < 0:
        raise ValueError("generation must be non-negative")
    material = DERIVATION_CONTEXT + f"{base_seed}:{site_id}:{generation}".encode("utf-8")
    return Ed25519PrivateKey.from_private_bytes(sha256(material).digest())


def key_id(site_id: str, generation: int) -> str:
    return f"{site_id}#k{generation}"


class SyntheticKeyring:
    """One synthetic site's signing keys and rotation schedule (rotation times in ascending order)."""

    def __init__(self, base_seed: int, site_id: str, rotations: Sequence[datetime] = ()):
        self.base_seed, self.site_id = base_seed, site_id
        self.rotations = [utc(t) for t in rotations]
        if self.rotations != sorted(self.rotations):
            raise ValueError("rotation times must be ascending")

    def generation_at(self, when: datetime) -> int:
        when = utc(when)
        return sum(1 for t in self.rotations if t <= when)

    def sign(self, payload: Mapping, made_at: datetime) -> Signature:
        generation = self.generation_at(made_at)
        return sign(payload, synthetic_private_key(self.base_seed, self.site_id, generation),
                    key_id(self.site_id, generation))


def synthetic_registry(base_seed: int, site_ids: Iterable[str],
                       rotations: Optional[Mapping[str, Sequence[datetime]]] = None) -> KeyRegistry:
    """The control layer's registry for synthetic sites, following each site's rotation schedule."""
    registry = KeyRegistry()
    schedules: Dict[str, Sequence[datetime]] = dict(rotations or {})
    for site in sorted(site_ids):
        registry.register(site, key_id(site, 0), public_key_hex(synthetic_private_key(base_seed, site, 0)))
        for generation, when in enumerate(schedules.get(site, ()), start=1):
            registry.rotate(site, key_id(site, generation),
                            public_key_hex(synthetic_private_key(base_seed, site, generation)), when)
    return registry
