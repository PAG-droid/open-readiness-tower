# What moves the 100-day answer

**Synthetic, illustrative and uncalibrated. Simulated, not a forecast.** This
page ranks the model's opt-in settings ("levers") by how much each one moves
its headline answer: the share of simulated responses that release a first GMP
lot within 100 days. It describes how sensitive *this model* is to *its own
assumptions*. It says nothing about any real site, regulator, programme or
outbreak, it is not a ranking of real-world policies, and it authorizes
nothing.

## How the comparison works

Each earlier change to the model added one optional setting and measured it on
its own. Here they are all measured the same way, so they can be put in one
table:

- **One baseline.** The default network of 4 founding nodes plus 20 virtual
  partners, with every setting at its default, seed 7. This is the published
  default run: first GMP lot median (p50) **78.14 days**, 86% of runs within
  100 days.
- **The same simulated worlds.** Every variation reruns exactly the 224
  simulated outbreaks of the default run, with the same random draws
  ("common random numbers"). A difference between two rows therefore comes
  from the setting that changed, not from luck of the draw.
- **One change at a time.** Each row changes a single setting against its
  reference row, usually the baseline. A test checks that nothing else
  differs.
- **Ranked by the share within 100 days.** The "share change" is in
  percentage points, paired run by run, with its standard error (SE). A change
  smaller than about two standard errors is not distinguishable from zero on
  this seed.

Words used below: a *GMP lot* is the first batch made to manufacturing
standard; *fill-finish* is putting the product into vials; *tech transfer* is
setting up a process at a new site; *pp* means percentage points.

## The ranked table

Seed 7, 224 replicates, baseline arm "4 + 20 nodes". Days are simulated days
from Day 0. "Beyond horizon" means later than day 180, the end of the run.

| Rank | Lever | Setting changed | Compared with | First GMP lot p50 / p90 (days) | Share within 100 days | Share change (pp, SE) | First lot change (mean days, SE) | Illustrative doses by day 100 (mean) |
|---|---|---|---|---|---|---|---|---|
| - | Baseline | default settings | - | 78.14 / 106.17 | 0.862 | - | - | 4,088 |
| 1 | Fill-finish reserved in advance | no fill-finish capacity reserved | baseline | 159.71 / beyond horizon | 0.007 | -85.6 (2.3) | +69.7 (1.5) | 20 |
| 2 | Tech-transfer speed | site set-up about twice as long | baseline | 116.86 / 173.38 | 0.238 | -62.4 (3.2) | +39.0 (0.8) | 726 |
| 3 | Competing programmes | 3 programmes instead of 1 | baseline | 83.62 / 116.35 | 0.776 | -8.6 (2.0) | +4.5 (0.9) | 2,995 |
| 4 | Fill-finish reserved in advance | half reserved, waiting starts when needed | baseline | 81.24 / 134.03 | 0.784 | -7.8 (1.8) | +5.2 (1.4) | 3,300 |
| 5 | Network size | 4 nodes instead of 4 + 20 | baseline | 79.44 / 121.37 | 0.829 | -3.3 (2.5) | +0.2 (1.1) | 4,300 |
| 6 | Fill-finish reserved in advance | half reserved, waiting starts on Day 0 | baseline | 80.22 / 112.61 | 0.833 | -2.9 (1.1) | +1.9 (0.6) | 3,680 |
| 7 | Negotiation gating | only partners who agree in time keep their sites | baseline | 78.66 / 108.05 | 0.859 | -0.3 (1.6) | +0.9 (0.9) | 3,746 |
| 8 | Allocation rule (3 programmes) | `mission_priority` | 3 programmes, `fixed_priority` | 84.08 / 127.44 | 0.779 | +0.3 (0.2) | +2.2 (0.5) | 2,794 |
| 9 | Allocation rule (3 programmes) | `first_ready` | 3 programmes, `fixed_priority` | 83.75 / 117.76 | 0.778 | +0.2 (0.2) | +0.8 (0.3) | 2,937 |
| 10 | Authorisation pathway | review keyed to the pathway | authorisation step on, default review | 78.14 / 106.17 | 0.862 | 0 (0) | 0 (0) | 4,088 |

