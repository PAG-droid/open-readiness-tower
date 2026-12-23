# Starter tasks on the simulation layer

> **Open tasks.** Each task below is an open GitHub issue, linked in its
> heading. Comment on the issue before you start. Tasks #56-#63 and #85 were
> completed by an outside contributor (@abubokkor-cse) and are removed here;
> when an issue closes, the maintainer removes its task from this file. The
> full problem statement, file list and checks for each task are in the issue.

Each task is small, uses synthetic data only, and can be checked by a command.
Before starting, run the tour (`python simulation/tour.py`), read
[the walkthrough](walkthrough.md), and read
[Rules for simulation changes](../CONTRIBUTING.md#rules-for-simulation-changes).
Every task ends with the full suite:

```bash
python -m pytest -q
```

---

## 9. Add a tour step showing the `pandemic_observed` assumption set ([#95](https://github.com/PAG-droid/open-readiness-tower/issues/95))

**Suggested labels:** `help wanted`

The opt-in assumption set from [the literature note](literature-priors.md) is
the largest sensitivity in the model, but the newcomer tour does not show it.
Add a short tour step that runs the 4-node arm under the default and under
`pandemic_observed` with a small replicate count and prints first-GMP-lot p50
and share within 100 days for each. Relevant files: `simulation/tour.py`,
`simulation/monte_carlo/run_mc.py` (`--assumption-set`),
`simulation/assumption_sets/overlay.py`.

## 10. Add Day-0 teams with a careless quality lead and a trusting regulatory lead ([#96](https://github.com/PAG-droid/open-readiness-tower/issues/96))

**Suggested labels:** `help wanted`

The example [Day-0 teams](day0-teams.md) only vary the platform and supply
leads. Add `quality_rubber_stamp` and `regulatory_trusting` teams, include
them in `compare_teams.py`, pin each verdict with a test, and report what
happens, including if a desk receives no decision that can go wrong.
Relevant files: `simulation/fixtures/day0/teams/`, `simulation/day0/team.py`,
`simulation/day0/compare_teams.py`, `simulation/tests/test_teams.py`.

## 11. Test that every register source citation points to an existing file ([#97](https://github.com/PAG-droid/open-readiness-tower/issues/97))

**Suggested labels:** `help wanted`, `good first issue`

Many register entries cite a document in their `source` text. Add a test that
every repository path a `source` cites exists, failing with the register id
and the missing path. Relevant files: `simulation/register/register.json`,
`simulation/register/check.py`, `simulation/tests/test_register.py`.

---

## Next-level tasks

These build on features merged in December 2026. Claim one the same way:
comment on the issue and wait to be assigned.

| Issue | Level | Task |
|---|---|---|
| [#103](https://github.com/PAG-droid/open-readiness-tower/issues/103) | good first issue | Check whether the allocation-policy readings hold across seeds |
| [#104](https://github.com/PAG-droid/open-readiness-tower/issues/104) | help wanted | Show the authorisation milestone in the local dashboard |
| [#105](https://github.com/PAG-droid/open-readiness-tower/issues/105) | intermediate | Report authorisation per programme when programmes compete |
| [#106](https://github.com/PAG-droid/open-readiness-tower/issues/106) | intermediate | Explain a pending authorisation in the horizon blockers |
| [#107](https://github.com/PAG-droid/open-readiness-tower/issues/107) | intermediate | Count the fill-finish acquisition wait in critical-path and bottleneck figures |
| [#108](https://github.com/PAG-droid/open-readiness-tower/issues/108) | design discussion | Should one rubber-stamping desk fail the Day-0 exercise on its own? |
| [#110](https://github.com/PAG-droid/open-readiness-tower/issues/110) | design discussion | Should the supply lead also decide on site evidence? |
| [#112](https://github.com/PAG-droid/open-readiness-tower/issues/112) | intermediate | Add an activation lag for reserved fill-finish capacity |
| [#113](https://github.com/PAG-droid/open-readiness-tower/issues/113) | intermediate | Add an optional chance that reserved fill-finish capacity is not available |
