# Commitment decay

**Synthetic and illustrative. No authorization.** A supplied signature is
checked so its validity end can be read. That check does not prove the
attested fact. Without attestations the pass reads `evidence_expires_at` only.

A capacity commitment is only as good as its evidence. Every manufacturing
capacity slot carries `evidence_expires_at`, the end of the validity window
for the partner's reservation evidence. If the partner doesn't reconfirm the
commitment before then, it should stop counting as capacity. The allocator
already skips slots with lapsed evidence when it runs. The decay pass makes
that loss visible and durable: it marks the slot `EXPIRED`, records why, and
warns about commitments that are about to lapse.

This is the first part of the Phase 3 roadmap item "automated decay engine".
"Decay" here means a commitment's evidence validity running out. It has
nothing to do with a SHA-256 digest expiring.

## Run it

```bash
python services/commitment_decay/decay.py --fixture simulation/fixtures/mock_data.json --as-of 2027-03-02T00:00:00Z
```

The fixture is any JSON file with a `slots` list (the replay fixture works).
Without `--as-of`, the fixture's `evaluation_time` is used. `--warn-days`
sets the warning horizon (default 14) and `--out` writes the JSON result to a
file. The result lists the updated slots, one audit record per transition,
and warnings. The same inputs give identical bytes.

From Python: `services.commitment_decay.decay.decay_slots(slots, as_of=...)`.

To also read a signed attestation, pass `attestations` (slot id to
`{"statement", "signature"}`, the [evidence record](evidence-record.md) shape)
and a `key_registry`.
The statement is `evidence_statement(...)` from
`services.connector_contract.signatures`, signed with a synthetic key from
`simulation.twin.signing_keys`. A verified attestation's `valid_until` counts
only when it is earlier than `evidence_expires_at`. The CLI does not take
attestations; it reads `evidence_expires_at` only.

The synthetic replay runs the pass before allocation and prints what lapsed:

```bash
python simulation/timeline_emitter/run_replay.py --as-of 2027-03-02T00:00:00Z
```

The European mRNA slot's evidence lapsed on 1 March, so the replay reports it
`AVAILABLE -> EXPIRED` and then the mRNA candidate as unallocated. Decay uses
the allocator's expiry boundary, so it never changes an allocation; it turns a
silent skip into a recorded status. `--no-decay` skips the pass and
`--warn-days` sets the warning horizon.

## Running it in the runtime

Both buses reject events older than the current state without changing it. The
rejection reason is `late_decay_tick` for a stale tick, `out_of_order_event` for
a stale commitment update and `invalid_event` for malformed input. Replaying an
already processed tick returns the stored result without a rejection.

The synthetic scenario engine (`services/agent_runtime`) runs the same pass as
an event. A `DecayTick` carries the scenario, an `as_of` instant and the
warning horizon. Its `event_id` is a digest of those three fields, so the same
tick published twice is one event. The engine handles it on the same path as a
commitment update:

