# Contribution challenge: channel material and publishing status

Drafts are not evidence of publication. Record actual post URLs in the campaign
discussion when publication is confirmed.

## LinkedIn draft

The backup reactor is available. The plan is still infeasible.

In one OpenReadiness scenario, a manufacturing commitment expires and a program
loses its allocation. A backup slot becomes available, but its required cold
storage is unavailable. The system can only restore the allocation when that
dependency changes. The corrective action remains proposed for human review.

I would like to use this example to invite a small, concrete contribution:
what other dependency would make the plan fail?

The report now includes a simple way to change one synthetic input, describe the
result you expect, and export a scenario proposal. You can submit it without
installing Python or writing code. The browser checks the form; the Python
validator and solver are used to evaluate the proposed case.

Over the next two weeks, I would welcome operational counterexamples, independent
reproductions, and a few contributed scenarios. Three small starting tasks cover a
storage-temperature disruption, an unresolved equipment identity, and reproducing
the existing results.

This remains an early prototype using synthetic data. It does not independently
verify evidence or authorize operational decisions. The purpose is to make the
assumptions easier to inspect and challenge.

Try a case and tell me where the model breaks:
https://pag-droid.github.io/open-readiness-tower/

#OpenSource #PandemicPreparedness #GlobalHealth

## OR-Tools forum draft

**Subject:** Distinguishing infeasibility from exclusion by a tie-break in maximum-cardinality allocation

I am working on a small synthetic allocation benchmark using Python and
OR-Tools/SCIP. Two candidates can each use the same exclusive resource during an
overlapping fixed interval. The objective maximizes the number allocated, then
applies an ID-based tie-break for reproducibility.

The selected plan allocates A and leaves B out. B conflicts with that assignment,
but it is not intrinsically infeasible: an equally sized solution can allocate B.
I want the explanation to preserve that distinction without implying a policy
priority.

The minimal example prints the installed OR-Tools version, proves the maximum
count, selects A, then maximizes B while keeping the count fixed. Both solutions
allocate one:
https://github.com/PAG-droid/open-readiness-tower/blob/main/simulation/examples/explain_allocation_tie.py

Is a separate solve for each unallocated candidate, with optimum cardinality
fixed and that candidate forced or maximized, a reasonable way to distinguish
"excluded by tie-break" from "cannot occur in any maximum-cardinality plan"?
Are there recommended approaches for doing this efficiently with many fixed
equipment and cumulative-storage constraints?

The larger benchmark is synthetic and does not authorize operational actions:
https://pag-droid.github.io/open-readiness-tower/

Before posting, include the script output/version. Follow the
[official support guidance](https://developers.google.com/optimization/support)
and cross-link any subsequent GitHub discussion.

## Hacker News: maintainer-authored submission required

The [HN guidelines](https://news.ycombinator.com/newsguidelines.html) prohibit
generated text and automated posting. Write the submission and comments yourself;
do not paste the drafts above into HN or solicit votes/coordinated comments.

Factual preparation notes, not submission copy:

- Working artifact: https://pag-droid.github.io/open-readiness-tower/
- Six selectable cases; local proposal export; no signup.
- Allocation runs in Python/OR-Tools; browser results are precomputed.
- Metadata checks do not verify evidence or confer operational authority.
- Explain your personal motivation and be available for technical questions.
- Follow [Show HN guidance](https://news.ycombinator.com/showhn.html), including
  its expectations of substantive personal work and a creator available to discuss it.

## Access limits at preparation

Browser access was unavailable and the discovered social publishing connector
was disabled by the administrator. LinkedIn and OR-Tools drafts require an
available account/session to publish. HN requires the maintainer's own writing
and manual submission regardless of browser availability. GitHub posts have
separate confirmed URLs.