With several programmes, the first-lot and dose columns describe programme 1;
the share counts every programme. Over the three programmes together,
illustrative doses by day 100 average about 12,700 under every allocation
rule.

Two outcomes are not the first GMP lot, so they sit outside the ranking:

| Outcome | Setting | Result | Change |
|---|---|---|---|
| Days to authorisation (opt-in authorisation step) | step on, default review | p50 140.7 days; 20% authorised within 120 days | reference |
| Days to authorisation | review keyed to the pathway | p50 123.5 days; 41% authorised within 120 days | -14.3 days (SE 1.0) |
| First lot released for supply (opt-in site-licensure step) | step on | site approved p50 128.3 days; first supply lot p50 129.4 days; 17% supplied within 100 days | supply comes 42.9 days (SE 1.9) after the first GMP lot on average; share within 100 days -69.2 pp (SE 3.1) |

One interaction was measured: slower tech transfer and half the fill-finish
capacity reserved, both at once. The share within 100 days falls by 66.0 pp
(SE 3.2), about 4.2 pp (SE 1.3) less than the two single changes added
together (-62.4 and -7.8). The effects overlap rather than stack: once slow
set-up has pushed most runs past day 100, a fill-finish wait has fewer runs
left to push out.

## Does the ranking hold across seeds?

The table above is one seed. The same comparison was rerun with base seeds 11,
13, 17 and 23; each seed uses its own converged default set (224, 140, 196,
280 and 252 replicates for seeds 7, 11, 13, 17 and 23). Seed 7 reproduces the
table above exactly. Each cell is the share change in percentage points
against the lever's reference row, with its SE. Levers tied on a seed share a rank.

| Lever | Seed 7 | Seed 11 | Seed 13 | Seed 17 | Seed 23 | Rank on every seed? |
|---|---|---|---|---|---|---|
| No fill-finish capacity reserved | -85.6 (2.3) | -89.1 (2.6) | -80.3 (2.8) | -78.9 (2.4) | -86.6 (2.1) | 1 on every seed |
| Site set-up about twice as long | -62.4 (3.2) | -63.2 (4.1) | -59.1 (3.5) | -59.4 (2.9) | -65.3 (3.0) | 2 on every seed |
| 3 programmes instead of 1 | -8.6 (2.0) | -11.4 (2.5) | -7.5 (2.2) | -7.5 (1.9) | -9.1 (2.0) | 3 on every seed |
| Half reserved, waiting starts when needed | -7.8 (1.8) | -9.4 (2.5) | -4.8 (1.5) | -5.3 (1.3) | -6.6 (1.6) | 4, except 5 on seed 13 |
| 4 nodes instead of 4 + 20 | -3.3 (2.5) | -2.7 (3.0) | -5.8 (3.1) | -1.4 (2.7) | -2.9 (2.6) | varies (4 to 7) |
| Half reserved, waiting starts on Day 0 | -2.9 (1.1) | -3.2 (1.5) | -0.2 (0.3) | -1.1 (0.6) | -2.1 (0.9) | varies (6 to 8) |
| Negotiation gating | -0.3 (1.6) | -3.7 (2.3) | +1.1 (1.6) | -0.8 (1.7) | 0.0 (1.6) | varies (5 to 8) |
| `mission_priority` (3 programmes) | +0.3 (0.2) | +0.3 (0.5) | 0.0 (0.0) | -0.1 (0.1) | 0.0 (0.2) | varies (8 to 9) |
| `first_ready` (3 programmes) | +0.2 (0.2) | -0.1 (0.1) | +0.2 (0.2) | -0.1 (0.1) | -0.2 (0.2) | varies (7 to 9) |
| Review keyed to the pathway | 0 | 0 | 0 | 0 | 0 | varies (8 to 10) |

What holds on every seed:

- **The top three, in order.** Fill-finish reserved in advance, tech-transfer
  speed and competing programmes rank 1, 2 and 3 on all five seeds, and the
  first two are each larger than everything else combined.
- **The interaction.** Slower tech transfer with half the fill-finish
  reserved costs less than the two single changes added together on every
  seed: by +4.2 (SE 1.3), +7.6 (2.2), +2.4 (1.1), +3.6 (1.1) and +3.6 (1.2) pp.
- **The allocation rule is not a speed lever.** Its share change stays within
  0.3 pp on every seed.
