# Changelog

## 0.2.0 demonstration prerelease

A synthetic commitment-change scenario now shows how an expired manufacturing
commitment affects an allocation and creates a human-review proposal. A later
backup-slot update restores modeled feasibility without approving the proposal.

- Allowlisted fixed-template CMO ingestion with validated event contracts.
- Redis Streams delivery, pending-message retry by the same consumer, and SQLite
  transactions for event results, scenario state, and idempotent proposals.
- Day 0/30/45/100 checkpoints, structured reports, malformed-event rejection, and
  duplicate-delivery checks. The offline transport supports local walkthroughs.
- Regression tests, real Redis CI checks, a Compose demonstration, a recording
  script, and domain-review questions.

This is a partial Phase 2 implementation. General document ingestion, operational
authorization, dependency scheduling, federated proof verification, and production
failover remain future work. Source hashes identify bytes, not validity.

Thank you to [rishav-raj-genx](https://github.com/rishav-raj-genx) for the first
external contribution: empty-input solver tests in
[PR #15](https://github.com/PAG-droid/open-readiness-tower/pull/15).
