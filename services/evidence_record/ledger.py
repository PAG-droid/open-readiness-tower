"""Append-only evidence record, with provenance, and the hard rule in code.

Design Part VI section 7.1: *no simulated result may move a readiness metric in
the live evidence record.* This module enforces that three ways:

1. **Append-only storage.** SQLite triggers reject every ``UPDATE`` and
   ``DELETE``; each row is chained to the previous one by SHA-256, and
   ``verify_chain`` recomputes the chain.
2. **Structural exclusion.** ``EvidenceLedger.readiness_metric`` reads only
   ``operational`` rows, and the pure ``readiness_metric`` raises if it is
   handed any other row.
3. **Verification gate.** ``verification_guard`` plugs into the action state
   machine: an action reaches ``VERIFIED`` only when both its proposal and its
   evidence are recorded as ``operational``, and that operational evidence
   carries a signed attestation of the same digest that verifies against the
   ledger's key registry (signature, key known, owned by the signer, active
   when the evidence was observed, not revoked, evidence valid now). A refused
   attempt is itself appended to the record.

A valid signature shows that a registered, unrevoked key signed the evidence
statement. It does not show that the attested fact is true.

Provenance is ``operational`` (real, independently verified), ``synthetic``
(hand-authored fixtures) or ``simulated`` (simulator output; a scenario id is
required). Writing ``operational`` rows requires ``allow_operational=True``.
The public repository holds no operational data and never enables it outside
tests, so in this repository no action ever reaches ``VERIFIED`` and the live
readiness metric stays empty.
"""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from typing import Callable, Dict, Iterable, List, Literal, Optional, Union

