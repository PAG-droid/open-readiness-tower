# Literature priors for five placeholder assumptions

**Synthetic, illustrative and uncalibrated.** This note sets five placeholder
assumptions in the simulation register beside what published evidence says
about the quantities they stand for. The evidence **informs priors and
calibrates nothing**. Every register entry stays `uncalibrated`, no default
value changes, and no published artefact changes. Where the evidence pulls
away from a default, the alternative value is offered as an opt-in assumption
set, `pandemic_observed`, which a run must ask for. Nothing here describes the
capacity of any real organisation, and nothing here is a forecast.

Almost all the quantitative evidence comes from the 2020-2022 pandemic vaccine
response: one emergency, under unusual political priority and resourcing. It
may be optimistic for a less salient outbreak, and pessimistic for a response
that has pre-positioned what that one lacked.

Conventions:

- **Stated**: a number or phrase written in the source, quoted with its
  location. Words in square brackets replace a pathogen name, which the
  [scenario content policy](scenario-content-policy.md) keeps out of this
  repository. For the same reason, reference titles that name a pathogen are
  omitted below; follow the DOI or URL.
- **Interpretation**: a reading or derivation by the authors of this note.
  Always labelled.
- Peer-reviewed DOIs were checked for existence and for retractions,
  expressions of concern and predatory-journal flags (none found). Grey
  literature was retrieved directly. Several journal papers were read only as
  abstracts or full-text excerpts; this is flagged where it matters.

How the model's Day 0 and day-100 milestones compare with the public 100 Days
Mission definitions is explained in [milestone definitions](milestone-definitions.md).

## Summary

| # | Placeholder | Default (unchanged) | Evidence strength | `pandemic_observed` (opt-in) |
|---|---|---|---|---|
| 1 | Decision envelope | 4 decisions per accountable role per day | None for the number; weak for the idea of a per-role bound | Not changed |
| 2 | Escalation wait for a deferred decision | 14 days | Weak (analogues only) | Not changed; a separate Day-0 option samples triangular 7/14/30 d and sweeps 7/14/30/90 d (section 2) |
| 3 | Technology transfer | Second-site step 18 d (14.4/18/27); site set-up steps scaled by an archetype speed with median 0.74-1.35 | Moderate that transfers took months, not weeks; weak for any precise number | Site speed median doubled; second-site step 30/90/210 d |
| 4 | Fill-finish lead time | `gmp_lot_released` 6 d (4.8/6/9); capacity pre-reserved | Weak | Not changed; a separate opt-in lead time for unreserved capacity, 30/60/150 d (section 4) |
| 5 | Emergency regulatory review | Keyed to site maturity: modes 30-75 d, lower maturity longer | Moderate to strong for the pandemic's review durations | Keyed to pathway: independent first review 15/22/60 d, reliance 2/7/30 d |

Two findings deserve a decision-maker's attention:

- **The default technology transfer is faster than any reported pandemic-era
  case.** The defaults represent the 100 Days Mission aspiration (transfer
  packages, sites and assays agreed in advance), not observed practice. No
  source retrieved shows that a second-site transfer of under 30 days has been
  achieved. Under the observed timescale, the share of simulated replicates
  with a first GMP lot within 100 days falls from about 0.83-0.86 to about
  0.21-0.24 (table below).
- **The defaults give lower-maturity sites longer regulatory reviews; the
  pandemic evidence points the other way.** In a study of 194 regulators,
  approval time *rose* with regulatory maturity (rho = 0.51), because less
  mature regulators relied on a reference authorisation or a WHO Emergency Use
  Listing. Maturity predicted the *pathway* more than the speed.

## 1. Decision envelope

**Default.** `decision_load.envelope.max_decisions_per_role_per_day = 4` and
`decision_load.per_role_daily_cap.cap_per_role_per_day = 4`
(`simulation/fixtures/day0/decision_load.json`). [Decision load](decision-load.md)
already calls it "a governance choice, not a measured human limit".

**What the evidence says.**

- Span of control in incident command concerns *people supervised*, not
  decisions taken. FEMA (2017), p. 21 (stated): "The optimal span of control
  for incident management is one supervisor to five subordinates; however,
  effective incident management frequently necessitates ratios significantly
  different from this. The 1:5 ratio is a guideline".
- Decision-fatigue studies measure drift across many repetitive decisions, not
  a ceiling on consequential ones, and their effects are contested. Shroff and
  Vamvourellis (2022), abstract (stated): "to the extent that decision fatigue
  plays a role in pretrial release judgments, effects are small and
  inconsistent with previous explanations implicating psychological depletion
  processes." Torres and Williams (2022), abstract only (stated): in 284 bail
  hearings, "judicial fatigue, measured as case order and session duration,
  limited the engagement for one judge, affected set bail amounts for both
  judges".
- An emergency-operations-centre case study (Li et al., 2021) describes
  structures and functions; it reports no decision rate.

**Interpretation.** No retrieved source counts consequential governance or
allocation decisions per accountable person per day. The 1:5 span guideline
supports bounding load per role; it does not support the number 4.

**Evidence strength: none** for the number; weak for the concept.

**Alternative used.** None. Keep 4 as a stated governance choice. A sensitivity
sweep of 2 to 8 would show how triage outcomes depend on the cap; a variant
that scales the cap with the lanes a role covers is a structural option.

## 2. Escalation wait for a deferred decision

**Default.** `decision_load.decision_delay.deferred_wait_days = 14`: the
assumed wait before a deferred, never-decided blocker in the mock Day-0
exercise is decided outside the exercise ([decision load](decision-load.md)).

**What the evidence says.** No source measures the latency of deferred
manufacturing or allocation decisions in an outbreak. The analogues:

- Operational early response against the 7-1-7 target. Bochner et al. (2023),
  results (stated), 41 events in five countries: "All seven early response
  actions were completed within a median of 8 days (range 0–72; IQR 4–15) and
  were slowest for vaccine-preventable diseases (median 31 days [range 4–72;
  IQR 17–44])". Nakiire et al. (2025), abstract only (stated): of 42 events,
  "19 (45%) met the 7-day early response target". Watakulsin et al. (2026),
  abstract (stated): over 1,435 events the median response duration was "2
  (0–5) days".
- High-level governance decisions. Wilder-Smith and Osman (2020) (stated): "The
  4-month delay by WHO after the international spread of [the 2014 epidemic] in
  West Africa before declaring a PHEIC has drawn much criticism." Pagotto (2026),
  abstract only (stated): for a 2018-2020 epidemic "it took four Emergency
  Committee (EC) meetings and nearly a year for the World Health Organization
  (WHO) Director-General to declare a PHEIC".

**Interpretation.** Operational actions with a clear owner take about a week
(median), about two weeks at the upper quartile, with a tail to about ten
weeks. Contested or political decisions have taken months. 14 days matches the
upper quartile of operational early response, a defensible central value that
may understate decisions needing cross-organisation or political sign-off.

**Evidence strength: weak** (adjacent analogues, not manufacturing governance).

