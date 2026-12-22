# Scenario content policy

OpenReadiness simulates the *operations* of a medical countermeasure response:
sites, slots, materials, evidence and decisions. It does not need, and must
not hold, information about how any pathogen works. This note sets the
boundary for scenarios, fixtures, prompts, documentation and contributions
(design Part VI, open question 5: the biosecurity posture of the scenario
engine). It is defensive: its purpose is to keep hazardous detail out of the
repository.

## Allowed

Scenario content describes the response, not the agent that causes it.

- **A coarse archetype label** for the pathogen, from the closed set in
  `PathogenArchetype` (`packages/schemas/open_readiness_schemas/outbreak.py`),
  for example `paramyxovirus_like`, `coronavirus_like` or `novel_no_family`. A
  label names a broad family-like category only, so that "the platform may or
  may not fit" can be simulated. It carries no property of any real organism.
- **Novelty** (`known`, `partial`, `unknown`) and **timing** (the day a
  sequence becomes available as an event, the warning signal before Day 0).
- **Network and manufacturing disruption**: synthetic nodes offline, degraded
  connectivity, material shocks, data maturity, operating states.
- **Illustrative manufacturing parameters** in illustrative units
  (`illustrative_batch`), registered as uncalibrated assumptions.

## Never allowed

Not in scenarios, fixtures, prompts, recorded model answers, tests,
documentation, issues or pull requests:

- Names of real pathogens, strains, subtypes or variants beyond the coarse
  family-like labels above, including as a label, a test value or an example.
- Genetic or protein sequences of any length, or identifiers that point to one
  (sequence database accession numbers).
- Biological characteristics or parameters of a pathogen: how it spreads, how
  severe it is, how it infects, how it evades immunity, or any number standing
  for such a property.
- Information on enhancing, acquiring, producing or modifying a pathogen or
  toxin, even framed as a scenario or counterexample.
- Real outbreak intelligence or surveillance data.
- Real facility locations, security arrangements or vulnerabilities.

The schema already enforces part of this: `PathogenProfile` has exactly three
fields (archetype label, novelty, sequence-available day), the label is a
closed set, unknown labels are rejected, and every scenario model forbids
extra fields. Adding a field that could carry pathogen detail is a scope
change and needs a maintainer decision, not only a review.

## Assess the combined set

Judge a contribution by what its pieces say together, not one piece at a time.
A label, a timing value, a disruption pattern and a prose explanation may each
be harmless alone and still, combined, point to a specific real event, organism
or facility. If the combination would let a reader identify or reconstruct
something on the "never allowed" list, it is not allowed, even when every
individual piece passes.

## How it is checked

`simulation/tests/test_scenario_content_policy.py` runs in CI and:

- asserts the pathogen field is the closed archetype set, that scenario models
  have no other field that could carry pathogen detail, and that unknown labels
  are rejected by the schema, the axes file and the generator;
- scans the repository's text files (code, fixtures, documentation, templates)
  for sequence-like strings, common accession-number formats, family-like
  labels outside the closed set, and a small, deliberately conservative list
  of real pathogen names;
- checks that persona prompts and agent-group outputs carry the coarse
  archetype label and nothing more specific.

A failure names the file, line and rule and points back here. The deny-list
lives only in that test, which is the one file the scan skips; every other
exception is listed there with its reason. Passing the check is necessary,
not sufficient: it cannot judge combined meaning.

## Review

Maintainers review every pull request that touches scenarios, fixtures,
prompts, recorded answers or documentation against this note, assessing the
combined set. When in doubt, the content stays out; a coarser label or an
illustrative value almost always serves the simulation equally well. Content
that breaches the policy is removed from the branch before merge.

To report policy-breaching content already in the repository, its history, an
issue or a pull request, use the private channel in
[SECURITY.md](../SECURITY.md). Do not quote the content in a public issue.
