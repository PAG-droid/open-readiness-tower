# Contributing to OpenReadiness

The project is maintained by [PAG-droid](https://github.com/PAG-droid). Bugs,
design discussions, documentation improvements, and focused pull requests are
welcome. For substantial changes, open an issue first to agree on scope.

## Start here

Most new work happens in the synthetic simulation layer. Before choosing a
task, set up the environment (see [Local setup](#local-setup)) and run the
ten-minute tour:

```bash
python simulation/tour.py
```

It runs every simulation layer once, in about ten seconds, and prints the
command to explore each one further. Then read the
[walkthrough](docs/walkthrough.md), which explains each step of the tour and
where it sits in the design. [Where things live](#where-things-live) maps each
component to its code and its documentation.

## Find your first contribution

Start with the [newcomer issues](https://github.com/PAG-droid/open-readiness-tower/contribute)
or the [help-wanted backlog](https://github.com/PAG-droid/open-readiness-tower/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22help%20wanted%22).
Each issue explains the problem, relevant files, acceptance criteria, and checks.

### Claiming a task

1. **Comment on the issue** with a one- or two-line plan before you start.
2. **The maintainer assigns the issue to you**, normally within a day. An
   assigned issue is taken; pick another one rather than opening a competing
   pull request.
3. **One claimed issue at a time** per person, so tasks stay available for
   others. Once your pull request is open, you may claim the next one.
4. **A claim lapses after seven days** with no pull request or update; the
   issue is then unassigned and free again. Say so in the issue if you need
   longer.

Pull requests are reviewed within about a day. Reviews ask for changes in
plain terms; small fixes such as a CHANGELOG conflict may be made by the
maintainer directly on your branch, and the review says so.

### Three levels of task

- **`good first issue`**: small, self-contained, one or two files, with the
  checks spelled out.
- **`intermediate`**: builds on a recently merged feature and touches the
  model or the runner; read the feature's PR and doc first.
- **`design discussion`**: an open modelling question. Comment with a proposal
  before writing code; the agreed proposal becomes an implementation issue.

Open simulation tasks are listed in
[docs/starter-issues-simulation.md](docs/starter-issues-simulation.md); the
earlier issue #24 asks for an independent reproduction of the readiness
benchmark.

### Credit

Every merged contribution is credited by name and pull request in the
CHANGELOG and in [Contributors](#contributors) below.

Try the [synthetic demo](docs/demo.md) to understand current behavior. Use
[Q&A](https://github.com/PAG-droid/open-readiness-tower/discussions/categories/q-a)
for setup questions and [Ideas](https://github.com/PAG-droid/open-readiness-tower/discussions/categories/ideas)
for design proposals and preparedness scenarios. Non-code contributions are welcome.

## Local setup

You can also contribute without a Python installation: open the
[interactive report](https://pag-droid.github.io/open-readiness-tower/), change
one synthetic input, and export a scenario proposal. The
[contribution challenge](docs/contribution-challenge.md) explains validation,
three starting tasks, and how to request help or acknowledgement.

Follow the virtual environment and installation instructions in README.md.
The project uses Pydantic v2, OR-Tools, the MCP Python SDK, and pytest. All
examples and fixtures must use synthetic data. The full test suite takes a few
minutes.

## Where things live

The simulation layer (design Part VI) runs alongside the planner. Every output
is synthetic, uncalibrated and labelled simulated. Paths are relative to the
repository root; a test checks that each one exists.

| Component | Code and fixtures | Explained in |
| --- | --- | --- |
| Newcomer tour | `simulation/tour.py` | [walkthrough](docs/walkthrough.md) |
| Distributions, named random streams, provenance | `packages/schemas/open_readiness_schemas/simulation.py` | [architecture](docs/architecture.md#current-prototype) |
| Scenario generator | `simulation/scenarios/generator.py`, `simulation/fixtures/scenario_axes.json` | [walkthrough step 1](docs/walkthrough.md#1-a-synthetic-outbreak-scenario) |
| Virtual partners | `simulation/twin/federation.py`, `simulation/fixtures/archetypes/` | [walkthrough step 3](docs/walkthrough.md#3-virtual-partners) |
| Attested-status adapter | `simulation/twin/attestation.py`, `simulation/fixtures/attestation_config.json` | [architecture](docs/architecture.md#current-prototype) |
| Critical path and single points of failure | `services/constraint_solver/critical_path.py`, `simulation/fixtures/activity_graphs/` | [architecture](docs/architecture.md#current-prototype) |
| Discrete-event network model | `simulation/twin/des.py`, `simulation/fixtures/twin_config.json` | [walkthrough step 4](docs/walkthrough.md#4-true-state-versus-attested-state) |
| Monte-Carlo runner | `simulation/monte_carlo/run_mc.py`, `simulation/fixtures/monte_carlo/` | [walkthrough step 5](docs/walkthrough.md#5-distributions-not-single-numbers) |
| Simulation register | `simulation/register/register.json`, `simulation/register/check.py` | [walkthrough step 5](docs/walkthrough.md#5-distributions-not-single-numbers) |
| Sensitivity analysis | `simulation/monte_carlo/sensitivity.py` | [architecture](docs/architecture.md#current-prototype) |
| Opt-in fill-finish reservation (acquisition lead time for capacity not pre-reserved; activation lag, reserved-failure what-if lever and reserved-backup mitigation for reserved capacity) and its comparison | `simulation/twin/des.py` (`FillFinishReservation`), `simulation/fixtures/fill_finish_reservation.json`, `simulation/monte_carlo/compare_fill_finish_reservation.py` | [literature priors](docs/literature-priors.md) section 4 |
| Opt-in alternative assumption sets (literature-informed priors) and their comparison | `simulation/assumption_sets/overlay.py`, `simulation/fixtures/assumption_sets/`, `simulation/monte_carlo/compare_assumption_sets.py` | [walkthrough step 6](docs/walkthrough.md#6-default-assumptions-versus-pandemic_observed), [literature priors](docs/literature-priors.md) |
| Opt-in authorisation step (review time as a milestone after the dossier) | `simulation/twin/authorisation.py`, `simulation/fixtures/authorisation_step.json` | [literature priors](docs/literature-priors.md#the-authorisation-step) |
| Opt-in site-licensure step (approval of a new site before its lots go to supply) | `simulation/twin/site_licensure.py`, `simulation/fixtures/site_licensure_step.json` | [literature priors](docs/literature-priors.md#the-site-licensure-step) |
| One comparison of all opt-in levers (one seed, common random numbers, ranked by change in the 100-day share) | `simulation/monte_carlo/compare_levers.py`, `simulation/tests/test_compare_levers.py` | [what moves the 100-day answer](docs/what-moves-the-answer.md) |
| Calibration data contract and backtest harness | `simulation/calibration/contract.py`, `simulation/calibration/backtest.py`, `simulation/fixtures/calibration/` | [calibration contract](docs/calibration-contract.md) |
| Evidence record and the hard rule | `services/evidence_record/ledger.py` | [walkthrough step 7](docs/walkthrough.md#7-the-hard-rule) |
| Operating states | `packages/fsm_engine/open_readiness_fsm/operating_state.py`, `simulation/twin/operating_states.py`, `simulation/fixtures/operating_policy.json` | [walkthrough step 2](docs/walkthrough.md#2-operating-states) |
| Rule-based behaviour policies | `simulation/behaviour/policy.py`, `simulation/behaviour/validator.py`, `simulation/behaviour/negotiation.py`, `simulation/fixtures/behaviour_policy.json` | [architecture](docs/architecture.md#current-prototype) |
| Language-model persona (replay-only) | `simulation/behaviour/llm_policy.py`, `simulation/behaviour/requalify.py` | [architecture](docs/architecture.md#current-prototype) |
| Mock Day-0 exercise | `simulation/day0/`, `simulation/fixtures/day0/` | [walkthrough step 8](docs/walkthrough.md#8-a-mock-day-0-exercise) |
| Decision load and burst-triage policies | `simulation/day0/decision_load.py`, `simulation/day0/compare_triage.py`, `simulation/fixtures/day0/decision_load.json` | [decision load](docs/decision-load.md) |
| Time cost of late or deferred decisions | `simulation/day0/decision_delay.py` | [decision load](docs/decision-load.md#time-cost-of-decision-delay) |
| Escalation wait of deferred decisions (sampled prior; sweep via `--escalation-sweep`) | `simulation/day0/decision_delay.py`, `simulation/day0/compare_triage.py`, `simulation/tests/test_escalation_wait.py` | [decision load](docs/decision-load.md#escalation-wait-sensitivity) |
| Per-role players (teams) and their comparison | `simulation/day0/team.py`, `simulation/day0/compare_teams.py`, `simulation/fixtures/day0/teams/` | [per-role players](docs/day0-teams.md) |
| Simulation MCP server | `simulation/mcp_server/server.py` | [MCP simulation server](docs/mcp-simulation.md) |
| Partner connector contract and conformance suite | `services/connector_contract/models.py`, `services/connector_contract/conformance.py` | [connector contract](docs/connector-contract.md) |
| Commitment decay: lapsed slots to `EXPIRED`, audit records, warnings | `services/commitment_decay/decay.py` | [commitment decay](docs/commitment-decay.md) |
| Reference partner-side connector (one synthetic site) | `simulation/partner_connector/server.py` | [connector contract](docs/connector-contract.md#two-kinds-of-server) |
| Signed attestations: synthetic keys, key registry, verification | `simulation/twin/signing_keys.py`, `services/connector_contract/signatures.py` | [connector contract](docs/connector-contract.md#signed-attestations), [evidence record](docs/evidence-record.md) |
| Nine agent groups | `simulation/agents/`, `simulation/fixtures/agents/` | [walkthrough step 9](docs/walkthrough.md#9-nine-agent-groups-over-mcp) |
| "How many days?" query page | `simulation/query/build.py`, `docs/query.html` | [walkthrough step 10](docs/walkthrough.md#10-how-many-days) |
| Local dashboard, roles, critical-path and supply-chain views | `apps/control-dashboard/server.py`, `simulation/fixtures/dashboard/roles.json` | [dashboard](docs/dashboard.md) |

## Rules for simulation changes

These rules keep simulated results honest and reproducible. CI enforces most
of them, and reviewers check the rest.

- **Synthetic data only.** Fixtures use archetype labels, illustrative units
  (`illustrative_batch`), synthetic ids (`VP-NN`, `synthetic_...`) and
  illustrative regions. Never add a real partner, real capacity figure, real
  pathogen detail, or confidential record.
- **Scenario content.** Pathogens appear only as a coarse archetype label
  from the closed set (for example `paramyxovirus_like`), with novelty and
  timing. Never add a real pathogen or strain name, a sequence or accession
  number, any biological property of a pathogen, enhancement or acquisition
  information, real outbreak intelligence, or real facility locations or
  security details, in code, fixtures, prompts, tests, docs or discussion.
  Reviewers assess the combined set, not each piece. Read the
  [scenario content policy](docs/scenario-content-policy.md); a CI test
  (`simulation/tests/test_scenario_content_policy.py`) scans for the
  machine-checkable part.
- **Register every numeric assumption.** Each scenario axis, archetype field,
  activity duration or dependency, network-model, adapter, behaviour or
  operating-policy value has an entry in `simulation/register/register.json`
  with its source, calibration status and the SHA-256 of its value. After you
  change or add such a value, run the check:

  ```bash
  python simulation/register/check.py
  ```

  It names every parameter that is missing or changed since registered. When
  the change is intended, update the register on purpose and commit it with
  your change:

  ```bash
  python simulation/register/check.py --write
  ```

  `--write` adds new entries as `uncalibrated` and resets a changed entry to
  `uncalibrated`; a calibration never survives a change of value. Only
  `check.py --calibrate RECORD.json` marks an entry `calibrated_against_pilot`,
  under a validated calibration record
  ([calibration contract](docs/calibration-contract.md)); never set it by hand,
  and never commit a calibration built from real partner data. Explain the
  new value's source in the pull request. The Monte-Carlo runner refuses to
  start while the register is out of date.
- **Keep runs deterministic.** Draw every random value from a named stream
  (`RandomStreams(base_seed, replicate).stream("name")` in
  `open_readiness_schemas.simulation`), never from the global `random` module
  or the clock. Give each new source of randomness its own stream name, so
  existing draws do not shift. The same seed and inputs must give
  byte-identical outputs; keep wall-clock timing out of reports.
- **Rebuild published artefacts deliberately.** CI fails when a checked-in
  artefact no longer matches its generator. If your change is meant to alter
  one, rebuild it, review the diff, and say why in the pull request:

  | Artefact | CI check | Rebuild |
  | --- | --- | --- |
  | `docs/query.html` | `python simulation/query/build.py --check docs/query.html` | `python simulation/query/build.py --out docs/query.html` |
  | `docs/index.html` (readiness benchmark report) | `python simulation/readiness_benchmark/run_benchmark.py --check-site docs/index.html` | `python simulation/readiness_benchmark/run_benchmark.py`, then copy `artifacts/readiness-benchmark/index.html` to `docs/index.html` |
  | Agent-group test set, `simulation/fixtures/agents/expected/` | `python simulation/agents/run_groups.py --check` | `python simulation/agents/run_groups.py --write-expected` |

  Changes to the network model, scenario axes or agent groups usually change
  the query page and the agent-group test set. Re-recording is a decision, not
  a way to make CI pass: confirm that each difference is the one you intended.
- **The hard rule.** No simulated result may move a readiness metric. The
  evidence record (`services/evidence_record/ledger.py`) enforces this: the
  readiness metric reads only `operational` rows, and an action reaches
  VERIFIED only when its proposal and evidence are operational. Record
  simulator output as `simulated` rows with a scenario id. Never enable
  operational rows outside tests, and never add a path that lets simulated
  output reach the metric or approve, accept, execute or verify an action.
  Agent groups and MCP tools only read and propose.
- **Language-model code stays in one file.** Under decision T1 (2026-12-21) a
  language model may act only as a synthetic partner, in
  `simulation/behaviour/llm_policy.py`, behind the rule validator. Tests and CI
  replay stored answers with no network or credentials. Nothing in `services/`
  or `packages/` may import it or the model SDK; an import-boundary test checks
  this. Do not add language-model calls anywhere else, and never let one
  compute an allocation or a schedule.
- **Keep synchronized sections in step.** The non-goals, reference baseline
  and roadmap sections are duplicated in README.md and CLAUDE.md. If you change
  one, change the other in the same pull request. When a capability changes,
  update `docs/architecture.md` and the roadmap, and keep unimplemented items
  unchecked.
- **Keep the tour and walkthrough working.** If you add or rename a command
  that the tour prints, update `docs/walkthrough.md`; a test checks that every
  tour command appears there.

## Pull request workflow

1. Fork the repository, or clone it directly if you have write access.
2. Create a branch: `git switch -c feat/short-description` (or `fix/...`, `docs/...`).
3. Make a focused change and add regression tests for changed behavior.
4. Run `python -m pytest` and the replay command documented in README.md. For
   simulation changes, also run `python simulation/tour.py` and the checks in
   [Rules for simulation changes](#rules-for-simulation-changes).
5. Open a pull request against `main`, explaining the problem, change, roadmap
   phase, and checks.
6. Respond to review and keep CI passing. A maintainer merges the pull request.

Keep scheduling and resource allocation deterministic. Each action transition
must retain validation and an audit record. Add a line under "Unreleased" in
CHANGELOG.md for user-visible changes. Read AGENTS.md and docs/architecture.md
for the current implementation boundaries.

## Areas for contribution

- Constraint optimization and allocation validation.
- Data schemas and evidence protocols.
- Action lifecycle validation and independent verification.
- Synthetic simulations and disruption scenarios: archetypes, Day-0 injects
  and players, sensitivity studies, and tests for the network model.
- Bounded agent manifests and unstructured-input parsing.
- Documentation of the simulation layer for newcomers and domain reviewers.

## Contributors

Thank you to everyone who has contributed to OpenReadiness:

- [@rishav-raj-genx](https://github.com/rishav-raj-genx): #15, the first external contribution.
- [@abubokkor-cse](https://github.com/abubokkor-cse): #66-#77 (tests, docs, a Day-0 player and a tour step), #90 (the ninth virtual-partner archetype), #91 and #93 (follow-on lot contention for fill-finish capacity).
- [@AndresBarriosProgramacion26](https://github.com/AndresBarriosProgramacion26): #99 (register source citations must point to existing files).
- [@gardemia-desing](https://github.com/gardemia-desing): #115 (two Day-0 teams, and the finding that the exercise cannot yet catch a careless quality or regulatory lead), #140 (Day-0 false-readiness test items for each desk), #152 (tie-aware ranks in the lever table), #157 (a pending authorisation named in the horizon blockers).
- [@llnzfr](https://github.com/llnzfr): #121 (allocation-policy comparison across seeds, and the finding that the seed-7 policy order is not stable).
- [@moaedsamer](https://github.com/moaedsamer): #126 (tie-aware competition ranks in the cross-seed policy comparison).
- [@AndrewDisco](https://github.com/AndrewDisco): #130 (`--seeds` for the lever ranking, reproducing the five-seed table exactly).
- [@Aditya27-02](https://github.com/Aditya27-02): #146 (late decay ticks told apart from invalid runtime events).
- [@Mannerless](https://github.com/Mannerless): #148 (a tour step comparing default assumptions with `pandemic_observed`), #149 (the fill-finish acquisition wait on the critical path), #150 (commitment decay reads signed-attestation expiry), #155 (an activation lag for reserved fill-finish capacity), #159 (a what-if chance that reserved fill-finish capacity fails to activate), #161 (reserved backups, with the spare capacity held counted on every row), #168 (reserved sites in the same illustrative region failing together), #170 (spare backups when several programmes compete, with the days gained and lost across the network).

The maintainer adds each new contributor here when their first pull request
merges.

## Community expectations

Be respectful, constructive, and specific. Critique ideas, support claims with
evidence, and respect privacy. The maintainer may moderate abusive interactions.
Contributions are provided under the repository's Apache License 2.0.

Report vulnerabilities using the private process in SECURITY.md.