**Alternative used.** Applied as an opt-in option of the mock Day-0 exercise,
not through `pandemic_observed` (the wait is read only by `simulation/day0/`,
not by the Monte-Carlo runner). The default stays a fixed 14 days and default
outputs are unchanged. `--escalation-wait sampled` draws each deferred item's
wait from a triangular 7/14/30-day prior
(`decision_load.escalation_wait.sampled`, registered, uncalibrated), and
`compare_triage.py --escalation-sweep` reports days lost, first GMP lot and
doses by day 100 at fixed waits of 7, 14, 30 and 90 days, the 90-day point
standing for the contested-governance tail, and over 20 sampled draws. On the
constructed stress burst under the global priority cap the days lost track the
wait one for one (7, 14, 30; past the horizon at 90 days); under the per-role
daily cap, which defers nothing, they do not depend on the wait. Table and
method: [decision load](decision-load.md#escalation-wait-sensitivity).

## 3. Technology transfer

**Defaults, and what they do in the model.**

- `tech_transfer_second_site` in the reference graph: 18 days, sampled
  triangular 14.4/18/27. In the network model this step is a side branch: no
  milestone depends on it, so it moves neither the first GMP lot nor the EUA
  dossier.
- `archetype.<name>.capability.tech_transfer_speed`: a lognormal multiplier
  with median e^mu between about 0.74 (`physics_informed_site`) and 1.35
  (`thin_data_site`). It scales the bound drug-substance site's set-up steps
  (`process_setup`, `fit_at_scale_check`, `ctm_manufacture`; see
  [architecture](architecture.md)). It is the parameter that drives the
  first-lot day most ([sensitivity](sensitivity.md)).
- *Interpretation:* at a speed-1 site, the path from binding the site to the
  first GMP lot (set-up, clinical-trial-material manufacture, release and
  fill-finish) has modes of about 35 scaled plus 16 unscaled days, about 51
  days in all.

**What the evidence says.**

- Pre-pandemic baseline, consultancy estimate reported in trade press.
  Markarian (2020) (stated), citing McKinsey: "tech transfer time for vaccines
  normally can take 18 to more than 30 months" and "the time can be shortened
  to 8–11 months, or even six months with regulatory flexibility."
- Deal-level grey literature built on company statements. Gil Abinader (2021)
  (stated): across "over 70 outsourcing and technology transfer deals",
  "delivery of the first batches started in under six months after the
  technology transfer began"; for mRNA, manufacturers "committed to deliver the
  first batches in just a few months after the deal was signed". Viral-vector
  examples: manufacturing began "less than seven months" and "just over three
  months" after the deal. The author notes that the list is not exhaustive and
  that deal dates are a proxy for the start of transfer.
- Case study. Massard da Fonseca et al. (2023), excerpt (stated): after the cell
  lines were received, "BioM estimated a period of three months to achieve the
  first batch of the [pandemic] vaccine, produced fully in Brazil". An
  estimate, not a measured outcome.
- Interview and literature studies. Feddema et al. (2023), excerpt (stated):
  "Even for highly experienced manufacturers, successful technology transfer is
  still very complex and often takes many months up to several years."
  Teichert et al. (2025), excerpt (stated): "Travel restrictions led to further
  delays in technology transfer during the pandemic".
- WHO (2022) (stated): the mRNA technology transfer hub "has already
  established mRNA vaccine production at laboratory scale". This is greenfield
  capability-building, a poor analogue for a platform-to-platform transfer.

**Interpretation.** Pandemic-era transfers between experienced partners on an
installed platform reached first batches in about 1 to 7 months (about 30 to
210 days), typically around 3 months; the fastest reported mRNA cases took
about a month (company-reported). The 18-day second-site step is faster than
every reported case. The default site path to a first lot (about 51 days at a
speed-1 site) sits at the fast end of the reported range, faster than its
typical value. The defaults are consistent only with a 100 Days Mission design
in which transfer packages, sites and assays are agreed in advance. The
archetype ordering (prepared, data-ready sites faster) agrees with the
qualitative literature; no source quantifies the multipliers.

**Evidence strength: moderate** that transfers took months, not weeks (several
independent sources agree, though the most quantitative is grey literature);
**weak** for any precise distribution.

**Alternative used (`pandemic_observed`).**

- `site_transfer_speed`: every archetype's `tech_transfer_speed` mu raised by
  0.69 (about ln 2), sigma unchanged, so each site's median speed doubles and
  the archetype ordering is kept. *Interpretation:* this puts a speed-1 site's
  binding-to-first-lot path at a median of about 90 days, the typical reported
  value, and the archetype range at about 75 to 120 days.
- `second_site_transfer`: `tech_transfer_second_site` triangular 30/90/210 days
  (expected value 90), the reported range. Included so the named step reflects
  the evidence; it moves no reported milestone.

## 4. Fill-finish lead time

**Default.** `gmp_lot_released` 6 days (4.8/6/9), needing a fill-finish node;
the lot interval is 14 days. Fill-finish capacity is either available or not:
no reservation, acquisition lead time or activation lag is modelled. Reserved
capacity, when the reservation option is on, is treated as usable at once.

**What the evidence says.**

- Gil Abinader (2021) (stated): for mRNA, contract manufacturers "typically
  takes between one to three months" to start delivering filled and finished
  vaccines.
- CEPI (2020), a plan (stated): "Until August 31st 2020: Reserve Capacities at
  selected Companies"; "Over next 8 weeks: Perform On-site Due Diligences at
  the selected companies".
- Gavi (2020) (stated): one manufacturer "will reserve manufacturing capacity
  for CEPI-designated [pandemic] vaccines from November 2020 to May 2022",
  another "from March 2021 to May 2022" in "new state-of-the-art fill finish
  facilities".
- Feddema et al. (2023), excerpt (stated): "a lack of technical facilities for
  upstream, downstream and fill and finish operations… remained a key
  bottleneck", while some firms reported "an unutilized fill and finish
  capacity".
- Milne et al. (2023), abstract (stated): EU official control laboratories
  "were ready to release the first [pandemic] vaccine batches, after protocol
  review and testing, at the time of the conditional marketing authorisation…
  with no delay". Official batch release can be off the critical path when
  prepared in advance; no duration is given.
- National Audit Office (2020), HC 1071, pp. 28 and 30 (stated): in the one
  audited case found for the 2020-2022 pandemic, a national programme reserved
  fill-finish capacity in August 2020 and the first fill-finish activity
  followed about a month later.

**Interpretation.** No published duration was found for the fill, inspect and
release step itself, so the 6-day step can be neither supported nor
contradicted; read it as "pre-reserved capacity". The literature does speak to
*acquiring* capacity: about 1 to 3 months to start at a contract manufacturer,
and reserved windows opening about 1 to 5 months after agreement. A scenario
without pre-reserved fill-finish would need a lead time of weeks to months
that the model does not represent. The audited reservation is a single case,
not a distribution: even reserved capacity took about a month to switch on.
No published rate was found for reserved capacity failing to activate at
all: the accounts are anecdotal, so that chance can only be a scenario
lever, not an estimate. Nothing was found on lot interval.

**Evidence strength: weak** (grey literature, partly plans).

**Alternative used.** Not in `pandemic_observed`: an acquisition lead time is a
new model feature, not a change of value, so it is a separate opt-in
(`run_mc.py --fill-finish-reserved-share S`, or an arm's
`fill_finish_reserved_share`; see the architecture note). Each fill-finish node
is pre-reserved independently with the share; a node that is not reserved is
usable for its first fill only after a lead time drawn from the registered
prior `simulation/fixtures/fill_finish_reservation.json`, triangular 30/60/150
days (`fill_finish_reservation.acquisition_lead_time_days`, uncalibrated). The
low end is the one-month start; the mode two months, between the CEPI plan's
reservation step plus eight weeks of due diligence and the one-to-three-month
start; the long tail the reserved windows opening about five months after
agreement. The clock starts when the node is bound, which is when the
programme's fill step is ready (`binding`, the default: acquisition begins
only once a lot is waiting, an upper bound), or at Day 0 (`arrival`:
acquisition of every unreserved node starts at once, a lower bound). Binding
prefers reserved nodes after attested status. Default runs never read it.

A second opt-in, `run_mc.py --fill-finish-activation-lag` (or an arm's
`fill_finish_activation_lag`), gives reserved nodes an activation lag drawn
from the same fixture, triangular 7/30/60 days
(`fill_finish_reservation.activation_lag_days`, uncalibrated). The low end is
one week; the mode one month, the audited switch-on; the long tail two
months. The lag is applied once per reserved node before its first fill, on
the same clock as the acquisition lead time. That shared clock defaults to
`binding`, the existing fill-finish wait clock: switch-on starts only when
the node is bound, just before the first fill. The cited case points the
other way. The audited programme reserved fill-finish capacity in August
2020 and the first fill-finish activity followed about a month later, so
switch-on is triggered at Day 0 (the call-off), in parallel with
drug-substance work. That Day-0 reading is
`--fill-finish-activation-lag --fill-finish-lead-time-clock arrival`, and it
is the central reading of the lag. The binding-clock lag is an upper bound
(switch-on starting only when the first fill is needed), not the central
reading. The shared default stays `binding` so a reserved-share run that
does not set the clock keeps the acquisition lead time's existing default;
the lag has no separate clock flag. Without a reserved share the default
still treats every node as reserved, so the lag then applies to every
fill-finish node. Off, reserved capacity stays usable at once.

A third opt-in, `run_mc.py --fill-finish-reserved-failure P` (or an arm's
`fill_finish_reserved_failure`), is the reserved-failure scenario lever:
each reserved node fails to activate with probability P, drawn once per node
from `fill_finish_reserved_failure:<node>`. The registered default is 0
(`fill_finish_reservation.reserved_failure_probability`, uncalibrated); a run
sets its own P. Because no published failure rate was found, any non-zero P
is an uncalibrated what-if, not an estimate, and the sweep below (P = 0,
0.1, 0.25 at 100% reserved) is a scenario lever only. A failed reserved node
behaves like an unreserved one: it waits the acquisition lead time on the
same clock, with no activation lag. That choice keeps the node in play (the
capacity exists, it just was not there when called, so it is acquired like
any other) and makes P = 1 at 100% reserved match the 0%-reserved run,
which the tests check. Binding still prefers reserved nodes, because the
failure is only found when the node is called. Without a reserved share
every node is treated as reserved, so the lever then applies to every
fill-finish node. At P = 0 nothing is drawn or added.

A fourth opt-in, `run_mc.py --fill-finish-reserved-backups N` (or an arm's
`fill_finish_reserved_backups`, which needs the failure lever above 0), is
the mitigation for that what-if: when the bound reserved node fails to
activate, up to N other reserved nodes are tried first, in binding order,
each with its own failure draw from `fill_finish_reserved_failure:<node>`
and, when the activation lag is on, its own lag. The programme rebinds to
the first that activates; only when every backup also fails, or none is
available, does it wait the acquisition lead time as above. The registered
default is 0 (`fill_finish_reservation.reserved_backups`, uncalibrated); a
run sets its own N. This is a scenario lever stacked on a scenario lever,
not a measured quantity: it answers "how much of the failure slippage
would holding spare reservations recover, if failures were independent per
node?". The spare reservations are counted, not priced (option D, #163):
each backup row reports `spare_reservations_held` (the number of backup
reservations held per programme, = N) and
`spare_reserved_node_days_unused` (the mean, per replicate, of days held
spare nodes were reserved but not used for a fill, counted from day 0 to
the programme's first fill, or the horizon if there is none: reserved
capacity is reserved in advance, so it is held from the start of the run,
not from binding, which happens only when the fill step is ready), and every
backup row label carries the suffix "(what-if; independent failures;
spare-reservation cost not modelled)", produced by one label function in
`compare_fill_finish_reservation.py` for the table, the JSON and this
section. No cost of holding the extra reservations is modelled, failures
are assumed independent in those rows (correlated failures are the fifth
opt-in below), and in a single-programme row no capacity the backups take
from other programmes is modelled (that is option B, below). A backup is only
available where another reserved node is eligible for the programme and
not held by another programme, so at a low reserved share, or with a
single reserved node, N can have nothing to try. At N = 0 nothing is drawn
or added. The sweep below adds 1 and 2 backups at P = 0.1 and 0.25.

