# What happens when a commitment expires?

This Phase 2 demonstration follows two synthetic medical-countermeasure programs
over a 100-day scenario clock. It tests a narrow question: when an observed
commitment changes, can the system identify the lost allocation and retain a
proposal for an accountable human to review?

## Reproduce it

After the README installation steps:

```bash
python simulation/commitment_change/run_demo.py
```

This default uses an in-memory transport, with SQLite for durable scenario results.
To exercise actual Redis Streams, with Docker running:

```bash
docker compose run --build --rm commitment-demo
docker compose down
```

Alternatively set `REDIS_URL` to a running development Redis instance and use
`python simulation/commitment_change/run_demo.py --transport redis`.
Use only a trusted development service with synthetic inputs. Compose exposes no
Redis host port. Authentication, TLS, retention policies, and production deployment
are outside this demonstration. Never commit a Redis URL containing credentials.

Each invocation creates `artifacts/commitment-change/<run-id>/` containing:

- `report.json`: structured checkpoints, input digests, event results, and proposals.
- `summary.md`: a short human-readable result.
- `state.sqlite3`: atomic scenario state, event results, and proposed actions.

Run directories are ignored by Git. The CLI deliberately creates a new scenario
instance each time; it does not resume an earlier run. Tests separately exercise
database reopen and pending-message recovery with the same consumer identity.

## Expected observations

| Checkpoint | Allocated | Unallocated | Observation |
| --- | ---: | ---: | --- |
| Day 0 | 2 | 0 | Both programs have eligible slots. |
| Day 30 | 1 | 1 | A mock document shortens `slot_beta` validity to the evaluation instant. |
| Day 45 | 2 | 0 | Another mock document makes `slot_backup` eligible. |
| Day 100 | 2 | 0 | Both allocations remain feasible under the modeled checks. |

The day-30 change creates one `PROPOSED` action owned by
`synthetic_readiness_officer`. The later recovery does not approve or close it.
One duplicate event reuses its stored result. One malformed event is rejected.
No human authorization or independent evidence verification occurs.

### Optional: decay ticks

```bash
python simulation/commitment_change/run_demo.py --decay-every 7
```

`--decay-every DAYS` (off by default) adds a deterministic scheduler that
publishes a commitment-decay tick every `DAYS` simulated days onto the same
transport, up to day 100. With `7`, the day-35 tick moves `slot_beta` to
`EXPIRED`, recording the lapse the day-30 document caused. The checkpoints
and the single proposal are unchanged. Ticks create no proposals.
`report.json` gains a `decay` block with the tick count and the transition
audit records. Without the option, output is unchanged. See
[commitment decay](commitment-decay.md#running-it-in-the-runtime).

Fixtures live in `simulation/fixtures/commitment_change/`. Both documents use a
fixed text template, with allowlisted paths and fields. The parser checks document
size, manifest permissions, schema, and a cooperative elapsed-time budget. It is
not an LLM, general contract reader, or process security sandbox.

## Delivery and audit behavior

The pipeline is mock document → validated `CommitmentUpdate` → Redis Stream →
deterministic solver → SQLite event result and `ActionRecord` proposal. A source
SHA-256 digest identifies the input bytes; it does not authenticate the document.
The synthetic producer is trusted. Incoming event digests are not checked against
an independent evidence source.

One ordered consumer processes each scenario. SQLite commits state, result, and
proposal together before Redis acknowledgement. Replaying a committed event after
an acknowledgement failure returns the stored result. Reusing an event ID with
different fields is rejected. Unknown slots, wrong scenarios, out-of-order events,
and events outside the horizon are rejected without state changes. Unexpected
processing failures remain pending for retry by the same consumer.

Rejected deliveries retain a digest and fixed reason in the rejection stream;
the original input still exists in the source stream until retention removes it.
This is synthetic-only storage, not an implementation of federated confidentiality.
Multi-consumer failover, cross-system exactly-once delivery, cryptographically
tamper-proof audit storage, and operational authorization are not implemented.

Before/after reports compare consecutive observations, including elapsed time;
they do not establish that the document alone caused every allocation change.
The solver checks platform, volume, status, and expiry metadata. It does not model
manufacturing-window scheduling, cross-slot facility collisions, cold-chain or
formulation dependencies, regulatory decisions, or clinical readiness. The
100-day clock does not validate an end-to-end 100-day response.

## Recording and review

A two-minute terminal walkthrough can be generated with the optional recording
script (Pillow and `ffmpeg` required):

```bash
python -m pip install "Pillow>=11,<13"
python scripts/record_demo.py
```

The recording captures actual offline command output and labels the transport.
Redis behavior is checked independently by CI. See the
[reviewer guide](reviewer-guide.md) for concrete questions and reproduction reports.