ROOT = Path(__file__).resolve().parents[2]
for _path in (str(ROOT), str(ROOT / "packages/schemas")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from pydantic import BaseModel, ConfigDict  # noqa: E402

from open_readiness_schemas.models import ActionRecord  # noqa: E402
from open_readiness_schemas.timestamps import naive_utc_now  # noqa: E402
from services.connector_contract.signatures import KeyRegistry, verify_evidence  # noqa: E402

EvidenceProvenance = Literal["operational", "synthetic", "simulated"]
Kind = Literal["run", "replicate", "evidence", "proposal", "transition", "refused_verification"]
GENESIS = "0" * 64

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    seq          INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id    TEXT UNIQUE,
    kind         TEXT NOT NULL CHECK (kind IN ('run','replicate','evidence','proposal','transition','refused_verification')),
    provenance   TEXT NOT NULL CHECK (provenance IN ('operational','synthetic','simulated')),
    scenario_id  TEXT,
    subject      TEXT,
    recorded_at  TEXT NOT NULL,
    body         TEXT NOT NULL,
    prev_sha256  TEXT NOT NULL,
    row_sha256   TEXT NOT NULL UNIQUE,
    CHECK (provenance <> 'simulated' OR scenario_id IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS records_subject ON records (kind, subject);
CREATE TRIGGER IF NOT EXISTS records_no_update BEFORE UPDATE ON records
BEGIN SELECT RAISE(ABORT, 'evidence record is append-only'); END;
CREATE TRIGGER IF NOT EXISTS records_no_delete BEFORE DELETE ON records
BEGIN SELECT RAISE(ABORT, 'evidence record is append-only'); END;
"""


class SimulatedEvidenceError(ValueError):
    """A non-operational row reached the live readiness computation."""


class VerificationRefused(ValueError):
    """An action tried to reach VERIFIED without operational provenance and verified, signed evidence."""


class LedgerRow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    seq: int
    record_id: Optional[str]
    kind: Kind
    provenance: EvidenceProvenance
    scenario_id: Optional[str]
    subject: Optional[str]
    recorded_at: str
    body: dict
    prev_sha256: str
    row_sha256: str


class ReadinessMetric(BaseModel):
    """Count of actions independently verified on operational evidence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    verified_actions: int
    by_domain: Dict[str, int]


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _row_hash(prev: str, record_id, kind, provenance, scenario_id, subject, recorded_at, body: str) -> str:
    payload = canonical([prev, record_id, kind, provenance, scenario_id, subject, recorded_at, body])
    return sha256(payload.encode("utf-8")).hexdigest()


def readiness_metric(rows: Iterable[LedgerRow]) -> ReadinessMetric:
    """Live readiness from operational transitions to VERIFIED. Raises on any non-operational row."""
    verified: Dict[str, str] = {}
    for row in rows:
        if row.provenance != "operational":
            raise SimulatedEvidenceError(
                f"row {row.seq} has provenance {row.provenance!r}; only operational rows may move a readiness metric")
        if row.kind == "transition" and row.body.get("to_state") == "VERIFIED":
            verified[row.subject] = row.body.get("domain", "")
    by_domain: Dict[str, int] = {}
    for domain in verified.values():
        by_domain[domain] = by_domain.get(domain, 0) + 1
    return ReadinessMetric(verified_actions=len(verified), by_domain=dict(sorted(by_domain.items())))


class EvidenceLedger:
    def __init__(self, path: Union[str, Path] = ":memory:", *, allow_operational: bool = False,
                 clock: Optional[Callable[[], object]] = None, key_registry: Optional[KeyRegistry] = None):
        self.db = sqlite3.connect(str(path), timeout=5, isolation_level=None)
        self.db.executescript(SCHEMA)
        self.allow_operational = allow_operational
        self.key_registry = key_registry
        self._clock = clock or naive_utc_now

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> "EvidenceLedger":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- writing -------------------------------------------------------------
    def transaction(self):
        """``with ledger.transaction():`` groups appends into one atomic commit."""
        ledger = self

        class _Tx:
            def __enter__(self):
                ledger.db.execute("BEGIN IMMEDIATE")

            def __exit__(self, exc_type, *_):
                ledger.db.execute("ROLLBACK" if exc_type else "COMMIT")

        return _Tx()

    def append(self, kind: Kind, provenance: EvidenceProvenance, body: dict, *, scenario_id: Optional[str] = None,
               subject: Optional[str] = None, record_id: Optional[str] = None) -> LedgerRow:
        if provenance == "operational" and not self.allow_operational:
            raise PermissionError("operational rows are disabled: this ledger holds synthetic and simulated records only")
        if provenance == "simulated" and not scenario_id:
            raise ValueError("a simulated row needs a scenario id")
        last = self.db.execute("SELECT row_sha256 FROM records ORDER BY seq DESC LIMIT 1").fetchone()
        prev = last[0] if last else GENESIS
        recorded_at = self._clock().isoformat()
        text = canonical(body)
        digest = _row_hash(prev, record_id, kind, provenance, scenario_id, subject, recorded_at, text)
        cur = self.db.execute(
            "INSERT INTO records (record_id, kind, provenance, scenario_id, subject, recorded_at, body, prev_sha256, row_sha256)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (record_id, kind, provenance, scenario_id, subject, recorded_at, text, prev, digest))
        return LedgerRow(seq=cur.lastrowid, record_id=record_id, kind=kind, provenance=provenance,
                         scenario_id=scenario_id, subject=subject, recorded_at=recorded_at, body=body,
                         prev_sha256=prev, row_sha256=digest)

    def record_evidence(self, evidence_hash: str, provenance: EvidenceProvenance, description: str,
                        scenario_id: Optional[str] = None, attestation: Optional[dict] = None) -> LedgerRow:
        """Append evidence. ``attestation`` is a signed statement, ``{"statement": ..., "signature": ...}``
        (see ``simulation.twin.attestation.evidence_attestation``); rows without one keep their old body."""
        body = {"evidence_hash": evidence_hash, "description": description}
        if attestation is not None:
            body["attestation"] = attestation
        return self.append("evidence", provenance, body, scenario_id=scenario_id, subject=evidence_hash)

    def record_proposal(self, action: ActionRecord, provenance: EvidenceProvenance,
                        scenario_id: Optional[str] = None) -> LedgerRow:
        return self.append("proposal", provenance, json.loads(action.model_dump_json()),
                           scenario_id=scenario_id, subject=action.action_id)

    # -- reading -------------------------------------------------------------
    def rows(self, kind: Optional[Kind] = None, *, provenance: Optional[EvidenceProvenance] = None,
             subject: Optional[str] = None, record_id: Optional[str] = None) -> List[LedgerRow]:
        clauses, args = [], []
        for column, value in (("kind", kind), ("provenance", provenance), ("subject", subject), ("record_id", record_id)):
            if value is not None:
                clauses.append(f"{column} = ?")
                args.append(value)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        cursor = self.db.execute(
            "SELECT seq, record_id, kind, provenance, scenario_id, subject, recorded_at, body, prev_sha256, row_sha256"
            f" FROM records{where} ORDER BY seq", args)
        return [LedgerRow(seq=s, record_id=r, kind=k, provenance=p, scenario_id=sc, subject=su, recorded_at=at,
                          body=json.loads(b), prev_sha256=pv, row_sha256=h)
                for s, r, k, p, sc, su, at, b, pv, h in cursor]

    def verify_chain(self) -> int:
        """Recompute every row hash in order. Returns the row count; raises on any break."""
        prev = GENESIS
        count = 0
        for s, r, k, p, sc, su, at, b, pv, h in self.db.execute(
                "SELECT seq, record_id, kind, provenance, scenario_id, subject, recorded_at, body, prev_sha256, row_sha256"
                " FROM records ORDER BY seq"):
            if pv != prev or _row_hash(prev, r, k, p, sc, su, at, b) != h:
                raise ValueError(f"evidence chain broken at row {s}")
            prev, count = h, count + 1
        return count

    def readiness_metric(self) -> ReadinessMetric:
        """The live metric: only operational rows are read (structural exclusion)."""
        return readiness_metric(self.rows("transition", provenance="operational"))

    # -- state-machine hooks -------------------------------------------------------
    def verification_guard(self, action: ActionRecord, evidence_hash: str) -> None:
        """Raise ``VerificationRefused`` (and record the attempt) unless the proposal and the evidence are
        operational and the operational evidence carries a signed attestation that verifies now."""
        proposals = self.rows("proposal", subject=action.action_id)
        evidence = self.rows("evidence", subject=evidence_hash)
        reasons = []
        if not proposals:
            reasons.append("action is not in the evidence record")
        elif proposals[-1].provenance != "operational":
            reasons.append(f"action provenance is {proposals[-1].provenance}")
        if not evidence:
            reasons.append("evidence hash is not in the evidence record")
        elif not any(e.provenance == "operational" for e in evidence):
            reasons.append(f"evidence provenance is {evidence[-1].provenance}")
        else:
            reasons += self._signature_reasons([e for e in evidence if e.provenance == "operational"], evidence_hash)
        if not reasons:
            return
        source = proposals[-1] if proposals else None
        provenance = source.provenance if source and source.provenance != "operational" else "synthetic"
        self.append("refused_verification", provenance,
                    {"action_id": action.action_id, "evidence_hash": evidence_hash, "reasons": reasons},
                    scenario_id=source.scenario_id if source else None, subject=action.action_id)
        raise VerificationRefused(f"{action.action_id} cannot reach VERIFIED: " + "; ".join(reasons))

    def _signature_reasons(self, rows: List[LedgerRow], evidence_hash: str) -> List[str]:
        """Empty when any of the operational evidence rows carries a verifying attestation of this digest."""
        if self.key_registry is None:
            return ["no key registry is configured, so the evidence signature cannot be verified"]
        failures: List[str] = []
        for row in rows:
            attestation = row.body.get("attestation")
            if not isinstance(attestation, dict) or "statement" not in attestation:
                failures.append("evidence has no signed attestation")
                continue
            statement = attestation["statement"]
            if not isinstance(statement, dict) or statement.get("digest") != evidence_hash:
                failures.append("attestation does not cover this evidence hash")
                continue
            found = verify_evidence(statement, attestation.get("signature"), self.key_registry, self._clock())
            if not found:
                return []
            failures += [f"attestation: {r}" for r in found]
        return sorted(set(failures), key=failures.index)

    def transition_recorder(self, provenance: EvidenceProvenance, scenario_id: Optional[str] = None):
        """An ``on_transition`` hook that appends each state change."""
        def record(action: ActionRecord, entry: dict) -> None:
            self.append("transition", provenance, dict(entry, domain=action.domain),
                        scenario_id=scenario_id, subject=action.action_id)
        return record


__all__ = [
    "EvidenceLedger",
    "LedgerRow",
    "ReadinessMetric",
    "SimulatedEvidenceError",
    "VerificationRefused",
    "readiness_metric",
]
