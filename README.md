# OpenReadiness: Operational Control Tower for Complex Crises

[![CI](https://github.com/PAG-droid/open-readiness-tower/actions/workflows/ci.yml/badge.svg)](https://github.com/PAG-droid/open-readiness-tower/actions/workflows/ci.yml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
[![Python: 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)](https://www.python.org/)

OpenReadiness is an open-source project for continuously checking and coordinating
operational readiness across partner networks before and during complex crises.
It aims to replace static preparedness scorecards with inspectable evidence,
dependency mapping, capacity conflict detection, and accountable action tracking.

**Status: early prototype.** This repository contains data schemas, a deterministic
capacity allocator, a six-state action engine, and synthetic replays. A bounded
Phase 2 demonstration now parses mock commitment documents, processes Redis
events, and persists results and human-review proposals in SQLite. Federated
evidence verification and production agent execution remain planned.
See [architecture and implementation status](docs/architecture.md) for boundaries.

**Explore the new [interactive readiness benchmark](https://PAG-droid.github.io/open-readiness-tower/):**
six synthetic cases cover shared equipment, existing reservations, timing,
cold-storage dependencies, and missing evidence. [Reproduce the results](docs/readiness-benchmark.md).

## Join the project

We welcome Python developers, optimization specialists, and preparedness
practitioners. You can contribute code, tests, documentation, or synthetic
scenarios.

- **New to the project?** [Pick a good first issue](https://github.com/PAG-droid/open-readiness-tower/contribute).
- **Want a larger task?** [Browse help-wanted issues](https://github.com/PAG-droid/open-readiness-tower/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22help%20wanted%22).
- **See it work:** [Follow the short synthetic demo](docs/demo.md).
- **Review a changing commitment:** [Run the 100-day scenario](docs/commitment-change-demo.md) and [challenge its assumptions](docs/reviewer-guide.md).
- **See which assumptions matter most:** [What moves the 100-day answer](docs/what-moves-the-answer.md) ranks every opt-in lever on the same simulated replicates.
- **Ask a question or propose a scenario:** [Join Discussions](https://github.com/PAG-droid/open-readiness-tower/discussions).

Every starter issue has acceptance criteria and pointers to the relevant files.
Read [CONTRIBUTING.md](CONTRIBUTING.md), comment on an issue to claim it (the
maintainer assigns it to you, normally within a day), and submit a focused pull
request. Tasks come in three levels: `good first issue`, `intermediate` and
`design discussion`. Every merged contribution is credited in the CHANGELOG and
in [CONTRIBUTING.md](CONTRIBUTING.md#contributors). Domain feedback is welcome
without coding.

The scenario-authoring form from the [contribution challenge](docs/contribution-challenge.md)
(29 November to 12 December 2026) still works: change one input, export a small
scenario proposal, and validate it with
`python simulation/readiness_benchmark/contribution.py scenario-proposal.json`.

## Design principles

1. Verify operational evidence and its freshness instead of relying on self-assessment.
2. Use bounded agents to parse unstructured inputs and deterministic algorithms
   for scheduling, capacity calculations, and resource allocation.
3. Keep proprietary source evidence with partner institutions; exchange proof
   metadata through a future federated verification network.
4. Track actions through `PROPOSED -> APPROVED -> ACCEPTED -> EXECUTING -> COMPLETED -> VERIFIED`.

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

## Quickstart

Requires Python 3.12 or newer and Git. CI exercises Python 3.12 and 3.13.

```bash
git clone https://github.com/PAG-droid/open-readiness-tower.git
cd open-readiness-tower
python -m venv .venv
```

Activate the environment in PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

Or on macOS/Linux:

```bash
source .venv/bin/activate
```

Install all local packages and test dependencies, then run the checks:

```bash
python -m pip install -r requirements-dev.txt
python -m pip check
python -m pytest
python simulation/timeline_emitter/run_replay.py
python simulation/readiness_benchmark/run_benchmark.py
```

Then take the [ten-minute walkthrough](docs/walkthrough.md), which runs every
simulation layer once and ends at the "how many days?" answer:

```bash
python simulation/tour.py
```

The replay uses synthetic data and should allocate two candidates, advance their
actions through APPROVED and ACCEPTED, and exit successfully. Fixture evidence
strings are placeholders, not verified cryptographic proofs.

Choose a disruption scenario or override the evaluation time:

```bash
python simulation/timeline_emitter/run_replay.py --fixture simulation/fixtures/capacity_shortage.json
python simulation/timeline_emitter/run_replay.py --fixture simulation/fixtures/platform_mismatch.json
python simulation/timeline_emitter/run_replay.py --as-of 2030-01-01T00:00:00Z
```

Expected allocation/unallocated counts are 1/1 for shortage, 0/1 for mismatch,
and 0/2 for the expired-evidence override. Included fixtures use a fixed
`evaluation_time`; `--as-of` overrides it. Without either, the solver uses the
current UTC clock. Naive allocation timestamps are interpreted as UTC. See the
[demo guide](docs/demo.md) for details and implementation limits.

## Containers

With Docker running:

```bash
docker compose run --build --rm constraint-worker
docker compose down
```

The worker runs the original one-shot replay. To run the commitment-change
demonstration through Redis Streams:

```bash
docker compose run --build --rm commitment-demo
docker compose down
```

Without Docker, run `python simulation/commitment_change/run_demo.py` for the
offline version. Expected allocated counts are **2 → 1 → 2 → 2** at days 0, 30,
45, and 100, with one action remaining `PROPOSED`. Reports are written under
`artifacts/commitment-change/`. See the [walkthrough](docs/commitment-change-demo.md).

## Repository layout

See [CONTRIBUTING.md#where-things-live](CONTRIBUTING.md#where-things-live) for the detailed component-to-doc map.

```text
.github/                        CI, ownership, issue and pull request templates
AGENTS.md                       Shared instructions for coding assistants
CONTRIBUTING.md                 Contributor workflow and detailed code map
packages/schemas/               Pydantic data contracts and simulation random streams
packages/fsm_engine/            Six-state action engine and operating-state machine
services/constraint_solver/     OR-Tools capacity allocator and critical-path analysis
services/agent_runtime/         Bounded synthetic ingestion and event processing
services/evidence_record/       Append-only SQLite evidence ledger and hard rule
services/connector_contract/    Partner connector contract models and conformance suite
services/commitment_decay/      Marks capacity slots EXPIRED when evidence or an earlier verified attestation lapses
apps/control-dashboard/         Local exercise dashboard, decision queue and views
simulation/agents/              Nine deterministic agent groups over simulation MCP
simulation/assumption_sets/     Opt-in alternative assumption sets (literature-informed priors)
simulation/behaviour/           Rule-based and replay-only LLM partner behaviour policies
simulation/calibration/         Calibration data contract and synthetic backtest harness
simulation/commitment_change/   100-day commitment-change demonstration
simulation/day0/                Mock Day-0 exercise, rubric scoring and after-action review
simulation/examples/            Standalone synthetic example scripts
simulation/fixtures/            Synthetic input data and archetype fixtures
simulation/mcp_server/          Simulation-mode MCP server (read and propose only)
simulation/monte_carlo/         Stratified Monte-Carlo runner, replay and sensitivity
simulation/partner_connector/   Reference partner-side connector for one synthetic site
simulation/query/               Standalone "how many days?" query page builder
simulation/readiness_benchmark/ Strict planning benchmark and report generator
simulation/register/            Simulation parameter register and drift checker
simulation/scenarios/           Synthetic outbreak scenario generator
simulation/tests/               Simulation-layer regression and consistency tests
simulation/timeline_emitter/    Phase 1 outbreak replay runner
simulation/twin/                Virtual-partner federation, attestation, DES and operating states
docs/                           Architecture, specifications, walkthrough and decisions
```

## Collaboration

Maintained by [PAG-droid](https://github.com/PAG-droid). Contributions use feature
branches and pull requests to `main`; external contributors can fork the public
repository. See [CONTRIBUTING.md](CONTRIBUTING.md) for checks and working areas,
and [SECURITY.md](SECURITY.md) for private vulnerability reporting.

## License

[Apache License 2.0](LICENSE), as specified in the original project scaffold.
