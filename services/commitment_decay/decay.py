"""Commitment decay: mark capacity slots whose commitment evidence has lapsed as EXPIRED.

A capacity slot carries ``evidence_expires_at``, the end of the validity window a
partner's reservation evidence was issued for. A commitment that is not
reconfirmed before that time decays: this pass returns copies of the slots with
``AVAILABLE`` or ``RESERVED`` status set to ``EXPIRED``, one audit record per
transition, and warnings for commitments that need attention before they lapse.

An optional attestation per slot, verified with the connector contract's
Ed25519 helpers, can only pull that instant earlier. The earlier of
``evidence_expires_at`` and a verified attestation's ``valid_until`` wins.
Decay never extends a commitment. An attestation that fails verification is
ignored for the expiry calculation and reported as a warning. Without
attestations the result is unchanged. Keys in this repository are synthetic.

Rules (evaluated at an explicit ``as_of``; naive times are UTC; expiry exactly at
``as_of`` counts as expired, matching the allocator):

- ``AVAILABLE``/``RESERVED`` with lapsed evidence -> ``EXPIRED`` (``EVIDENCE_EXPIRED``).
- The same, when a verified attestation's ``valid_until`` is strictly earlier
  and is what has lapsed -> ``EXPIRED`` (``ATTESTATION_EXPIRED``).
- ``MAINTENANCE``/``CONFLICT_FLAGGED`` with lapsed evidence: status retained, because
  those statuses are set by people and decay never overwrites them; warning
  ``EXPIRED_EVIDENCE_STATUS_RETAINED``.
- ``EXPIRED`` is final here. Fresh evidence on an expired slot is reported
  (``RENEWED_EVIDENCE_ON_EXPIRED_SLOT``) but never restores the slot: a person
  decides that, through a new commitment record.
- Live commitments: ``EXPIRING_SOON`` when the binding instant lapses within
  ``warn_within``, and ``VALIDITY_ENDS_BEFORE_WINDOW`` when it lapses before
  the slot's window ends.
- A supplied attestation that does not verify: warning ``ATTESTATION_NOT_VERIFIED``.
  The slot's ``evidence_expires_at`` is unchanged.

The pass is pure and deterministic (inputs are never mutated; output is sorted by
slot id) and idempotent (running it on its own output yields no transitions).
It reads validity metadata, and a signature only to decide whether an attestation's
end may be read. It does not prove the attested fact, contact a partner, release
an allocation or authorize anything. ``independent_evidence_verification`` stays
false.

    python services/commitment_decay/decay.py --fixture simulation/fixtures/mock_data.json --as-of 2027-01-20T00:00:00Z
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Literal, Mapping, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field, ValidationError

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from open_readiness_schemas.models import ManufacturingCapacitySlot, SlotStatus  # noqa: E402
from open_readiness_schemas.timestamps import as_utc  # noqa: E402
from services.connector_contract.signatures import KeyRegistry, Signature, verify_evidence  # noqa: E402

DEFAULT_WARN_WITHIN = timedelta(days=14)
LIVE = (SlotStatus.AVAILABLE, SlotStatus.RESERVED)
HUMAN_SET = (SlotStatus.MAINTENANCE, SlotStatus.CONFLICT_FLAGGED)

WarningCode = Literal["EXPIRING_SOON", "VALIDITY_ENDS_BEFORE_WINDOW",
                      "EXPIRED_EVIDENCE_STATUS_RETAINED", "RENEWED_EVIDENCE_ON_EXPIRED_SLOT",
                      "ATTESTATION_NOT_VERIFIED"]
ReasonCode = Literal["EVIDENCE_EXPIRED", "ATTESTATION_EXPIRED"]


class SignedAttestation(BaseModel):
    """One signed evidence statement, the shape an evidence-record row stores.

    ``statement`` is ``evidence_statement(...)`` and ``signature`` is its
    Ed25519 signature. Verification goes through ``verify_evidence``.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    statement: dict[str, Any]
    signature: Signature


class DecayTransition(BaseModel):
    """Audit record for one slot moved to EXPIRED."""
    model_config = ConfigDict(frozen=True)

    slot_id: str
    facility_id: str
    from_status: SlotStatus
    to_status: SlotStatus = SlotStatus.EXPIRED
    reason_code: ReasonCode = "EVIDENCE_EXPIRED"
    evidence_hash: str
    evidence_expires_at: datetime
    as_of: datetime
    # Kept for the record: an expired slot no longer supports this allocation,
    # but decay does not release or reassign it. A person does.
    allocated_candidate_id: Optional[str] = None
    # Set only when the attestation's end is what lapsed. Omitted otherwise so
    # a result with no attestations stays byte-identical.
    attestation_valid_until: Optional[datetime] = Field(default=None, exclude_if=lambda value: value is None)