A fifth opt-in, `run_mc.py --fill-finish-reserved-common-cause Q` (or an
arm's `fill_finish_reserved_common_cause`), is the correlated-failure
what-if for those backup rows: failures can share a cause, grouped by
illustrative region only (the nodes' `illustrative_region_X` attribute, no
real-world geography and no archetype grouping). A reserved node fails if
its region's common-cause draw fails (probability Q, one draw per region
from `fill_finish_reserved_common_cause:<region>`) or its own per-node draw
fails (P, above), so a primary and a backup in the same region share the
common cause and backups in another region do not. The registered default
is 0 (`fill_finish_reservation.reserved_common_cause_probability`,
uncalibrated); a run sets its own Q. Because no published rate was found,
any non-zero Q is an uncalibrated what-if, not an estimate, and the
independent-failure backup benefit above is an upper bound as Q rises. At
Q = 0 nothing extra is drawn or added, so those rows are byte-identical to
the independent ones; at Q = 1 with every backup in the primary's region,
backups recover nothing, which the tests check. The draws nest across Q as
they do across P. Correlated rows keep the option-D physical count and
carry the suffix "(what-if; correlated failures Q=<q>; spare-reservation
cost not modelled)" from the same label function, with the
independent-failure rows unchanged. The sweep below adds Q = 0, 0.25, 0.5
and 1 at P = 0.25 with 2 backups.

