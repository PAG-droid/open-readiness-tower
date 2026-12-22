---
name: Simulation task
about: Propose or scope a focused change to the synthetic simulation layer
title: "[Simulation] "
labels: enhancement
assignees: ''
---

## Problem

What is missing or wrong, and who does it affect? Name the component (see
"Where things live" in CONTRIBUTING.md).

## Relevant files

List the code, fixtures, tests and documentation involved.

## Acceptance criteria

- [ ] Observable outcome, checkable by a command or a test.
- [ ] Data stays synthetic; no real partner, capacity figure or pathogen detail.
- [ ] Scenario content follows `docs/scenario-content-policy.md`: coarse
      archetype labels only, assessed as a combined set.

## Checks to run

Give the exact commands. For simulation changes these usually include:

```bash
python -m pytest -q
python simulation/tour.py
python simulation/register/check.py                 # if a numeric assumption changes
python simulation/query/build.py --check docs/query.html
python simulation/agents/run_groups.py --check
```

## Boundaries

- Does any registered assumption change? It must be re-registered on purpose
  with `python simulation/register/check.py --write`.
- Does any published artefact change (`docs/query.html`, `docs/index.html`,
  the agent-group test set)? Say why.
- Simulated results never move a readiness metric, and language-model code
  stays in `simulation/behaviour/llm_policy.py`, replay-only in CI.
- Which roadmap phase does this belong to?