class DecayWarning(BaseModel):
    model_config = ConfigDict(frozen=True)

    slot_id: str
    code: WarningCode
    detail: str


class DecayResult(BaseModel):
    as_of: datetime
    warn_within_days: float
    slots: list[ManufacturingCapacitySlot]
    transitions: list[DecayTransition]
    warnings: list[DecayWarning]
    human_authorization: Literal[False] = False
    independent_evidence_verification: Literal[False] = False


def _split_attestation(value: Any) -> tuple[Mapping[str, Any], Any] | str:
    try:
        parsed = value if isinstance(value, SignedAttestation) else SignedAttestation.model_validate(value)
    except (ValidationError, TypeError):
        return "attestation is missing or malformed"
    return parsed.statement, parsed.signature


def _verified_until(slot: ManufacturingCapacitySlot, raw: Any, registry: Optional[KeyRegistry],
                    as_of: datetime) -> tuple[Optional[datetime], Optional[str]]:
    """Validity end of one verified attestation, or why it was not applied.

    Signature, key ownership, activity and revocation use
    ``verify_evidence(..., check_window=False)``. An attestation that has
    reached ``valid_until`` is not a verification failure: the caller compares
    that end with ``as_of``. A statement for a different evidence hash, or one
    that is not yet valid, is not applied, so it cannot move the expiry.
    """
    split = _split_attestation(raw)
    if isinstance(split, str):
        return None, split
    statement, signature = split
    if not isinstance(registry, KeyRegistry):
        return None, "no key registry is configured, so the attestation cannot be verified"
    reasons = list(verify_evidence(statement, signature, registry, as_of, check_window=False))
    digest = statement.get("digest") if isinstance(statement, Mapping) else None
    if digest != slot.evidence_hash:
        reasons.append("attestation digest does not match the slot evidence hash")
    if reasons:
        return None, "; ".join(reasons)
    observed = as_utc(datetime.fromisoformat(str(statement["observed_at"]).replace("Z", "+00:00")))
    valid_until = as_utc(datetime.fromisoformat(str(statement["valid_until"]).replace("Z", "+00:00")))
    if as_of < observed:
        return None, f"attestation is not valid before {observed.isoformat()}"
    return valid_until, None


