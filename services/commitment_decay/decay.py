"""Commitment decay: mark capacity slots whose commitment evidence has lapsed as EXPIRED.

A capacity slot carries ``evidence_expires_at``, the end of the validity window a
partner's reservation evidence was issued for. A commitment that is not
reconfirmed before that time decays: this pass returns copies of the slots with
``AVAILABLE`` or ``RESERVED`` status set to ``EXPIRED``, one audit record per
transition, and warnings for commitments that need attention before they lapse.

Rules (evaluated at an explicit ``as_of``; naive times are UTC; expiry exactly at
``as_of`` counts as expired, matching the allocator):

- ``AVAILABLE``/``RESERVED`` with lapsed evidence -> ``EXPIRED`` (``EVIDENCE_EXPIRED``).
- ``MAINTENANCE``/``CONFLICT_FLAGGED`` with lapsed evidence: status retained, because
  those statuses are set by people and decay never overwrites them; warning
  ``EXPIRED_EVIDENCE_STATUS_RETAINED``.
- ``EXPIRED`` is final here. Fresh evidence on an expired slot is reported
  (``RENEWED_EVIDENCE_ON_EXPIRED_SLOT``) but never restores the slot: a person
  decides that, through a new commitment record.
- Live commitments: ``EXPIRING_SOON`` when evidence lapses within ``warn_within``,
  and ``VALIDITY_ENDS_BEFORE_WINDOW`` when it lapses before the slot's window ends.

The pass is pure and deterministic (inputs are never mutated; output is sorted by
slot id) and idempotent (running it on its own output yields no transitions).
It reads validity metadata only. It does not verify the evidence hash, contact a
partner, release an allocation or authorize anything.

    python services/commitment_decay/decay.py --fixture simulation/fixtures/mock_data.json --as-of 2027-01-20T00:00:00Z
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Iterable, Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from open_readiness_schemas.models import ManufacturingCapacitySlot, SlotStatus  # noqa: E402
from open_readiness_schemas.timestamps import as_utc  # noqa: E402

DEFAULT_WARN_WITHIN = timedelta(days=14)
LIVE = (SlotStatus.AVAILABLE, SlotStatus.RESERVED)
HUMAN_SET = (SlotStatus.MAINTENANCE, SlotStatus.CONFLICT_FLAGGED)

WarningCode = Literal["EXPIRING_SOON", "VALIDITY_ENDS_BEFORE_WINDOW",
                      "EXPIRED_EVIDENCE_STATUS_RETAINED", "RENEWED_EVIDENCE_ON_EXPIRED_SLOT"]


class DecayTransition(BaseModel):
    """Audit record for one slot moved to EXPIRED."""
    model_config = ConfigDict(frozen=True)

    slot_id: str
    facility_id: str
    from_status: SlotStatus
    to_status: SlotStatus = SlotStatus.EXPIRED
    reason_code: Literal["EVIDENCE_EXPIRED"] = "EVIDENCE_EXPIRED"
    evidence_hash: str
    evidence_expires_at: datetime
    as_of: datetime
    # Kept for the record: an expired slot no longer supports this allocation,
    # but decay does not release or reassign it. A person does.
    allocated_candidate_id: Optional[str] = None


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


def decay_slots(slots: Iterable[ManufacturingCapacitySlot], *, as_of: datetime,
                warn_within: timedelta = DEFAULT_WARN_WITHIN) -> DecayResult:
    """Apply commitment decay at ``as_of`` and return new slots plus audit records."""
    if warn_within < timedelta(0):
        raise ValueError("warn_within must not be negative")
    as_of = as_utc(as_of)
    ordered = sorted(slots, key=lambda s: s.slot_id)
    ids = [s.slot_id for s in ordered]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate slot_id")

    out, transitions, warnings = [], [], []
    for slot in ordered:
        expires = slot.evidence_expires_at
        lapsed = expires <= as_of
        if slot.status in LIVE and lapsed:
            transitions.append(DecayTransition(
                slot_id=slot.slot_id, facility_id=slot.facility_id, from_status=slot.status,
                evidence_hash=slot.evidence_hash, evidence_expires_at=expires, as_of=as_of,
                allocated_candidate_id=slot.allocated_candidate_id))
            out.append(slot.model_copy(update={"status": SlotStatus.EXPIRED}))
            continue
        out.append(slot.model_copy())
        if slot.status in HUMAN_SET and lapsed:
            warnings.append(DecayWarning(
                slot_id=slot.slot_id, code="EXPIRED_EVIDENCE_STATUS_RETAINED",
                detail=f"evidence lapsed at {expires.isoformat()}; status {slot.status.value} is set by a person "
                       "and is not overwritten"))
        elif slot.status == SlotStatus.EXPIRED and not lapsed:
            warnings.append(DecayWarning(
                slot_id=slot.slot_id, code="RENEWED_EVIDENCE_ON_EXPIRED_SLOT",
                detail=f"evidence now valid until {expires.isoformat()}, but the slot stays EXPIRED until a person "
                       "restores it through a new commitment"))
        elif slot.status in LIVE:
            if expires <= as_of + warn_within:
                warnings.append(DecayWarning(
                    slot_id=slot.slot_id, code="EXPIRING_SOON",
                    detail=f"evidence lapses at {expires.isoformat()}; reconfirm before then or the slot expires"))
            if expires < slot.window_end:
                warnings.append(DecayWarning(
                    slot_id=slot.slot_id, code="VALIDITY_ENDS_BEFORE_WINDOW",
                    detail=f"evidence lapses at {expires.isoformat()}, before the window ends at "
                           f"{slot.window_end.isoformat()}"))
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