- It checks the scenario, the 100-day horizon and ordering (a tick earlier
  than the engine's current state is rejected), then runs `decay_slots` on the
  stored slots at `as_of`. A tick carries no attestations, so this path still
  reads `evidence_expires_at` only.
- Only the status of each slot that decay moved to `EXPIRED` changes. Slot
  order and every other field stay as they were.
- The new state and a result (transitions, warnings, allocations before and
  after) are committed to SQLite in one transaction, before the Redis message
  is acknowledged. A redelivered or replayed tick returns the stored result and
  runs nothing twice. `ScenarioEngine.decay_transitions()` lists every audit
  record in commit order.
- A tick creates no proposal, even when a candidate loses its allocation over
  the elapsed time. The result reports it in `newly_unallocated_candidates`
  for a person to act on.

`services/agent_runtime/scheduler.py` publishes ticks onto the in-memory or
Redis bus. Ticks fall on a fixed grid, `anchor + k * interval`, up to an
optional end. Each poll publishes every grid instant at or before the clock's
reading that it hasn't published yet. What gets published depends on the grid
and the clock reading, not on how often the scheduler polls. The clock is
injected: tests and the demo use the scenario clock. A restarted scheduler
republishes from the anchor, and the engine treats those ticks as duplicates.

```bash
python simulation/commitment_change/run_demo.py --decay-every 7
```

With ticks every 7 simulated days, the day-35 tick moves `slot_beta` from
`AVAILABLE` to `EXPIRED`. Its evidence lapsed on day 30. The allocations at
each checkpoint are the same as without ticks. See the
[commitment-change demo](commitment-change-demo.md).

## Rules

Evaluated at an explicit `as_of`. Naive times are UTC. Evidence that expires
exactly at `as_of` counts as expired, the same boundary the allocator uses (a
test pins that the two agree).

| Slot status | Binding instant lapsed? | Result |
|---|---|---|
| `AVAILABLE` or `RESERVED` | yes, and the slot's `evidence_expires_at` is the earlier instant | becomes `EXPIRED`, audit record `EVIDENCE_EXPIRED` |
| `AVAILABLE` or `RESERVED` | yes, and a verified attestation's `valid_until` is strictly earlier | becomes `EXPIRED`, audit record `ATTESTATION_EXPIRED` (the record also keeps the attestation end) |
| `AVAILABLE` or `RESERVED` | no, but the binding instant lapses within the warning horizon | unchanged, warning `EXPIRING_SOON` |
| `AVAILABLE` or `RESERVED` | no, but the binding instant lapses before the slot's window ends | unchanged, warning `VALIDITY_ENDS_BEFORE_WINDOW` |
| `MAINTENANCE` or `CONFLICT_FLAGGED` | yes | unchanged, warning `EXPIRED_EVIDENCE_STATUS_RETAINED` |
| `EXPIRED` | no (evidence renewed) | unchanged, warning `RENEWED_EVIDENCE_ON_EXPIRED_SLOT` |
| `EXPIRED` | yes | unchanged |
| any | a supplied attestation does not verify | expiry unchanged, warning `ATTESTATION_NOT_VERIFIED` |

The binding instant is `evidence_expires_at`, unless the caller supplied an
attestation that verifies and its `valid_until` is earlier. The earlier one
wins. A later attestation does not extend the commitment. Verification uses
`verify_evidence` with the window check off, so an attestation that has
reached `valid_until` is still a verified statement whose end can be read.
Unknown key, revoked key, a signature that does not match, a statement for a
different evidence hash, and an attestation that is not yet valid are not
applied. An equal end keeps `EVIDENCE_EXPIRED`: the attestation did not pull
the lapse earlier.

Design choices:

- **People's statuses win.** `MAINTENANCE` and `CONFLICT_FLAGGED` are set by
  people, so decay never overwrites them. It only reports that their evidence
  lapsed too.
- **Expiry is one-way.** Decay never restores an expired slot, even when its
  evidence has been renewed. A person brings the capacity back through a new
  commitment record. A machine can take capacity off the board, but it can't
  put it back on.
- **Allocations are recorded, not released.** When an allocated slot expires,
  the audit record names the candidate it was holding. Decay doesn't release
  the allocation or reassign the candidate; that remains a human decision.
- **The earlier end wins.** A verified attestation can move the lapse earlier.
  It cannot move it later. An attestation that fails verification is a warning
  and leaves `evidence_expires_at` as the only clock.

The pass is pure (it never changes its inputs), deterministic (output is
sorted by slot id) and idempotent (running it on its own output gives no new
transitions). Every result carries `human_authorization: false` and
`independent_evidence_verification: false`.

## What it does not do

- It doesn't prove that a commitment is true. When the caller supplies signed
  attestations and a key registry, it verifies each signature
  (`verify_evidence` in `services/connector_contract/signatures.py`; synthetic
  Ed25519 keys only, see
  [signed attestations](connector-contract.md#signed-attestations)) and uses
  the earlier of `evidence_expires_at` and a verified attestation's
  `valid_until`. An attestation that fails verification is ignored for the
  expiry calculation and reported as `ATTESTATION_NOT_VERIFIED`; it never
  extends a commitment. Without attestations, decay still reads
  `evidence_expires_at` only. A valid signature shows that a registered key
  signed the statement, not that the attested fact is true, and
  `independent_evidence_verification` stays false. The keys in this
  repository are synthetic and publicly derivable.
- It isn't a production service. The synthetic runtime runs it when a decay
  tick arrives, and the scheduler below publishes ticks on a clock the caller
  supplies, but nothing runs continuously and nothing is deployed. The
  commitment-change demo enables ticks only with `--decay-every`.
- It doesn't contact partners to ask for reconfirmation, and it creates no
  actions, even in the runtime. A warning is information for a person, and so
  is a candidate reported as newly unallocated after a tick.
- It covers the original allocator's capacity slots only. Reservations in the
  strict planner carry no evidence of their own (the resources they use do),
  so they don't decay here.
