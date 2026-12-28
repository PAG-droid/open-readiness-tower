# OpenReadiness: Architecture and code-generation guidance

Read [AGENTS.md](AGENTS.md) for shared repository instructions, development
commands, validation requirements, and contribution conventions. Read
[README.md](README.md) and [docs/architecture.md](docs/architecture.md) before
changing behavior.

The following non-goals, reference baseline, and roadmap govern all code
generation and pull requests. Keep these sections synchronized with README.md.
Map behavior changes to a roadmap phase, preserve the 100-day medical
countermeasure reference baseline, and document implementation limits. Do not
silently expand scope or represent future safeguards as implemented.

## What OpenReadiness Is NOT (Non-Goals)

To preserve architectural clarity, OpenReadiness explicitly avoids the following patterns:

- **NOT an Interactive Chatbot**: Agents are event-driven, schema-bounded background workers that ingest documents, audit evidence, and emit structured JSON records. They are not conversational chat assistants.
- **NOT an LLM Decision-Maker**: Language models are strictly confined to unstructured ingestion and summarization. Solvers (Google OR-Tools) handle mathematical allocations, graph databases enforce dependency constraints, and accountable humans retain sole authority over all operational, policy, and funding decisions. One narrow exception, in the simulation only: a language model may role-play a *synthetic* partner's answer to a data-sharing request, in `simulation/behaviour/llm_policy.py`. It sees only archetype and sampled parameters, every answer passes the same rule validator as the rule-based policy (raw records never leave a node; no climb without a return and funded running cost), CI replays recorded answers with no network or key, nothing in `services/` or `packages/` may import it, and its outputs never move a readiness metric or compute an allocation.
- **NOT a Centralized Data Lake**: Participating partner organizations (manufacturers, clinical trial networks, regulators) do not pool proprietary operational data into a central repository. The system queries decentralized edge endpoints (Vault Connectors) and stores only SHA-256 cryptographic hashes, verification timestamps, and validity expiration metadata.
- **NOT a Generic Workflow Manager**: The system is purpose-built around a deterministic 6-stage finite state machine (`PROPOSED -> APPROVED -> ACCEPTED -> EXECUTING -> COMPLETED -> VERIFIED`) that requires cryptographic proof verification before any task can be marked `VERIFIED`.

**Implementation status:** These are required architectural boundaries, not claims
that every safeguard is implemented. The current FSM checks for a nonempty
evidence string and records transitions in memory; it does not authenticate
actors. With the evidence record's verification guard attached, `VERIFIED` also
requires operational provenance and an Ed25519-signed attestation of the
evidence that verifies against a key registry. Only synthetic, publicly
derivable keys exist in this repository, and operational rows are disabled
outside tests. A valid signature shows that a registered key signed the
payload, not that the attested fact is true. Vault Connectors, a graph
database, and a general agent runtime are not yet implemented. A bounded
fixed-template synthetic ingestion worker is available. A SHA-256
hash alone does not establish authenticity or operational readiness. See
[architecture and implementation status](docs/architecture.md).

## Domain Scope & Reference Baseline

While OpenReadiness is architected as a domain-agnostic control tower for complex multi-entity crises, the **primary reference benchmark for synthetic data, unit tests, and simulation scenarios is rapid medical countermeasure response under a 100-day operational timeline**:

- **Upstream Inputs**: Biological threat intelligence, sequence-matched vaccine/therapeutic candidate platforms, target dose requirements, and required bioreactor volumes.
- **Downstream Resources**: Global manufacturing bioreactor slots (mRNA, viral vector, recombinant protein), cold-chain transit envelopes, regulatory submission dossiers, and clinical trial network readiness.
- **Core Constraint Challenge**: Preventing capacity collisions (double-booking of shared facilities) and surfacing expired commitments before crisis activation.

The 100-day timeline defines the reference benchmark for development; the current
synthetic replay does not yet validate an end-to-end 100-day response or all of
these resource domains. The original allocator prevents reuse of a single slot
and excludes expired evidence metadata. The separate readiness benchmark also
checks fixed windows, shared equipment, existing reservations, and cold-storage
dependencies when explicit resource identities and required inputs are supplied.
Neither path independently verifies evidence or authorizes operations.

## 3-Phase Engineering Roadmap

Phase 1 checkmarks indicate implemented prototype components, not completion of
all architectural safeguards or validation of operational readiness.

### Phase 1: Core Deterministic Baseline (Current)

- [x] Pydantic v2 schemas for candidates, manufacturing capacity slots, and agent manifests (`packages/schemas`).
- [x] Deterministic 6-stage finite state machine (FSM) enforcing auditable action lifecycles (`packages/fsm_engine`).
- [x] Google OR-Tools Mixed-Integer Linear Programming (MILP) solver for bioreactor slot allocations (`services/constraint_solver`).
- [x] Runnable chronological outbreak replay harness (`simulation/timeline_emitter`).

