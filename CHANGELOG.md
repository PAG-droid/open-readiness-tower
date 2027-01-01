# Changelog

## Unreleased

- Run reserved fill-finish backups under multi-programme contention
  (option B of #163, #165), with no new lever or registered parameter:
  whenever several programmes run with `fill_finish_reserved_backups`
  above 0, each programme holds up to N reserved spare nodes from day 0
  (programme order, ranks 2 to N+1 of its eligible reserved order by
  attested status then id, skipping nodes already held as another
  programme's spare and leaving rank 1 free for its primary, as in
  #161), out of the pool the others can bind, released at the holder's
  first fill or when the spare itself takes that fill; a holder that
  never fills keeps them to the horizon, and a holder with no primary
  left binds its own first spare. Per-programme rows report
  `spare_reservations_held` actually held, `spare_reserved_node_days_unused`
  and `spare_contention_wait_days`, with network totals; contention rows
  carry the suffix "(what-if; independent failures; capacity cost to
  other programmes modelled, monetary cost not)" from the same label
  function (correlated wording when Q is above 0), single-programme rows
  unchanged, and each contention row reports first-lot days recovered,
  first-lot days lost by any programme versus the same programme count
  with no backups, and net, paired against that same programme count
  with no backups. Spares are counted, never priced; at one programme or N = 0
  nothing is held or added, so reports keep their bytes.
  `compare_fill_finish_reservation.py` sweeps 2, 3 and 5 programmes at
  P = 0.25 with 2 backups (seed 7, 224 replicates): mean recovered
  10.8-42.7 days, lost 0-4.3, net +10.4 to +40.6 across arms and
  programme counts (`docs/literature-priors.md` section 4). Contributed by
  @Mannerless in #170 (#165), thank you.
- Add an opt-in correlated-failure common-cause what-if for reserved
  fill-finish backups (`FillFinishReservation.reserved_common_cause_probability`
  in `simulation/twin/des.py`; arm field `fill_finish_reserved_common_cause`;
  `run_mc.py --fill-finish-reserved-common-cause Q`). Groups are by
  illustrative region only: a reserved node fails if its region's
  common-cause draw fails (probability Q, one draw per region from
  `fill_finish_reserved_common_cause:<region>`) or its own per-node draw
  fails (P), so a primary and a backup in the same region share the common
  cause and backups in another region do not. The registered default is 0
  (`fill_finish_reservation.reserved_common_cause_probability`, one new
  `uncalibrated` entry); no published rate was found, so any non-zero Q is
  an uncalibrated what-if, not an estimate
  (`docs/literature-priors.md` section 4). At Q = 0 nothing extra is drawn
  or added; at Q = 1 with every backup in the primary's region, backups
  recover nothing (test-checked); the draws nest across Q as they do across
  P. Correlated backup rows keep the option-D spare count and carry the
  suffix "(what-if; correlated failures Q=<q>; spare-reservation cost not
  modelled)" from the same label function, independent rows unchanged.
  `compare_fill_finish_reservation.py` also sweeps Q = 0, 0.25, 0.5, 1 at
  P = 0.25 with 2 backups (seed 7, 224 replicates): the mean first-lot
  slip rises from +1.9-2.0 days at Q = 0 (identical to the independent
  row) to +8.0-9.7 at Q = 0.25, +20.1-23.8 at Q = 0.5 and +67.2-69.7 at
  Q = 1 (every region fails, matching the 0%-reserved slip). Off by
  default: default `report.json` differs only in the embedded register
  digest. Contributed by @Mannerless in #168 (#166), thank you.
