# Review the commitment-change scenario

We are seeking a small group of reviewers across manufacturing operations,
preparedness coordination, and software reliability. No coding is required to
challenge the assumptions. Start with the [walkthrough](commitment-change-demo.md).

## Three questions

1. **Manufacturing operations:** What additional dependency would make the backup
   slot unusable even when platform, volume, status, and validity checks pass?
2. **Preparedness coordination:** Who should own the lost-allocation proposal, what
   evidence would they request, and which institution can authorize a response?
3. **Software reliability:** Which delivery, ordering, or evidence failure would
   make the reported allocations misleading? Can you provide a synthetic example?

Use [a scenario review issue](https://github.com/PAG-droid/open-readiness-tower/issues/new?template=scenario_review.md)
or [Discussions](https://github.com/PAG-droid/open-readiness-tower/discussions).
Describe the assumption, a synthetic counterexample, the expected observation,
and whether it fits Phase 2 or belongs in a later phase. Include no confidential
partner records, real commitments, or personal information.

## Independent reproduction

Please report the release tag or commit, operating system, Python version or
Docker version, transport (`memory` or `redis`), and observed checkpoint counts.
Expected allocations are **2 → 1 → 2 → 2**, with one action remaining `PROPOSED`.
Attach a sanitized synthetic summary or describe any discrepancy.

## First contribution and continued participation

Thank you to [rishav-raj-genx](https://github.com/rishav-raj-genx) for the first
external code contribution, empty-input solver tests in
[PR #15](https://github.com/PAG-droid/open-readiness-tower/pull/15).

Existing starter issues remain available: solver tests
[#6](https://github.com/PAG-droid/open-readiness-tower/issues/6), FSM regression tests
[#8](https://github.com/PAG-droid/open-readiness-tower/issues/8), and a data dictionary
[#9](https://github.com/PAG-droid/open-readiness-tower/issues/9). Check each issue
for current ownership before beginning.

We will assess interest through independent reproductions, substantive scenario
critiques, and returning contributors. Stars and impressions provide context but
do not establish operational validity. Review incoming feedback weekly and turn
accepted counterexamples into focused issues with observable acceptance criteria.

## Targeted review briefs for the new benchmark

Start with the [browser report](https://PAG-droid.github.io/open-readiness-tower/)
and [model decisions](readiness-benchmark.md). An approximately 20-minute review
with one counterexample is enough for an initial contribution.

| Reviewer | Case and question | Useful deliverable |
| --- | --- | --- |
| Manufacturing specialist | Shared equipment and blocked backup: do canonical equipment IDs, full-slot occupancy, and immediate storage transfer represent the right constraints? | One missing dependency or invalid operational assumption, expressed with synthetic inputs. |
| Preparedness coordinator | Recovery: who should own the proposed action, what evidence must they request, and who can authorize the next step? | A proposed ownership/evidence boundary and an example where automatic closure would be wrong. |
| Optimization engineer | Shared equipment, cumulative cold storage, and missing evidence: does the result stay feasible and reproducible under reordered inputs and competing reservations? | A failing fixture, an independently reproduced result, or a clearly scoped solver improvement. |

Use one issue per finding. Record the case/checkpoint, expected behavior, observed
behavior, and a synthetic counterexample. Distinguish accepted findings, unanswered
questions, and implementation tasks. No reviewer has been recruited merely because
these briefs exist; direct invitations require named recipients.
