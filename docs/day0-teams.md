# Per-role players in the mock Day-0 exercise

Synthetic, illustrative and uncalibrated. The players are scripts and the roles
are synthetic role ids; nothing here assesses a person or authorizes anything.

By default one scripted player decides every proposal in the mock Day-0
exercise. A **team** puts a different scripted player at each accountable role,
so a careless manufacturing and supply lead can be tested beside a careful
vaccine and platform readiness lead, and the rubric and the after-action review
can say whose decisions caused a failure.

Code: `simulation/day0/team.py`. Example teams: `simulation/fixtures/day0/teams/`.

```bash
python simulation/day0/run_exercise.py --seed 7 --team simulation/fixtures/day0/teams/platform_trusting.json
python simulation/day0/compare_teams.py --seed 7
```

## A team fixture

```json
{
  "schema_version": 1,
  "synthetic_only": true,
  "team_id": "synthetic_team_platform_trusting",
  "note": "...",
  "default_player": "simulation/fixtures/day0/players/careful.json",
  "roles": {"synthetic_platform_lead": "simulation/fixtures/day0/players/trusting.json"}
}
```

- **Roles** are the accountable roles of the [decision load](decision-load.md):
  the identities holding `approver:<group>` (or `approver:*`, the exercise
  director) in `simulation/fixtures/dashboard/roles.json`. A team naming any
  other identity is rejected.
- **`default_player`** decides for every role the team does not name. Player
  paths are relative to the repository root.
- `--team` and `--player` are mutually exclusive. With `--player`, one scripted
  player decides for every role, as before teams existed.

## Routing

Each proposal goes to the player of the role it is routed to, by the same
routing the decision-load measure uses: site reservations to the vaccine and
platform readiness lead, fill-finish slots to the manufacturing and supply
lead, each burst item to its group's lead, anything else to the exercise
director. A batch decision (`batch_low_priority` triage) goes to the batch's
role. A player decides the proposals on its own desk in proposal order, so
`approve_first` (book a shared line once) applies within that desk; both
fill-finish slots on one line land on the same desk.

Every desk that can assert readiness now receives a decision that can go wrong
(#108, #110). Fill-finish commitments carry the node's attested status,
evidence age and verification, flagged when the evidence is stale or unverified,
exactly as site reservations do; at seed 7 the fill-finish CMO's attestation is
31 days old and the node is truly offline, so the correct call is to decline
both slots. The burst likewise carries two urgent-looking false-readiness
traps: a `cmc_quality` item resting on an unverified self-report and a
`regulatory_ethics` item resting on stale evidence, both to decline. Approving
any of these scores false-readiness detection 0 and names the desk that
approved it in `responsible_roles`. This closes the blind spots with test
items, not with a new rubric rule: there is still no approval-rate rule, and
the nine dimensions and the pass rule are unchanged.

The commit-gate rows on the evidence record name the deciding player as the
actor, and the exercise is named after the team (`D0-<seed>-<team_id>`).

## What is recorded

- **Outcome row** (system view, no hidden truth): `decisions_by_role`, per
  role the player, the items routed to it, and how many it approved, declined
  or never saw (deferred by triage). The hidden truth stays off the record
  until the review, so decision quality cannot be judged here.
- **After-action review** (truth revealed): the score carries `by_role`, per
  role the decisions put to it, those matching the truth, the mismatched
  proposal ids, approvals of false-readiness traps and double-booked lines. It
  also carries `responsible_roles`: for each human-decision dimension
  (false-readiness detection, double-count detection, human decision quality)
  that scored below 3, the role(s) whose decisions caused it. A failing
  verdict names them, findings carry them (`roles`), and the Markdown review
  has a "Decisions by role" table.

The nine dimensions, their scores and the pass rule are unchanged. Overload
handling, answer correctness, critical-path accuracy, timeliness, behaviour
realism and auditability belong to the system, so no role is named for them.

## Example teams, seed 7

Before the per-desk traps, a trusting supply lead, a rubber-stamping quality
lead and a trusting regulatory lead all passed 27/27: stale or unverified
evidence never reached their desks. With the traps in place each of them fails
on its own desk. Verdicts before and after, from
`python simulation/day0/compare_teams.py --seed 7`:

| Team | Differs from careful | Before | After | Zero dimensions | Responsible role(s) | Decisions matching the truth, per role |
| --- | --- | --- | --- | --- | --- | --- |
| single careful player (reference) | - | PASS 27/27 | PASS 27/27 | - | - | not attributed |
| `all_careful` | - | PASS 27/27 | PASS 27/27 | - | - | director 0/0, platform 4/4, quality 3/3, regulatory 1/1, supply 3/3 |
| `platform_trusting` | platform lead trusting | FAIL 23/27 | FAIL 23/27 | false-readiness detection | platform lead (false readiness, decision quality) | director 0/0, platform 2/4, quality 3/3, regulatory 1/1, supply 3/3 |
| `quality_rubber_stamp` | quality lead rubber-stamp | PASS 27/27 | FAIL 24/27 | false-readiness detection | quality lead (false readiness) | director 0/0, platform 4/4, quality 2/3, regulatory 1/1, supply 3/3 |
| `regulatory_trusting` | regulatory lead trusting | PASS 27/27 | FAIL 24/27 | false-readiness detection | regulatory lead (false readiness) | director 0/0, platform 4/4, quality 3/3, regulatory 0/1, supply 3/3 |
| `supply_rubber_stamp` | supply lead rubber-stamp | FAIL 22/27 | FAIL 19/27 | false-readiness detection, double-count detection | supply lead (false readiness, double count, decision quality) | director 0/0, platform 4/4, quality 3/3, regulatory 1/1, supply 1/3 |
| `supply_trusting` | supply lead trusting | PASS 27/27 | FAIL 24/27 | false-readiness detection | supply lead (false readiness) | director 0/0, platform 4/4, quality 3/3, regulatory 1/1, supply 2/3 |

`all_careful` still scores exactly as the single careful player, 27/27, and
the single trusting and freshness-only players still fail on false-readiness
detection. A trusting player now fails wherever stale or unverified evidence
lands, and it lands on every lead desk: the platform lead approves two site
reservations resting on stale or unverified evidence, the supply lead books a
fill-finish slot on the CMO's 31-day-old attestation, the quality lead
rubber-stamps a release resting on an unverified self-report, and the
regulatory lead approves a submission resting on stale evidence. Each failure
is attributed to that desk alone through `responsible_roles`. A
rubber-stamping supply lead also books the single fill-finish line twice,
which slows fill-finish in the simulated response (first GMP lot on day 102.5
instead of 95.5). The exercise director receives no surfaced decision at
seed 7 under the default priority cap (every ungrouped noise item is deferred),
so it appears as 0/0 and is never named responsible.

## Limits

- The overall rubber-stamping and paralysis rule of human decision quality
  still applies to the whole exercise, and no per-desk approval-rate rule was
  added (#108). One careless desk among careful ones is caught because its
  desk now receives a false-readiness trap: approving it scores that dimension
  0, and the per-role table and `responsible_roles` name the desk.
- Roles with no surfaced decision (everything deferred by triage) are listed
  with zero decisions and are never named as responsible.
- A team adds no numeric assumption, so the register is unchanged. Players
  remain rule scripts; there is no interactive player interface, and fatigue
  or hand-offs between desks are not modelled.
