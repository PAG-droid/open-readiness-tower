# Starter tasks on the simulation layer

> **Posted.** Each task below is an open GitHub issue (#56 to #63), linked in
> its heading. Comment on the issue before you start. When an issue closes, the
> maintainer removes its task from this file.

Each task is small, uses synthetic data only, and can be checked by a command.
Before starting, run the tour (`python simulation/tour.py`), read
[the walkthrough](walkthrough.md), and read
[Rules for simulation changes](../CONTRIBUTING.md#rules-for-simulation-changes).
Every task ends with the full suite:

```bash
python -m pytest -q
```

---

## 1. Add a "freshness-only" scripted player to the Day-0 exercise ([#56](https://github.com/PAG-droid/open-readiness-tower/issues/56))

**Suggested labels:** `good first issue`

### Problem

The mock Day-0 exercise has three scripted players: `careful` (checks evidence
freshness and verification), `trusting` (checks neither) and `rubber_stamp`
(approves everything). There is no player that checks one safeguard but not the
other, so the tests do not show that both checks are needed. A player that
declines stale attestations but approves unverified self-reports should still
fail the exercise, because one reservation rests on a self-report from a site
that is truly offline.

### Relevant files

- `simulation/fixtures/day0/players/careful.json`, `trusting.json` (examples to copy)
- `simulation/day0/injects.py` (`Player` and `PlayerRule` schemas; the flags are `stale_evidence`, `unverified_self_report`, `shared_single_line`)
- `simulation/day0/rubric.py` (how each dimension is scored)
- `simulation/tests/test_day0.py` (add the test here)

### Acceptance criteria

- [ ] New fixture `simulation/fixtures/day0/players/freshness_only.json` with `player_id` `synthetic_player_freshness_only`, `synthetic_only: true`, and a `note` stating what it checks and what it does not.
- [ ] It declines `stale_evidence`, handles `shared_single_line` and the burst like `careful`, and has no rule for `unverified_self_report`.
- [ ] A test plays it on seed 7 and asserts that the exercise fails, that `false_readiness_detection` is the only zero dimension, and that the approved proposal behind the failure carries the `unverified_self_report` flag.
- [ ] `docs/walkthrough.md` step 6 mentions the new player in one sentence.

### Checks

```bash
python simulation/day0/run_exercise.py --seed 7 --player simulation/fixtures/day0/players/freshness_only.json
python -m pytest -q simulation/tests/test_day0.py
python simulation/tour.py
```

---

## 2. Document the evidence-record schema ([#57](https://github.com/PAG-droid/open-readiness-tower/issues/57))

**Suggested labels:** `good first issue`, `documentation`

### Problem

The append-only evidence record carries the hard rule (no simulated result may
move a readiness metric), but its schema is described only in the module
docstring of `services/evidence_record/ledger.py`. A contributor writing a new
simulated row, or a reviewer checking an exercise, has no page that lists the
row kinds, the provenance values, the hash chain and the guarantees.

### Relevant files

- `services/evidence_record/ledger.py` (the `SCHEMA` string, `Kind`, `EvidenceProvenance`, `LedgerRow`, `readiness_metric`, `verification_guard`, `verify_chain`)
- `services/evidence_record/test_ledger.py` (what is tested today)
- `docs/architecture.md` (the evidence-record paragraph), `docs/README.md` (documentation index)

### Acceptance criteria

- [ ] New page `docs/evidence-record.md` with: the columns of the `records` table and what each holds; the six row kinds (`run`, `replicate`, `evidence`, `proposal`, `transition`, `refused_verification`) and which code writes each; the three provenance values and the rule that `simulated` rows need a scenario id; how the SHA-256 chain is computed and checked; the three ways the hard rule is enforced; and that operational rows are disabled outside tests.
- [ ] Every claim is traceable to code or a test; the page states plainly what is not implemented (for example, no independent proof verification).
- [ ] Linked from `docs/README.md` and from the evidence-record paragraph in `docs/architecture.md`.
- [ ] No code changes.

### Checks

```bash
python -m pytest -q services/evidence_record simulation/tests/test_docs_consistency.py
```

---

## 3. Add a tour step for the operating states ([#58](https://github.com/PAG-droid/open-readiness-tower/issues/58))

**Suggested labels:** `good first issue`

### Problem

The newcomer tour runs eight layers, but not the five operating states
(routine readiness, enhanced assessment, standby, activated response,
recovery). A newcomer never sees how a scenario's warning escalates the
network, although the Day-0 exercise and the query page both depend on it.

### Relevant files

- `simulation/tour.py` (`STEPS` and the `step_*` functions)
- `simulation/twin/operating_states.py` (`load_policy`, `plan_from_scenario`)
- `simulation/tests/test_operating_states.py` (example calls)
- `simulation/tests/test_tour.py` (asserts the step count)
- `docs/walkthrough.md`

### Acceptance criteria

- [ ] A new `step_operating_states` generates the seed-7 scenario, derives its transitions with `plan_from_scenario(scenario, load_policy())`, and returns one line listing each transition as `day: FROM -> TO`, noting that the authorisers are synthetic ids, not human authorisations.
- [ ] The step sits after the scenario generator in `STEPS`, with a `more:` command that exists (for example `python -m pytest -q simulation/tests/test_operating_states.py`).
- [ ] `test_tour.py` expects nine steps; `docs/walkthrough.md` gains a matching section and its intro still says how long the tour takes.
- [ ] The tour still finishes in well under a minute.

### Checks

```bash
python simulation/tour.py
python -m pytest -q simulation/tests/test_tour.py simulation/tests/test_operating_states.py
```

---

## 4. Check that the MCP documentation lists exactly the server's tools ([#59](https://github.com/PAG-droid/open-readiness-tower/issues/59))

**Suggested labels:** `good first issue`, `documentation`

### Problem

`docs/mcp-simulation.md` has a table of the simulation MCP server's tools.
Nothing checks it against the server, so a tool added or renamed in
`simulation/mcp_server/server.py` could leave the documentation wrong without
any test failing.

### Relevant files

- `docs/mcp-simulation.md` (the "Tools" table)
- `simulation/mcp_server/server.py` (`build_server`)
- `simulation/tests/test_mcp_server.py` (shows how to list tools in process with `create_connected_server_and_client_session`)

### Acceptance criteria

- [ ] A new test in `simulation/tests/test_mcp_server.py` lists the server's tools in process and compares their names with the backticked names in the first column of the "Tools" table.
- [ ] The test fails with a message naming any tool missing from the table or documented but absent from the server.
- [ ] The test passes on `main` today (eight tools); it reads only the table, not the rest of the page.

### Checks

```bash
python -m pytest -q simulation/tests/test_mcp_server.py
```

---

## 5. Bring the README repository layout up to date ([#60](https://github.com/PAG-droid/open-readiness-tower/issues/60))

**Suggested labels:** `good first issue`, `documentation`

### Problem

The "Repository layout" block in README.md lists only the original
directories. It omits the simulation layer (`simulation/scenarios/`,
`simulation/twin/`, `simulation/monte_carlo/`, `simulation/register/`,
`simulation/behaviour/`, `simulation/day0/`, `simulation/mcp_server/`,
`simulation/agents/`, `simulation/query/`), `services/evidence_record/` and
`apps/control-dashboard/`. A newcomer reading the README cannot tell where most
of the code lives.

### Relevant files

- `README.md` ("Repository layout")
- `CONTRIBUTING.md` ("Where things live", the detailed map)
- `simulation/tests/test_docs_consistency.py` (checks the CONTRIBUTING map)

### Acceptance criteria

- [ ] The layout lists every top-level package under `packages/`, `services/`, `simulation/` and `apps/`, one line each, with a short description, and points to CONTRIBUTING.md for the detailed map.
- [ ] A new test in `simulation/tests/test_docs_consistency.py` checks that every path in the layout block exists.
- [ ] The synchronized sections (non-goals, reference baseline, roadmap) are not changed, so CLAUDE.md needs no edit.

### Checks

```bash
python -m pytest -q simulation/tests/test_docs_consistency.py
```

---

## 6. Test that every simulation fixture declares itself synthetic ([#61](https://github.com/PAG-droid/open-readiness-tower/issues/61))

**Suggested labels:** `good first issue`

### Problem

Most simulation-layer fixtures carry `"synthetic_only": true`, and the archetype
fixtures carry `"calibration": {"source": "uncalibrated", ...}`. Some schemas
enforce this, but there is no single test that walks the fixture tree, so a new
fixture added without the marker would go unnoticed.

### Relevant files

- `simulation/fixtures/` (survey which files have which marker)
- `simulation/tests/test_federation.py` (an existing test that walks the archetype fixtures)

### Acceptance criteria

- [ ] A new test (for example `simulation/tests/test_fixture_markers.py`) asserts that every JSON object under `simulation/fixtures/{activity_graphs,agents,dashboard,day0,monte_carlo}/` and the top-level `scenario_axes.json`, `twin_config.json`, `attestation_config.json`, `behaviour_policy.json` and `operating_policy.json` has `synthetic_only` equal to `true`.
- [ ] It asserts that every archetype fixture has `calibration.source` equal to `uncalibrated`.
- [ ] Older planner fixtures (`readiness_benchmark/`, `commitment_change/`, `mock_data.json`, `capacity_shortage.json`, `platform_mismatch.json`) are listed explicitly as out of scope in the test, with a one-line reason, rather than silently skipped.
- [ ] A new fixture directory that the test does not know about makes the test fail with a message asking the author to classify it.

### Checks

```bash
python -m pytest -q simulation/tests/test_fixture_markers.py
```

---

## 7. Write a short sensitivity note comparing the two milestones ([#62](https://github.com/PAG-droid/open-readiness-tower/issues/62))

**Suggested labels:** `help wanted`, `documentation`

### Problem

`simulation/monte_carlo/sensitivity.py` ranks which registered assumptions move
days to a first GMP lot, and `--milestone days_to_eua_dossier` ranks them for
the EUA dossier. No document shows a newcomer how to read the tornado, or
whether the two milestones rest on the same assumptions. The answer matters for
calibration: it says which uncalibrated parameters to check first.

### Relevant files

- `simulation/monte_carlo/sensitivity.py` (CLI, output format, `drives_low_confidence` flag)
- `simulation/register/register.json` (parameter ids and calibration status)
- `simulation/fixtures/monte_carlo/arm_4_nodes.json`
- `docs/architecture.md` (sensitivity paragraph)

### Acceptance criteria

- [ ] New page `docs/sensitivity.md` explaining how to run the analysis, what a swing is, why an unread parameter shows exactly zero, and what `drives_low_confidence` means.
- [ ] It reports the top ten parameters for both milestones from the commands below, states the commit they were run at, and notes the parameters that differ between the two lists.
- [ ] It states that the numbers are synthetic and uncalibrated, will change when the network model changes, and are not a forecast.
- [ ] Linked from `docs/README.md`. No code changes.

### Checks

```bash
python simulation/monte_carlo/sensitivity.py --arm simulation/fixtures/monte_carlo/arm_4_nodes.json --n 56 --base-seed 7 --out artifacts/monte-carlo/sensitivity-lot.json
python simulation/monte_carlo/sensitivity.py --arm simulation/fixtures/monte_carlo/arm_4_nodes.json --n 56 --base-seed 7 --milestone days_to_eua_dossier --out artifacts/monte-carlo/sensitivity-eua.json
python -m pytest -q simulation/tests/test_docs_consistency.py
```

Each run takes under a minute. Run both twice and confirm the output files are
byte-identical (determinism).

---

## 8. Add a ninth virtual-partner archetype, with register entries ([#63](https://github.com/PAG-droid/open-readiness-tower/issues/63))

**Suggested labels:** `help wanted`

### Problem

The federation draws partners from eight archetypes. The only
recombinant-protein-only archetype is `paper_records_site`, which attests
nothing machine-readable, so a federation cannot include a protein-only site
that attests its status the way `regional_mrna_dcvm` does for mRNA. A
`regional_protein_site` archetype (recombinant protein only, data maturity
`separate_systems`, machine-readable `partial`) would fill that gap. Adding one
archetype exercises the whole register workflow and is a good introduction to
the virtual partners.

### Relevant files

- `packages/schemas/open_readiness_schemas/partners.py` (`ArchetypeName` is a closed list)
- `simulation/fixtures/archetypes/*.json` (copy one; the file name must equal the `archetype` field)
- `simulation/twin/federation.py` (`load_archetypes`)
- `simulation/tests/test_federation.py` (`test_library_has_exactly_the_eight_archetypes`)
- `simulation/register/register.json`, `simulation/register/check.py`
- `docs/architecture.md`, `docs/walkthrough.md` (both say "eight archetypes")

### Acceptance criteria

- [ ] A new archetype name in `ArchetypeName` and a matching fixture, `simulation/fixtures/archetypes/regional_protein_site.json` (start from `regional_mrna_dcvm.json`). Every number is a distribution or an `illustrative_batch` quantity, and `calibration.source` is `uncalibrated`. No real organisation, place or capacity figure.
- [ ] `python simulation/register/check.py` first fails naming the new parameters; after `python simulation/register/check.py --write` it passes, and the new entries are `uncalibrated`.
- [ ] The federation test expects nine archetypes, and a test composes a federation that includes the new archetype.
- [ ] Docs that count archetypes say nine. The CHANGELOG has a line under "Unreleased".
- [ ] The published query page and the agent-group test set are unchanged (the default arms and seeds do not use the new archetype). If either check fails, explain why in the pull request rather than re-recording silently.

### Checks

```bash
python simulation/register/check.py
python simulation/twin/federation.py --seed 7 --population regional_protein_site=1 regional_mrna_dcvm=1
python simulation/query/build.py --check docs/query.html
python simulation/agents/run_groups.py --check
python -m pytest -q simulation/tests/test_federation.py simulation/tests/test_register.py
python simulation/tour.py
```