### Phase 2: Ingestion Agents & Event-Driven Bus (Next Milestone)

**Partial implementation:** The commitment-change demonstration connects
allowlisted mock CMO documents to validated events, Redis Streams, deterministic
allocation, and durable `PROPOSED` actions. Candidate-event streaming, general
regulatory/contract ingestion, and the remaining dependencies below are still open.
See [the demonstration and its limits](docs/commitment-change-demo.md).

The [readiness benchmark](docs/readiness-benchmark.md) adds a separate strict
fixed-window planner and a browser-readable synthetic report. It checks equipment
collisions, existing commitments, cold-storage capacity/temperature, opt-in
formulation and fill-finish steps, stated transit legs between facilities, stated
drug-substance holds, and explicit unknowns. Event-runtime integration of this planner, and general dependency graphs remain open. This report is not the Phase 3 dashboard.

A synthetic simulation layer (design Part VI) now runs alongside the planner:
scenario generation, virtual partners, a discrete-event network model separating
true from attested state, critical-path and single-point-of-failure analysis,
a Monte-Carlo runner with a simulation register and sensitivity analysis, an
append-only evidence record that keeps simulated results out of the readiness
metric, the five operating states, rule-based and replay-only language-model
partner behaviour, a scripted mock Day-0 exercise with rubric scoring and an
after-action review, and nine deterministic agent groups that read and propose
through a simulation-mode MCP server. A standalone ["how many days?" page](docs/query.html)
answers, per synthetic scenario, how many days to a first GMP lot, from which
sites and what is blocking, with the agents' proposals as a decision queue. A
local [control dashboard](docs/dashboard.md) lets a person approve or decline those
proposals as recorded, simulated exercise decisions. Every output is synthetic, uncalibrated and labelled
simulated; none is a forecast or real capacity. See
[architecture and implementation status](docs/architecture.md).

- [ ] Connect Redis/NATS event bus to stream candidate intervention payloads to workers.
- [ ] Implement bounded agent runtime manifests (`services/agent_runtime`) to parse mock regulatory filings and CMO contracts into structured `ActionRecord` payloads.
- [ ] Add cold-chain storage and formulation dependency checks to the constraint solver. (Partial: the strict fixed-window planner checks cold storage and opt-in formulation and fill-finish steps on dedicated lines; stated transit legs between facilities (timing, temperature envelope, evidence; no lane capacity or geography); stated drug-substance holds in cold storage between steps (stability limit, temperature, volume, facility). The original allocator applies the same checks, with lines exclusive and cold storage cumulative across candidates, only when given the opt-in `dependencies` argument; by default it does none of these.)
- [x] Expand synthetic fixtures with multi-pathogen outbreak timelines and disruption injects (synthetic scenario generator, network-model shocks, mock Day-0 injects; archetype labels only).

### Phase 3: Zero-Trust Federated Proofs & Control Dashboard

- [ ] Implement Vault Connector edge adapters calculating and verifying SHA-256 evidence hashes. (Partial: a public [partner connector contract](docs/connector-contract.md) with a conformance suite, a synthetic reference connector, and Ed25519-signed synthetic attestations verified against a key registry with rotation and revocation exist; real connectors, partner-held keys, key distribution and authentication do not.)
- [ ] Automated cryptographic decay engine (marking unconfirmed reservations as `EXPIRED`). (Partial: a deterministic [commitment-decay pass](docs/commitment-decay.md) marks capacity slots whose commitment evidence has lapsed as `EXPIRED`, with an audit record per transition and warnings for commitments about to lapse; it reads `evidence_expires_at` and, when the caller supplies one, a verified attestation's earlier validity end (a failed signature never extends the slot), never overwrites a status a person set, never restores an expired slot, and runs as a step of the synthetic replay; the synthetic runtime can also run it as a durable, idempotent decay-tick event published onto the Redis or in-memory bus by a deterministic scheduler (opt-in in the commitment-change demo with `--decay-every`); there is no production scheduling service.)
- [ ] Web-based operational readiness dashboard (`apps/control-dashboard`) for human decision queues and supply chain graph visualization. (Partial: a local, synthetic exercise dashboard with a role-gated decision queue, a critical-path graph and a first-cut Day-0 supply-chain view of sites, stages and material shocks exists; authentication, per-site material routing and live network-model state do not.)

In Phase 3, "decay" means expiration of evidence validity or commitments, not
expiration of a SHA-256 digest. The allocator's evidence-expiry filter skips
lapsed slots at run time; the separate decay pass records the lapse as an
`EXPIRED` status with an audit trail. Checking a supplied signature shows that a registered key signed that statement; it does not show that the attested fact is true.
