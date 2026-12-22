# Evidence Record Schema and Guarantees

The append-only evidence record (`services/evidence_record/ledger.py`) is the
SQLite ledger that enforces OpenReadiness's hard rule: **no simulated result may
move a readiness metric in the live evidence record.**

All statements on this page trace directly to
`services/evidence_record/ledger.py` and `services/evidence_record/test_ledger.py`.

## Table schema (`records`)

Defined by `SCHEMA` in `services/evidence_record/ledger.py` (with an index
`records_subject` on `(kind, subject)`):

| Column | SQLite type & constraints | What it holds |
| --- | --- | --- |
| `seq` | `INTEGER PRIMARY KEY AUTOINCREMENT` | Monotonic insertion order used to order rows and verify the hash chain. |
| `record_id` | `TEXT UNIQUE` | Optional caller-supplied unique identifier (for example, a Monte-Carlo `run_id`). |
| `kind` | `TEXT NOT NULL CHECK (...)` | One of the six allowed row kinds (`Kind`). |
| `provenance` | `TEXT NOT NULL CHECK (...)` | One of the three allowed provenance values (`EvidenceProvenance`). |
| `scenario_id` | `TEXT` | Scenario identifier. Required by both Python validation and a SQLite `CHECK` constraint whenever `provenance = 'simulated'`. |
| `subject` | `TEXT` | Indexed entity key (for example, an `action_id`, an `evidence_hash`, a `run_id`, or `operating_state`). |
| `recorded_at` | `TEXT NOT NULL` | ISO-8601 UTC timestamp from the ledger's clock (`naive_utc_now` by default). |
| `body` | `TEXT NOT NULL` | Canonical JSON object (`sort_keys=True`, compact separators, ASCII-escaped). |
| `prev_sha256` | `TEXT NOT NULL` | `row_sha256` of the preceding row, or `GENESIS` (`"0" * 64`) on the first row. |
| `row_sha256` | `TEXT NOT NULL UNIQUE` | SHA-256 hex digest committing to the row and `prev_sha256`. |

## Row kinds (`Kind`)

`Kind` restricts `records.kind` to six values:

| Kind | Written by | Purpose |
| --- | --- | --- |
| `run` | `simulation/monte_carlo/run_mc.py`, `simulation/day0/run_exercise.py`, `simulation/day0/aar.py` | Header/summary metadata for a Monte-Carlo battery, Day-0 exercise, or after-action review. |
| `replicate` | `simulation/monte_carlo/run_mc.py` | Individual Monte-Carlo replicate outcome records (used by `simulation/monte_carlo/replay.py`). |
| `evidence` | `EvidenceLedger.record_evidence` (exercised in `services/evidence_record/test_ledger.py` and `simulation/tour.py`) | Evidence hash and description keyed by `subject = evidence_hash`. |
| `proposal` | `EvidenceLedger.record_proposal`, `simulation/mcp_server/server.py`, `simulation/day0/run_exercise.py`, `simulation/day0/aar.py` | Serialized `ActionRecord` or exercise proposal (`subject = action_id`). |
| `transition` | `EvidenceLedger.transition_recorder`, `simulation/twin/operating_states.py` (`ledger_recorder`), `simulation/day0/run_exercise.py`, `apps/control-dashboard/server.py` | State-machine transitions for actions (`ActionStateMachine`), operating states (`subject = operating_state`), or exercise commit-gate decisions. |
| `refused_verification` | `EvidenceLedger.verification_guard` | Audit record appended whenever a `VERIFIED` transition is refused for lacking operational proposal or operational evidence provenance. |

## Provenance values (`EvidenceProvenance`)

`EvidenceProvenance` allows exactly three values:

- **`operational`** — Real, independently verified operational records. Writing
  an `operational` row requires `EvidenceLedger(..., allow_operational=True)`;
  otherwise `append()` raises `PermissionError`. Outside tests, this public
  repository never enables `allow_operational=True`.
- **`synthetic`** — Hand-authored fixture or synthetic test data.
- **`simulated`** — Output produced by the simulator. Both `append()` and the
  table constraint `CHECK (provenance <> 'simulated' OR scenario_id IS NOT NULL)`
  require a non-empty `scenario_id`.

## SHA-256 hash chain

Every `append()` computes `row_sha256` via `_row_hash` over the canonical JSON
array:

```text
[prev_sha256, record_id, kind, provenance, scenario_id, subject, recorded_at, canonical_body]
```

encoded as UTF-8, where `prev_sha256` is the previous row's `row_sha256` (or
`GENESIS = "0" * 64` for the first row).

`EvidenceLedger.verify_chain()` scans `records ORDER BY seq`, recomputes every
`_row_hash`, checks both `prev_sha256` linkage and `row_sha256` equality, and
returns the total row count or raises `ValueError("evidence chain broken at row <seq>")`.
`test_ledger_is_append_only_and_chained` verifies that even if the SQLite
triggers are dropped and a row is mutated directly, `verify_chain()` catches the
break.

## How the hard rule is enforced (three layers)

1. **Append-only storage.** SQLite triggers `records_no_update` and
   `records_no_delete` abort every `UPDATE` and `DELETE` with
   `evidence record is append-only`, backed by the SHA-256 chain checked by
   `verify_chain()`.
2. **Structural exclusion.** `EvidenceLedger.readiness_metric()` queries only
   `kind = 'transition'` rows with `provenance = 'operational'`, and the pure
   `readiness_metric(rows)` function raises `SimulatedEvidenceError` if handed
   any row whose provenance is not `'operational'`
   (`test_metric_raises_when_handed_any_non_operational_row`).
3. **Verification gate.** `EvidenceLedger.verification_guard(action, evidence_hash)`
   plugs into `ActionStateMachine`: an action reaches `VERIFIED` only when its
   latest `proposal` row and a matching `evidence` row are both `operational`.
   Any refused attempt appends a `refused_verification` row, raises
   `VerificationRefused`, and leaves the action state and audit log unchanged
   (`test_thousand_simulated_verification_attempts_leave_the_metric_unchanged`,
   `test_operational_evidence_on_a_simulated_action_is_still_refused`,
   `test_refused_transition_has_no_side_effects`).

## What is not implemented

- **No independent cryptographic proof verification or actor authentication.**
  `verification_guard` checks provenance tags recorded in the local SQLite
  ledger; it does not verify external signatures, partner certificates, or
  Vault Connector proofs.
- **Operational rows disabled outside tests.** Because `allow_operational`
  defaults to `False` and is never turned on outside tests in this public
  repository, no action reaches `VERIFIED` here and `readiness_metric()` stays
  at `verified_actions == 0`.
- **Local tamper detection only.** An attacker with direct write access to the
  SQLite file who drops triggers and rewrites every subsequent hash from the
  point of tampering is not stopped by local hashing alone; external anchoring
  is not implemented.