- **The outcomes outside the ranking.** Review keyed to the pathway brings
  authorisation 13.1 to 15.1 days earlier (SE about 1). With the site-licensure
  step on, the first lot released for supply comes 39.8 to 46.6 days after the
  first GMP lot on average, and the share supplied within 100 days falls by
  67.1 to 74.1 pp.

What does not hold:

- **The baseline itself.** The seed-7 default (p50 78.1 days, 86% within 100
  days) is one draw. Across the five seeds the default first GMP lot p50 is
  77.0 to 83.5 days and the share within 100 days is 0.79 to 0.89. Quote the
  range, not the seed-7 value.
- **The order below rank 4.** Network size, Day-0 reservation, negotiation
  gating and the allocation rules each move the share by at most about 6 pp
  and change places between seeds. Reserving half with the wait starting on
  Day 0 costs a little on every seed (0.2 to 3.2 pp); the others are within
  about two standard errors of zero on every seed. Read them as small, not as
  an order.

To reproduce, run the `--seeds` command under [Reproduce](#reproduce).

## What each lever means, and what it does not

**Fill-finish capacity reserved in advance.** By default every fill-finish
node is treated as already contracted, so the first GMP lot can be filled as
soon as it is ready. The opt-in setting makes unreserved capacity wait a
sampled lead time (30 to 150 days, most likely 60) before its first fill. With
nothing reserved, almost no run reaches a first lot by day 100; with half
reserved, about 8 pp fewer runs do; if the waiting starts on Day 0 instead of
when the lot is ready, the wait mostly overlaps other work and the loss is
about 3 pp. *It means* that in this model, holding fill-finish capacity in
advance is worth as much as everything else upstream. *It does not mean* real
lead times are 30 to 150 days: the prior comes from grey literature and is
uncalibrated ([literature priors](literature-priors.md), section 4).

**Tech-transfer speed.** The `site_transfer_speed` group of the
`pandemic_observed` assumption set makes every site's set-up steps take about
twice as long, the timescale reported during the 2020-2022 pandemic response.
The median first lot moves from 78 to 117 days and the share within 100 days
drops by 62 pp. *It means* the 100-day answer rests heavily on the defaults'
fast set-up, which represent a design aspiration. *It does not mean* real
transfers take exactly twice as long: the doubling is a derived reading of
one emergency, applied uniformly.

**Competing programmes.** Three programmes compete for the same sites instead
of one. The share of programmes with a first lot by day 100 falls by about
9 pp; the latest of the three programmes reaches its first lot at about day 96
(median). *It means* sharing scarce sites costs time even under a simple,
orderly queue. *It does not mean* three is a realistic number, or that the
model captures how real programmes would negotiate access.

**Allocation rule at three programmes.** Who gets a contested site first:
programme 1 always (`fixed_priority`, the reference here), whoever is ready
first (`first_ready`), or a stated mission weight (`mission_priority`). The
overall share hardly changes (under 0.3 pp); what changes is *who* waits:
under `mission_priority` programme 1's share within 100 days falls from 0.80
to 0.77 as the weighted programme moves ahead. *It means* the rule is mainly a
fairness and priority choice, not a speed lever, in this model. *It does not
mean* any rule is right; see [allocation policies](allocation-policies.md).

**Network size.** Only the 4 founding nodes instead of 4 plus 20 virtual
partners. The share falls by about 3 pp, within about one and a half standard
errors of zero; the median first lot barely moves. *It means* extra partners
of mixed data maturity add little to the *first* lot, because the first lot
uses the best available site. *It does not mean* a larger network is useless:
its value would show in later lots, in resilience to disruption, and in more
programmes, which this headline does not measure. The pairing is also weaker
here, because the two networks are different sets of synthetic nodes.

**Negotiation gating.** Only partners who agree to join within the agreement
window keep their drug-substance sites. No measurable change in the share
(-0.3 pp, SE 1.6). *It means* in this model the first lot rarely depends on a
late-joining partner. *It does not mean* negotiation never matters: the
behaviour rules are simple and the agreement window is a placeholder.

**Authorisation pathway.** With the opt-in authorisation step on, review time
becomes a milestone after the dossier. Keying review to the pathway (reliance
on a reference authorisation for lower-maturity sites) brings authorisation
about 14 days earlier and roughly doubles the share authorised within 120 days
(20% to 41%). It does not move the first GMP lot, so its share change in the
ranked table is zero by construction. *It does not mean* any real regulator
behaves this way; the reference authority is a single programme-level
assumption ([literature priors](literature-priors.md#the-authorisation-step)).

**Site licensure (reported, not ranked).** With the opt-in site-licensure
step, a newly set-up site can supply only once its authority approves it. The
first GMP lot is unchanged, but the first lot released for supply waits for
the approval: on average about 43 days after the first lot, and only 17% of
runs supply within 100 days. Its approval-time prior rests on **weak
evidence**: one documented case of a new site's approval and no published
duration for reliance
([literature priors](literature-priors.md#the-site-licensure-step)). Read it as
"approval of new sites could matter as much as manufacturing", not as a
measured delay.

## A different kind of result: Day-0 decisions

Two levers concern the people running the response on Day 0: how a burst of
decisions is triaged, and how long a deferred decision waits for escalation.
They come from a **single seeded exercise** (one simulated world, seed 7, a
constructed burst of 9 decisions), not from the 224-run Monte-Carlo above, so
they have no spread or standard error and must not be compared row for row
with the table above.

| Triage policy (stress burst) | Escalation wait for deferred items | Days lost on the first GMP lot | First GMP lot (day) | Illustrative doses by day 100 |
|---|---|---|---|---|
| No triage | - | 0 | 95.5 | 1,000 |
| Global daily cap (`priority_cap`) | 7 / 14 / 30 / 90 days | 7 / 14 / 30 / past horizon | 102.5 / 109.5 / 125.5 / none | 0 |
| Global daily cap (`priority_cap`) | sampled 7-30 days, 20 draws | mean 16.2 (range 10-24) | mean 111.7 | 0 in every draw |
| Per-role daily cap (`per_role_daily_cap`) | any wait, 7 to 90 days | 1 | 96.5 | 1,000 |

The global cap defers a decision on the critical path, so the first lot slips
by the whole escalation wait; the per-role cap delays two items instead of
deferring them, costs one day, and never depends on the wait. *It means* how decisions are triaged can matter
as much as a manufacturing lever, in this exercise. *It does not mean* real
decision-makers would defer the same items; see
[decision load](decision-load.md).

## Caveats

- **One at a time.** Each row moves one setting. Real levers move together,
  and only one interaction (tech transfer with half reservation) is measured.
- **One seed per table.** The ranked table comes from seed 7 and 224
  simulated outbreaks; standard errors describe sampling within that set.
  [Five seeds](#does-the-ranking-hold-across-seeds) confirm the top three
  levers and the interaction, and move the baseline and the smaller effects.
- **Uncalibrated.** Every number rests on registered, uncalibrated priors over
  synthetic nodes. The ranking reflects the size of the assumed changes as
  much as the model's structure: a smaller assumed lead time or a milder
  transfer slow-down would rank lower.
- **The headline is narrow.** The share of first GMP lots by day 100 says
  nothing about dose volumes later, equity of access, or resilience.
- **No new mechanism.** The comparison reruns existing settings; it changes no
  default and no published figure.

## Reproduce

    python simulation/monte_carlo/compare_levers.py
    python simulation/monte_carlo/compare_levers.py --seeds 7 11 13 17 23
    python simulation/day0/compare_triage.py --seed 7 --stress-burst
    python simulation/day0/compare_triage.py --seed 7 --stress-burst --escalation-sweep

The first command uses seed 7 and `--n 280` by default (the default run
converges at 224 replicates) and takes about three minutes on a laptop. It
writes `artifacts/levers/comparison.json` (identical bytes on every run) and
`comparison.md`. `--lever KEY` runs a subset (reference rows are added
automatically) and `--no-interaction` skips the interaction run. The second
command builds the [cross-seed table](#does-the-ranking-hold-across-seeds): it
runs the comparison once per base seed and writes `seeds.json` and `seeds.md`
(one row per lever and seed with the share change and its SE, the baseline per
seed, each seed's ranking, with tied levers sharing a rank, and the
interaction per seed); it takes about five times as long. The Day-0
commands write to `artifacts/day0/`.
