"""Signed attestations: canonical payloads, Ed25519 signatures and the control layer's key registry.

What a valid signature proves, and what it does not:

- It proves that the holder of a key registered for that site, active when
  the statement was made and not revoked, signed exactly this payload.
- It does **not** prove that the attested fact is true, that the record behind
  a digest exists, or that the key was not misused. The synthetic keys in this
  repository are derived from public seeds (``simulation/twin/signing_keys.py``),
  so anyone can recompute them: they demonstrate the mechanism, not trust.

Canonical form: JSON with sorted keys, no insignificant whitespace, ASCII
escapes and no NaN or infinity (the same form as the evidence record), encoded
as ASCII and prefixed with the domain-separation string ``SIGNING_CONTEXT`` so
a signature over an attestation can never be replayed as a signature over
something else. The verifier canonicalises the payload exactly as received.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any, Dict, Iterable, List, Literal, Mapping, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from pydantic import BaseModel, ConfigDict, Field

ALGORITHM = "ed25519"
SIGNING_CONTEXT = b"openreadiness/attestation/v1\n"
STATEMENT_TYPE = "openreadiness.evidence_attestation"
KeyId = str
KEY_ID_PATTERN = r"^[A-Za-z0-9_.:#-]{1,96}$"


class Signature(BaseModel):
    """An Ed25519 signature over the canonical payload, naming the key that made it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    algorithm: Literal["ed25519"] = "ed25519"
    key_id: str = Field(pattern=KEY_ID_PATTERN)
    value: str = Field(pattern=r"^[0-9a-f]{128}$", description="64-byte signature, hex")


class KeyRecord(BaseModel):
    """One registered public key. ``active_from=None`` means no lower bound."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key_id: str = Field(pattern=KEY_ID_PATTERN)
    site_id: str = Field(min_length=1, max_length=64)
    algorithm: Literal["ed25519"] = "ed25519"
    public_key: str = Field(pattern=r"^[0-9a-f]{64}$", description="32-byte raw public key, hex")
    active_from: Optional[datetime] = None
    retired_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    revocation_reason: Optional[str] = None


def utc(value: datetime) -> datetime:
    """Aware UTC; a naive value is taken to be UTC (the evidence record's clock is naive UTC)."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def iso(value: datetime) -> str:
    return utc(value).isoformat().replace("+00:00", "Z")


def canonical_bytes(payload: Mapping[str, Any]) -> bytes:
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return SIGNING_CONTEXT + text.encode("ascii")


def public_key_hex(private_key: Ed25519PrivateKey) -> str:
    return private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()


def sign(payload: Mapping[str, Any], private_key: Ed25519PrivateKey, key_id: str) -> Signature:
    """Ed25519 is deterministic (RFC 8032): the same key and payload always give the same signature."""
    return Signature(key_id=key_id, value=private_key.sign(canonical_bytes(payload)).hex())


def signature_matches(payload: Mapping[str, Any], signature: Signature, public_key: str) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key)).verify(
            bytes.fromhex(signature.value), canonical_bytes(payload))
        return True
    except (InvalidSignature, ValueError):
        return False


def evidence_statement(site_id: str, digest: str, observed_at: datetime, valid_until: datetime) -> Dict[str, Any]:
    """The signed form of one piece of evidence: who attests which digest, when, and until when."""
    return {"type": STATEMENT_TYPE, "version": 1, "site_id": site_id, "digest": digest,
            "observed_at": iso(observed_at), "valid_until": iso(valid_until)}