def decay_slots(slots: Iterable[ManufacturingCapacitySlot], *, as_of: datetime,
                warn_within: timedelta = DEFAULT_WARN_WITHIN,
                attestations: Optional[Mapping[str, SignedAttestation | Mapping[str, Any]]] = None,
                key_registry: Optional[KeyRegistry] = None) -> DecayResult:
    """Apply commitment decay at ``as_of`` and return new slots plus audit records.

    ``attestations`` maps a slot id to a signed evidence statement. With a
    ``key_registry``, a statement that verifies can only make the binding
    expiry earlier than ``evidence_expires_at``. Omit both and the result
    matches the evidence-field pass exactly.
    """
    if warn_within < timedelta(0):
        raise ValueError("warn_within must not be negative")
    if attestations is not None and not isinstance(attestations, Mapping):
        raise ValueError("attestations must be a mapping of slot id to signed attestation")
    supplied: dict[str, Any] = {} if attestations is None else dict(attestations)
    if any(not isinstance(key, str) for key in supplied):
        raise ValueError("attestation keys must be slot ids")
    as_of = as_utc(as_of)
    ordered = sorted(slots, key=lambda s: s.slot_id)
    ids = [s.slot_id for s in ordered]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate slot_id")

    out, transitions, warnings = [], [], []
    for slot in ordered:
        expires = slot.evidence_expires_at
        valid_until, problem = (None, None) if slot.slot_id not in supplied else _verified_until(
            slot, supplied[slot.slot_id], key_registry, as_of)
        effective, cause = expires, "evidence"
        if valid_until is not None and valid_until < expires:
            effective, cause = valid_until, "attestation"
        lapsed = effective <= as_of
        when = expires if cause == "evidence" else effective
        clock = "evidence" if cause == "evidence" else "signed attestation"
        if slot.status in LIVE and lapsed:
            transitions.append(DecayTransition(
                slot_id=slot.slot_id, facility_id=slot.facility_id, from_status=slot.status,
                reason_code="ATTESTATION_EXPIRED" if cause == "attestation" else "EVIDENCE_EXPIRED",
                evidence_hash=slot.evidence_hash, evidence_expires_at=expires, as_of=as_of,
                allocated_candidate_id=slot.allocated_candidate_id,
                attestation_valid_until=valid_until if cause == "attestation" else None))
            out.append(slot.model_copy(update={"status": SlotStatus.EXPIRED}))
        else:
            out.append(slot.model_copy())
            if slot.status in HUMAN_SET and lapsed:
                warnings.append(DecayWarning(
                    slot_id=slot.slot_id, code="EXPIRED_EVIDENCE_STATUS_RETAINED",
                    detail=f"{clock} lapsed at {when.isoformat()}; status {slot.status.value} is set by a person "
                           "and is not overwritten"))
            elif slot.status == SlotStatus.EXPIRED and not lapsed:
                if cause == "evidence":
                    detail = (f"evidence now valid until {expires.isoformat()}, but the slot stays EXPIRED until a "
                              "person restores it through a new commitment")
                else:
                    detail = (f"signed attestation now valid until {effective.isoformat()}, but the slot stays "
                              "EXPIRED until a person restores it through a new commitment")
                warnings.append(DecayWarning(
                    slot_id=slot.slot_id, code="RENEWED_EVIDENCE_ON_EXPIRED_SLOT", detail=detail))
            elif slot.status in LIVE:
                if effective <= as_of + warn_within:
                    warnings.append(DecayWarning(
                        slot_id=slot.slot_id, code="EXPIRING_SOON",
                        detail=f"{clock} lapses at {when.isoformat()}; reconfirm before then or the slot expires"))
                if effective < slot.window_end:
                    warnings.append(DecayWarning(
                        slot_id=slot.slot_id, code="VALIDITY_ENDS_BEFORE_WINDOW",
                        detail=f"{clock} lapses at {when.isoformat()}, before the window ends at "
                               f"{slot.window_end.isoformat()}"))
        if problem is not None:
            warnings.append(DecayWarning(
                slot_id=slot.slot_id, code="ATTESTATION_NOT_VERIFIED",
                detail=f"signed attestation was not verified ({problem}); evidence_expires_at is unchanged"))
    for missing in sorted(set(supplied) - set(ids)):
        warnings.append(DecayWarning(
            slot_id=missing, code="ATTESTATION_NOT_VERIFIED",
            detail="no slot with this id; attestation ignored"))
    return DecayResult(as_of=as_of, warn_within_days=warn_within.total_seconds() / 86400, slots=out,
                       transitions=transitions, warnings=warnings)


def result_bytes(result: DecayResult) -> bytes:
    return (json.dumps(result.model_dump(mode="json"), indent=2, sort_keys=True) + "\n").encode("utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mark capacity slots with lapsed commitment evidence as EXPIRED "
                                                 "(synthetic; metadata only, no verification, no authorization)")
    parser.add_argument("--fixture", type=Path, default=ROOT / "simulation/fixtures/mock_data.json",
                        help="JSON file with a 'slots' list and an optional 'evaluation_time'")
    parser.add_argument("--as-of", help="evaluation time (ISO 8601; default: the fixture's evaluation_time)")
    parser.add_argument("--warn-days", type=float, default=DEFAULT_WARN_WITHIN.days,
                        help=f"warn when evidence lapses within this many days (default {DEFAULT_WARN_WITHIN.days})")
    parser.add_argument("--out", type=Path, help="write the JSON result here instead of standard output")
    args = parser.parse_args(argv)
    try:
        data = json.loads(args.fixture.read_text(encoding="utf-8"))
        stamp = args.as_of or data.get("evaluation_time")
        if stamp is None:
            parser.error("no --as-of given and the fixture has no evaluation_time")
        as_of = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        slots = [ManufacturingCapacitySlot.model_validate(s) for s in data["slots"]]
        result = decay_slots(slots, as_of=as_of, warn_within=timedelta(days=args.warn_days))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    payload = result_bytes(result)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes(payload)
    else:
        sys.stdout.write(payload.decode("utf-8"))
    print(f"{len(result.transitions)} expired, {len(result.warnings)} warnings at {result.as_of.isoformat()} "
          "(synthetic; no verification, no authorization)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