- Add an opt-in reserved-backup mitigation for the reserved-failure
  scenario lever below (`FillFinishReservation.reserved_backups` in
  `simulation/twin/des.py`; arm field `fill_finish_reserved_backups`;
  `run_mc.py --fill-finish-reserved-backups N`, which needs the failure
  lever above 0). When the bound reserved node fails to activate, up to N
  other reserved nodes are tried first, in binding order, each with its own
  failure draw and, when set, activation lag; the programme rebinds to the
  first that activates, and only when every backup also fails, or none is
  available, does it wait the acquisition lead time. The registered default
  is 0 (`fill_finish_reservation.reserved_backups`, one new `uncalibrated`
  entry); it is a scenario lever stacked on the failure what-if and assumes
  independent per-node failures. The spare reservations are counted, not
  priced (option D, #163): backup rows report `spare_reservations_held`
  (= N) and mean `spare_reserved_node_days_unused` from day 0 (reserved
  capacity is held from the start of the run) to the first fill (or the
  horizon), every backup row label carries the suffix
  "(what-if; independent failures; spare-reservation cost not modelled)"
  from one label function in `compare_fill_finish_reservation.py`, and no
  cost of holding the spare reservations is modelled
  (`docs/literature-priors.md` section 4).
  `compare_fill_finish_reservation.py` also sweeps 1 and 2 backups at
  P = 0.1 and 0.25 (seed 7, 224 replicates): one backup cuts the mean
  first-lot slip from +5.6-5.8 to +0-0.5 days at P = 0.1 and from
  +12.3-12.8 to +2.4-2.9 days at P = 0.25; a second backup leaves 0 and
  +1.9-2.0 days respectively. Off by default: at N = 0 nothing is drawn or
  added, and default `report.json` differs from the failure-lever branch
  only in the embedded register digest. (Follow-up to #113.) Contributed by
  @Mannerless in #161 (#163), thank you.
- Add an opt-in reserved-failure scenario lever for fill-finish capacity
  reserved in advance (`FillFinishReservation.reserved_failure_probability`
  in `simulation/twin/des.py`; arm field `fill_finish_reserved_failure`;
  `run_mc.py --fill-finish-reserved-failure P`). Each reserved node fails to
  activate with probability P (one draw per node from
  `fill_finish_reserved_failure:<node>`) and then waits the acquisition lead
  time like an unreserved node, with no activation lag, so P = 1 at 100%
  reserved matches the 0%-reserved run. The registered default is 0
  (`fill_finish_reservation.reserved_failure_probability`, one new
  `uncalibrated` entry); no published failure rate was found, so any
  non-zero P is an uncalibrated what-if, not an estimate
  (`docs/literature-priors.md` section 4). Without a reserved share every
  node is treated as reserved. When a failed node's wait delays the first
  fill, the static critical path includes `fill_finish_acquisition`.
  `compare_fill_finish_reservation.py` sweeps P = 0, 0.1 and 0.25 at 100%
  reserved (seed 7, 224 replicates): P = 0 matches the default; P = 0.25
  moves the first-GMP-lot p50 to 85.645 / 87.019 / 87.177 days and the
  100-day share to 0.6195 / 0.6605 / 0.647. Off by default: default runs,
  `report.html` and published artefacts are unchanged; default `report.json`
  differs only in the embedded register digest, because the register gained
  an entry. Contributed by @Mannerless in #159 (#113), thank you.
- Explain a pending authorisation in the horizon blockers (#106). With the
  opt-in authorisation step on and `days_to_authorisation` not reached by the
  horizon, the timeline's blockers gain one `authorisation:` line naming the
  stage still pending: dossier not ready, independent review running,
  reference review running, or reliance review running, with the review's
  expected day (and no bound site, so no authorising pathway, when that is
  the case). No change when the step is off or authorisation is reached.
  Monte-Carlo rows with the step on count the line in their blocker count.
  Contributed by @gardemia-desing in #157 (#106), thank you.
- Add an opt-in activation lag for fill-finish capacity reserved in advance
  (`FillFinishReservation.activation_lag` in `simulation/twin/des.py`; arm
  field `fill_finish_activation_lag`; `run_mc.py --fill-finish-activation-lag`).
  Reserved nodes, once bound, wait a lag drawn from the registered prior
  `simulation/fixtures/fill_finish_reservation.json` (triangular 7/30/60 days,
  the suggestion of `docs/literature-priors.md` section 4; one new
  `uncalibrated` entry, `fill_finish_reservation.activation_lag_days`). The
  lag is applied once per node before its first fill, on the same clock as
  the acquisition lead time (default `binding`). The central reading of the
  lag is the Day-0 clock (`--fill-finish-lead-time-clock arrival`): switch-on
  starts at the call-off, matching the audited case; binding-clock lag is an
  upper bound. Without a reserved share every node is treated as reserved, so
  the lag then applies to every fill-finish node. When the lag delays the
  first fill, the static critical path includes `fill_finish_activation`.
  `compare_fill_finish_reservation.py` adds 100% and 50% reserved with the
  lag on, on both clocks (seed 7, 224 replicates). Binding-clock, every node
  reserved: first-GMP-lot p50 111.23 / 111.422 / 110.517 days, share within
  100 days 0.2108 / 0.2533 / 0.2438. Day-0 clock, every node reserved: p50
  unchanged at 79.441 / 78.14 / 78.66, mean slip +0.032 / +0.054 / +0.016
  days. Evidence: National Audit Office (2020), HC 1071, pp. 28 and 30.
  Off by default: default runs, `report.html` and published artefacts are
  unchanged; default `report.json` differs only in the embedded register
  digest, because the register gained an entry. Contributed by @Mannerless
  in #155 (#112), thank you.
- Docs: use tie-aware ranks in the cross-seed lever table in
  `docs/what-moves-the-answer.md` (#133): negotiation gating varies 5 to 8
  and review keyed to the pathway varies 8 to 10, with tied levers sharing
  a rank. No share change or SE changed. Contributed by @gardemia-desing in
  #152, thank you.
- Mock Day-0 exercise: close the per-desk blind spots with test items, not a
  new rubric rule (#108, #110). Fill-finish commitments carry the node's
  attested status, evidence age and verification. The two fill-finish traps
  sit on different CMOs (`population.cmo_fillfinish: 2`) so they are tested
  independently: the double-count line is a healthy CMO booked exactly once,
  and the stale attestation (31 days at seed 7) is a single slot on a second,
  truly offline CMO, so a trusting supply lead fails false-readiness
  detection on the stale slot while still scoring 3 on double-count
  detection, and a lead who checks evidence but not the shared line fails
  double-count detection alone. The burst carries a `cmc_quality` item
  resting on an unverified self-report and a `regulatory_ethics` item resting
  on stale evidence (a trusting or rubber-stamping quality or regulatory lead
  now fails the same way, as a parametrized per-desk test checks for all four
  desks that can assert readiness). A trap counts as evidence-flagged only on
  `stale_evidence`/`unverified_self_report`, not on `shared_single_line`
  alone. `batch-record-template` was bumped from priority 2 to 1: without
  the bump the two new priority-1 traps displace that real GMP blocker past
  the global cap into the 14-day escalation wait, costing 14 days (pinned by
  a regression test; see `docs/decision-load.md`). `all_careful` still passes
  27/27 (first GMP lot day 79.4, 3000 illustrative doses by day 100, with a
  healthy CMO online) and the trusting and freshness-only players still fail;
  the standard burst is 12 items (19 proposals with gate 1), so the
  decision-load comparison numbers move and the global priority cap now
  defers the priority-2 cold-chain item at no cost in days. Before/after team
  verdicts in `docs/day0-teams.md`; no register change. Contributed by
  @gardemia-desing in #140, thank you.
- Commitment decay: optional signed attestations. `decay_slots` takes
  attestations keyed by slot id and a key registry; a verified attestation's
  `valid_until` counts only when it is earlier than `evidence_expires_at`
  (`reason_code: ATTESTATION_EXPIRED`). A failed verification is a warning
  and never extends the slot. Without attestations, `result_bytes` is
  unchanged. Synthetic keys only. See `docs/commitment-decay.md`. Roadmap
  Phase 3 (partial). Contributed by @Mannerless in #150 (#136), thank you.
- Monte Carlo critical path: an unreserved fill-finish node's acquisition lead
  time is the pseudo-activity `fill_finish_acquisition` when it delays the
  first fill, so that replicate's critical activities and bottlenecks name it
  and the arm summary's bottleneck frequencies count it. The
  single-point-of-failure sweep names it when the lot is still inside the
  window. A lead time absorbed by slack is omitted. Off, or with every node
  reserved, those figures are unchanged (`docs/literature-priors.md` section
  4). Roadmap Phase 2. Contributed by @Mannerless in #149 (#107), thank you.
- Tour: a newcomer step after Monte-Carlo runs the 4-node arm under the default
  assumptions and under the opt-in `pandemic_observed` set, with the same small
  stratified replicate count as the Monte-Carlo step, and prints first-GMP-lot
  p50 and the share within 100 days for each (synthetic and uncalibrated). See
  `docs/walkthrough.md`. Contributed by @Mannerless in #148 (#95), thank you.
- Runtime: distinguish late decay ticks and out-of-order commitment updates
  from malformed events in both rejection logs (`late_decay_tick`,
  `out_of_order_event`, `invalid_event`; #145). Contributed by @Aditya27-02 in
  #146, thank you.

- Original allocator: opt-in dependency checks. `BioreactorAllocationSolver.solve`
  takes a keyword-only `dependencies` argument (`AllocatorDependencies`) that runs
  the strict planner's cold-storage, formulation, fill-finish, transit and hold
  checks (shared code, refactored into `assess_dependencies`,
  `add_capacity_constraints` and `capacity_conflicts`) on every pair that passes
  the original filters. BLOCKED or UNKNOWN pairs are not allocatable; lines are
  exclusive and cold storage cumulative across candidates; conflict messages name
  the reason codes. Without the argument every result is unchanged. Roadmap Phase 2.
- Strict planner: stated drug-substance hold steps. An offer may state one
  hold per destination step (`Offer.holds`: `before_step`, window, a
  `COLD_STORAGE` `resource_id`, evidence); the demand states the stability
  limit, temperature and volume (`hold_max_hours`, `hold_temp_c`,
  `hold_volume_liters`). Checks start at the previous step's end, the limit,
  the deadline, the previous step's facility, the temperature envelope,
  capacity, status and evidence (`HOLD_*`, `MISSING_HOLD`,
  `WRONG_RESOURCE_KIND`); the held volume competes for cumulative cold-storage
  capacity. Without a hold every result is unchanged; `docs/index.html`
  regenerated for the new optional fields. Roadmap Phase 2.
- Runtime: commitment decay runs in the synthetic scenario engine as a
  content-addressed `DecayTick` event, through the same durable, idempotent
  path as commitment updates (SQLite commit before Redis acknowledgement; a
  replayed tick returns the stored result). A deterministic scheduler
  (`services/agent_runtime/scheduler.py`, injectable clock) publishes ticks on
  a fixed grid; `run_demo.py --decay-every DAYS` enables it, off by default
  with unchanged output. Ticks create no proposals. Roadmap Phase 3 (partial).
- Docs: `sensitivity.md` reruns the tornado analysis on seeds 7, 11, 13, 17
  and 23 at `24c982f` (seed 7 reproduces the published tables exactly).
  Regional mRNA tech-transfer speed ranks first on every seed for both
  milestones (18-27 d swing), and four more parameters stay in the top seven.
  Only 6 of the 14 parameters that ever reach a top ten are in it on every
  seed, and the seed-7 rank 6 (regional mRNA platform fit) falls to ranks
  11-15.
- Strict planner: stated transit legs between facilities. When consecutive
  steps (production, formulation, fill-finish, storage) sit at different
  `facility_id`s, an offer must state a leg into the later step
  (`Offer.transit_legs`, `to_step`, window, `min_hours`, temperature envelope,
  evidence); a missing leg is UNKNOWN. Checks departure at the previous step's
  end, stated duration, arrival by the deadline, the next step starting on
  arrival, the product temperature inside the envelope, and evidence. No lane
  capacity, no geography. Same-site plans and the six benchmark results are
  unchanged; `docs/index.html` regenerated for the new optional field. Roadmap
  Phase 2.
- Strict planner: opt-in fill-finish step after formulation (or production)
  and before cold storage (`fill_finish_required`, `fill_finish_hours`, a stated
  `fill_volume_liters`, a `FILL_FINISH_LINE` resource, and an offer's
  `fill_finish_resource_id`/`fill_finish_window`). Same rules as formulation:
  the two now share one process-step check, with unchanged reason codes.
  Drug-product volume is never inferred. Off by default: benchmark results
  unchanged; `docs/index.html` regenerated for the new optional schema fields.
  Roadmap Phase 2.
- Replay: runs the commitment-decay pass before allocation and prints each
  lapsed commitment (`AVAILABLE -> EXPIRED`) and each warning; `--no-decay`
  skips it, `--warn-days` sets the horizon. Allocation is unchanged (same
  expiry boundary; a test pins it). `--as-of 2027-03-02T00:00:00Z` shows the
  mRNA slot lapsing. Roadmap Phase 3 (partial).
- Commitment decay (`services/commitment_decay/decay.py`): marks `AVAILABLE`
  and `RESERVED` capacity slots whose `evidence_expires_at` has passed as
  `EXPIRED`, with one audit record per transition, and warns about commitments
  that lapse within a horizon or before their window ends. Statuses a person
  set are never overwritten and an expired slot is never restored. Pure,
  deterministic and idempotent; same expiry boundary as the allocator. Reads
  metadata only; not scheduled. See `docs/commitment-decay.md`. Roadmap Phase 3
  (partial).
- Strict planner: opt-in formulation step between drug-substance production
  and cold storage (`formulation_required`, `formulation_hours`, a
  `FORMULATION_LINE` resource with declared `platforms`, and an offer's
  `formulation_resource_id`/`formulation_window`). Checks timing, duration,
  platform, batch volume, evidence, status and exclusive use; missing inputs
  stay UNKNOWN. Off by default: the six benchmark results are unchanged, and
  `docs/index.html` is regenerated only because the plan schema gained the new
  optional fields. Roadmap Phase 2.
- Docs: credit the #130 contributor; replace completed starter task #127
  with #133.
- `compare_levers.py --seeds 7 11 13 17 23` runs the lever comparison once per
  base seed and writes `seeds.json` and `seeds.md` (share change per lever and
  seed with its SE, baseline per seed, tie-aware ranking per seed, interaction
  per seed). Without `--seeds` the output is unchanged (#127).
- Docs: credit the #126 contributor; replace completed starter task #123
  with #127.
- `compare_policies.py --seeds`: tied policies now share a competition rank
  (1, 2, 2, 2, 5), `rank_by_seed` lists tie groups, and `seeds.md` shows ties
  with `=`, so a tie-break is no longer read as a difference (#123).
- Docs: `what-moves-the-answer.md` reruns the lever ranking on seeds 7, 11,
  13, 17 and 23. The top three levers and the interaction hold on every seed;
  the baseline (p50 77.0-83.5 days, 0.79-0.89 within 100 days) and the order
  below rank 4 do not. A one-command `--seeds` option is open as #127.
- Docs: credit the #121 contributor in CONTRIBUTING.md; remove completed
  starter tasks (#96, #97, #103) and list #122, #123 and #124.
- Check whether the allocation-policy readings hold across seeds:
  `simulation/monte_carlo/compare_policies.py --seeds 7 11 13` runs the
  comparison once per base seed and writes `seeds.json` and `seeds.md` (one row
  per arm, policy and seed with the share within 100 days and the worst
  programme's share, plus each arm's policy order on every seed and whether it
  is the same on all of them). Without `--seeds` the output is unchanged. The
  three-seed table at `--n 56` is in `docs/allocation-policies.md` (#103).
- Add `quality_rubber_stamp` and `regulatory_trusting` Day-0 team fixtures
  (#96), picked up automatically by `compare_teams.py`. Both pass 27/27 at
  seed 7, and tests pin why: the quality desk only receives priority 1-2,
  truth-relevant burst items, so approving everything matches the truth, and
  no proposal is routed to the regulatory desk at all, so a trusting
  regulatory lead decides nothing. Documented as a finding in
  `docs/day0-teams.md`; no behavior or verdict changes.
- Docs: add the latest contributor to CONTRIBUTING.md and list #110, #112
  and #113 among the next-level starter tasks.
- Rank every opt-in lever on one seed and one replicate set:
  `simulation/monte_carlo/compare_levers.py` runs the default experiment
  (seed 7, `--n 280`, converged at 224 replicates) and reruns the
  `4 + 20 nodes` arm over exactly those replicates, changing one setting at a
  time: tech-transfer speed (`pandemic_observed` group `site_transfer_speed`),
  fill-finish reserved share 0 / 0.5 (and 0.5 with the Day-0 clock),
  authorisation pathway (`regulatory_pathway` with the authorisation step on),
  3 competing programmes, the allocation rule at 3 programmes, negotiation
  gating and network size (the default run's other arms), plus the
  site-licensure step reported separately (supply outcome, weak evidence) and
  one interaction (tech transfer x half reservation). Each row reports
  first-GMP-lot p50/p90, the share within 100 days, illustrative doses by day
  100 and, where relevant, authorisation or first-supply-lot figures, with
  paired differences and standard errors (`metrics.paired_difference`), ranked
  by the absolute change in the 100-day share; writes
  `artifacts/levers/comparison.{json,md}` (deterministic; about three
  minutes). New public page `docs/what-moves-the-answer.md` (ranked table,
  one paragraph per lever, Day-0 triage and escalation-wait results in a
  separate section, caveats, commands), linked from the README, the docs
  index and `docs/literature-priors.md`. On seed 7: no fill-finish reserved
  -85.6 pp, slower tech transfer -62.4 pp, 3 programmes -8.6 pp, half
  reserved -7.8 pp; network size, gating and the allocation rule are within
  about 3 pp. No new mechanism, register entry or default change; published
  artefacts are unchanged.

- Add an opt-in site-licensure step: a newly set-up drug-substance site must be
  approved by its authority (facility licensure, or adding the site to the
  authorisation) before its lots go to supply
  (`simulation/twin/site_licensure.py`, inputs
  `simulation/fixtures/site_licensure_step.json`; `run_mc.py
  --site-licensure-step`, arm field `site_licensure_step`, or
  `site_licensure=` on `simulate_response` / `simulate_programmes`). The
  approval starts when the bound site finishes `process_setup` and takes an
  independent review (triangular 30/75/180 days) or, for archetypes on the
  reliance pathway, a reliance review (triangular 14/30/90 days), drawn from
  the named stream `site_licensure:review`. New milestones
  `days_to_site_licensure` and `days_to_first_supply_lot` (the later of the
  first GMP lot and the approval; earlier lots are held until it) and
  `supply_doses_by_day_100`; the first GMP lot, the dossier, the
  authorisation step and `doses_by_day_100` are unchanged. `pandemic_observed`
  gains `site_licensure.reliance_archetypes` (group `regulatory_pathway`, the
  same five archetypes as the authorisation step), read only with the step on;
  the overlay accepts `site_licensure.<field>` targets. Five new
  `uncalibrated` register entries. The prior rests on weak evidence (one
  documented site-addition case of about 7 months from starting materials to
  approval, and policy reports naming facility licensure as a delay without
  durations; `docs/literature-priors.md`, "The site-licensure step"). Seed 7,
  224 replicates, three standard arms: the first-supply-lot p50 is 131.586 /
  129.369 / 130.189 days against a first GMP lot of 79.441 / 78.14 / 78.66,
  and the share supplying within 100 days 0.1535 / 0.1706 / 0.1621 against
  0.8289 / 0.8621 / 0.8594. Off by default: default runs, `report.html` and
  published artefacts are unchanged; default `report.json` differs only in the
  embedded register digest.
- Add `docs/milestone-definitions.md`: the model's Day 0, first-GMP-lot, dossier
  and authorisation milestones next to the public 100 Days Mission definitions
  (IPPS 2023 and 2026 implementation reports, CEPI 2022), with how to compare
  them. Docs only.
- Add an opt-in fill-finish acquisition lead time for capacity that was not
  reserved in advance (`FillFinishReservation` in `simulation/twin/des.py`;
  arm fields `fill_finish_reserved_share` and `fill_finish_lead_time_clock`;
  `run_mc.py --fill-finish-reserved-share S` and
  `--fill-finish-lead-time-clock binding|arrival`). Each fill-finish node is
  pre-reserved independently with the given share; an unreserved node, once
  bound, is usable for its first fill only after a lead time drawn from the
  registered prior `simulation/fixtures/fill_finish_reservation.json`
  (triangular 30/60/150 days, the suggestion of
  `docs/literature-priors.md` section 4; one new `uncalibrated` entry,
  `fill_finish_reservation.acquisition_lead_time_days`). The clock starts at
  binding (default) or at Day 0. Binding prefers reserved nodes after
  attested status. `compare_fill_finish_reservation.py` compares 0, 50 and
  100% reserved on the three standard arms (seed 7, 224 replicates): with
  none reserved the first-GMP-lot p50 moves from 79.441 / 78.14 / 78.66 to
  about 159 days and the share within 100 days to under 0.01; with half
  reserved to 86.821 / 81.242 / 83.751 days; counting the lead time from
  Day 0 instead, none reserved gives 94.033 / 94.639 / 93.264 days. 100%
  reserved reproduces the default exactly. Off by default: default runs,
  `report.html` and published artefacts are unchanged; default `report.json`
  differs only in the embedded register digest, because the register gained
  an entry.
- Contributor process: claiming rules (comment, maintainer assigns, one claim at a
  time, claims lapse after seven days), three task levels (`good first issue`,
  `intermediate`, `design discussion`) and a Contributors list in
  CONTRIBUTING.md; README points to both. Six new issues (#103-#108) listed in
  `docs/starter-issues-simulation.md`.
- Apply the escalation-wait prior from `docs/literature-priors.md` as an opt-in
  option of the mock Day-0 exercise. The default stays a fixed 14-day wait for a
  deferred, never-decided item, and default records, after-action reviews and
  triage comparisons are byte-identical. `--escalation-wait sampled` on
  `run_exercise.py` and `compare_triage.py` draws each deferred item's wait
  from a triangular 7/14/30-day prior, rounded up to whole days, on its own
  named stream `day0:escalation_wait:<proposal id>` (`--escalation-draw K`
  picks the replicate; the world stays the seed's). `--escalation-wait DAYS`
  accepts only a registered sweep value. `compare_triage.py
  --escalation-sweep` reports days lost, first GMP lot and doses by day 100
  for `priority_cap` and `per_role_daily_cap` at 7, 14, 30 and 90 days and
  over 20 sampled draws (`artifacts/day0/escalation_sweep*.{json,md}`). On the
  stress burst (seed 7) the global cap loses 7 / 14 / 30 days and passes the
  horizon at 90 (sampled: mean 16.2, range 10-24); the per-role cap loses 1
  day at every wait. Three new register entries,
  `decision_load.escalation_wait.{sampled,sweep_days,sweep_draws}` (kind
  `escalation_wait_option`, uncalibrated); Monte-Carlo figures and published
  artefacts are unchanged, though an embedded register digest changes because
  the register gained entries. Docs: `docs/decision-load.md` (escalation-wait
  sensitivity), `docs/literature-priors.md` section 2.
- Add an opt-in authorisation step to the network model
  (`simulation/twin/authorisation.py`, inputs in
  `simulation/fixtures/authorisation_step.json`; `run_mc.py
  --authorisation-step`, `ArmConfig.authorisation_step`, `authorisation=` on
  `simulate_response` / `simulate_programmes`). Review time becomes a real
  milestone, `days_to_authorisation`: the EUA-dossier day plus the bound
  site's sampled review time, or, for an archetype on the reliance pathway,
  plus a programme-level reference authority's independent first review
  (triangular 15/22/60 days, its own random stream) before the site's
  reliance review. The runner reports authorisation p10/p50/p90, the share
  authorised within a registered 120-day window and pathway shares; the
  comparison script (`compare_assumption_sets.py --authorisation-step`)
  replaces its post-hoc dossier-plus-review figure with the milestone.
  `pandemic_observed` gains one patch (`authorisation.reliance_archetypes`,
  group `regulatory_pathway`) naming the same five archetypes as its
  reliance review times; it is read only with the step on. With the step on,
  seed 7, the default authorisation p50 is 136.11 / 140.72 / 144.709 days on
  the three standard arms (the post-hoc figure, within rounding) and
  161.571 / 162.929 / 164.262 under `pandemic_observed`; the pathway-keyed
  review alone shortens authorisation by about 12 to 15 days, not the 32 to
  40 days of the post-hoc figure, because reliance now waits for the
  reference decision. Four new register entries (uncalibrated). Off, every
  output is unchanged: default `report.json` differs only in the embedded
  register digest, `report.html` is byte-identical, and published artefacts
  are unchanged.
- Test that every repository-relative `docs/...`, `simulation/...`, and
  `services/...` path cited in `simulation/register/register.json` `source`
  fields exists on disk.
- Add literature-informed priors for five placeholder assumptions
  (`docs/literature-priors.md`: decision envelope, escalation wait, technology
  transfer, fill-finish lead time, emergency regulatory review), with
  published sources, evidence strength and limits. They inform priors and
  calibrate nothing; every register entry stays `uncalibrated` and no default
  value changes. Add an opt-in assumption-set overlay
  (`simulation/assumption_sets/overlay.py`, sets in
  `simulation/fixtures/assumption_sets/`, `run_mc.py --assumption-set NAME`)
  and one set, `pandemic_observed`: the median site technology-transfer
  multiplier doubled (the bound site's set-up steps take twice as long),
  second-site transfer 30/90/210 days, and review
  time keyed to the regulatory pathway (independent first review 15/22/60
  days, reliance 2/7/30 days for archetypes the defaults treat as lower
  maturity). Its 19 values are registered under
  `assumption_set.pandemic_observed.*` (uncalibrated); 20 default entries now
  point to the note in their source text, value hashes unchanged.
  `compare_assumption_sets.py` compares the default and the set, and each
  patch group alone, under common random numbers: on the three standard arms
  (seed 7) the first-GMP-lot p50 moves from 79.441 / 78.14 / 78.66 to
  118.561 / 116.86 / 118.284 days and the share within 100 days from about
  0.85 to about 0.22, all from site transfer speed. Default runs, published
  artefacts and Monte-Carlo figures are unchanged; default `report.json`
  differs only in the embedded register digest, because the register gained
  entries.
- Add a ninth virtual-partner archetype, `regional_protein_site`
  (`simulation/fixtures/archetypes/regional_protein_site.json`), representing a
  synthetic recombinant-protein-only site with `separate_systems` data maturity
  and `partial` machine-readability, with uncalibrated register entries.
  Published artefacts and default agent-group outputs are unchanged.
- Add opt-in follow-on lot fill-finish contention between competing programmes
  (`lot_fill_finish_contention`, off by default on `simulate_programmes`,
  `ArmConfig`, `des.py --lot-fill-finish-contention`, and
  `run_mc.py --lot-fill-finish-contention`). When enabled, each follow-on lot
  holds its bound fill-finish node exclusively for its lot interval (one lot at
  a time per node, no pre-emption), waiting lots are ordered by the active
  allocation policy, and waits are recorded in `lot_contention_wait_days` and
  horizon blockers. Default runs, published artefacts and existing Monte-Carlo
  reports remain byte-identical.
- Allow a different scripted player per accountable role in the mock Day-0
  exercise (`simulation/day0/team.py`; `docs/day0-teams.md`). A team fixture
  (`simulation/fixtures/day0/teams/`) maps roles from the dashboard role book
  to player files, with a default; `run_exercise.py --team` is mutually
  exclusive with `--player`, which is unchanged byte for byte. Each proposal
  and batch is decided by the player of the role the decision-load routing
  sends it to. The outcome row records decisions per role (system view); the
  review scores per-role decision quality against the revealed truth and
  names the role(s) responsible for each human-decision dimension below 3,
  in the verdict and findings. Four example teams and
  `simulation/day0/compare_teams.py`: at seed 7 a trusting platform lead fails
  on false readiness and a rubber-stamping supply lead on double counting,
  each named; a trusting supply lead passes, because stale and unverified
  evidence never reaches the supply desk. Default verdicts, published
  artefacts, the register and Monte-Carlo results are unchanged.
- Cost decision delay in simulated days in the mock Day-0 exercise
  (`simulation/day0/decision_delay.py`; `docs/decision-load.md`). Each burst
  item may name the activity its decision unblocks (`unblocks`). A decision
  triage delays by `d` days holds that activity to `d` days after its start in
  the undelayed truth run, and the existing discrete-event model re-runs the
  response with those holds (new opt-in `activity_holds` in
  `simulate_response`; empty by default, so every other run is unchanged). A
  deferred, never-decided item is taken as escalated after
  `decision_load.decision_delay.deferred_wait_days` (14 days, registered,
  uncalibrated). The outcome row and the after-action review record days lost
  on the first GMP lot in total, per role and per item, and the first lot and
  illustrative doses by day 100 with and without the delays;
  `compare_triage.py` reports them per policy. Overload handling now also
  scores 2 when decision delay costs days; answer correctness compares the
  Day-0 answer with the undelayed response. Default verdicts are unchanged
  (careful 27/27 PASS, trusting and freshness-only FAIL); on the stress burst
  the global cap loses 14 days (first lot past day 100) and the per-role cap
  1 day (overload score 3 to 2). Published artefacts and Monte-Carlo results
  are unchanged.
- Measure and bound the human decision load in the mock Day-0 exercise
  (design failure mode 5; `docs/decision-load.md`). Proposals map to the
  accountable agent-group lead in the dashboard role book (exercise director as
  fallback); decisions required, put, delayed and deferred, queue length and
  peak per role per day are recorded with the outcome and in the after-action
  review, against a registered, illustrative envelope (`decision_load.*`). Burst
  triage is now a choice of `priority_cap` (default, unchanged behaviour),
  `per_role_daily_cap` and `batch_low_priority`; the rubric's overload-handling
  score reads the measured load (default scores unchanged).
  `simulation/day0/compare_triage.py` compares the policies for seed 7 and the
  three scripted players, with an optional constructed stress burst. The
  dashboard queue shows pending proposals per role beside the envelope. Published
- Define a calibration data contract with a register workflow and a backtest
  harness (`docs/calibration-contract.md`, `simulation/calibration/`). A pilot
  partner would share attested, signed summaries of a defined process (sample
  size, mean, sd, quantiles; never raw records), mapped to register parameter
  ids. A register entry becomes `calibrated_against_pilot` only with a
  validated calibration record (`check.py --calibrate`); a changed value or a
  removed record reverts it to `uncalibrated`. Sensitivity confidence stays
  `low` until every influential parameter is calibrated against pilot data.
  `python simulation/calibration/backtest.py` fits registered families to
  synthetic summaries and checks held-out summaries without refitting: one
  synthetic case passes, one with a misspecified family fails. No real
  calibration data exists; the register stays uncalibrated and published
  artefacts are unchanged.
- Add a scenario content policy (`docs/scenario-content-policy.md`, design
  Part VI open question 5): scenarios carry only coarse archetype labels,
  novelty, timing, disruption and illustrative manufacturing parameters, never
  real pathogen names, sequences, pathogen biology, enhancement or acquisition
  information, real outbreak intelligence or real facility details, assessed as
  a combined set. A CI test (`simulation/tests/test_scenario_content_policy.py`)
  checks the closed archetype set and the absence of free-text pathogen fields,
  scans repository text for sequence-like strings, accession numbers,
  out-of-set family labels and a conservative deny-list of names, and checks
  persona prompts and agent-group outputs. Two existing negative tests now use
  a synthetic rejected label. CONTRIBUTING, SECURITY and the PR and simulation
  task templates point to the policy. Outputs and published artefacts are
  unchanged.
- Sign attestations with synthetic per-site keys and verify them (partner
  connector contract 0.2.0). Each synthetic site has a deterministic Ed25519
  key derived from the seed (`simulation/twin/signing_keys.py`; never a real
  key, and reproducible by anyone). The attested-status adapter's evidence
  (`evidence_attestation`) and every connector `get_attested_status` response
  carry a signature over a canonical, domain-separated JSON payload. A
  control-layer key registry with rotation and revocation
  (`services/connector_contract/signatures.py`) verifies signature, key
  ownership, key status and the validity window. The evidence record's
  verification gate now also requires operational evidence to carry a
  verifying signed attestation (`EvidenceLedger(..., key_registry=...)`); the
  hard rule is unchanged, and simulated evidence never counts, signed or not.
  The conformance suite gains a `signatures` check (`--key-registry`,
  `--verify-at`) that fails a tampered payload, a wrong, unknown or revoked key
  and an expired attestation. A signature shows that a registered key signed
  the payload, not that the attested fact is true. `cryptography` is now a
  declared dependency (it was already installed through `mcp`). Published
  artefacts are unchanged.
- Specify the partner connector contract (version 0.1.0,
  `docs/connector-contract.md`): the four tools one partner site exposes
  (`describe_connector`, `get_attested_status`, `get_capacity_presence`,
  `request_records`, which always refuses), closed Pydantic payloads with
  provenance labels and UTC evidence timestamps
  (`services/connector_contract/models.py`), structured refusal codes, and the
  fields a connector must never return. A conformance suite
  (`services/connector_contract/conformance.py`) checks any MCP server command
  for tool surface, schema, provenance, refusals, forbidden content, evidence
  timestamps and determinism. A reference partner-side connector backed by one
  synthetic virtual partner (`simulation/partner_connector/server.py`) passes;
  a deliberately non-conforming stub fails every check. Preparation for
  implementation plan step 5; real connectors stay a gated private track, and
  responses are not yet signed.
- Make site allocation between competing programmes an explicit, comparable
  policy (`allocation_policy` on `simulate_programmes`, `des.py`, Monte-Carlo
  arms and `run_mc.py`): `fixed_priority` (default, the previous rule),
  `first_ready`, `mission_priority` (registered illustrative weights in
  `simulation/fixtures/allocation_policy.json`), `fewest_options` and
  `most_delayed`. Default outputs are byte-identical. New
  `simulation/monte_carlo/compare_policies.py` runs the same replicates per
  policy; on the 3-arm fixtures (K = 3, seed 7, 280 replicates) the rule moves
  delay between programmes but changes the share within 100 days by at most
  0.2 points and total doses by about 0.2 %. Framing for decision-makers in
  [allocation policies](docs/allocation-policies.md).
- Let several programmes compete for sites in the network model (opt-in;
  `simulate_programmes`, `des.py --programmes K`, the Monte-Carlo arm field
  `programmes` or `run_mc.py --programmes K`). Each programme runs the
  reference graph on its own platform; a drug-substance site serves one
  programme's set-up campaign or follow-on lot at a time and a fill-finish
  node one programme's fill-finish step, bound on attested status, fit and id
  in a fixed priority order. A programme with nothing free waits and reports a
  contention blocker. The report adds per-programme and aggregate metrics
  (share of programmes within 100 days, latest first lot, total doses,
  contention waits). With one programme (the default) reports are
  byte-identical; no new registered parameter. On the 3-arm fixtures (seed 7,
  280 replicates) gating costs about 0.6 d and 220 illustrative doses with one
  programme. With two it adds no measurable contention. With three it costs
  about 26 programme-days of waiting, 3,000 doses (about a quarter) and 5
  points of programmes within 100 days.
- Contributions from @abubokkor-cse (thank you), the first wave from the
  simulation-layer starter issues:
  - a test that the MCP documentation lists exactly the server's tools (#68);
  - tests that rejected action transitions leave state and audit data unchanged (#73);
  - an up-to-date README repository layout, with a test that its paths exist (#67);
  - an evidence-record schema page (`docs/evidence-record.md`, #70);
  - a data dictionary for the planner fixtures (`docs/data-dictionary.md`, #74);
  - a sensitivity note comparing the first-lot and EUA-dossier milestones (`docs/sensitivity.md`, #75);
  - a freshness-only Day-0 player showing that checking freshness alone still fails (#71);
  - an operating-states step in the newcomer tour and walkthrough (#69);
  - solver tests for compatibility, capacity and unavailable slot statuses (#72);
  - a test that every simulation fixture declares itself synthetic (#66);
  - two contributed scenarios: a cold-storage temperature excursion (#76) and an
    incomplete equipment-identity mapping (#77).
- docs: close the two-week contribution challenge and record its results and
  retrospective.
- Bind fill-finish to synthetic nodes and model lots and doses by day 100 in
  the network model. The `gmp_lot_released` step now needs a node with
  fill-finish capacity that is truly online (chosen on attested status, then
  id; a blocker names it when it waits). After the first GMP lot, lots follow
  a cadence set by the bottleneck of the bound site's drug-substance run and
  the fill-finish node's capacity, with registered illustrative settings
  (`drug_substance_run_days`, `doses_per_illustrative_batch`). The
  Monte-Carlo report replaces `doses_by_day_100: not_modelled` with a weighted
  distribution of illustrative doses and a paired difference between arms.
  Fill-finish-only nodes now negotiate, and `negotiation_gates_sites` also
  removes the fill-finish capacity of nodes that did not join. Single
  programme, no contention, yield or lot failure. Monte-Carlo numbers change
  slightly (the fill-finish step can now wait for an offline node); ungated
  reports are no longer byte-identical to earlier versions.
- Point contributors at the simulation layer: CONTRIBUTING.md now starts with
  the tour and walkthrough, maps each simulation component to its code and
  documentation (checked by `simulation/tests/test_docs_consistency.py`), and
  states the simulation rules (synthetic data, register, determinism,
  published artefacts, the hard rule, decision T1, synchronized sections).
  Adds eight draft starter tasks (`docs/starter-issues-simulation.md`, not yet
  posted as issues) and a simulation-task issue template.
- Add a first-cut supply-chain view to the local dashboard
  (`/api/supply-chain/<seed>`): synthetic partner sites by stage (drug
  substance, fill-finish, then QC release and the dossier as process steps),
  each with its Day-0 attested status (icon and label, not colour alone),
  evidence age, and offline, degraded and paper-only flags; the scenario's
  material shocks on the flow; and the usable drug-substance sites against the
  activity graph's two site slots. Keyboard tooltips, a table view, and a test
  that no sampled parameter or hidden truth leaves the server.
- Let the negotiation outcome gate which sites the network model may use, as an
  opt-in Monte-Carlo arm setting (`negotiation_gates_sites`, fixture
  `arm_4_plus_20_gated.json`): nodes that did not join within the agreement
  window cannot be bound, the report records the flag and sites gated out per
  replicate, and ungated reports keep their exact bytes.
- Fix: the local dashboard now reads a request body before rejecting a write,
  so clients on Windows get the 403/404 instead of an intermittent connection
  reset (the source of a rare flaky test).
- Add a critical-path graph view to the local dashboard: the activity graph
  solved under each scenario's public state, with the critical chain and
  single-point-of-failure activities marked (badge, not colour alone), hover and
  keyboard tooltips, and a table view.
- Add role-based authorization to the local dashboard: synthetic exercise
  identities, group-scoped approvers, an exercise director, an auditor-only
  full evidence view and a read-only observer, enforced by the server and
  recorded with each decision (no authentication).
- Add a ten-minute newcomer tour (`simulation/tour.py`, run in CI) and
  walkthrough (`docs/walkthrough.md`) from a fresh clone to the "how many
  days?" answer, linked from the README quickstart.
- Add a local control dashboard: the query answer plus a decision queue where a
  person approves or declines agent proposals as simulated exercise decisions
  on the evidence record; loopback-only with forgery-resistant writes; CI
  exercises an approval in headless Chromium.
- Add the "how many days?" query surface: a deterministic standalone page
  (`docs/query.html`) and terminal answer per synthetic scenario, with the
  agent groups' findings and a PROPOSED-only decision queue; CI checks the
  published page and exercises it in headless Chromium.
- Add the nine agent groups as deterministic MCP clients of the simulation
  server, each behind an enforced manifest with a fixed report schema, filing
  only PROPOSED actions, with a recorded test set for re-qualification and a
  stdio runner.
- Add a simulation-mode MCP server (eight read-and-propose tools over a
  synthetic federation) as the tool layer for the agent groups, with a truth
  guard and a propose-only contract; add the `mcp` dependency.
- Add a scripted mock Day-0 exercise: inject schedule with false-readiness and
  double-count traps, an overload burst with triage, a commit gate whose
  decisions shape the simulated world, nine-dimension rubric scoring against
  hidden truth (any zero fails), and an after-action review rebuilt from the
  evidence record that logs findings as PROPOSED actions. Update the roadmap
  status in README and CLAUDE.md.
- Add a language-model persona policy for synthetic partners behind the
  rule-based interface and validator, with a prompt-hash response store for
  offline replay, an optional live recorder (`llm` extra), a model-swap
  re-qualification run, and an import-boundary test. Amend the "not an LLM
  decision-maker" non-goal with this single simulation-only exception
  (decision T1).
- Add a rule-based sharing-ladder behaviour policy, a harness validator that
  enforces the must-honour rules outside any policy and logs every override,
  and a host-partner negotiation loop within a mandated envelope. The
  Monte-Carlo runner now reports the reachable-capacity fraction instead of
  `not_modelled`; arms may set their own envelope.
- Fix: the network model now waits for the scenario's sequence-available day.
  Root activities named in the new twin-config field
  `sequence_gated_activities` (`seq_available` in the reference graphs) are
  released by a `sequence_available` event on that day; previously the sampled
  `axes.sequence_available_day` had no effect on any milestone.
- Add the five operating states as a second deterministic state machine, with
  human-authorised, reasoned, time-ordered transitions, an audit log and an
  illustrative per-state parameter table, and derive each scenario's transition
  sequence from its timing under a registered illustrative policy.
- Add an append-only, hash-chained evidence record with provenance, a live
  readiness metric that excludes and rejects non-operational rows, and a
  verification guard and transition hook on the action state machine. The
  Monte-Carlo runner can append runs to the record, and a replay rebuilds the
  identical report from it.
- Add a simulation register with value hashes and calibration status; the
  Monte-Carlo runner refuses unregistered, changed or pinned parameters and
  flags every metric's confidence. Add one-at-a-time sensitivity (tornado) with
  common random numbers, a `pinned` distribution that preserves the random
  stream, and a `FractionDist` type for archetype fractions.
- Add a Monte-Carlo runner with stratified sampling, common random numbers
  across arms, a convergence check on p50/p90, and the eight design output
  metrics (two reported as `not_modelled`), with a reproducible `report.json`,
  a static HTML report and per-replicate timing. The scenario generator accepts
  forced strata; federations can be composed in tranches that keep node ids.
- Add a discrete-event network model separating true from attested node state,
  with false-readiness gap incidents, outage pauses and resumes, sampled
  durations, and weekly planner observations over a rolling 100-day window.
  The attested-status adapter accepts attested states and a rolling window
  start; activities accept an optional duration distribution.
- Add a deterministic critical-path engine with explained infeasibility and a
  single-point-of-failure sweep (removal and degradation), plus an illustrative
  100-day reference activity graph.
- Add an attested-status adapter that turns synthetic nodes into planner inputs
  for a simulated day and runs the existing strict planner unchanged, plus a
  command-line readiness view over a generated scenario and federation.
- Add virtual partners: a closed, distribution-only schema for synthetic
  manufacturer nodes, eight archetype fixtures, and a federation composer with
  reproducible per-node parameter draws. All nodes are tagged synthetic and
  uncalibrated.
- Add a synthetic outbreak-scenario generator over independent, configurable
  axes, with the public scenario and its hidden truth as separate objects.
  Same seed and replicate reproduce byte-identical JSON. Pathogens are coarse
  archetype labels only.
- Add simulation primitives: validated parameter distributions, a provenance
  label for non-operational records, and independent named random streams for
  reproducible replicates. The action engine accepts an injected clock and
  rejects transitions stamped earlier than the previous one; default wall-clock
  timestamps are unchanged. Replace deprecated `datetime.utcnow()` defaults.
- Use neutral synthetic identifiers in fixtures (`cmo_site_alpha`,
  `cmo_site_beta`) and remove an external-organization reference from the
  benchmark guide, so public material carries no real sites or affiliations.
- Add browser export of bounded synthetic scenario proposals, with a Python
  validator that expands a pinned reference fixture and evaluates the expected
  allocation count. Export alone does not run the solver or authorize actions.
- Launch a two-week contribution challenge with scoped scenario tasks and an
  independent reproduction guide.

## 0.3.0 benchmark prerelease

- Add a separate strict planner for fixed manufacturing windows, shared equipment,
  existing reservations, and cumulative cold-storage capacity/temperature.
- Keep unknown resource identities, incomplete evidence, and undeclared reservation
  inventory unresolved. Evidence metadata does not establish authenticity.
- Publish six reproducible synthetic cases and an offline-capable interactive
  report with checkpoint selection, constraint explanations, and JSON export.
- Retain the same human-review proposal through recovery; no lifecycle advances
  or operational authorizations occur. Add three targeted reviewer briefs.

This extends Phase 2. The original allocator and Redis demo retain their behavior;
integration of the new planner into that event runtime remains future work. Transit,
formulation, flexible scheduling, general dependency graphs, and independent proof
verification remain unimplemented.

## 0.2.0 demonstration prerelease

A synthetic commitment-change scenario now shows how an expired manufacturing
commitment affects an allocation and creates a human-review proposal. A later
backup-slot update restores modeled feasibility without approving the proposal.

- Allowlisted fixed-template CMO ingestion with validated event contracts.
- Redis Streams delivery, pending-message retry by the same consumer, and SQLite
  transactions for event results, scenario state, and idempotent proposals.
- Day 0/30/45/100 checkpoints, structured reports, malformed-event rejection, and
  duplicate-delivery checks. The offline transport supports local walkthroughs.
- Regression tests, real Redis CI checks, a Compose demonstration, a recording
  script, and domain-review questions.

This is a partial Phase 2 implementation. General document ingestion, operational
authorization, dependency scheduling, federated proof verification, and production
failover remain future work. Source hashes identify bytes, not validity.

Thank you to [rishav-raj-genx](https://github.com/rishav-raj-genx) for the first
external contribution: empty-input solver tests in
[PR #15](https://github.com/PAG-droid/open-readiness-tower/pull/15).
