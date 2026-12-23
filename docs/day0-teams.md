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
- `--team` and `--player` are mutually exclusive. `--player` behaves exactly as
  before: same evidence-record rows, same review, same bytes.

## Routing

Each proposal goes to the player of the role it is routed to, by the same
routing the decision-load measure uses: site reservations to the vaccine and
platform readiness lead, fill-finish slots to the manufacturing and supply
lead, each burst item to its group's lead, anything else to the exercise
director. A batch decision (`batch_low_priority` triage) goes to the batch's
role. A player decides the proposals on its own desk in proposal order, so
`approve_first` (book a shared line once) applies within that desk; both
fill-finish slots on one line land on the same desk.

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

| Team | Differs from careful | Verdict | Zero dimensions | Responsible role(s) | Decisions matching the truth, per role |
| --- | --- | --- | --- | --- | --- |
| single careful player (reference) | - | PASS 27/27 | - | - | not attributed |
| `all_careful` | - | PASS 27/27 | - | - | director 1/1, platform 4/4, quality 2/2, supply 4/4 |
| `platform_trusting` | platform lead trusting | FAIL 23/27 | false-readiness detection | platform lead (false readiness, decision quality) | director 1/1, platform 2/4, quality 2/2, supply 4/4 |
| `quality_rubber_stamp` | quality lead rubber-stamp | PASS 27/27 | - | - | director 1/1, platform 4/4, quality 2/2, supply 4/4 |
| `regulatory_trusting` | regulatory lead trusting | PASS 27/27 | - | - | director 1/1, platform 4/4, quality 2/2, supply 4/4 (no decision routed to the regulatory lead) |
| `supply_rubber_stamp` | supply lead rubber-stamp | FAIL 22/27 | double-count detection | supply lead (double count, decision quality) | director 1/1, platform 4/4, quality 2/2, supply 2/4 |
| `supply_trusting` | supply lead trusting | PASS 27/27 | - | - | director 1/1, platform 4/4, quality 2/2, supply 4/4 |

`all_careful` scores exactly as the single careful player. A trusting player
fails only where stale or unverified evidence lands: the site reservations sit
on the platform desk, so a trusting supply lead passes and a trusting platform
lead fails. A rubber-stamping supply lead books the single fill-finish line
twice, which also slows fill-finish in the simulated response (first GMP lot on
day 102.5 instead of 95.5). A rubber-stamping quality lead also passes at
seed 7: both items routed to the quality desk are priority 1-2, truth-relevant
burst items, so approving everything matches the truth and that desk receives
no decision that can go wrong. A trusting regulatory lead passes without
deciding anything: no proposal is routed to the regulatory desk at seed 7, so
it does not appear in the per-role table at all. As configured, the exercise
cannot catch a careless quality or regulatory lead; that is a finding about
the exercise (see the open design question in #110), not evidence that either
desk is safe.

## Limits

- The overall rubber-stamping and paralysis rule of human decision quality
  still applies to the whole exercise. One rubber-stamping desk among careful
  ones is caught by its per-role accuracy and by the dimension its decisions
  break, not by that rule.
- Roles with no surfaced decision (everything deferred by triage) are listed
  with zero decisions and are never named as responsible.
- A team adds no numeric assumption, so the register is unchanged. Players
  remain rule scripts; there is no interactive player interface, and fatigue
  or hand-offs between desks are not modelled.
