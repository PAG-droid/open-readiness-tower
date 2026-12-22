# Break this plan: a two-week contribution challenge

> **Closed.** The challenge ran 29 November–12 December 2026 and received no
> external submissions. Results and the retrospective are recorded below. The
> three challenge issues stay open as ordinary starter tasks.

**29 November–12 December 2026. Review checkpoints: 6 and 13 December.**

The backup reactor is available, but cold storage blocks its use. What other
dependency would make the plan fail?

Start with the [interactive report](https://pag-droid.github.io/open-readiness-tower/).
Choose a case and checkpoint, then use **Break this plan: contribute one change**.
Describe the result you expect and export `scenario-proposal.json`. The issue link
includes the proposal, so you can participate without installing Python.

## Three concrete contributions

| Task | Starting point | Expected observation |
| --- | --- | --- |
| [Temperature excursion #22](https://github.com/PAG-droid/open-readiness-tower/issues/22) | Recovery, day 50; change `cold_backup.temperature_min_c` to -25. | One allocated program; `COLD_TEMPERATURE_MISMATCH`. This models an envelope change, not telemetry or product stability. |
| [Incomplete identity #23](https://github.com/PAG-droid/open-readiness-tower/issues/23) | Recovery, day 50; clear `slot_backup.resource_id`. | One allocation; beta UNKNOWN; `MISSING_RESOURCE`. |
| [Independent reproduction #24](https://github.com/PAG-droid/open-readiness-tower/issues/24) | Run a pinned commit/release in your environment. | Recovery counts 2 → 1 → 1 → 2; the action stays PROPOSED. |

Comment on the issue before starting. Post a proposal or setup question; a
maintainer can help turn it into a test. You can also ask to arrange a short
pairing session. Agree a time in the issue; no session is automatically scheduled.
Say whether and how you would like public credit.

## Validate an exported proposal

After the README installation steps:

```bash
python simulation/readiness_benchmark/contribution.py scenario-proposal.json
```

The command checks the proposal schema, known source fixture and its digest,
checkpoint, edit targets, allowed fields, and the complete resulting `Plan`. It
then runs the deterministic solver. It writes `fixture.json` and `result.json`
under `artifacts/contributions/<proposal-digest>/`.

- Exit **0**: observed allocation count matches your expectation.
- Exit **1**: valid proposal, different observed count. Keep both files and explain
  the discrepancy; a mismatch is reviewable, not proof that the solver is wrong.
- Exit **2**: invalid input, stale source, or evaluation failure.

The browser checks form values, but does not run Pydantic or the solver. Exporting
is not full validation. The issue body identifies an unevaluated proposal. No
actions are authorized and no independent evidence verification occurs.

The browser supports one edit per export. Hand-edited proposals support up to ten
distinct allowlisted edits. Numeric edits must be finite and within ±1 billion;
capacity must be positive. Resource availability, capacity, temperature limits,
evidence removal/expiry, and offer equipment identity are editable. Unknown fields,
duplicate edits, arbitrary file paths, and code execution are not supported.
Input size is limited to 32 KiB. Export again if the source fixture has changed.

For a PR, put contributed fixtures under `simulation/fixtures/contributed/` and
add a focused regression test. Keep the six published reference cases intact.
Maintainers should verify the reason as well as the count, discuss assumptions,
and credit authors only with permission. Use synthetic, nonconfidential data.

## Campaign targets and review ledger

These are learning goals, not forecasts. Record the issue or PR supporting each
count. Do not count maintainer-generated examples, CI runs, downloads, clones,
automated comments, or unconfirmed invitations as participation.

| Measure | Two-week target | Recorded at launch | Recorded at close (12 Dec) |
| --- | ---: | ---: | ---: |
| Substantive external scenario critiques | 5 | 0 | 0 |
| Independent successful reproductions | 3 | 0 | 0 |
| Accepted externally contributed scenarios | 2 | 0 | 0 |
| Returning external contributors | Track separately | 0 | 0 |

Evidence: no comments on #22, #23 or #24; no replies in the challenge Discussion;
no proposals submitted through the report form; no forks.

On **6 December**, review responses and setup problems; clarify tasks blocking
participants. On **13 December**, link accepted findings, reproductions, and
merged scenarios, and choose subsequent work from that evidence. These are review
dates in the campaign plan, not an unattended monitoring service.

Use the [channel-specific material](challenge-outreach.md), with the working
report as the common entry point. Turn accepted findings into a focused test or
issue. Existing starter tasks remain available alongside the challenge tasks.

## Retrospective

**What happened.** No one outside the maintainer took part. The targets were set
as learning goals, and the lesson is clear: a new project with no existing users
does not attract scenario critiques from a broadcast invitation alone, even when
the task is small and needs no coding. That matches what is generally observed
for scientific open-source tools, which usually grow from a few named
contributors before any wider community forms.

**What we keep.** The proposal workflow (browser form → `scenario-proposal.json` →
`contribution.py` validation and solver run) works and stays. Issues #22–#24
remain open as starter tasks.

**What changes.**
1. Invite specific people directly, each with a single named task and an offer to
   pair, instead of broadcasting an open call.
2. Build the next layer first: a scenario engine with synthetic partner sites and
   repeated randomized runs, giving reviewers a richer question to challenge than
   six fixed cases. This has since been built: see the
   [ten-minute walkthrough](walkthrough.md) and the simulation starter issues
   #56–#63.
3. Run any future challenge only once there is a demo worth critiquing and at
   least two committed reviewers before launch.
