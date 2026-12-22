"""Signed attestations: canonical form, synthetic key derivation, registry rotation and revocation."""

from datetime import datetime, timezone
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from services.connector_contract.signatures import (  # noqa: E402
    SIGNING_CONTEXT,
    KeyRegistry,
    canonical_bytes,
    evidence_statement,
    public_key_hex,
    verify_evidence,
)
from simulation.twin.signing_keys import (  # noqa: E402
    SyntheticKeyring,
    key_id,
    synthetic_private_key,
    synthetic_registry,
)

T0 = datetime(2030, 1, 1, tzinfo=timezone.utc)
OBSERVED = datetime(2030, 1, 3, tzinfo=timezone.utc)
VALID = datetime(2030, 2, 1, tzinfo=timezone.utc)
STATEMENT = evidence_statement("VP-05", "c" * 64, OBSERVED, VALID)


def _signed(seed=7, site="VP-05", statement=STATEMENT, rotations=()):
    return SyntheticKeyring(seed, site, rotations).sign(statement, OBSERVED)


def test_canonical_form_is_sorted_compact_ascii_and_domain_separated():
    assert canonical_bytes({"b": 1, "a": "é"}) == SIGNING_CONTEXT + b'{"a":"\\u00e9","b":1}'
    with pytest.raises(ValueError):
        canonical_bytes({"x": float("nan")})


def test_key_derivation_is_deterministic_and_separated_by_seed_site_and_generation():
    a = public_key_hex(synthetic_private_key(7, "VP-05", 0))
    assert a == public_key_hex(synthetic_private_key(7, "VP-05", 0))
    assert len({a, public_key_hex(synthetic_private_key(8, "VP-05", 0)),
                public_key_hex(synthetic_private_key(7, "VP-06", 0)),
                public_key_hex(synthetic_private_key(7, "VP-05", 1))}) == 4
    assert _signed() == _signed()  # Ed25519 signatures are deterministic


def test_a_valid_attestation_verifies_inside_its_window_only():
    registry = synthetic_registry(7, ["VP-05"])
    assert verify_evidence(STATEMENT, _signed(), registry, OBSERVED) == []
    assert verify_evidence(STATEMENT, _signed(), registry, datetime(2030, 1, 31, 23, tzinfo=timezone.utc)) == []
    assert any("expired" in r for r in verify_evidence(STATEMENT, _signed(), registry, VALID))
    assert any("not valid before" in r for r in verify_evidence(STATEMENT, _signed(), registry, T0))
    assert verify_evidence(STATEMENT, _signed(), registry, VALID, check_window=False) == []


@pytest.mark.parametrize("statement, signature, expected", [
    (dict(STATEMENT, digest="d" * 64), _signed(), "does not match"),          # tampered payload
    (STATEMENT, _signed(seed=99), "does not match"),                          # wrong key, same key id
    (STATEMENT, _signed(site="VP-06"), "is not in the key registry"),         # unknown key
    (dict(STATEMENT, site_id="VP-06"), _signed(), "belongs to VP-05, not VP-06"),
    (STATEMENT, {"algorithm": "ed25519", "key_id": "VP-05#k0"}, "missing or malformed"),
])
def test_bad_signatures_fail_with_a_reason(statement, signature, expected):
    registry = synthetic_registry(7, ["VP-05"])
    assert any(expected in r for r in verify_evidence(statement, signature, registry, OBSERVED)), \
        verify_evidence(statement, signature, registry, OBSERVED)


def test_revocation_takes_effect_from_its_time_whatever_the_statement_claims():
    registry = synthetic_registry(7, ["VP-05"])
    registry.revoke(key_id("VP-05", 0), datetime(2030, 1, 10, tzinfo=timezone.utc), "synthetic drill")
    assert verify_evidence(STATEMENT, _signed(), registry, OBSERVED) == []
    late = verify_evidence(STATEMENT, _signed(), registry, datetime(2030, 1, 10, tzinfo=timezone.utc))
    assert any("revoked" in r and "synthetic drill" in r for r in late)


def test_rotation_retires_the_old_key_for_new_statements_only():
    switch = datetime(2030, 1, 2, tzinfo=timezone.utc)
    registry = synthetic_registry(7, ["VP-05"], rotations={"VP-05": [switch]})
    assert [r.key_id for r in registry.keys_for("VP-05")] == ["VP-05#k0", "VP-05#k1"]
    assert registry.active_key("VP-05", OBSERVED).key_id == "VP-05#k1"
    # the site signs with the key active when the evidence was observed (after the switch: k1)
    good = SyntheticKeyring(7, "VP-05", [switch]).sign(STATEMENT, OBSERVED)
    assert good.key_id == "VP-05#k1" and verify_evidence(STATEMENT, good, registry, OBSERVED) == []
    # the retired key cannot sign statements made after its retirement
    stale = SyntheticKeyring(7, "VP-05").sign(STATEMENT, OBSERVED)
    assert any("not active" in r for r in verify_evidence(STATEMENT, stale, registry, OBSERVED))
    # ... but still verifies what it signed while active
    early = evidence_statement("VP-05", "c" * 64, datetime(2030, 1, 1, 12, tzinfo=timezone.utc), VALID)
    old = SyntheticKeyring(7, "VP-05").sign(early, datetime(2030, 1, 1, 12, tzinfo=timezone.utc))
    assert verify_evidence(early, old, registry, OBSERVED) == []


def test_registry_round_trips_through_json_and_rejects_duplicates():
    registry = synthetic_registry(7, ["VP-05", "VP-02"])
    registry.revoke("VP-02#k0", T0, "drill")
    again = KeyRegistry.from_json(registry.to_json())
    assert again.records() == registry.records()
    assert "private" not in registry.to_json()
    with pytest.raises(ValueError, match="already registered"):
        registry.register("VP-05", "VP-05#k0", registry.lookup("VP-05#k0").public_key)
