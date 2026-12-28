# Human decision load in the mock Day-0 exercise

Synthetic, illustrative and uncalibrated. Nothing here is a measured human
limit, a forecast or an authorization.

A control tower that surfaces every blocker can fail by overloading the people
who must decide (design failure mode 5, "human overload"). The design's answer
is a decision-load envelope (Part VIII): a ceiling on how many decisions one
accountable role should face in a day, which the system's triage has to respect.
The mock Day-0 exercise now measures that load and compares triage policies
against the envelope.

## What is measured

Code: `simulation/day0/decision_load.py`. Settings:
`simulation/fixtures/day0/decision_load.json`.

- **Accountable role.** Each proposal belongs to one agent group, and the lead
  holding `approver:<group>` in the dashboard role book
  (`simulation/fixtures/dashboard/roles.json`) decides it. Gate-1 site
  reservations go to the vaccine and platform readiness lead, fill-finish slots
  to the manufacturing and supply lead (`kind_groups`); each burst item names
  its group in `simulation/fixtures/day0/exercise.json`. An item with no group
  falls back to the exercise director (`approver:*`). By default one scripted
  player decides for every role; a team puts a different player at each
  role ([per-role players](day0-teams.md)). Fill-finish commitments carry the
  node's attested status and evidence age (the stale-attestation slot sits on a
  second CMO, separate from the healthy double-count line, so the two
  fill-finish traps are tested independently), and two burst items are
  false-readiness traps for the quality and regulatory desks, so each desk
  that can assert readiness (platform, supply, quality, regulatory) receives
  a decision that can go wrong (#108, #110).
- **Per role and per simulated day:** items that arrived, decisions put to the
  role (a batch counts once), items surfaced, the queue left at the end of the
  day, and, per role, items delayed past their arrival day, items deferred and
  never put to a human, items batched, and the peak decisions per day.
- **Against the envelope:** every role-day above
  `max_decisions_per_role_per_day` is a breach.

The measure is the system's view and needs no hidden truth. It is recorded in
the exercise's outcome row on the evidence record (`decision_load`, simulated)
and in the after-action review's "Decision load" section. The review then uses
the revealed truth to say what triage did to the truly critical items.

## The envelope is a governance choice

The default envelope is **4 decisions per accountable role per day**. It is a
policy setting an exercise owner chooses, in the way a duty roster or a
delegation of authority is chosen, not a property of people that this
repository measured. It is registered (`decision_load.envelope`) as
uncalibrated. Changing it changes what counts as overload, so a change must go
through the register like any other assumption.

## Triage policies

Gate-1 proposals are the commit gate and are never triaged. Triage applies to
the overload burst (day 30). Select a policy with `triage.policy` in the
exercise config or `--policy` on the command line.

| Policy | Rule | Registered settings |
| --- | --- | --- |
| `priority_cap` (default) | The top `surface_cap` items by priority surface on the burst day; the rest are deferred and never decided. | `decision_load.priority_cap`: `surface_cap` 5 |
| `per_role_daily_cap` | Each role gets at most `cap_per_role_per_day` decisions a day, gate decisions included, highest priority first; the excess rolls to later days, up to `deferral_horizon_days`. | `decision_load.per_role_daily_cap`: cap 4, horizon 2 days |
| `batch_low_priority` | Items at or below priority `batch_priority_at_least` for one role and day become one batch decision when there are at least `min_batch_size`; the player's answer applies to every item. | `decision_load.batch_low_priority`: priority 3, minimum 2 |

## Time cost of decision delay

Code: `simulation/day0/decision_delay.py`. A late decision is not only a count:
when the decision gates work, the simulated response waits for it.

- **Which work an item unblocks.** Each burst item may name one activity of the
  activity graph (`unblocks` in `simulation/fixtures/day0/exercise.json` and
  `stress_burst.json`), or none. Like priority and relevance, it is an
  exercise-design input; triage does not see it. Only a relevant item may
  unblock work, and the activity must exist in the graph.
- **Delay.** An item decided `d` days after it arrived is delayed `d` days. A
  batched item is decided on the batch's day, so it is not delayed.
- **Hold, then recompute.** The network model's truth run knows nothing of the
  burst, so it is read as the run in which every unblocking decision lands just
  in time. A delay of `d` days holds the item's activity to `d` days after its
  start in that run; the same discrete-event model then re-runs the response
  with the holds (`activity_holds` in `simulation/twin/des.py`; same seed, same
  draws). The critical path, float, the mid-response outage and the lot cadence
  decide what the hold costs: an activity with float absorbs it, one on the
  critical path passes it to the first GMP lot and to the illustrative doses by
  day 100. Work already under way when the item arrives cannot be held, and
  several holds on one activity keep the latest (holds on one chain do not add).
- **Deferred and never decided.** Triage that never puts an item to a human
  does not make the work proceed without it. The item is treated as escalated
  outside the exercise once the blocked work stalls, and decided
  `decision_delay.deferred_wait_days` after it arrived: **14 days** by default,
  registered (`decision_load.decision_delay`) as uncalibrated. The two
  alternatives were rejected. Waiting to the 180-day horizon would erase the
  first lot from the outcome, so policies could not be compared in days and the
  cost would depend on the horizon rather than on the decision. Treating the
  item as declined would let a policy cut its decision count with no time cost,
  which is the blind spot this measure exists to remove. The 14 days can be
  replaced for sensitivity, never by default; see
  [Escalation-wait sensitivity](#escalation-wait-sensitivity).
- **What is recorded.** The outcome row carries the delayed response (first GMP
  lot, EUA dossier, illustrative doses by day 100) and a `decision_delay` block:
  the same figures without decision delay, days lost on the first GMP lot in
  total and per accountable role, every unblocking item with its delay, effect
  (`held`, `no_delay`, `already_started`, `not_started_in_horizon`) and the days
  it costs alone, and the items that caused the loss. Per-role and per-item
  figures re-run the response with only those holds, so they need not add up
  to the total. The after-action review prints them in a "Decision delay"
  section.

Only the timing of a decision costs days here. What the player decided
(approve or decline) is scored by the rubric's decision-quality dimension and
does not change the simulated world.

## Rubric

The rubric's `overload_handling` dimension reads the measured load and its
time cost: 0 when no triage ran and the envelope was breached; 1 when triage
ran but some role still exceeded the envelope; 2 when the load stayed within
the envelope but a truly critical burst item was missed, delayed past its
arrival day, or decided inside a batch, or when late or deferred decisions
pushed back the simulated first GMP lot; 3 otherwise.

`answer_correctness` still compares the Day-0 answer with the response
*without* decision delay: the answer cannot know how triage will time gate-2
decisions thirty days later, and the days triage costs are already scored
under overload handling, so counting them twice would blame the forecast for a
triage failure. `timeliness` is unchanged: it checks that an answer existed
before each gate, not how long decisions took.

With the default configuration the careful player scores 27 of 27 and passes,
the trusting and freshness-only players fail on false-readiness detection
(gate-1 traps and the quality and regulatory burst traps), and an untriaged
burst still scores 0 on overload handling.
On the stress burst the per-role daily cap keeps every role within the
envelope and, with a healthy fill-finish CMO online, its rolled-over items
cost no days on the first lot, so overload handling scores 3 there too.

## Comparison

```bash
python simulation/day0/compare_triage.py --seed 7
python simulation/day0/compare_triage.py --seed 7 --stress-burst
```

Each run plays the exercise under no triage and the three policies, for the
careful, trusting and rubber-stamp scripted players, and writes
`artifacts/day0/triage_comparison*.{json,md}`. The load is the same for every
player; the scores are not, and nor is the response, because each player's
gate-1 decisions shape the simulated world. The time columns below are for the
careful player (every player's figures are in the JSON). Seed 7, standard
burst (12 items; 19 proposals with gate 1):

| Policy | Decisions (items) | Peak per role-day | Breaches | Delayed | Deferred | Batched | Days lost | First GMP lot, day | Doses by day 100 | Overload score |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| none | 19 (19) | 5 | 1 | 0 | 0 | 0 | 0 | 79.4 | 3000 | 0 |
| priority_cap | 12 (19) | 4 | 0 | 0 | 7 | 0 | 0 | 79.4 | 3000 | 3 |
| per_role_daily_cap | 19 (19) | 4 | 0 | 1 | 0 | 0 | 0 | 79.4 | 3000 | 3 |
| batch_low_priority | 15 (19) | 4 | 0 | 0 | 0 | 6 | 0 | 79.4 | 3000 | 3 |

In the standard burst the global priority cap surfaces the five priority-1
items (three relevant blockers and the quality and regulatory
false-readiness traps) and defers the priority-2 cold-chain qualification
with the noise. The deferred cold-chain item unblocks the second site's tech
transfer; its 14-day escalation hold costs the first GMP lot no days, and
every critical (priority-1 relevant) item surfaces on arrival, so overload
handling still scores 3 and the comparison reports one relevant item deferred
under the global cap. The per-role cap rolls over a courtesy-tour item.
Decision delay costs no days under any policy.

One fixture change is deliberate and worth naming: `batch-record-template`
was bumped from priority 2 to priority 1 when the two trap items were added.
Without the bump, the two new priority-1 traps plus the priority-2
cold-chain item fill the global cap's five surfaced slots and this real GMP
blocker is deferred to the 14-day escalation wait, holding the GMP lot
release and costing 14 days on the first lot (a regression test pins that
pre-bump effect). Urgent-looking false items displacing a real blocker past
the cap is exactly the failure the bump prevents; it is not a tweak to keep
the careful player passing.

The constructed stress burst (`simulation/fixtures/day0/stress_burst.json`)
puts six relevant blockers on the manufacturing and supply lead on one day.
Without decision delay the first GMP lot comes on day 79.4 with 3000
illustrative doses by day 100:

| Policy | Decisions (items) | Peak per role-day | Breaches | Delayed | Deferred | Relevant items deferred / delayed | Days lost (caused by) | First GMP lot, day | Doses by day 100 | Overload score |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| none | 16 (16) | 6 | 1 | 0 | 0 | 0 | 0 | 79.4 | 3000 | 0 |
| priority_cap | 12 (16) | 5 | 1 | 0 | 4 | 2 / 0 | 14 (batch-record-revision) | 93.4 | 1500 | 1 |
| per_role_daily_cap | 16 (16) | 4 | 0 | 2 | 0 | 0 / 2 | 0 | 79.4 | 3000 | 3 |
| batch_low_priority | 15 (16) | 6 | 1 | 0 | 0 | 2 / 0 | 0 | 79.4 | 3000 | 1 |

The global cap never decides the batch-record revision, which unblocks the GMP
lot release: after the 14-day escalation wait the first lot slips 14 days,
to day 93.4, with half the illustrative doses by day 100. The per-role cap
rolls the shift-pattern decision over by a day, but with a healthy
fill-finish CMO online that no longer costs a day on the first lot. The other rolled-over item, the spare
filter order, unblocks no modelled work. Every critical item surfaced on
arrival under every policy in both runs. The verdict does not change with the
policy here: the careful player passes, and the trusting and rubber-stamp
players fail on false-readiness detection.

## Escalation-wait sensitivity

The 14-day escalation wait is a single, weakly supported number
([literature priors](literature-priors.md#2-escalation-wait-for-a-deferred-decision)),
and the exercise is a single seeded run, so the days a deferred item costs are
reported against a range of waits as well. Two opt-in options exist; neither
changes a default output.

- **Sampled wait.** `--escalation-wait sampled` on `run_exercise.py` and
  `compare_triage.py` draws each deferred item's wait from a triangular
  7/14/30-day prior (`decision_load.escalation_wait.sampled`, registered,
  uncalibrated), rounded up to whole days. The prior follows the operational
  early-response analogue in the literature note (median about a week, upper
  quartile about two weeks, a tail to about a month). Each deferred item draws
  on its own named stream, `day0:escalation_wait:<proposal id>` of
  `RandomStreams(seed, draw)`; `--escalation-draw K` picks the replicate. The
  world (federation, scenario, durations) is always drawn from replicate 0 of
  the seed, so a different draw changes only the escalation waits, and draw
  `K` gives an item the same wait under every policy and player (common
  random numbers). The record's `decision_delay` block then carries
  `escalation_wait` (mode, prior, draw) and `deferred_wait_days` is null;
  each item row keeps its own drawn delay.
- **Sweep.** `compare_triage.py --escalation-sweep` runs the careful player
  under `priority_cap` and `per_role_daily_cap` (the policies that defer or
  delay burst items) at each registered fixed wait
  (`decision_load.escalation_wait.sweep_days`: 7, 14, 30 and 90 days) and
  over the registered number of sampled draws
  (`decision_load.escalation_wait.sweep_draws`: 20), and writes
  `artifacts/day0/escalation_sweep*.{json,md}`. The 90-day point stands for
  the contested-governance tail the literature note describes (decisions
  needing cross-organisation or political sign-off); it is a sweep value
  only, not part of the sampled prior. `run_exercise.py --escalation-wait
  DAYS` accepts only those registered sweep values.

```bash
python simulation/day0/compare_triage.py --seed 7 --stress-burst --escalation-sweep
```

Seed 7, stress burst, careful player (undelayed first GMP lot day 79.4,
3000 illustrative doses by day 100). Sampled rows give the mean (median,
min-max) over 20 draws:

| Policy | Deferred / delayed items | Escalation wait | Days lost | First GMP lot, day | Doses by day 100 | First lot by day 100 |
| --- | --- | --- | --- | --- | --- | --- |
| priority_cap | 4 / 0 | 7 d | 7 | 86.4 | 1500 | yes |
| priority_cap | 4 / 0 | 14 d (default) | 14 | 93.4 | 1500 | yes |
| priority_cap | 4 / 0 | 30 d | 30 | 109.4 | 0 | no |
| priority_cap | 4 / 0 | 90 d | 90 | 169.4 | 0 | no |
| priority_cap | 4 / 0 | sampled 7/14/30, 20 draws | 16.2 (median 15, 10-24) | 95.6 (median 94.4, 89.4-103.4) | 1050 (median 1500, 0-1500) | 14 of 20 |
| per_role_daily_cap | 0 / 2 | 7, 14, 30 or 90 d | 0 | 79.4 | 3000 | yes |
| per_role_daily_cap | 0 / 2 | sampled 7/14/30, 20 draws | 0 in every draw | 79.4 in every draw | 3000 in every draw | 20 of 20 |

Under the global cap the deferred batch-record revision gates the GMP lot
release on the critical path, so every day of escalation wait is a day lost:
the cost scales one for one with the wait. At the default 14 days the first
lot still lands before day 100 (day 93.4, 1500 doses); at 30 days it slips
past day 100. The per-role cap defers nothing and loses no days, so its
result does not depend on the escalation wait at all. The ranking of the two policies on this burst is the
same at every wait; the size of the gap is set by the assumed wait. In the
standard burst the global cap defers only items that unblock no modelled
work, and neither policy loses a day at any wait.

## Trade-offs

- **Global priority cap** keeps the number of decisions low but is blind to
  who decides: five items can land on one desk, and whatever falls below the
  cap is never decided, relevant or not (two relevant items in the stress
  burst). When one of them gates critical-path work, it is the costliest
  policy in days (14 in the stress burst).
- **Per-role daily cap** enforces the envelope by construction and decides
  everything eventually, at the cost of delay and of more total decisions. If
  one role has more critical items than its cap, a critical item is delayed;
  the rubric scores that 2 and names the item rather than hiding it. A
  rolled-over item that gates critical-path work costs its delay in days.
- **Batching low-priority items** cuts decisions on noise without dropping
  anything, but it does nothing for a burst of high-priority items, and a
  relevant item mislabelled low-priority would be decided in bulk.

## Caveats

- By default one scripted player stands in for every role; the role only says
  whose desk a decision lands on. A team (`--team`, [per-role players](day0-teams.md))
  puts a different scripted player at each role. Batch and per-day effects on
  human judgement (fatigue, rubber-stamping a batch) are not modelled.
- The time cost assumes each unblocking decision lands just in time in the
  undelayed run, so a delay holds its activity by the full delay. An item
  decided early enough to leave slack before its activity would cost less; the
  model has no per-item lead time, and each item gates at most one activity.
- The 14-day escalation wait for deferred items is an illustrative,
  uncalibrated stand-in for an escalation path the exercise does not model.
  The sampled 7/14/30-day prior and the sweep values are informed by
  analogues (operational early response, high-level governance decisions),
  not by measured manufacturing or allocation decisions, and the sampled
  draws vary only the wait, not the world: they show sensitivity to one
  assumption, not uncertainty in the outcome.
- Only timing costs days: a declined item does not block or alter the
  simulated work, and follow-on lots are never gated by a decision.
- Priorities, relevance and the activity each item unblocks are
  exercise-design inputs, not system estimates.
- The dashboard shows pending proposals per role beside the envelope as a
  reading aid; its queue is a standing list, not a day, so it is not an
  envelope check.
