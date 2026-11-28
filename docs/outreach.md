# Contributor announcement copy

These templates are ready for a maintainer to share from their chosen accounts.
Their presence here does not mean they have been posted to LinkedIn or external
communities. Keep links and implementation claims current when reusing them.

## LinkedIn

What happens to a response plan when a manufacturing commitment expires?

I have added a small synthetic scenario to OpenReadiness to make that question
more concrete. Two programs initially have eligible manufacturing slots. On day
30, an updated commitment document makes one slot ineligible. The system identifies
the affected program, recalculates the remaining allocation, and proposes an action
for a named human owner to review.

On day 45, a second update makes a backup slot eligible. That restores feasibility
within the model. It does not authorize production or close the proposed action.

This distinction is central to the project. Information about a resource,
mathematical feasibility, and institutional authority are different things. A
useful readiness system needs to preserve those distinctions as conditions change.

The demonstration now connects bounded document ingestion, an event bus, a
deterministic allocator, and durable records. It also checks duplicate deliveries
and malformed inputs. The documents are synthetic and use a fixed template; this
is not yet general contract interpretation or independent evidence verification.
The 100-day clock is a scenario timeline, not validation of a complete response.

I would welcome a few reviewers with manufacturing, preparedness coordination,
or software reliability experience. What dependency would make the backup slot
unusable? Who should own the corrective action? What evidence would they need
before acting?

Thank you to rishav-raj-genx for the first external code contribution, adding
solver tests. There are still small, clearly scoped contributions available.

The walkthrough, expected results, and review questions are here:
https://github.com/PAG-droid/open-readiness-tower/blob/main/docs/commitment-change-demo.md

#OpenSource #PandemicPreparedness #GlobalHealth

## Direct reviewer invitation

Hi [name], I am developing OpenReadiness, an early open-source prototype for
operational readiness coordination. I would value your perspective on a small
synthetic scenario: a manufacturing commitment expires, an allocation is lost,
and a corrective action is proposed for human review.

Could you look at the walkthrough and identify one operational assumption that
would fail in practice? In particular, [choose the relevant question from the
reviewer guide]. A short comment or a synthetic counterexample would be useful;
no code or confidential information is needed.

Walkthrough: https://github.com/PAG-droid/open-readiness-tower/blob/main/docs/commitment-change-demo.md

## Python and optimization communities

Looking for a small open-source contribution? OpenReadiness has scoped tasks for
Python/Pydantic tests, OR-Tools allocation edge cases, schema validation, and
synthetic replay scenarios. The project separates deterministic allocation from
any future unstructured-input agents. It uses pytest and CI on Python 3.12/3.13,
plus a container replay check.

Starter tasks: https://github.com/PAG-droid/open-readiness-tower/contribute
Demo and current limitations: https://github.com/PAG-droid/open-readiness-tower/blob/main/docs/demo.md

## Preparedness and public-health communities

What should operational readiness software prove before it calls a resource
available? OpenReadiness is an early open-source prototype exploring capacity
conflicts and accountable action workflows with synthetic data.

We would value feedback on realistic, nonconfidential disruption scenarios,
evidence freshness, and the difference between a claimed resource and a verified
commitment. Coding is optional; a concrete scenario or documentation correction
is useful. The prototype does not yet verify real-world readiness.

Discuss ideas: https://github.com/PAG-droid/open-readiness-tower/discussions/categories/ideas
Try the synthetic walkthrough: https://github.com/PAG-droid/open-readiness-tower/blob/main/docs/demo.md

## Sharing checklist

- Choose a relevant, named community and follow its promotion rules.
- Use the audience-specific version and a concrete task link.
- Share through the maintainer's chosen account; do not imply an employer or
  partner endorsement.
- Answer questions and keep issue availability current.
