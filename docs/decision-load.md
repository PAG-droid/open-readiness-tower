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
  falls back to the exercise director (`approver:*`).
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

## Rubric

The rubric's `overload_handling` dimension now reads the measured load:
0 when no triage ran and the envelope was breached; 1 when triage ran but some
role still exceeded the envelope; 2 when the load stayed within the envelope
but a truly critical burst item was missed, delayed past its arrival day, or
decided inside a batch; 3 otherwise. With the default configuration the scores
are unchanged: the careful player still scores 3 and passes, and an untriaged
burst still scores 0.

## Comparison

```bash
python simulation/day0/compare_triage.py --seed 7
python simulation/day0/compare_triage.py --seed 7 --stress-burst
```

Each run plays the exercise under no triage and the three policies, for the
careful, trusting and rubber-stamp scripted players, and writes
`artifacts/day0/triage_comparison*.{json,md}`. The load is the same for every
player; the scores are not. Seed 7, standard burst (10 items; 16 proposals with
gate 1):

| Policy | Decisions (items) | Peak per role-day | Breaches | Delayed | Deferred | Batched | Overload score |
| --- | --- | --- | --- | --- | --- | --- | --- |
| none | 16 (16) | 5 | 1 | 0 | 0 | 0 | 0 |
| priority_cap | 11 (16) | 4 | 0 | 0 | 5 | 0 | 3 |
| per_role_daily_cap | 16 (16) | 4 | 0 | 1 | 0 | 0 | 3 |
| batch_low_priority | 12 (16) | 4 | 0 | 0 | 0 | 6 | 3 |

The constructed stress burst (`simulation/fixtures/day0/stress_burst.json`)
puts six relevant blockers on the manufacturing and supply lead on one day:

| Policy | Decisions (items) | Peak per role-day | Breaches | Delayed | Deferred | Relevant items deferred / delayed | Overload score |
| --- | --- | --- | --- | --- | --- | --- | --- |
| none | 15 (15) | 6 | 1 | 0 | 0 | 0 / 0 | 0 |
| priority_cap | 11 (15) | 5 | 1 | 0 | 4 | 2 / 0 | 1 |
| per_role_daily_cap | 15 (15) | 4 | 0 | 2 | 0 | 0 / 2 | 3 |
| batch_low_priority | 14 (15) | 6 | 1 | 0 | 0 | 0 / 0 | 1 |

Every critical item surfaced on arrival under every policy in both runs.
Human-decision-quality and the verdict do not change with the policy here: the
careful player passes, the trusting and rubber-stamp players fail on their
gate-1 decisions.

## Trade-offs

- **Global priority cap** keeps the number of decisions low but is blind to
  who decides: five items can land on one desk, and whatever falls below the
  cap is never decided, relevant or not (two relevant items in the stress
  burst).
- **Per-role daily cap** enforces the envelope by construction and decides
  everything eventually, at the cost of delay and of more total decisions. If
  one role has more critical items than its cap, a critical item is delayed;
  the rubric scores that 2 and names the item rather than hiding it.
- **Batching low-priority items** cuts decisions on noise without dropping
  anything, but it does nothing for a burst of high-priority items, and a
  relevant item mislabelled low-priority would be decided in bulk.

## Caveats

- One scripted player stands in for every role; the role only says whose desk
  a decision lands on. Batch and per-day effects on human judgement (fatigue,
  rubber-stamping a batch) are not modelled.
- A delayed decision does not feed back into the network model: the truth run
  happens before the burst, so delay costs no simulated days here.
- Priorities and relevance are exercise-design inputs, not system estimates.
- The dashboard shows pending proposals per role beside the envelope as a
  reading aid; its queue is a standing list, not a day, so it is not an
  envelope check.
