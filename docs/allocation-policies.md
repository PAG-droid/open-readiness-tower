# Allocation policies between competing programmes

**Synthetic, illustrative and uncalibrated.** This note frames a governance
choice for a decision-maker. It shows what each rule optimises and what the
simulator says it costs. It does not recommend an allocation for any real
programme, site or outbreak, and nothing here authorizes anything.

## The decision

When several programmes need the same scarce capacity (a drug-substance site
for their set-up campaign, a fill-finish node for their first GMP lot), someone
decides who goes first. In a real response that decision belongs to an
accountable body, for example CEPI and its partners. The multi-programme
network model of PR #80 hid this choice inside a fixed programme order. It is
now a named, configurable setting, `allocation_policy`, so the choice is
explicit and its consequences can be compared on the same simulated
replicates.

## The rules

Each rule ranks the programmes that are asking for a node at the same moment,
including those already waiting when a held node frees. Ties fall to the next
key and finally to programme number. A programme that is ready earlier still
binds earlier when nobody else is asking.

| Policy | Rule | What it optimises | What it gives up |
| --- | --- | --- | --- |
| `fixed_priority` (default) | Programme number (programme 1 first). | Predictability: a standing order agreed in advance. | Ignores readiness, waiting time and need; a later-ranked programme can queue indefinitely behind earlier ones. |
| `first_ready` | Earliest request first, then programme number. | Procedural fairness: first come, first served. | Rewards whoever happened to be ready first, not whoever matters most or uses capacity best. |
| `mission_priority` | Highest registered illustrative weight per programme number (`simulation/fixtures/allocation_policy.json`: programme 2 weighted 2, the others 1), then earliest request. | An explicit mission choice, for example favouring a programme against a novel pathogen. | Other programmes wait longer; the weights are a value judgement and must be owned as one. |
| `fewest_options` | Fewest free eligible nodes, then fewest eligible nodes, then earliest request. | Throughput: a programme with few alternatives binds first, so flexible programmes take the others and more run in parallel (a most-constrained-first heuristic). | Can starve a flexible programme; it reduces to `first_ready` when all contenders share the same eligible nodes. |
| `most_delayed` | Most set-up contention days already lost, then earliest request. | Compensating fairness: a programme that already lost time at one bottleneck goes first at the next. | Can delay a programme that is about to finish; it reduces to `first_ready` when nobody has waited yet. |

Out of scope: pre-emption (taking a node back from a programme mid-campaign)
and reservation (holding a node idle for a programme not yet ready). Both
change what "held" means and would need their own tests; they are not
modelled. Follow-on lots after the first GMP lot alternate on a shared site,
fewest lots first, under every policy by default; when opt-in
`lot_fill_finish_contention` is enabled (`--lot-fill-finish-contention`),
follow-on lots also contend one at a time per fill-finish node and waiting
lots are ordered by the same active allocation policy.

## How the comparison is run

```bash
python simulation/monte_carlo/compare_policies.py --n 280 --base-seed 7 --programmes 3 --no-early-stop
```

It runs the three Monte-Carlo fixtures (`arm_4_nodes.json`,
`arm_4_plus_20_nodes.json`, `arm_4_plus_20_gated.json`) once per policy with
three competing programmes. Every policy uses the same replicates and the same
named random streams, so scenarios, federations, per-node draws and activity
durations are identical; the script checks that the scenarios match before it
reports. Output goes to `artifacts/policy-comparison/` (`comparison.json` is
byte-identical for the same seed; `comparison.md` is the table below).

To check whether the readings hold on other seeds, add `--seeds`:

```bash
python simulation/monte_carlo/compare_policies.py --n 56 --seeds 7 11 13 --programmes 3
```

That runs the comparison once per base seed and writes `seeds.json` and
`seeds.md` to the same `--out` folder (default `artifacts/policy-comparison/`)
instead of `comparison.json` and `comparison.md`; without the option the
output is unchanged.

## What the comparison shows