class KeyRegistry:
    """The control layer's map from site to public keys, with rotation and revocation.

    Rotation retires a site's active key at a time and activates a new one; a
    retired key still verifies statements made while it was active. Revocation
    is for compromise: from ``revoked_at`` on, a revoked key verifies nothing,
    whenever the statement claims to have been made. An unknown key verifies
    nothing.
    """

    def __init__(self, records: Iterable[KeyRecord] = ()):
        self._keys: Dict[str, KeyRecord] = {}
        for record in records:
            self._add(record)

    def _add(self, record: KeyRecord) -> None:
        if record.key_id in self._keys:
            raise ValueError(f"key {record.key_id} is already registered")
        self._keys[record.key_id] = record

    def register(self, site_id: str, key_id: str, public_key: str, active_from: Optional[datetime] = None) -> KeyRecord:
        record = KeyRecord(key_id=key_id, site_id=site_id, public_key=public_key,
                           active_from=None if active_from is None else utc(active_from))
        self._add(record)
        return record

    def active_key(self, site_id: str, at: datetime) -> Optional[KeyRecord]:
        at = utc(at)
        for record in self.keys_for(site_id):
            if _active(record, at) and not _revoked(record, at):
                return record
        return None

    def rotate(self, site_id: str, new_key_id: str, new_public_key: str, at: datetime) -> KeyRecord:
        at = utc(at)
        for record in self.keys_for(site_id):
            if record.retired_at is None and (record.active_from is None or record.active_from <= at):
                self._keys[record.key_id] = record.model_copy(update={"retired_at": at})
        return self.register(site_id, new_key_id, new_public_key, active_from=at)

    def revoke(self, key_id: str, at: datetime, reason: str) -> KeyRecord:
        if key_id not in self._keys:
            raise KeyError(f"unknown key {key_id}")
        record = self._keys[key_id].model_copy(update={"revoked_at": utc(at), "revocation_reason": reason})
        self._keys[key_id] = record
        return record

    def lookup(self, key_id: str) -> Optional[KeyRecord]:
        return self._keys.get(key_id)

    def keys_for(self, site_id: str) -> List[KeyRecord]:
        return sorted((r for r in self._keys.values() if r.site_id == site_id), key=lambda r: r.key_id)

    def records(self) -> List[KeyRecord]:
        return sorted(self._keys.values(), key=lambda r: r.key_id)

    def to_json(self) -> str:
        return json.dumps({"keys": [json.loads(r.model_dump_json()) for r in self.records()]}, indent=2,
                          sort_keys=True) + "\n"

    @classmethod
    def from_json(cls, text: str) -> "KeyRegistry":
        return cls(KeyRecord.model_validate(k) for k in json.loads(text)["keys"])


def _active(record: KeyRecord, when: datetime) -> bool:
    return (record.active_from is None or record.active_from <= when) and \
        (record.retired_at is None or when < record.retired_at)


def _revoked(record: KeyRecord, at: datetime) -> bool:
    return record.revoked_at is not None and record.revoked_at <= at


def verify_signature(payload: Mapping[str, Any], signature: Any, registry: KeyRegistry, *, signer: str,
                     made_at: datetime, at: datetime) -> List[str]:
    """Reasons the signature fails (empty means valid): key known, owned by ``signer``, active at
    ``made_at``, not revoked at ``at``, and the signature matches the canonical payload."""
    try:
        sig = signature if isinstance(signature, Signature) else Signature.model_validate(signature)
    except (ValueError, TypeError):
        return ["signature is missing or malformed"]
    record = registry.lookup(sig.key_id)
    if record is None:
        return [f"key {sig.key_id} is not in the key registry"]
    reasons = []
    if record.site_id != signer:
        reasons.append(f"key {sig.key_id} belongs to {record.site_id}, not {signer}")
    if _revoked(record, utc(at)):
        reasons.append(f"key {sig.key_id} was revoked at {iso(record.revoked_at)}"
                       + (f" ({record.revocation_reason})" if record.revocation_reason else ""))
    if not _active(record, utc(made_at)):
        reasons.append(f"key {sig.key_id} was not active at {iso(made_at)}")
    if not signature_matches(payload, sig, record.public_key):
        reasons.append("signature does not match the payload (tampered, or signed by another key)")
    return reasons


def verify_evidence(statement: Mapping[str, Any], signature: Any, registry: KeyRegistry, at: datetime, *,
                    check_window: bool = True) -> List[str]:
    """Verify a signed evidence statement at time ``at``: signature, key ownership, key active when the
    evidence was observed, key not revoked at ``at``, and (unless ``check_window`` is false) ``at`` inside
    [observed_at, valid_until)."""
    if not isinstance(statement, Mapping) or statement.get("type") != STATEMENT_TYPE:
        return ["not an evidence attestation statement"]
    try:
        observed = datetime.fromisoformat(str(statement["observed_at"]).replace("Z", "+00:00"))
        valid_until = datetime.fromisoformat(str(statement["valid_until"]).replace("Z", "+00:00"))
        signer = str(statement["site_id"])
    except (KeyError, ValueError):
        return ["attestation statement lacks a site id or valid timestamps"]
    reasons = verify_signature(statement, signature, registry, signer=signer, made_at=observed, at=at)
    if check_window:
        if utc(at) < utc(observed):
            reasons.append(f"attestation is not valid before {iso(observed)}")
        elif utc(at) >= utc(valid_until):
            reasons.append(f"attestation expired at {iso(valid_until)}")
    return reasons


__all__ = [
    "ALGORITHM", "SIGNING_CONTEXT", "STATEMENT_TYPE", "KeyRecord", "KeyRegistry", "Signature",
    "canonical_bytes", "evidence_statement", "iso", "public_key_hex", "sign", "signature_matches", "utc",
    "verify_evidence", "verify_signature",
]
