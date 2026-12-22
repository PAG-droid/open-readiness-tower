# Starter tasks on the simulation layer

> **Open tasks.** Each task below is an open GitHub issue, linked in its
> heading. Comment on the issue before you start. Tasks #56-#60 and #62 were
> completed by an outside contributor (@abubokkor-cse) and are removed here;
> when an issue closes, the maintainer removes its task from this file.

Each task is small, uses synthetic data only, and can be checked by a command.
Before starting, run the tour (`python simulation/tour.py`), read
[the walkthrough](walkthrough.md), and read
[Rules for simulation changes](../CONTRIBUTING.md#rules-for-simulation-changes).
Every task ends with the full suite:

```bash
python -m pytest -q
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