Base seed 7, 280 replicates per arm, stratified sampling, no early stop, three
competing programmes, common random numbers across policies. Confidence: low
(every parameter is uncalibrated). "Within 100 d" is the share of programmes
with a first GMP lot on or before day 100; p50/p90 are days to each
programme's first GMP lot ("beyond" means beyond the 180-day horizon); doses
are illustrative doses by day 100, summed over programmes (mean); the wait is
the total set-up contention wait over programmes (mean days). Fairness: the
worst programme's share within 100 days, and the mean spread between the
latest and earliest first lot across programmes (an unreached lot counted at
day 180). "Changed" counts replicates in which any programme's milestone
differs from `fixed_priority`.

| Arm | Policy | Within 100 d | P1 p50 / p90 | P2 p50 / p90 | P3 p50 / p90 | Doses by day 100 | Wait (d) | Worst share | Spread (d) | Changed |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 nodes | `fixed_priority` | 0.541 | 85.2 / 141.8 | 102.7 / beyond | 107.8 / beyond | 6,647 | 74.7 | 0.450 | 54.6 | - |
| 4 nodes | `first_ready` | 0.541 | 85.6 / 168.6 | 103.2 / beyond | 103.9 / beyond | 6,647 | 74.8 | 0.445 | 54.7 | 30 |
| 4 nodes | `mission_priority` | 0.541 | 86.4 / 170.3 | 101.5 / beyond | 106.5 / beyond | 6,647 | 74.7 | 0.461 | 54.7 | 33 |
| 4 nodes | `fewest_options` | 0.541 | 85.6 / 168.6 | 103.2 / beyond | 103.9 / beyond | 6,647 | 74.8 | 0.445 | 54.7 | 30 |
| 4 nodes | `most_delayed` | 0.541 | 85.6 / 168.6 | 103.2 / beyond | 103.9 / beyond | 6,647 | 74.8 | 0.445 | 54.7 | 30 |
| 4 + 20 nodes | `fixed_priority` | 0.768 | 82.9 / 116.1 | 81.9 / 123.1 | 83.1 / 142.7 | 12,456 | 18.1 | 0.751 | 32.1 | - |
| 4 + 20 nodes | `first_ready` | 0.770 | 82.9 / 116.9 | 81.9 / 123.8 | 83.1 / 142.4 | 12,477 | 18.1 | 0.755 | 32.2 | 14 |
| 4 + 20 nodes | `mission_priority` | 0.771 | 83.6 / 123.6 | 81.8 / 120.1 | 83.1 / 142.7 | 12,481 | 18.0 | 0.762 | 32.2 | 22 |
| 4 + 20 nodes | `fewest_options` | 0.770 | 82.9 / 116.9 | 81.9 / 123.8 | 83.1 / 142.4 | 12,477 | 18.1 | 0.755 | 32.2 | 14 |
| 4 + 20 nodes | `most_delayed` | 0.770 | 82.9 / 116.9 | 81.9 / 123.8 | 83.1 / 142.4 | 12,477 | 18.1 | 0.755 | 32.2 | 14 |
| 4 + 20, gated | `fixed_priority` | 0.716 | 83.9 / 122.0 | 83.8 / 119.4 | 91.5 / 152.2 | 9,488 | 27.1 | 0.613 | 38.4 | - |
| 4 + 20, gated | `first_ready` | 0.718 | 84.0 / 124.4 | 83.8 / 122.1 | 90.2 / 151.7 | 9,509 | 27.1 | 0.626 | 38.5 | 15 |
| 4 + 20, gated | `mission_priority` | 0.718 | 84.1 / 129.6 | 83.8 / 117.4 | 90.2 / 152.2 | 9,514 | 27.0 | 0.623 | 38.5 | 23 |
| 4 + 20, gated | `fewest_options` | 0.718 | 84.0 / 124.4 | 83.8 / 122.1 | 90.2 / 151.7 | 9,509 | 27.1 | 0.626 | 38.5 | 15 |
| 4 + 20, gated | `most_delayed` | 0.718 | 84.0 / 124.4 | 83.8 / 122.1 | 90.2 / 151.7 | 9,509 | 27.1 | 0.626 | 38.5 | 15 |

Readings, all within this simulated, uncalibrated model:

- **The rule mostly moves delay between programmes; it barely changes the
  total.** Across policies the share of programmes within 100 days moves by at
  most 0.2 points, total doses by at most about 26 illustrative doses (0.2 %),
  and total contention wait by under 0.1 day. Capacity sets the total: going
  from 4 to 24 nodes lifts the share within 100 days from 0.54 to 0.77 under
  every rule, and gating removes about 0.05 of it.
- **Who carries the delay does change.** Under `fixed_priority` the
  lowest-ranked programme carries it (in the 4-node arm P3's median first lot
  is day 107.8; its mean set-up wait is 36.9 days against 10.4 for P1). Under
  `first_ready` P3's median improves to day 103.9 and the cost moves into
  P1's tail (p90 from day 141.8 to 168.6). `mission_priority` buys the
  favoured programme P2 a better median and tail (in the larger arms its p90
  improves by 3 days ungated and 2 days gated) and charges it to P1 (p90 worse
  by 7.5 to 7.6 days).
- **Fairness measures disagree with each other.** `mission_priority` raises
  the worst programme's share within 100 days in all three arms (in the
  4-node arm the worst-off programme under `fixed_priority` is P2, the one it
  favours); `first_ready` raises it in the two larger arms and lowers it in
  the 4-node arm. The spread of first-lot days hardly moves under any rule.
  Which measure counts is part of the governance choice.
- **Two rules made no difference here.** `fewest_options` and `most_delayed`
  gave exactly the `first_ready` result in every replicate. In these arms the
  programmes contending for the same node never differed in free or eligible
  nodes in a way that changed an outcome, and no later requester had lost
  more time than an earlier one. Constructed cases in
  `simulation/tests/test_allocation_policy.py` show where they do differ:
  with a programme that can use only one shared site, `fewest_options` lets
  both programmes run in parallel and releases 5,000 instead of 2,000
  illustrative doses by day 100; and `most_delayed` lets a programme that
  already waited 35 days for a site fill before one that asked earlier.
- **The rule rarely binds.** A policy changed some programme's milestone in
  only 14 to 33 of 280 replicates per arm. Most of the time, requests do not
  coincide, and a programme ready earlier binds earlier under every rule.
- **Follow-on lot fill-finish contention widens the policy trade-off on lot
  waits.** With `lot_fill_finish_contention` enabled for two programmes on the
  4-node arm (base seed 7, 56 stratified replicates, no early stop),
  `fixed_priority` puts most of the follow-on lot waiting on the
  lower-priority programme (mean 28.9 days for P2 against 6.7 days for P1),
  whereas `first_ready` splits it more evenly (19.1 days for P1 against 16.5
  days for P2); mean total illustrative doses by day 100 fall about 2.9 %
  (from 7,360 to 7,149) versus the default with the option off.

## Does the ranking hold across seeds?

Run with `--seeds 7 11 13 --n 56 --programmes 3` (about one and a half minutes;
56 replicates per arm instead of 280, so the numbers are noisier than the table
above). Each cell is the share of programmes within 100 days / the worst
programme's share within 100 days. Rank 1 is the highest share, then the
highest worst share; tied policies share a competition rank (1, 2, 2, 2, 5).
These are simulated, uncalibrated numbers like the rest of this page.