Option B (#165) then runs those backups under multi-programme contention,
with no new lever or registered parameter: whenever several programmes
run with reserved backups above 0, each programme holds up to N reserved
spare fill-finish nodes from day 0 -- in programme order, as ranks 2 to
N+1 of its eligible reserved order (attested status then id, skipping
nodes another programme already holds as a spare), leaving rank 1 free
for its primary, as in the single-programme backup order -- and a held
spare is out of the pool the other programmes can bind until the
holder's first fill, or until the spare itself takes that fill as the
backup; a holder that never fills keeps its spares to the horizon, and a
holder with no primary left in the pool binds its own first spare as the
primary rather than deadlocking. Rank 1 is not held at day 0, so another
programme can still bind it first under the allocation policy. The
capacity cost to other programmes is therefore modelled in their days;
any monetary cost is not, and the spares are still counted, never priced.
Per-programme rows come first (`spare_reservations_held` actually held,
which can be below N when the reserved pool runs out, its unused
node-days from day 0 to first fill or horizon, and
`spare_contention_wait_days`, days its fill step was ready but it could
not bind while an eligible node was another programme's held spare), and
each contention row also reports the network total paired against the
same programme count with no backups: first-lot days recovered,
first-lot days lost by any programme versus the same programme count
with no backups (the holder itself can be the programme that lost days),
and the net (recovered minus lost).
Contention row labels carry the suffix "(what-if; independent failures;
capacity cost to other programmes modelled, monetary cost not)" from the
same label function -- the correlated-failure wording when Q is above 0 --
while single-programme rows keep their existing suffixes. At one
programme or N = 0 nothing is held or added, so those reports keep their
bytes. The sweep below adds 2, 3 and 5 programmes at P = 0.25 with
2 backups.

The static critical path, bottleneck and single-point-of-failure figures
represent that wait as a pseudo-activity, `fill_finish_acquisition`. The wait
is time until an unreserved fill-finish node can take a first fill, so it is
recorded as its own activity, with a resource of the same name, and the
existing solver decides whether the activity is on the chain. On the binding
clock the activity starts when the fill step's predecessors finish, and a
positive lead time extends that chain. On the arrival clock it starts at Day
0, in parallel with the drug-substance steps, and the fill starts at the later
of the two; a lead time that finishes first is absorbed by slack and is left
off the chain, the bottleneck list and the single-point-of-failure sweep. The
sweep names the wait when removing its resource would make a milestone
infeasible and the base case still reaches that milestone inside the window. A
base case the lead time has already pushed past the window is not attributed
to the wait. With the option off, or with every node reserved and the
activation lag off, no pseudo-activity is added and those figures are
unchanged. With the activation lag on, a reserved node's wait is the
pseudo-activity `fill_finish_activation`, represented the same way. A
reserved node that fails to activate waits as `fill_finish_acquisition`,
like an unreserved node, unless a reserved backup activates in its place,
in which case the figures describe the backup node: no wait with the lag
off, or `fill_finish_activation` for its lag.

    python simulation/monte_carlo/compare_fill_finish_reservation.py --n 280 --base-seed 7

**Synthetic, illustrative, uncalibrated; simulated, not a forecast.** Seed 7,
the three standard arms. The default run converges at 224 replicates per arm
(the published figures, every node pre-reserved); each variant runs exactly
those 224 replicates with common random numbers (reservation, lead-time,
activation-lag and reserved-failure draws use their own streams). The
failure rows are the what-if sweep P = 0, 0.1, 0.25 at 100% reserved,
the backup rows add 1 and 2 reserved backups at P = 0.1 and 0.25, and the
correlated rows sweep Q = 0, 0.25, 0.5, 1 at P = 0.25 with 2 backups
(grouped by illustrative region only; a node fails if its region's
common-cause draw, probability Q, or its own per-node draw, P, fails),
and the last rows run 2, 3 and 5 programmes at P = 0.25 with 2 backups
under spare contention (option B; programme 1's first lot in the main
columns, per-programme rows and the recovered/lost/net network total in
the JSON). "Bound node reserved" is the
weighted share of replicates whose fill-finish node was pre-reserved. The
last two columns are the option-D physical count on backup rows only:
spare reservations held (= N) and mean spare node-days unused, counted
from day 0 to the first fill (or the horizon): reserved capacity is
reserved in advance, so a spare is held from the start of the run, not
from binding, which happens only when the fill step is ready. The count
is never priced. On contention rows the held count is programme 1's mean
actually held and the last three columns are the network total (mean
first-lot days recovered, first-lot days lost by any programme versus
the same programme count with no backups, and net).

| Arm | Fill-finish capacity | First GMP lot p50 (d) | p90 (d) | Share within 100 d | Doses by day 100 p50 | Doses by day 100 mean | Bound node reserved | First lot vs default (mean d) | Spare reservations held | Spare node-days unused (mean) | Recovered (mean d) | Lost (mean d) | Net (mean d) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4 nodes | default (all pre-reserved) | 79.441 | 121.374 | 0.8289 | 3000 | 4300.4 |  |  |  |  |  |  |  |
| 4 nodes | reserved 0% | 158.994 | beyond horizon | 0.0014 | 0 | 1.434 | 0 | +67.184 |  |  |  |  |  |
| 4 nodes | reserved 50% | 86.821 | beyond horizon | 0.6152 | 2000 | 2962.03 | 0.7405 | +12.857 |  |  |  |  |  |
| 4 nodes | reserved 100% | 79.441 | 121.374 | 0.8289 | 3000 | 4300.4 | 1 | 0 |  |  |  |  |  |
| 4 nodes | reserved 0%, clock Day 0 | 94.033 | 139.74 | 0.5555 | 1000 | 2462.63 | 0 | +15.799 |  |  |  |  |  |
| 4 nodes | reserved 50%, clock Day 0 | 82.218 | 128.74 | 0.765 | 2000 | 3817.79 | 0.7405 | +3.989 |  |  |  |  |  |
| 4 nodes | reserved 100%, activation lag | 111.23 | 154.392 | 0.2108 | 0 | 602.89 | 1 | +32.526 |  |  |  |  |  |
| 4 nodes | reserved 50%, activation lag | 119.654 | beyond horizon | 0.155 | 0 | 481.359 | 0.7405 | +38.82 |  |  |  |  |  |
| 4 nodes | reserved 100%, activation lag, clock Day 0 | 79.441 | 121.374 | 0.8289 | 3000 | 4300.4 | 1 | +0.032 |  |  |  |  |  |
| 4 nodes | reserved 50%, activation lag, clock Day 0 | 82.218 | 128.74 | 0.765 | 2000 | 3817.79 | 0.7405 | +3.989 |  |  |  |  |  |
| 4 nodes | reserved 100%, failure P=0 (what-if) | 79.441 | 121.374 | 0.8289 | 3000 | 4300.4 | 1 | 0 |  |  |  |  |  |
| 4 nodes | reserved 100%, failure P=0.1 (what-if) | 82.218 | 176.167 | 0.7172 | 2000 | 3525.22 | 1 | +5.828 |  |  |  |  |  |
| 4 nodes | reserved 100%, failure P=0.25 (what-if) | 85.645 | beyond horizon | 0.6195 | 2000 | 2980.26 | 1 | +12.275 |  |  |  |  |  |
| 4 nodes | reserved 100%, failure P=0.1, backups 1 (what-if; independent failures; spare-reservation cost not modelled) | 79.618 | 124.641 | 0.819 | 3000 | 4274.12 | 1 | +0.519 | 1 | 72.0177 |  |  |  |
| 4 nodes | reserved 100%, failure P=0.1, backups 2 (what-if; independent failures; spare-reservation cost not modelled) | 79.618 | 124.641 | 0.819 | 3000 | 4274.12 | 1 | 0 | 2 | 152.247 |  |  |  |
| 4 nodes | reserved 100%, failure P=0.25, backups 1 (what-if; independent failures; spare-reservation cost not modelled) | 79.797 | 138.983 | 0.7913 | 2000 | 4036.19 | 1 | +2.864 | 1 | 69.4945 |  |  |  |
| 4 nodes | reserved 100%, failure P=0.25, backups 2 (what-if; independent failures; spare-reservation cost not modelled) | 79.797 | 136.314 | 0.7946 | 2000 | 4049.33 | 1 | +2.032 | 2 | 150.009 |  |  |  |
| 4 nodes | reserved 100%, failure P=0.25, backups 2 (what-if; correlated failures Q=0; spare-reservation cost not modelled) | 79.797 | 136.314 | 0.7946 | 2000 | 4049.33 | 1 | +2.032 | 2 | 150.009 |  |  |  |
| 4 nodes | reserved 100%, failure P=0.25, backups 2 (what-if; correlated failures Q=0.25; spare-reservation cost not modelled) | 83.198 | beyond horizon | 0.6603 | 2000 | 3466.38 | 1 | +9.694 | 2 | 171.913 |  |  |  |
| 4 nodes | reserved 100%, failure P=0.25, backups 2 (what-if; correlated failures Q=0.5; spare-reservation cost not modelled) | 108.048 | beyond horizon | 0.4655 | 0 | 2441.44 | 1 | +23.826 | 2 | 205.316 |  |  |  |
| 4 nodes | reserved 100%, failure P=0.25, backups 2 (what-if; correlated failures Q=1; spare-reservation cost not modelled) | 158.994 | beyond horizon | 0.0014 | 0 | 1.434 | 1 | +67.184 | 2 | 301.894 |  |  |  |
| 4 nodes | reserved 100%, failure P=0.25, backups 2, programmes 2 (what-if; independent failures; capacity cost to other programmes modelled, monetary cost not) | 85.831 | beyond horizon | 0.654 | 2000 | 2463.93 | 1 | +5.767 | 1.6903 | 136.133 | 10.795 | 0 | 10.795 |
| 4 nodes | reserved 100%, failure P=0.25, backups 2, programmes 3 (what-if; independent failures; capacity cost to other programmes modelled, monetary cost not) | 86.707 | beyond horizon | 0.6587 | 2000 | 2142.45 | 1 | +6.19 | 1.6903 | 131.558 | 11.416 | 0.993 | 10.422 |
| 4 nodes | reserved 100%, failure P=0.25, backups 2, programmes 5 (what-if; independent failures; capacity cost to other programmes modelled, monetary cost not) | 90.616 | beyond horizon | 0.6117 | 1000 | 1673.17 | 1 | +8.385 | 1.6903 | 129.856 | 15.76 | 4.267 | 11.493 |
| 4 + 20 nodes | default (all pre-reserved) | 78.14 | 106.173 | 0.8621 | 3000 | 4087.72 |  |  |  |  |  |  |  |
| 4 + 20 nodes | reserved 0% | 159.711 | beyond horizon | 0.0066 | 0 | 19.708 | 0 | +69.651 |  |  |  |  |  |
| 4 + 20 nodes | reserved 50% | 81.242 | 134.028 | 0.7841 | 2000 | 3300.34 | 0.9132 | +5.168 |  |  |  |  |  |
| 4 + 20 nodes | reserved 100% | 78.14 | 106.173 | 0.8621 | 3000 | 4087.72 | 1 | 0 |  |  |  |  |  |
| 4 + 20 nodes | reserved 0%, clock Day 0 | 94.639 | 134.028 | 0.5594 | 1000 | 2205.18 | 0 | +16.562 |  |  |  |  |  |
| 4 + 20 nodes | reserved 50%, clock Day 0 | 80.222 | 112.611 | 0.8329 | 3000 | 3679.69 | 0.9132 | +1.917 |  |  |  |  |  |
| 4 + 20 nodes | reserved 100%, activation lag | 111.422 | 140.475 | 0.2533 | 0 | 729.226 | 1 | +31.955 |  |  |  |  |  |
| 4 + 20 nodes | reserved 50%, activation lag | 113.488 | 156.502 | 0.1993 | 0 | 531.179 | 0.9132 | +34.728 |  |  |  |  |  |
| 4 + 20 nodes | reserved 100%, activation lag, clock Day 0 | 78.14 | 106.173 | 0.8621 | 3000 | 4087.72 | 1 | +0.054 |  |  |  |  |  |
| 4 + 20 nodes | reserved 50%, activation lag, clock Day 0 | 80.222 | 112.611 | 0.8329 | 3000 | 3679.69 | 0.9132 | +1.917 |  |  |  |  |  |
| 4 + 20 nodes | reserved 100%, failure P=0 (what-if) | 78.14 | 106.173 | 0.8621 | 3000 | 4087.72 | 1 | 0 |  |  |  |  |  |
| 4 + 20 nodes | reserved 100%, failure P=0.1 (what-if) | 82.151 | 148.988 | 0.7593 | 2000 | 3381.39 | 1 | +5.613 |  |  |  |  |  |
| 4 + 20 nodes | reserved 100%, failure P=0.25 (what-if) | 87.019 | 170.44 | 0.6605 | 2000 | 2895.36 | 1 | +12.812 |  |  |  |  |  |
| 4 + 20 nodes | reserved 100%, failure P=0.1, backups 1 (what-if; independent failures; spare-reservation cost not modelled) | 78.214 | 106.173 | 0.8588 | 3000 | 4077.86 | 1 | 0 | 1 | 67.4168 |  |  |  |
| 4 + 20 nodes | reserved 100%, failure P=0.1, backups 2 (what-if; independent failures; spare-reservation cost not modelled) | 78.14 | 106.173 | 0.8621 | 3000 | 4087.72 | 1 | 0 | 2 | 141.006 |  |  |  |
| 4 + 20 nodes | reserved 100%, failure P=0.25, backups 1 (what-if; independent failures; spare-reservation cost not modelled) | 79.718 | 114.543 | 0.8297 | 3000 | 3865.01 | 1 | +2.402 | 1 | 64.9285 |  |  |  |
| 4 + 20 nodes | reserved 100%, failure P=0.25, backups 2 (what-if; independent failures; spare-reservation cost not modelled) | 78.891 | 112.611 | 0.841 | 3000 | 3892.31 | 1 | +1.911 | 2 | 137.525 |  |  |  |
| 4 + 20 nodes | reserved 100%, failure P=0.25, backups 2 (what-if; correlated failures Q=0; spare-reservation cost not modelled) | 78.891 | 112.611 | 0.841 | 3000 | 3892.31 | 1 | +1.911 | 2 | 137.525 |  |  |  |
| 4 + 20 nodes | reserved 100%, failure P=0.25, backups 2 (what-if; correlated failures Q=0.25; spare-reservation cost not modelled) | 82.945 | 154.196 | 0.7315 | 2000 | 3352.66 | 1 | +8.03 | 2 | 150.376 |  |  |  |
| 4 + 20 nodes | reserved 100%, failure P=0.25, backups 2 (what-if; correlated failures Q=0.5; spare-reservation cost not modelled) | 90.71 | beyond horizon | 0.5587 | 1000 | 2660.95 | 1 | +20.099 | 2 | 184.186 |  |  |  |
| 4 + 20 nodes | reserved 100%, failure P=0.25, backups 2 (what-if; correlated failures Q=1; spare-reservation cost not modelled) | 159.711 | beyond horizon | 0.0066 | 0 | 19.708 | 1 | +69.651 | 2 | 302.052 |  |  |  |
| 4 + 20 nodes | reserved 100%, failure P=0.25, backups 2, programmes 2 (what-if; independent failures; capacity cost to other programmes modelled, monetary cost not) | 82.218 | 117.756 | 0.7991 | 3000 | 3275.19 | 1 | +3.707 | 1.843 | 125.447 | 18.802 | 0.001 | 18.801 |
| 4 + 20 nodes | reserved 100%, failure P=0.25, backups 2, programmes 3 (what-if; independent failures; capacity cost to other programmes modelled, monetary cost not) | 83.619 | 123.195 | 0.7925 | 2000 | 2964.34 | 1 | +4.503 | 1.843 | 128.014 | 21.146 | 0.085 | 21.061 |
| 4 + 20 nodes | reserved 100%, failure P=0.25, backups 2, programmes 5 (what-if; independent failures; capacity cost to other programmes modelled, monetary cost not) | 85.796 | 123.195 | 0.7662 | 2000 | 2574.11 | 1 | +6.556 | 1.843 | 134.409 | 42.693 | 2.072 | 40.621 |
| 4 + 20 nodes, negotiation-gated | default (all pre-reserved) | 78.66 | 108.048 | 0.8594 | 2000 | 3745.56 |  |  |  |  |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 0% | 159.073 | beyond horizon | 0.0033 | 0 | 13.139 | 0 | +69.543 |  |  |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 50% | 83.751 | 147.523 | 0.7523 | 2000 | 2745.56 | 0.8738 | +7.011 |  |  |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 100% | 78.66 | 108.048 | 0.8594 | 2000 | 3745.56 | 1 | 0 |  |  |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 0%, clock Day 0 | 93.264 | 132.134 | 0.5749 | 1000 | 2030.49 | 0 | +15.842 |  |  |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 50%, clock Day 0 | 81.674 | 116.216 | 0.8223 | 2000 | 3261.2 | 0.8738 | +2.339 |  |  |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 100%, activation lag | 110.517 | 147.49 | 0.2438 | 0 | 643.874 | 1 | +31.862 |  |  |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 50%, activation lag | 114.065 | 161.9 | 0.202 | 0 | 526.927 | 0.8738 | +35.039 |  |  |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 100%, activation lag, clock Day 0 | 78.66 | 108.048 | 0.8594 | 2000 | 3745.56 | 1 | +0.016 |  |  |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 50%, activation lag, clock Day 0 | 81.674 | 116.216 | 0.8223 | 2000 | 3261.2 | 0.8738 | +2.339 |  |  |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 100%, failure P=0 (what-if) | 78.66 | 108.048 | 0.8594 | 2000 | 3745.56 | 1 | 0 |  |  |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 100%, failure P=0.1 (what-if) | 82.218 | 148.988 | 0.7453 | 2000 | 3018.09 | 1 | +5.708 |  |  |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 100%, failure P=0.25 (what-if) | 87.177 | 172.094 | 0.647 | 2000 | 2561.69 | 1 | +12.764 |  |  |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 100%, failure P=0.1, backups 1 (what-if; independent failures; spare-reservation cost not modelled) | 78.66 | 108.048 | 0.8594 | 2000 | 3745.56 | 1 | 0 | 1 | 67.7887 |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 100%, failure P=0.1, backups 2 (what-if; independent failures; spare-reservation cost not modelled) | 78.66 | 108.048 | 0.8594 | 2000 | 3745.56 | 1 | 0 | 2 | 142.852 |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 100%, failure P=0.25, backups 1 (what-if; independent failures; spare-reservation cost not modelled) | 80.084 | 116.468 | 0.827 | 2000 | 3537.43 | 1 | +2.845 | 1 | 64.7342 |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 100%, failure P=0.25, backups 2 (what-if; independent failures; spare-reservation cost not modelled) | 80.084 | 113.476 | 0.8383 | 2000 | 3550.15 | 1 | +1.911 | 2 | 139.317 |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 100%, failure P=0.25, backups 2 (what-if; correlated failures Q=0; spare-reservation cost not modelled) | 80.084 | 113.476 | 0.8383 | 2000 | 3550.15 | 1 | +1.911 | 2 | 139.317 |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 100%, failure P=0.25, backups 2 (what-if; correlated failures Q=0.25; spare-reservation cost not modelled) | 82.788 | 166.638 | 0.7092 | 2000 | 3059.77 | 1 | +8.855 | 2 | 156.833 |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 100%, failure P=0.25, backups 2 (what-if; correlated failures Q=0.5; spare-reservation cost not modelled) | 92.435 | beyond horizon | 0.5269 | 1000 | 2425.94 | 1 | +21.91 | 2 | 191.488 |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 100%, failure P=0.25, backups 2 (what-if; correlated failures Q=1; spare-reservation cost not modelled) | 159.073 | beyond horizon | 0.0033 | 0 | 13.139 | 1 | +69.543 | 2 | 301.744 |  |  |  |
| 4 + 20 nodes, negotiation-gated | reserved 100%, failure P=0.25, backups 2, programmes 2 (what-if; independent failures; capacity cost to other programmes modelled, monetary cost not) | 83.879 | 127.438 | 0.7851 | 2000 | 2610.94 | 1 | +4.035 | 1.8416 | 131.778 | 18.774 | 0.001 | 18.772 |
| 4 + 20 nodes, negotiation-gated | reserved 100%, failure P=0.25, backups 2, programmes 3 (what-if; independent failures; capacity cost to other programmes modelled, monetary cost not) | 84.37 | 130.646 | 0.7673 | 2000 | 2312.09 | 1 | +5.521 | 1.8416 | 129.763 | 24.974 | 0.3 | 24.674 |
| 4 + 20 nodes, negotiation-gated | reserved 100%, failure P=0.25, backups 2, programmes 5 (what-if; independent failures; capacity cost to other programmes modelled, monetary cost not) | 86.288 | 128.941 | 0.7071 | 2000 | 1972.78 | 1 | +7.823 | 1.8416 | 132.041 | 42.716 | 2.613 | 40.102 |

"Beyond horizon" means the quantile lies past day 180. The mean first-lot
difference covers only replicates where both runs reach the lot, so with none
reserved it understates the delay (most replicates no longer reach the lot by
day 180). *Interpretation:* with no fill-finish capacity reserved and
acquisition starting only when a lot is waiting, almost no replicate releases a
first lot within 100 days; starting acquisition at Day 0 recovers about two
thirds of the 100-day share. Reserving half the nodes recovers most of it,
more in the 24-node arms, where binding finds a reserved node in about 0.87
to 0.91 of replicates against about 0.74 in the 4-node arm. Reserving every
node is the default. The lead-time prior is weak evidence and the 100-day
shares move strongly with it, so read the table as "pre-reserved fill-finish
capacity is a precondition of the default timeline", not as a quantity.
The binding-clock lag rows are an upper bound: switch-on starts only when the
first fill is needed, so the whole lag lands on the critical path. With every
node reserved the first-GMP-lot p50 moves to 111.23 / 111.422 / 110.517 days
and the share within 100 days to 0.2108 / 0.2533 / 0.2438; half reserved is
later still (119.654 / 113.488 / 114.065 days). The central reading starts
switch-on at Day 0. With every node reserved the Day-0 lag is almost entirely
absorbed by slack: p50 stays 79.441 / 78.14 / 78.66, the 100-day share stays
0.8289 / 0.8621 / 0.8594, and the mean first-lot slip is +0.032 / +0.054 /
+0.016 days. Half reserved on the Day-0 clock matches half reserved with the
Day-0 acquisition clock and no lag (82.218 / 80.222 / 81.674 days; share
0.765 / 0.8329 / 0.8223), because the reserved nodes' lag finishes before the
fill is ready and the unreserved nodes still wait the acquisition lead time.
The lag prior rests on one audited case and is uncalibrated. The failure
rows are a what-if sweep, not a rate: at P = 0 they match the default
exactly; at P = 0.1 the first-GMP-lot p50 moves to 82.218 / 82.151 /
82.218 days and the 100-day share to 0.7172 / 0.7593 / 0.7453; at P = 0.25
the p50 moves to 85.645 / 87.019 / 87.177 days and the share to 0.6195 /
0.6605 / 0.647, with a mean slip of about +12.3 to +12.8 days. Read them as
"even a one-in-ten chance that the reserved node is not there when called
costs about a tenth of the 100-day share", not as a measured failure
probability: no published rate was found. One reserved backup recovers
most of that what-if slippage: at P = 0.1 the mean slip falls from
+5.6-5.8 days to +0-0.5 days and the 100-day share returns to
0.819 / 0.8588 / 0.8594, and at P = 0.25 from +12.3-12.8 days to
+2.4-2.9 days, share 0.7913 / 0.8297 / 0.827. A second backup removes
the rest at P = 0.1 (mean slip 0 in every arm) and leaves +1.9-2.0 days
at P = 0.25. That is the arithmetic of independent draws -- a backup only
fails to rescue when it fails too -- read beside the spare reservations
held and their unused node-days in the last two columns; the cost of
holding them is not modelled, and correlated failures would shrink the
benefit. Under multi-programme contention (option B, the last rows) the
trade-off is explicit: at P = 0.25 with 2 backups, holding spares (ranks
2 to N+1, after each programme's rank-1 primary) out of the other
programmes' pool recovers a mean 10.8-42.7 first-lot days across the
network, against 0-4.3 first-lot days lost by any programme versus the
same programme count with no backups, for a net of +10.4 to +40.6 days
depending on arm and programme count (2, 3 or 5) -- positive in every
row. The lost figure counts any programme whose first lot is later than
in the no-backup run, the holder itself included, so it is not purely
capacity taken from other programmes; any monetary cost is still not
modelled.

**Limits.** Reservation is drawn per node, so the realised share varies by
replicate around the expected one. The critical-path figures use the static
graph's durations (tech-transfer multipliers and sampled step lengths), so
they name the wait when it delays that static first fill; a network-model
pause can move the simulated fill without moving those figures, and the
reverse. Acquisition always succeeds; there is no failed contract, and no
cost. A node's lead time or activation lag runs once even when several
programmes use it. Reserved capacity either activates after the lag or, with
the lag off, at once; a chance that it fails to activate exists only as the
uncalibrated what-if lever above, and the backup mitigation assumes
independent per-node failures, counts the spare reservations held and
their unused node-days without pricing them, and -- in single-programme
rows -- models no cost of holding them; multi-programme rows model the
capacity cost to other programmes in their days, never a monetary cost.

## 5. Emergency regulatory review

**Default.** `archetype.<name>.capability.regulatory_maturity.review_time_days`,
triangular (low/mode/high): `cmo_fillfinish` 15/30/75,
`established_dcvm_highvolume` 15/30/90, `reluctant_sharer` 15/35/90,
`physics_informed_site` 20/40/100, `regional_mrna_dcvm` and
`regional_protein_site` 20/45/120, `paper_records_site` 25/50/120,
`thin_data_site` 30/60/150, `unsettled_science_site` 40/75/180. Lower maturity
means a longer review. By default the network model samples this value but
does not consume it: `days_to_eua_dossier` is the day the dossier is ready, not
an authorisation. The opt-in [authorisation step](#the-authorisation-step)
turns it into the milestone `days_to_authorisation`.

**What the evidence says.**

- First independent emergency reviews by mature regulators. Lythgoe and
  Middleton (2021), results (stated): "The median review time from initial
  submission to approval was similar for the FDA (21 days; range, 18-23) and
  EMA (22 days; range, 18-37), but longer for HC (84 days; range, 61-148)."
  Discussion (stated): the FDA's median for 21 new vaccines in 2010-2020 was 12
  months; under emergency authorisation "the median review time was 21 days".
- Suphap et al. (2025), excerpt (stated): "The UK spent 62 days reviewing and
  approving COMIRNATY… Singapore (10 days), the EU, Philippines, Thailand, EU
  (21 days), and Malaysia (25 days)… review times were 3–27 times faster than
  standard review times."
- Reliance in Latin America. van der Zee et al. (2022), abstract only (stated):
  "56 authorizations of 10 different [pandemic] vaccines… in 18 countries… The
  median review time was just 15 days and does not meaningfully differ between
  reliance and non-reliance authorizations."
- Global, by WHO maturity level, 194 regulators. Ostad Ali Dehaghi et al.
  (2025), excerpts (stated): "a moderate positive correlation (ρ = 0.51)… was
  observed between the WHO maturity level ranks and the vaccine's approval
  time… Therefore, the results indicate a significantly longer approval time
  with increased wealth and regulatory maturity." The most mature authorities
  "are usually the first regulators to evaluate the submission, ensuring a
  complete evaluation". And: "Within 15 days of its WHO EUL, it [one product]
  was granted import permits/approvals in 101 out of the 145
  countries/territories seeking to receive vaccines via the COVAX initiative".

**Interpretation.** A mature regulator assessing a dossier first, under rolling
or emergency procedures, took about 18 to 37 days, with outliers to about 60 to
150. Authorisations relying on a reference decision or an Emergency Use Listing
were faster: most COVAX recipients within 15 days of the listing. The default's
direction conflicts with this: maturity predicted the pathway (first assessor
or reliance) more than the speed. One study (van der Zee) found no meaningful
difference between reliance and non-reliance in its region, so the size of the
reliance advantage is uncertain; its direction rests on the 194-regulator
study. Site data maturity may still lengthen the manufacturing-quality part of
a review; no source quantifies that.

**Evidence strength: moderate to strong** for pandemic emergency review
durations; **weak** for extrapolating to other pathogens or contexts.

**Alternative used (`pandemic_observed`, group `regulatory_pathway`).** Review
time is keyed to the pathway, not to site maturity:

- independent first review, triangular 15/22/60 days, for the archetypes whose
  default review mode is under 45 days (`cmo_fillfinish`,
  `established_dcvm_highvolume`, `physics_informed_site`, `reluctant_sharer`);
- reliance on a reference authorisation or listing, triangular 2/7/30 days, for
  the archetypes the defaults treat as lower maturity (default mode 45 days or
  more: `regional_mrna_dcvm`, `regional_protein_site`, `paper_records_site`,
  `thin_data_site`, `unsettled_science_site`).

Without the authorisation step, the post-hoc figure below assumes a reference
authorisation already exists when the dossier is ready. With the step, the set
also lists the same five archetypes in `authorisation.reliance_archetypes`
(same group), so their review starts only after a programme-level reference
authorisation. The 45-day cut-off is read from the defaults, not from the
literature.

## The `pandemic_observed` assumption set

`simulation/fixtures/assumption_sets/pandemic_observed.json` holds 21 patches in
three groups (`site_transfer_speed`, `second_site_transfer`,
`regulatory_pathway`). The mechanism, `simulation/assumption_sets/overlay.py`,
is general: a patch names the register id it replaces and gives a value of the
same shape, inline or by reference to a shared definition. Other sets can be
added as files in the same folder.

    python simulation/monte_carlo/run_mc.py --n 280 --base-seed 7 \
        --arm simulation/fixtures/monte_carlo/arm_4_nodes.json \
        --assumption-set pandemic_observed
    python simulation/monte_carlo/compare_assumption_sets.py --n 280 --base-seed 7
    python simulation/assumption_sets/overlay.py --show pandemic_observed

The newcomer tour (`python simulation/tour.py`) runs the 4-node arm under the
default assumptions and under `pandemic_observed` and prints first-GMP-lot p50
and the share within 100 days for each. Those tour figures are synthetic and
uncalibrated, from a short stratified run, not the published comparison below.

Each patched value is registered under its own id,
`assumption_set.pandemic_observed.<id>`, as `uncalibrated` with a source
pointing here; the default entries and their value hashes are unchanged. The
default register entries for technology-transfer speed, review time, the
second-site transfer and the fill-finish step now also point to this note in
their source text, still `uncalibrated`. A run under the set records it in
`config.assumption_set` and says so in its notice. Without the flag nothing
changes: default reports are byte-identical except for the embedded register
digest, which changes because the register gained entries.

## The authorisation step

`simulation/twin/authorisation.py` adds an opt-in milestone after the dossier,
so review time is consumed by the network model instead of being added post
hoc. It is off by default; switch it on with `run_mc.py --authorisation-step`
(or `authorisation_step` on an arm) and, for the comparison,
`compare_assumption_sets.py --authorisation-step`.

    python simulation/monte_carlo/compare_assumption_sets.py --n 280 --base-seed 7 \
        --authorisation-step

Design choices (interpretation and modelling choices, not findings):

- **Whose review counts.** The authority of the bound drug-substance site's
  jurisdiction, represented by that site's archetype; its review time is the
  site's sampled `review_time_days`, already drawn for every node. One
  authorisation per programme; other jurisdictions, and a WHO-style listing as
  such, are not modelled.
- **Independent first review** (every archetype by default): authorisation on
  the dossier day plus that review time. Under the defaults the step therefore
  reproduces the post-hoc "dossier + review" figure exactly (to rounding)
  wherever it falls inside the 180-day horizon.
- **Reliance** (archetypes in `authorisation.reliance_archetypes`: none by
  default; the five lower-maturity archetypes under `pandemic_observed`):
  reliance needs a reference authorisation of the same product. Each programme
  has one programme-level reference authority that starts an independent first
  review when the dossier is ready, taking `authorisation.reference_review_time_days`
  (triangular 15/22/60, the same prior as the set's independent first review,
  drawn from its own named stream so no other draw shifts). The site's review
  time then counts as the reliance review from the reference decision, matching
  the stated evidence that reliance approvals followed within about 15 days of a
  listing. Authorisation = dossier + reference review + reliance review.
- An authorisation after the horizon is "not reached", like every other
  milestone. `authorisation.window_days = 120` (the 100-day window plus about
  the three-week median first emergency review) is the reporting threshold for
  the share authorised; it is not a target.

The three inputs are registered as `authorisation.*` (uncalibrated) and the
set's `reliance_archetypes` value as
`assumption_set.pandemic_observed.authorisation.reliance_archetypes`. Not
modelled: the reference authority as a node (no capacity, queue, outage or
attestation), rolling review before the dossier is complete, requests for
information, and authorisations in further jurisdictions. The step describes
programme 1 of a multi-programme run and does not drive convergence.

## The site-licensure step

**Synthetic, illustrative, uncalibrated; weak evidence.** A site that has just
received a process cannot supply until its authority has approved it as a
producer: facility licensure, or adding the site to the product's
authorisation. The defaults have no such step: a lot counts as soon as
`gmp_lot_released` finishes. `simulation/twin/site_licensure.py` adds it as an
opt-in step, off by default; switch it on with `run_mc.py --site-licensure-step`
(or `site_licensure_step` on an arm).

Evidence (all from the 2020-2022 pandemic or from policy reports):

- IPPS (2026), p71 (stated): "Fragmented regulatory frameworks, uneven NRA
  maturity, and limited reliance or emergency-use mechanisms delay facility
  licensure and product release." It names the delay; it gives no duration.
- Case study, a 2021 drug-substance transfer to a public manufacturer.
  Massard da Fonseca et al. (2023), excerpts (stated): the cell lines were
  received in June 2021, the manufacturer "estimated a period of three months
  to achieve the first batch", batches ran "initially test batches for
  inspection of the manufacturing process, then for validation, and finally,
  once approved, batches that could be delivered", and "In January 2022,
  [the national regulator] approved the request to include [the manufacturer]
  as a drug substance producer". *Interpretation:* about 7 months (about 210
  days) from starting materials to approval of the new site, about 4 months
  after the estimated first batch. Soares et al. (2023) report the whole
  transfer at 16 months. This is the single documented case.
- CEPI (2022), p11 (stated): pandemic-era "regulatory filing, review and
  approval was very short (less than a month for [pandemic] vaccines versus
  12 months for other vaccines)". That is product review, not site licensure.
- CEPI, RAND Europe and Brown University (2026), p17 (stated): reliance
  addresses "the time lost when products that are sufficiently mature for
  emergency use in one jurisdiction must still pass through separate reviews
  before they can be used elsewhere". No duration for a site.

Design choices (interpretation and modelling choices, not findings):

- **What it gates: supply only.** `days_to_site_licensure` is the approval
  day; `days_to_first_supply_lot` is the later of the first GMP lot and that
  approval. A lot released by QC before the approval is held and goes to
  supply on the approval day. That is an assumption: the case describes
  deliverable batches only after the approval and says nothing about earlier
  ones, so the variant where pre-approval lots are never supplied would give
  fewer supply doses. `days_to_first_gmp_lot`, follow-on lots, the EUA dossier
  (which needs the first lot's data, not its supply) and the authorisation step
  keep their meaning and their values. The runner reports
  `supply_doses_by_day_100` beside the unchanged `doses_by_day_100`. Making
  the step gate `gmp_lot_released` itself would also have delayed the dossier,
  which the evidence does not support.
- **When the clock starts.** When the bound site finishes `process_setup`
  (`site_licensure.start_activity`): the process is in place, so the site can
  be inspected and conformance lots made while the review runs. In the case
  above the clock would start a little after the starting materials arrived.
- **Approval time.** Independent review `site_licensure.review_time_days`,
  triangular 30/75/180 days. The high end is about the case's 7 months minus
  about a month of set-up; the low end is the pandemic's "less than a month"
  product review plus an inspection; the mode is a design choice. Every
  archetype reviews independently by default.
- **Reliance variant.** Archetypes in `site_licensure.reliance_archetypes`
  (none by default; under `pandemic_observed` the same five lower-maturity
  archetypes as the authorisation step's reliance list) rely on a reference
  authority's inspection or listing of the site, assumed already in place, and
  take `site_licensure.reliance_review_time_days`, triangular 14/30/90 days.
  No source gives a duration for this; the values only encode "shorter than an
  independent review".
- One draw per programme from the named stream `site_licensure:review`
  (`programme:<n>:site_licensure:review` from programme 2), so no other draw
  shifts. An approval past the horizon is "not reached".

The four inputs are registered as `site_licensure.*` (uncalibrated, source
pointing here) and the set's list as
`assumption_set.pandemic_observed.site_licensure.reliance_archetypes`. Not
modelled: the inspection as its own event, approval conditions or requests for
information, conformance lots that can never be supplied, licensure in further
jurisdictions, and any link between site approval and product authorisation.
The step describes programme 1 and does not drive convergence.

**Default versus the step** (seed 7, `--n 280`, the three standard arms; all
runs use the default run's 224 replicates, the `pandemic_observed` rows with
`--n 224 --no-early-stop`). The first-lot and dose columns do not change with
the step on; they are repeated for comparison. "Beyond horizon" means past day
180. Supply doses are illustrative doses in lots released for supply by day
100.

| Arm | Assumptions | First GMP lot p50 (d) | Share within 100 d | Doses by day 100 mean | Site licensure p50 (d) | First supply lot p50 (d) | p90 (d) | Share within 100 d | Supply doses by day 100 mean | Reliance share |
|---|---|---|---|---|---|---|---|---|---|---|
| 4 nodes | default, step off | 79.441 | 0.8289 | 4300.4 | | | | | | |
| 4 nodes | default, step on | 79.441 | 0.8289 | 4300.4 | 131.348 | 131.586 | beyond horizon | 0.1535 | 904.893 | 0 |
| 4 nodes | `pandemic_observed`, step on | 118.561 | 0.2151 | 687.041 | 110.492 | 132.111 | beyond horizon | 0.093 | 143.691 | 0.5905 |
| 4 + 20 nodes | default, step off | 78.14 | 0.8621 | 4087.72 | | | | | | |
| 4 + 20 nodes | default, step on | 78.14 | 0.8621 | 4087.72 | 128.306 | 129.369 | beyond horizon | 0.1706 | 829.064 | 0 |
| 4 + 20 nodes | `pandemic_observed`, step on | 116.86 | 0.2377 | 725.807 | 110.667 | 132.596 | beyond horizon | 0.0901 | 103.258 | 0.5501 |
| 4 + 20 nodes, negotiation-gated | default, step off | 78.66 | 0.8594 | 3745.56 | | | | | | |
| 4 + 20 nodes, negotiation-gated | default, step on | 78.66 | 0.8594 | 3745.56 | 128.207 | 130.189 | 176.247 | 0.1621 | 705.982 | 0 |
| 4 + 20 nodes, negotiation-gated | `pandemic_observed`, step on | 118.284 | 0.2137 | 609.643 | 104.287 | 127.358 | beyond horizon | 0.1047 | 130.969 | 0.7203 |

    python simulation/monte_carlo/run_mc.py --n 280 --base-seed 7 \
        --arm simulation/fixtures/monte_carlo/arm_4_nodes.json \
        --arm simulation/fixtures/monte_carlo/arm_4_plus_20_nodes.json \
        --arm simulation/fixtures/monte_carlo/arm_4_plus_20_gated.json \
        --site-licensure-step

**Reading (interpretation).** Under the defaults the approval, not the
manufacturing, sets the first supply lot: its median moves from about 79 days
(first GMP lot) to about 130, and the share of runs supplying by day 100 falls
from about 0.83-0.86 to about 0.15-0.17. Under `pandemic_observed` the slower
transfer and the approval overlap: reliance shortens the approval for over
half the bound sites, so the first-supply-lot median stays near 130 days, while
the share supplying by day 100 falls to about 0.09-0.10. The prior rests on one
documented case and on statements without durations, so the size of the effect
is weak evidence; the direction (a new site's first lots wait for its approval)
is what the sources support. All of this is a property of the model and its
assumptions, not evidence about any real response.

## Default versus `pandemic_observed`

**Synthetic, illustrative, uncalibrated; simulated, not a forecast.** Seed 7,
`--n 280`, the three standard arms. The default run converges at 224 replicates
per arm (the published figures); the set and each group alone run exactly those
224 replicates, with common random numbers. "Dossier + review" is the EUA-dossier
day plus the bound site's sampled review time, a post-hoc illustration, because
the network model does not consume review time.

| Arm | Assumptions | First GMP lot p50 (d) | p90 (d) | Share within 100 d | Doses by day 100 p50 | Doses by day 100 mean | Dossier + review p50 (d) | First lot vs default (mean d) |
|---|---|---|---|---|---|---|---|---|
| 4 nodes | default | 79.441 | 121.374 | 0.8289 | 3000 | 4300.4 | 136.109 | |
| 4 nodes | pandemic_observed | 118.561 | beyond horizon | 0.2151 | 0 | 687.041 | 144.488 | +38.596 |
| 4 + 20 nodes | default | 78.14 | 106.173 | 0.8621 | 3000 | 4087.72 | 140.721 | |
| 4 + 20 nodes | pandemic_observed | 116.86 | 173.381 | 0.2377 | 0 | 725.807 | 146.313 | +39.016 |
| 4 + 20 nodes, negotiation-gated | default | 78.66 | 108.048 | 0.8594 | 2000 | 3745.56 | 144.709 | |
| 4 + 20 nodes, negotiation-gated | pandemic_observed | 118.284 | 176.528 | 0.2137 | 0 | 609.643 | 143.819 | +39.04 |

"Beyond horizon" means the quantile lies past day 180. Doses are illustrative
doses (illustrative batches times a registered conversion), not a real count.
The mean first-lot difference covers replicates where both runs reach the lot
(20 replicates per arm reach it only under the defaults).

**With the authorisation step** (`--authorisation-step`, same seed, arms and
224 replicates; the first-lot and dose columns are unchanged and omitted).
"Beyond horizon" means past day 180; the mean difference covers replicates where
both runs are authorised by day 180.

| Arm | Assumptions | Authorisation p50 (d) | p90 (d) | Share authorised within 120 d | Reliance share | Authorisation vs default (mean d) |
|---|---|---|---|---|---|---|
| 4 nodes | default | 136.11 | beyond horizon | 0.2363 | 0 | |
| 4 nodes | pandemic_observed | 161.571 | beyond horizon | 0.0291 | 0.5905 | +21.816 |
| 4 + 20 nodes | default | 140.72 | 177.541 | 0.2011 | 0 | |
| 4 + 20 nodes | pandemic_observed | 162.929 | beyond horizon | 0.0437 | 0.5501 | +18.492 |
| 4 + 20 nodes, negotiation-gated | default | 144.709 | beyond horizon | 0.1847 | 0 | |
| 4 + 20 nodes, negotiation-gated | pandemic_observed | 164.262 | beyond horizon | 0.0328 | 0.7203 | +17.484 |

| Arm | Patch group | Authorisation (d) | Authorisation reachability changed |
|---|---|---|---|
| 4 nodes | `site_transfer_speed` | +33.473 | 61 |
| 4 nodes | `regulatory_pathway` | -11.556 | 13 |
| 4 nodes | `second_site_transfer` | 0 | 0 |
| 4 + 20 nodes | `site_transfer_speed` | +32.502 | 94 |
| 4 + 20 nodes | `regulatory_pathway` | -14.34 | 13 |
| 4 + 20 nodes | `second_site_transfer` | 0 | 0 |
| 4 + 20 nodes, negotiation-gated | `site_transfer_speed` | +32.939 | 87 |
| 4 + 20 nodes, negotiation-gated | `regulatory_pathway` | -15.286 | 23 |
| 4 + 20 nodes, negotiation-gated | `second_site_transfer` | 0 | 0 |

**What drives the difference** (each group alone, paired mean differences
against the default, without the authorisation step):

| Arm | Patch group | First lot (d) | Doses by day 100 | Dossier + review (d) |
|---|---|---|---|---|
| 4 nodes | `site_transfer_speed` | +38.596 | -3613.36 | +37.936 |
| 4 nodes | `regulatory_pathway` | 0 | 0 | -32.498 |
| 4 nodes | `second_site_transfer` | 0 | 0 | 0 |
| 4 + 20 nodes | `site_transfer_speed` | +39.016 | -3361.91 | +38.066 |
| 4 + 20 nodes | `regulatory_pathway` | 0 | 0 | -33.07 |
| 4 + 20 nodes | `second_site_transfer` | 0 | 0 | 0 |
| 4 + 20 nodes, negotiation-gated | `site_transfer_speed` | +39.04 | -3135.92 | +38.23 |
| 4 + 20 nodes, negotiation-gated | `regulatory_pathway` | 0 | 0 | -39.95 |
| 4 + 20 nodes, negotiation-gated | `second_site_transfer` | 0 | 0 | 0 |

**Reading (interpretation).** The site transfer speed carries the whole
first-lot effect: about 39 days later, and the 100-day share drops from about
0.85 to about 0.22. The pathway-keyed review shortens dossier-plus-review by
about 32 to 40 days, because bound sites whose archetype the defaults treat
as lower maturity move to the reliance pathway; combined with the slower
transfer, the dossier-plus-review median ends within about 8 days of the
default. The second-site step
changes nothing reported, because no milestone depends on it. With the
authorisation step the direction holds but the pathway effect shrinks: the
pathway-keyed review shortens authorisation by about 12 to 15 days instead of
32 to 40, because a reliance site now waits for the reference authority's
first review (median about 22 days) before its own short review. Combined with
the slower transfer, authorisation comes about 17 to 22 days later than under
the defaults, and the share authorised within 120 days falls from about 0.18 to
0.24 to about 0.03 to 0.04. All of this is a property of the model and its
assumptions, not evidence about any real response.

[What moves the 100-day answer](what-moves-the-answer.md) puts the
`site_transfer_speed` and `regulatory_pathway` groups beside the other opt-in
levers (fill-finish reservation, competing programmes, allocation rule,
negotiation gating, network size) on the same seed and replicates, and ranks
them by their change in the share within 100 days.

## Limits

- Priors, not calibration. Nothing here passed the
  [calibration contract](calibration-contract.md); every entry stays
  `uncalibrated`.
- One emergency dominates the evidence. Durations under different political
  salience, platform readiness or regulatory preparation may differ in either
  direction.
- Several sources are company statements, plans or estimates, and several
  journal papers were read only as abstracts or excerpts (Nakiire, Pagotto,
  Torres and Williams, van der Zee). No peer-reviewed dataset of "transfer
  start to first GMP lot" was found, and the McKinsey original could not be
  retrieved.
- The doubling of site speed is a derived reading of the reported timescale,
  not a measured multiplier, and it is applied uniformly across archetypes.
- By default the review-time effect is shown only post hoc. The opt-in
  authorisation step makes it a milestone and makes reliance wait for a
  reference authorisation, but that reference authority is a single
  programme-level assumption (no queue, no rolling review, no further
  jurisdictions), and its 15/22/60-day prior reuses the first-review evidence
  above.
- CEPI's 2026 report *Realising the 100 Days Mission* and the 2026 IPPS
  implementation report were consulted only for the site-licensure step; they
  name facility licensure and separate reviews as delays but give no
  durations. The site-licensure prior rests on one documented site-addition
  case.

## References

Bochner, A. F., Makumbi, I., Aderinola, O. M., et al. (2023). Implementation of
the 7-1-7 target for detection, notification, and response to public health
threats in five countries: A retrospective, observational study. *The Lancet
Global Health*. https://doi.org/10.1016/S2214-109X(23)00133-X

CEPI. (2020, August 3). *COVAX Drug Product Workshop, Part 2* [Presentation].
https://media.tghn.org/medialibrary/2020/11/20200803_DP_Workshop_2_presentation.pdf

CEPI. (2022). *Delivering pandemic vaccines in 100 days: What will it take?*
https://static.cepi.net/downloads/2024-02/CEPI-100-Days-Report-Digital-Version_29-11-22.pdf

CEPI, RAND Europe, & Pandemic Center, Brown University School of Public
Health. (2026). *Realising the 100 Days Mission: Accelerating defence and
health capabilities for medical countermeasures readiness* [Policy report].
https://static.cepi.net/downloads/2026-08/Policy%20report_Realising%20the%20100%20Days%20Mission_August%202026.pdf

Federal Emergency Management Agency. (2017). *National Incident Management
System* (3rd ed.). U.S. Department of Homeland Security.
https://www.fema.gov/sites/default/files/2020-07/fema_nims_doctrine-2017.pdf

Feddema, J. J., Fernald, K., Schikan, H., et al. (2023). Upscaling vaccine
manufacturing capacity: Key bottlenecks and lessons learned. *Vaccine*.
https://doi.org/10.1016/j.vaccine.2023.05.027

Gavi. (2020, October 26). *CEPI expands global manufacturing network, reserving
manufacturing capacity for over 1 billion doses*. VaccinesWork.
https://gavi.org/vaccineswork/cepi-expands-global-manufacturing-network-reserving-manufacturing-capacity-over-1-billion-doses

Gil Abinader, L. (2021, February 22). [Title names a pathogen; see URL.]
Knowledge Ecology International. https://www.keionline.org/35364

International Pandemic Preparedness Secretariat. (2026). *100 Days Mission
implementation report: Progress in 2025 & priorities for 2026* (27 January
2026). https://anrs.fr/wp-content/uploads/2026/01/ipps-implementation-report-2026-v6-web.pdf

Li, Q., Jin, L., et al. (2021). [Title names a pathogen; see DOI.] *Infectious
Diseases of Poverty*. https://doi.org/10.1186/s40249-020-00789-x (consulted;
reports no decision-rate figure)

Lythgoe, M. P., & Middleton, P. (2021). [Title names a pathogen; see DOI.]
*JAMA Network Open*. https://doi.org/10.1001/jamanetworkopen.2021.14531

Markarian, J. (2020, September 1). Preparing pandemic vaccine capacity.
*BioPharm International*.
https://www.biopharminternational.com/view/preparing-pandemic-vaccine-capacity

Massard da Fonseca, E., Shadlen, K. C., de Moraes Achcar, H., et al. (2023).
Vaccine technology transfer in a global health crisis: Actors, capabilities,
and institutions. *Research Policy*. https://doi.org/10.1016/j.respol.2023.104739

Milne, C., Wagner, R., Cano, F., et al. (2023). [Title names a pathogen; see
DOI.] *npj Vaccines*. https://doi.org/10.1038/s41541-023-00617-x

Nakiire, L., Bochner, A. F., Nabatanzi, M., et al. (2025). Implementing the
7-1-7 target to improve epidemic preparedness and response in Uganda. *BMJ
Global Health*. https://doi.org/10.1136/bmjgh-2024-018207

Ostad Ali Dehaghi, R., Khadem Broojerdi, A., Magdy, A., et al. (2025). [Title
names a pathogen; see DOI.] *Vaccines, 13*(6), 638.
https://doi.org/10.3390/vaccines13060638

Pagotto, B. F. (2026). [Title names a pathogen; see DOI.] *Health Policy and
Planning*. https://doi.org/10.1093/heapol/czag094

Shroff, R., & Vamvourellis, K. (2022). Pretrial release judgments and decision
fatigue. *Judgment and Decision Making*.
https://doi.org/10.1017/S1930297500009384

Soares, P. F., Medeiros, M. Z., Abreu, J. L., et al. (2023). [Title names a
pathogen; see DOI.] *Production, 33*. https://doi.org/10.1590/0103-6513.20220111

Suphap, S., Luksameesate, P., Nerapusee, O., et al. (2025). [Title names a
pathogen; see DOI.] *Journal of Pharmaceutical Policy and Practice*.
https://doi.org/10.1080/20523211.2025.2520861

Teichert, A., Kilz, S., Vosen, A., et al. (2025). [Title names a pathogen; see
DOI.] *Vaccines, 13*(2), 142. https://doi.org/10.3390/vaccines13020142

Torres, L. C., & Williams, J. H. (2022). Tired judges? An examination of the
effect of decision fatigue in bail proceedings. *Criminal Justice and
Behavior*. https://doi.org/10.1177/00938548221081072

van der Zee, I. T., Vreman, R. A., Liberti, L. E., et al. (2022). [Title names
a pathogen; see DOI.] *Revista Panamericana de Salud Pública*.
https://doi.org/10.26633/RPSP.2022.115

Watakulsin, P., Jitpeera, C., Promduangsi, P., et al. (2026). Implementation of
7-1-7 for improving timeliness in outbreak detection and response in Thailand:
A mixed-methods study on challenges in application and achievement of targets
in 2024-25. *Wellcome Open Research*.
https://doi.org/10.12688/wellcomeopenres.25087.1

Wilder-Smith, A., & Osman, S. (2020). Public health emergencies of
international concern: A historic overview. *Journal of Travel Medicine*.
https://doi.org/10.1093/jtm/taaa227

World Health Organization. (2022, February 18). *WHO announces first technology
recipients of mRNA vaccine hub with strong support from African and European
partners* [News release].
https://www.who.int/news/item/18-02-2022-who-announces-first-technology-recipients-of-mrna-vaccine-hub-with-strong-support-from-african-and-european-partners

Author lists beyond the first three are abbreviated "et al."; volume and page
details are given only where retrieved.