| Arm | Policy | Seed 7 | Seed 11 | Seed 13 | Rank on seeds 7, 11, 13 |
| --- | --- | --- | --- | --- | --- |
| 4 nodes | `fixed_priority` | 0.527 / 0.400 | 0.585 / 0.385 | 0.543 / 0.432 | 5, 5, 1 |
| 4 nodes | `first_ready` | 0.527 / 0.432 | 0.585 / 0.398 | 0.534 / 0.419 | 2, 2, 3 |
| 4 nodes | `mission_priority` | 0.527 / 0.439 | 0.594 / 0.385 | 0.543 / 0.432 | 1, 1, 1 |
| 4 nodes | `fewest_options` | 0.527 / 0.432 | 0.585 / 0.398 | 0.534 / 0.419 | 2, 2, 3 |
| 4 nodes | `most_delayed` | 0.527 / 0.432 | 0.585 / 0.398 | 0.534 / 0.419 | 2, 2, 3 |
| 4 + 20 nodes | `fixed_priority` | 0.769 / 0.703 | 0.772 / 0.697 | 0.712 / 0.611 | 5, 2, 1 |
| 4 + 20 nodes | `first_ready` | 0.778 / 0.755 | 0.772 / 0.697 | 0.712 / 0.611 | 1, 2, 1 |
| 4 + 20 nodes | `mission_priority` | 0.778 / 0.755 | 0.780 / 0.697 | 0.712 / 0.611 | 1, 1, 1 |
| 4 + 20 nodes | `fewest_options` | 0.778 / 0.755 | 0.772 / 0.697 | 0.712 / 0.611 | 1, 2, 1 |
| 4 + 20 nodes | `most_delayed` | 0.778 / 0.755 | 0.772 / 0.697 | 0.712 / 0.611 | 1, 2, 1 |
| 4 + 20, gated | `fixed_priority` | 0.728 / 0.558 | 0.707 / 0.481 | 0.705 / 0.534 | 5, 2, 1 |
| 4 + 20, gated | `first_ready` | 0.737 / 0.611 | 0.707 / 0.481 | 0.705 / 0.534 | 1, 2, 1 |
| 4 + 20, gated | `mission_priority` | 0.737 / 0.611 | 0.716 / 0.481 | 0.705 / 0.534 | 1, 1, 1 |
| 4 + 20, gated | `fewest_options` | 0.737 / 0.611 | 0.707 / 0.481 | 0.705 / 0.534 | 1, 2, 1 |
| 4 + 20, gated | `most_delayed` | 0.737 / 0.611 | 0.707 / 0.481 | 0.705 / 0.534 | 1, 2, 1 |

The seed-7 ranking does not hold on the other seeds: no arm has the same
policy order on all three seeds. Many cells are exact ties (`first_ready`,
`fewest_options` and `most_delayed` often give identical numbers), so they
share a rank rather than splitting by config order. The gap in share within 100 days
between policies is at most about 0.9 points on every arm and seed. The worst
programme's share moves more on seed 7, where `fixed_priority` is about 3 to 5
points below the other policies (0.703 against 0.755 with 4 + 20 nodes, 0.558
against 0.611 gated), but that gap shrinks or disappears on seeds 11 and 13.

What does hold is the larger reading: capacity moves the total share far more
than the rule does (from 0.53-0.59 with 4 nodes to 0.71-0.78 with 4 + 20 nodes,
depending on the seed), while the rule moves it by at most about a point. The
seed-7 conclusion stands; its exact policy order, and the size of the
`fixed_priority` fairness gap, should not be read as stable.

## Caveats

- Uncalibrated, synthetic and illustrative. No value here describes a real
  site, programme, pathogen or capacity.
- One base seed (7) and 280 replicates per arm. Differences of a few tenths
  of a point or a few days are within what another seed could move.
- A simple contention model: one programme per site at a time for set-up,
  one per fill-finish node for the first fill, bindings made once and never
  revised, no pre-emption, reservation, partial capacity, yield or lot
  failure. Richer contention (several lines per site, re-binding) could make
  the rule matter more.
- Programmes differ only by position and platform: they run the same graph
  against the same pathogen, so a mission weight is attached to a programme
  number, not to a real pathogen's characteristics.
- The arms' top-level metrics and the static critical path describe programme
  1, as before.

## Options for a decision-maker

The simulator does not choose. It can help a governance body see what each
option protects and who pays for it:

1. Keep a standing order (`fixed_priority`) when predictability matters most,
   accepting that the lowest-ranked programme absorbs the delay.
2. Use first come, first served (`first_ready`) when procedural neutrality
   matters most, accepting that readiness, not importance, decides.
3. Name a mission priority (`mission_priority`) when one programme matters
   more, owning the weights as a value judgement and the cost to the others.
4. Use a throughput rule (`fewest_options`) or a compensating rule
   (`most_delayed`) when contenders differ in flexibility or in time already
   lost; in these arms neither differed from first come, first served.

In every case the larger lever in this model is capacity, not the rule.
