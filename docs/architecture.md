# Architecture and implementation status

## Vision

OpenReadiness aims to replace static preparedness assessments with an event-driven
network that continuously checks operational evidence, maps dependencies, detects
capacity conflicts, and tracks accountable corrective actions across partners.

The intended architecture separates unstructured-input parsing by bounded agents
from deterministic scheduling and capacity allocation. Partner-owned evidence
should remain decentralized, with hashes, freshness metadata, and verification
results exchanged instead of proprietary source documents.

## Current prototype

- Pydantic contracts describe candidate interventions, manufacturing slots,
  action records, and agent runtime manifests. Dose counts and volumes must be
  positive (volumes must also be finite), and manufacturing windows must end
  after they start. Negative storage temperatures remain valid.
- An OR-Tools mixed-integer solver matches candidates to available slots by
  production platform and volume, assigning at most one candidate per slot.
  Slots are eligible only when their evidence expiry is strictly later than the
  evaluation time. This validates freshness metadata, not the evidence itself.
- A six-state engine enforces sequential transitions and records an in-memory
  audit entry for each transition. The final transition requires a nonempty
  evidence string.
- Simulation primitives (`open_readiness_schemas.simulation`) provide parameter
  distributions (triangular, uniform, beta, Poisson, lognormal, geometric) that
  reject bare numbers, a `Provenance` label (`synthetic` or `simulated`), and
  named random streams seeded from `(base_seed, replicate, stream)`, so drawing
  from one stream never shifts another. The action engine accepts an injected
  clock, so a simulation can stamp transitions with simulated time; transition
  times within one machine may not go backwards. These are groundwork for
  synthetic scenario generation. Sampled values are assumptions, not evidence.
- A synthetic outbreak-scenario generator (`simulation/scenarios/generator.py`)
  samples independent axes from `simulation/fixtures/scenario_axes.json`:
  coarse pathogen archetype labels (including a no-family draw), novelty,
  platform decision, synthetic nodes offline on Day 0 with optional return,
  degraded connectivity, material shocks, per-node data maturity, and warning
  before Day 0. Each axis uses its own random stream, so changing one axis does
  not change the others for the same seed. It returns the public
  `OutbreakScenario` and a separate `ScenarioTruth` (platform fit) intended for
  post-run scoring only. Pathogen detail is deliberately limited to archetype
  labels, under the [scenario content policy](scenario-content-policy.md); a
  CI test checks the closed label set and scans the repository for
  sequence-like strings, accession numbers and named real pathogens, but it
  cannot judge combined meaning, which stays a reviewer's job. The network model and the Monte-Carlo runner below consume
  scenarios, and the axes are uncalibrated assumptions.
- Virtual partners (`open_readiness_schemas.partners`) are synthetic
  manufacturer nodes with capacity, capability, data-maturity and behaviour
  blocks. Every numeric field is a distribution or a quantity in the unit
  `illustrative_batch`; the schema has no field for a real capacity figure, and
  calibration is fixed to `uncalibrated`. The schema is closed to free text:
  archetypes are a fixed list of nine, labels are derived from the archetype,
  regions are `illustrative_region_A`–`Z`, and ids are `VP-NN`. Nine archetype
  fixtures live in `simulation/fixtures/archetypes/`, and
  `simulation/twin/federation.py` composes a federation and samples per-node
  parameter draws from streams keyed by node id. Virtual partners are never real
  capacity.
- An attested-status adapter (`simulation/twin/attestation.py`) turns each
  synthetic node's status on a simulated day into planner `Resource`/`Offer`
  records and assembles a `Plan` from the scenario's platform decision, then
  calls the existing strict planner unchanged. Offline nodes are `UNAVAILABLE`,
  degraded connectivity is `UNKNOWN`, paper-only or non-machine-readable nodes
  attest no evidence (`MISSING_EVIDENCE`), and stale attestations reach the
  planner's existing expiry and validity checks. Illustrative adapter
  assumptions, including the conversion from `illustrative_batch` to the
  planner's litre fields, live in `simulation/fixtures/attestation_config.json`.
  One bioreactor per node; fill-finish-only nodes, cold chain, material shocks,
  and changes over simulated time are not modelled yet. Results are labelled
  simulated and rest on synthetic nodes.
- A deterministic critical-path engine (`services/constraint_solver/critical_path.py`)
  solves an activity DAG whose requirements are each satisfied by any one listed
  resource, returning earliest-finish milestone days and the ordered critical
  chain; unsatisfied requirements make downstream milestones infeasible with an
  explanation. `spof_sweep` removes or degrades one resource at a time. A
  resource counts as a single point of failure when the change makes a
  milestone infeasible or moves it from within the 100-day window to beyond;
  milestones already late in the base case are not attributed to one resource.
  The illustrative reference graph in `simulation/fixtures/activity_graphs/`
  reproduces a design worked example (67 days to a first GMP lot, 72 to an EUA
  dossier) and is not a result. Activities may also carry a duration
  distribution for simulations; the deterministic solve uses expected values.
  Resource contention between activities is not implemented.
- A discrete-event network model (`simulation/twin/des.py`) runs a scenario over
  a synthetic federation to day 180. It separates each node's true state
  (advanced by scheduled shocks and recoveries) from its attested state (changed
  only by periodic status updates; paper-only and non-machine-readable nodes
  never attest) and logs a gap incident whenever a node is attested available
  while truly offline. Critical-path activities run with sampled durations,
  scaled by the site's sampled tech-transfer speed and by scenario material
  shocks. The response clock starts on Day 0, but root activities named in the
  twin config's `sequence_gated_activities` (the reference graphs gate
  `seq_available`) cannot start before the scenario's sampled
  `pathogen.sequence_available_day`, so a later sequence shifts every
  milestone. The Monte-Carlo static critical path is not offset: it attributes
  bottlenecks and single points of failure on the graph measured from
  sequence availability, and reported milestone days come from the network
  model. The site is chosen from attested status, in-flight work pauses during
  an outage and resumes with its remaining duration, and new work starts only
  after all of a day's events. The fill-finish step (`gmp_lot_released`, the
  activities needing a resource in the twin config's `fill_finish_resources`)
  is bound to a node too: one with `fill_finish_capacity_per_day` and the
  selected platform installed, chosen once when the step is first ready, from
  attested status then id. The step waits while that node is truly offline and
  is reported as a blocker (`waiting for fill-finish node ...`, or `no eligible
  fill-finish node`); tech-transfer speed does not scale it. After the first GMP
  lot, later lots follow a cadence model: each lot is the bound site's
  `drug_substance_capacity_per_run` illustrative batches, released one
  bottleneck interval after the previous one, `max(drug_substance_run_days,
  batches / fill_finish_capacity_per_day)`, and progressing only while both the
  site and the fill-finish node are truly online. Doses are batches times the
  registered `doses_per_illustrative_batch` (illustrative doses, not a real
  conversion). With the illustrative archetype capacities the 14-day run is
  almost always the bottleneck. Simplifications: no pipelining of
  drug-substance runs behind the first lot, no per-lot QC release, yield, lot
  failure or material-shock effect on the cadence, and the lot model draws no
  random numbers, so no existing draw shifts. Weekly observations call the
  strict planner on attested states over a rolling 100-day window, so every
  plan keeps the 100-day reference window. Configuration lives in
  `simulation/fixtures/twin_config.json`. Lot failures, human decision points
  and re-binding to another site or fill-finish node are not modelled.
- **Several programmes (opt-in).** By default the network model runs one
  programme. `simulate_programmes` (and `des.py --programmes K`, the
  Monte-Carlo arm field `programmes`, or `run_mc.py --programmes K`) runs K
  programmes (up to 5) over the same nodes on one clock. Each runs the
  reference activity graph on its own platform: an arm's
  `programme_platforms` list when given, else the forced platform for every
  programme, else programme 1 takes the platform the single-programme policy
  picks and the others the next candidates in the same ranking (most
  eligible sites, then name), cycling when K exceeds the candidates. The
  contention rules, with capacity one per role and no new numeric assumption:
  - A drug-substance site is held by one programme's *set-up campaign*, from
    binding until that programme's last site-bound step finishes (in the
    reference graph `process_setup`, `fit_at_scale_check` and
    `ctm_manufacture`), and runs one programme's follow-on lot at a time.
  - A fill-finish node is held by one programme's fill-finish step
    (`gmp_lot_released`). Follow-on lots share fill-finish nodes: filling a
    lot takes a fraction of the lot interval, and fill-finish time-sharing is
    not modelled.
  - Binding still follows what the control layer can see. When several
    programmes request a node at the same moment (including programmes
    already waiting when a held node frees), the arm's *allocation policy*
    decides who binds first (see "Allocation policy between programmes"
    below); the default, `fixed_priority`, is programme 1 first. A programme
    ready earlier still binds earlier when nobody else is asking. A site held by another programme's set-up campaign (or a
    fill-finish node held by another's fill-finish step) is skipped; an idle
    site ranks before one running another programme's lot, then attested
    status, sampled fit and id as before (fill-finish: attested status, then
    id). With nothing free the programme waits, re-tries after every event,
    and reports a contention blocker (`waiting for a drug-substance site ...
    (contention: all N eligible held by other programmes)`). Bindings are
    still made once and never revised, and a held site that goes offline
    stays held.
  - On a site a waiting set-up campaign goes before follow-on lots, and by
    default the follow-on lots of several programmes alternate on a shared
    site (fewest lots first) while sharing fill-finish nodes without
    contention. With the opt-in `lot_fill_finish_contention` setting (on
    `simulate_programmes`, `ArmConfig`, `des.py --lot-fill-finish-contention`,
    or `run_mc.py --lot-fill-finish-contention`; off by default so existing
    reports remain byte-identical), each follow-on lot holds its bound
    fill-finish node exclusively for its lot interval (one lot at a time per
    node, symmetric to `lot_at_site`), a waiting set-up fill step still waits
    for an in-flight follow-on lot rather than pre-empting it, and waiting
    follow-on lots are ordered by the active allocation policy. Wait days on a
    contested fill-finish node are recorded in `lot_contention_wait_days`.
  - With reserved fill-finish backups above 0, spare contention (#165)
    applies on top: each programme holds up to N reserved spare nodes from
    day 0 (programme order, ranks 2 to N+1 of its eligible reserved order
    by attested status then id, skipping nodes already held as another
    programme's spare and leaving rank 1 free for its primary), out of
    the pool the others can bind, released at the holder's first fill or
    when the spare itself takes
    that fill; a holder that never fills keeps them to the horizon, and a
    holder with no primary left binds its own first spare. Per programme
    the model reports the spares actually held, their unused node-days
    and `spare_contention_wait_days`; the capacity cost to other
    programmes is modelled in their days, any monetary cost is not. At
    one programme or N = 0 nothing is held, so runs keep their bytes.
  - Gating (`negotiation_gates_sites`), outages and attestation apply exactly
    as for one programme: a gated-out node is never eligible, so gating removes
    contended capacity.
  - Programme 1 draws its durations from the original `duration:<activity>`
    streams; programme n draws from `programme:<n>:duration:<activity>`, so
    adding programmes shifts no existing draw. With K = 1 the run is exactly
    the single-programme run.
  Per programme the model reports milestones, lots, blockers and two contention
  waits: `contention_wait_days` (days on which set-up work was ready but
  blocked only because another programme held the node it needed) and
  `lot_contention_wait_days` (the same for its next follow-on lot); an open
  wait counts to the horizon. Waiting on an outage is not contention. Not
  modelled: pre-emption, reservations, partial capacity (several lines)
  within a site, and programme-specific graphs.
- **Allocation policy between programmes.** Who gets a contested
  drug-substance site or fill-finish node is a governance choice, so it is a
  named setting (`simulate_programmes(allocation_policy=...)`,
  `des.py --allocation-policy`, the Monte-Carlo arm field
  `allocation_policy`, or `run_mc.py --allocation-policy`). Each policy ranks
  the programmes that have a pending request; ties fall to the next key and
  finally to programme number:
  - `fixed_priority` (default, the original rule): programme number.
  - `first_ready`: earliest request first (first come, first served).
  - `mission_priority`: highest illustrative weight per programme number,
    registered in `simulation/fixtures/allocation_policy.json` (programme 2
    weighted 2, the others 1), then earliest request. Only the order of the
    weights matters. A run that uses this policy refuses to start while the
    weights are unregistered, and records them in its report.
  - `fewest_options`: fewest free eligible nodes, then fewest eligible nodes,
    then earliest request (a most-constrained-first rule that tends to keep
    more programmes running in parallel).
  - `most_delayed`: most set-up contention days already lost, then earliest
    request (a compensating fairness rule).
  The policy orders node binding, and—when `lot_fill_finish_contention` is
  enabled—also orders waiting follow-on lots contending for a shared
  fill-finish node. Set-up work still goes before follow-on lots, and with
  `lot_fill_finish_contention` off (the default) lot alternation on a shared
  site (fewest lots first) is the same under every policy; there is no
  pre-emption or reservation. With one programme every policy is
  the single-programme run, and the default leaves every existing output byte
  for byte unchanged. Durations come from per-programme named streams, so runs
  under different policies share common random numbers.
  `simulation/monte_carlo/compare_policies.py` runs the same replicates once
  per policy and reports, per policy and arm, the share of programmes within
  100 days, per-programme first-lot p50/p90, total doses by day 100,
  contention waits and two fairness measures (the worst programme's share
  within 100 days and the spread of first-lot days). The trade-offs and caveats
  are in [allocation policies](allocation-policies.md); the comparison frames
  options for a decision-maker and recommends no real allocation.
- A Monte-Carlo runner (`simulation/monte_carlo/run_mc.py`) repeats the network
  model, critical path and single-point-of-failure sweep over many replicates
  and compares experimental arms (federations, in
  `simulation/fixtures/monte_carlo/`). Every draw comes from a named stream, so
  all arms share common random numbers; a larger arm is composed in tranches
  that keep the smaller arm's node ids and draws. Sampling is stratified over
  pathogen archetype × Day-0 offline count with equal allocation and
  probability weights, and runs stop when the weighted p50 and p90 of days to a
  first GMP lot are stable between batches. The report covers the eight
  output metrics of the design. Doses by day 100 is a weighted distribution
  (mean, p10/p50/p90, share zero, lots released) of the network model's
  illustrative doses in lots released by day 100; it is zero, not missing, when
  the first lot comes later, and arm comparisons carry its paired difference.
  It is reported as `not_modelled` only for a twin config without lots. The
  reachable-capacity fraction comes from the behaviour policy below. The static
  critical path treats the fill-finish resource as unavailable only when no
  eligible fill-finish node is up for part of the horizon; it does not follow
  the network model's attested-status choice of one node, so a stale
  attestation can delay the network model's first lot without showing on the
  static path. An arm with `programmes` above 1 (or every arm, with
  `--programmes K`) runs competing programmes: the arm's top-level metrics,
  static critical path and existing comparisons describe programme 1, and a
  `programmes` block adds per-programme milestones, doses by day 100 and
  contention waits, plus aggregates: the share of programmes with a first GMP
  lot within 100 days, the latest first lot across programmes, total doses
  and total contention waits. Comparisons between arms with the same K add
  per-programme paired differences. Single-programme reports are unchanged
  byte for byte. `report.json` is
  byte-identical for the same seed and inputs; wall-clock per replicate goes to
  a separate `timing.json`. Bottleneck and single-point-of-failure frequencies
  reflect the reference graph: a resource with no listed alternative appears in
  every replicate whose baseline is feasible. All outputs are labelled
  synthetic, illustrative and simulated.
- A simulation register (`simulation/register/register.json`, checked by
  `simulation/register/check.py`) lists every modelling assumption a run uses:
  scenario-axis leaves, archetype fields, activity durations and dependencies,
  and network-model and adapter settings. Each entry records its source, its
  calibration status (all `uncalibrated` today) and the SHA-256 of its value,
  so an edited value counts as unregistered until the register is updated on
  purpose, and a changed value loses any calibration. The Monte-Carlo runner
  refuses to start when a parameter is missing, changed or pinned, and names
  it; its report carries the register digest and a confidence flag on every
  metric (low while any parameter used is uncalibrated).
  `simulation/monte_carlo/sensitivity.py` pins each registered distribution at
  its 10th and 90th percentile, one at a time, on the same replicates. A
  pinned distribution still consumes its draws, so a parameter the model does
  not read shows a swing of exactly zero. Rows are ranked into a tornado, and an
  uncalibrated parameter that moves the p50 by at least two days is flagged as
  driving low confidence.
- Opt-in alternative assumption sets (`simulation/assumption_sets/overlay.py`,
  sets in `simulation/fixtures/assumption_sets/`; see
  [literature priors](literature-priors.md)). A set replaces chosen register
  parameters (archetype fields, activity durations) with alternative values
  before a Monte-Carlo run, only when the run asks for it
  (`run_mc.py --assumption-set NAME`). Each patched value is registered under
  its own id, `assumption_set.<name>.<id>`, as `uncalibrated`, so the default
  entries and their value hashes are untouched; the report records the set in
  `config.assumption_set`, and without it default reports keep their bytes.
  Patches that change a distribution's parameters within its family keep every
  random stream aligned, so `compare_assumption_sets.py` compares the default
  and the set, and each patch group alone, on the same replicates. The one set
  today, `pandemic_observed`, slows site technology transfer and the
  second-site transfer to timescales reported in the 2020-2022 pandemic and
  keys review time to the regulatory pathway (independent first review or
  reliance). It informs priors and calibrates nothing. By default the network
  model does not consume review time, so the comparison shows it only as an
  illustrative EUA-dossier day plus review time; with the opt-in authorisation
  step below it reports the real milestone instead
  (`compare_assumption_sets.py --authorisation-step`).
- Opt-in authorisation step (`simulation/twin/authorisation.py`, inputs in
  `simulation/fixtures/authorisation_step.json`; `run_mc.py
  --authorisation-step`, an arm's `authorisation_step`, or `authorisation=` on
  `simulate_response` / `simulate_programmes`). When a programme's EUA dossier
  is ready, the authority of the bound drug-substance site's jurisdiction
  (represented by the site's archetype) reviews it, and the network model
  reaches the milestone `days_to_authorisation` at the dossier day plus the
  site's sampled `review_time_days` (independent first review, every archetype
  by default). An archetype listed in `reliance_archetypes` (none by default;
  five under `pandemic_observed`) relies on a reference authorisation: a
  programme-level reference authority starts an independent first review when
  the dossier is ready (`reference_review_time_days`, triangular 15/22/60,
  drawn from its own named stream), and the site's review time then counts as
  the reliance review from that reference decision. The reference authority is
  not a node (no capacity, queue, outage or attestation); rolling review,
  requests for information and further jurisdictions are not modelled. An
  authorisation past the horizon is not reached. The runner reports p10/p50/p90,
  the share authorised within the registered `authorisation.window_days`
  (120), pathway shares and paired differences, for programme 1; convergence
  still tracks the first GMP lot. The three inputs are registered
  (`authorisation.*`, uncalibrated) and recorded in `config.authorisation`.
  Off, the run, its events and every report keep their bytes.
- Opt-in fill-finish reservation (`FillFinishReservation` in
  `simulation/twin/des.py`; the arm fields `fill_finish_reserved_share` and
  `fill_finish_lead_time_clock`, or `run_mc.py --fill-finish-reserved-share S`
  and `--fill-finish-lead-time-clock`). By default every fill-finish node is
  treated as pre-reserved, which is how the short fill-and-release step reads
  ([literature priors](literature-priors.md) section 4). With a share, each
  fill-finish node is pre-reserved independently with that probability (one
  uniform draw from its own stream `fill_finish_reserved:<node>`, so shares
  nest and arms with the same node ids share reservations). A node that is
  not reserved becomes usable for its first fill only after an acquisition
  lead time drawn once per node from `fill_finish_lead_time:<node>`, under
  the registered prior `simulation/fixtures/fill_finish_reservation.json`
  (triangular 30/60/150 days, `fill_finish_reservation.*`, uncalibrated).
  The clock starts when the node is bound, which is when the programme's fill
  step is ready (`binding`, the default and the upper bound), or at Day 0
  (`arrival`, where acquisition starts at once). Binding prefers reserved
  nodes after attested status. With several programmes the node's lead time
  runs once, whichever programme binds it first. Follow-on lots come after the
  first fill, so the lead time never delays them. It is a new mechanism rather
  than a new value, so it is an arm setting and not an assumption-set patch
  (the overlay only replaces values of existing parameters). When the lead
  time delays the first fill, the static critical path includes it as the
  pseudo-activity `fill_finish_acquisition` (see [literature priors](literature-priors.md)
  section 4); a lead time absorbed by slack is omitted. With the option off,
  or with every node reserved and the activation lag off, no draw, event,
  ordering or critical-path activity is added and reports keep their bytes;
  `simulation/monte_carlo/compare_fill_finish_reservation.py` compares
  0, 50 and 100% reserved (and 0 and 50% with the Day-0 clock) on the default
  run's replicates. A further opt-in, the arm field
  `fill_finish_activation_lag` or `run_mc.py --fill-finish-activation-lag`,
  makes a reserved node wait an activation lag drawn once per node from
  `fill_finish_activation_lag:<node>` (triangular 7/30/60 days,
  `fill_finish_reservation.activation_lag_days`, uncalibrated) before its
  first fill, on the same clock. That clock defaults to `binding` (the
  existing fill-finish wait clock). The central reading of the lag is the
  Day-0 clock (`--fill-finish-lead-time-clock arrival`): switch-on starts at
  the call-off, in parallel with drug-substance work. Binding-clock lag is
  an upper bound. Without a reserved share every node is treated as
  reserved, so the lag then applies to every fill-finish node. When that
  lag delays the first fill, the static critical path includes it as
  `fill_finish_activation`. Off, reserved capacity is usable at once and
  reports keep their bytes; the comparison also reports 100% and 50%
  reserved with the lag on, on both clocks. A third opt-in, the arm field
  `fill_finish_reserved_failure` or `run_mc.py
  --fill-finish-reserved-failure P`, makes each reserved node fail to
  activate with probability P (one draw per node from
  `fill_finish_reserved_failure:<node>`; registered default 0,
  `fill_finish_reservation.reserved_failure_probability`, uncalibrated).
  No published failure rate was found, so P is a scenario lever (what-if),
  not an estimate. A failed node waits the acquisition lead time like an
  unreserved node, with no activation lag, so P = 1 at 100% reserved
  matches the 0%-reserved run; binding still prefers reserved nodes,
  because the failure is found only when the node is called. At P = 0
  nothing is drawn or added and reports keep their bytes; the comparison
  sweeps P = 0, 0.1 and 0.25 at 100% reserved. A fourth opt-in, the arm
  field `fill_finish_reserved_backups` or `run_mc.py
  --fill-finish-reserved-backups N` (needs the failure lever above 0), is
  the mitigation for that what-if: when the bound reserved node fails to
  activate, up to N other reserved nodes are tried first, in binding order,
  each with its own failure draw and, when set, activation lag, and the
  programme rebinds to the first that activates; only when every backup
  also fails, or none is available, does it wait the acquisition lead time
  (registered default 0, `fill_finish_reservation.reserved_backups`,
  uncalibrated). The spare reservations are counted, not priced (option D,
  #163): backup rows report `spare_reservations_held` (= N) and mean
  `spare_reserved_node_days_unused` from day 0 (reserved capacity is held
  from the start of the run) to the first fill (or the horizon), with the
  row-label suffix "(what-if; independent failures;
  spare-reservation cost not modelled)" from one label function in the
  compare script; no cost of holding them is modelled, and a
  backup is only available where another reserved node is eligible and not
  held by another programme. At N = 0 nothing is drawn or added; the
  comparison also sweeps 1 and 2 backups at P = 0.1 and 0.25. A fifth
  opt-in, the arm field `fill_finish_reserved_common_cause` or `run_mc.py
  --fill-finish-reserved-common-cause Q`, is the correlated-failure
  what-if: groups are by illustrative region only, and a reserved node
  fails if its region's common-cause draw fails (probability Q, one draw
  per region from `fill_finish_reserved_common_cause:<region>`) or its own
  per-node draw fails (P), so a primary and a backup in the same region
  share the common cause and backups in another region do not (registered
  default 0, `fill_finish_reservation.reserved_common_cause_probability`,
  uncalibrated; Q is a what-if, not an estimate). At Q = 0 nothing extra
  is drawn or added; at Q = 1 with every backup in the primary's region,
  backups recover nothing. Correlated rows keep the option-D count with
  the suffix "(what-if; correlated failures Q=<q>; spare-reservation cost
  not modelled)" from the same label function; the comparison also sweeps
  Q = 0, 0.25, 0.5, 1 at P = 0.25 with 2 backups.
- Opt-in site-licensure step (`simulation/twin/site_licensure.py`, inputs in
  `simulation/fixtures/site_licensure_step.json`; `run_mc.py
  --site-licensure-step`, an arm's `site_licensure_step`, or
  `site_licensure=` on `simulate_response` / `simulate_programmes`). A newly
  set-up site must be approved by its authority (facility licensure, or adding
  the site to the authorisation) before its lots go to supply. When a
  programme's bound site finishes `process_setup` (`start_activity`), the
  network model draws an approval time (independent review, triangular
  30/75/180 days; for archetypes in `reliance_archetypes`, none by default and
  five under `pandemic_observed`, reliance on a reference inspection,
  triangular 14/30/90 days) from its own named stream `site_licensure:review`
  and reaches `days_to_site_licensure` that long after. `days_to_first_supply_lot`
  is the later of the first GMP lot and the approval; lots released before it
  are held and go to supply on the approval day. The step gates supply only:
  the first GMP lot, follow-on lots, the dossier and the authorisation step are
  unchanged. The runner adds both milestones, `supply_doses_by_day_100`
  (beside the unchanged `doses_by_day_100`), pathway shares and paired
  differences, for programme 1; convergence still tracks the first GMP lot.
  The four inputs are registered (`site_licensure.*`, uncalibrated, weak
  evidence: [literature priors](literature-priors.md#the-site-licensure-step))
  and recorded in `config.site_licensure`. Off, no draw or event is added and
  every report keeps its bytes.
- A calibration data contract (`simulation/calibration/contract.py`, see
  [calibration contract](calibration-contract.md)) fixes what a pilot partner
  would share to calibrate a registered parameter: an attested, signed summary
  of one defined process at one site over one period (sample size of at least
  five, mean, standard deviation, quantiles; never raw records or extremes),
  mapped to register parameter ids. A register entry may be
  `calibrated_against_pilot` only with a validated calibration record (summary
  sets by digest, method, date, fitted distribution, value before and after, a
  passing held-out backtest); a changed value or a removed record reverts it
  to `uncalibrated`. Sensitivity output stays `low` until every influential
  parameter is calibrated against pilot summaries. A backtest harness
  (`simulation/calibration/backtest.py`) fits a registered family to synthetic
  summaries from a hidden truth and checks held-out summaries without
  refitting; a correctly specified synthetic case passes and a misspecified
  one fails. No real calibration data exists, and every register entry stays
  `uncalibrated`.
- An append-only evidence record (`services/evidence_record/ledger.py`,
  SQLite; see [evidence-record schema and guarantees](evidence-record.md)) holds runs, replicates, evidence, proposals, transitions and refused
  verification attempts, each with a provenance (`operational`, `synthetic` or
  `simulated`; simulated rows require a scenario id). Triggers reject every
  update and delete, and each row is chained to the previous one by SHA-256.
  The hard rule is enforced in code: the live readiness metric reads only
  operational rows and raises if handed any other, and a verification guard on
  the action state machine lets an action reach VERIFIED only when both its
  proposal and its evidence are operational and that evidence carries an
  Ed25519-signed attestation that verifies against the ledger's key registry
  (key registered to the signing site, active when the evidence was observed,
  not revoked, evidence still valid); refused attempts are recorded. A
  signature shows that a registered key signed the statement, not that the
  fact is true, and the only keys here are synthetic.
  Operational rows are disabled unless explicitly enabled, which this
  repository does only in tests, so here no action is ever verified. The
  Monte-Carlo runner can append a run (`--ledger`), and
  `simulation/monte_carlo/replay.py` rebuilds the identical report from the
  evidence record alone.
- A rule-based behaviour policy (`simulation/behaviour/`) models how a
  synthetic partner climbs the four-rung sharing ladder (local tool only,
  low-sensitivity artifacts, attested status and summaries, federated queries
  with raw records kept on site). Its thresholds on sampled willingness to
  federate and trust in host, by negotiation style, cost sensitivity and
  disruption response, live in `simulation/fixtures/behaviour_policy.json` and
  are registered. Policies share one interface, and every response passes a
  separate harness validator that enforces the must-honour rules: raw records
  never leave the node, a rung is climbed only with a concrete return and a
  funded running cost and by one rung at most, an ask needing a bilateral IP
  agreement is declined, responsiveness under disruption follows the archetype,
  and nothing is shared above the rung's ceiling. Each override is returned as
  a logged violation. A negotiation loop lets the host add the concessions a
  partner asks for, within a mandated envelope and a round limit. The
  Monte-Carlo runner negotiates with every node that has drug-substance or
  fill-finish capacity (nodes offline on Day 0 or with degraded connectivity
  negotiate under disruption) and reports the reachable drug-substance
  capacity fraction within an agreement window (and its fill-finish
  counterpart), with validator override counts. By default the
  negotiation outcome does not restrict which sites the network model may use.
  An arm with `negotiation_gates_sites: true` (for example
  `simulation/fixtures/monte_carlo/arm_4_plus_20_gated.json`) does: in each
  replicate, nodes that did not join within the window lose their
  drug-substance and fill-finish capacity for the network model and the static
  critical path, so they are never the bound site or the fill-finish node, and
  the report records the flag and how many nodes each replicate gated out.
  Scenario, draws and durations are those of the ungated arm, so the paired
  comparison isolates the gate. The gate changes only which nodes are
  eligible: platform choice follows the gated site counts, and lot failures
  and re-binding remain unmodelled. With one programme a lost site costs
  little, because the model needs only one; with several competing programmes
  (above) the gate removes capacity they contend for. In the reference fixtures the
  fill-finish-only CMO is pragmatic and joins, so gating fill-finish rarely
  changes the fill-finish node; the gate's effect on doses by day 100 comes
  mostly from a smaller bound site. A gated arm refuses the language-model persona policy, so its
  answers never move a simulated milestone. No language model is involved in
  the rule-based runs; outcomes are synthetic and are not real partner
  decisions.
- A second deterministic state machine
  (`packages/fsm_engine/open_readiness_fsm/operating_state.py`) holds the five
  operating states: routine readiness, enhanced assessment, standby, activated
  response and recovery. Only the seven transitions of the design diagram are
  allowed; there is no jump from routine readiness to an activated response.
  Each transition needs a named human authoriser and a reason, may record the
  agent that proposed it, is timed in simulated days that may not go backwards,
  and is kept in an audit log; a rejected transition has no side effects. A
  per-state parameter table (data cadence, agent tempo, attention threshold,
  standing authorities, dominant service, human role) holds illustrative labels
  that nothing reads yet. `simulation/twin/operating_states.py` derives the
  transitions a scenario's timing implies, under a registered illustrative
  policy (`simulation/fixtures/operating_policy.json`), and applies them
  through the machine; a cold Day 0 escalates through every state on Day 0.
  Transitions can be appended to the evidence record as simulated rows, which
  never move the readiness metric. The authorisers are synthetic ids: these
  transitions are simulations, not human authorisations.
- A language-model persona policy (`simulation/behaviour/llm_policy.py`) sits
  behind the rule-based policy's interface, under decision T1: the one place a
  language model may act, and only as a synthetic partner. The persona holds
  only archetype and sampled parameters; every answer passes the same harness
  validator inside the negotiation loop, so a proposed `share_raw` or unfunded
  climb is overridden and logged; malformed output counts as a decline and is
  reported. Answers are stored by prompt hash in a response store, and a run
  whose prompts are all stored replays identically with no network or
  credentials. Tests and CI use only stored answers, produced by a labelled
  scripted test double; live recording (`run_mc.py --behaviour-store PATH
  --record-with-model`) needs the optional `llm` extra and credentials, and no
  model-recorded store is committed yet. Reports name the policy, model, prompt
  version and store digest. `simulation/behaviour/requalify.py` re-runs the
  scenario battery under two policies with common random numbers and diffs the
  conclusions (design section 7.3 item 6). An import-boundary test keeps
  `services/` and `packages/` from importing the policy or the model SDK.
- A scripted mock Day-0 exercise (`simulation/day0/`) integrates the layer
  above. Control composes a synthetic federation and a warned scenario and
  resolves injects: a connectivity drop, stale attestations and an unverified
  self-report on nodes that are truly offline (including the fill-finish CMO,
  whose slot commitments carry its attested status and evidence age), two
  fill-finish slots on one single-line CMO presented as independent, an
  excipient shock, an approved site going offline mid-response, and an overload
  burst carrying false-readiness traps for the quality and regulatory desks.
  The operating states escalate on the warning. At a Day-0 commit gate the
  system answers days to a first GMP lot, from which sites and what is
  blocking, then proposes reservations and fill-finish commitments with flags
  for stale, unverified or shared-line evidence; a
  scripted player (`simulation/fixtures/day0/players/`) approves or declines
  each one, and approvals move to APPROVED in the action state machine. The
  decisions shape the simulated world (only approved sites can be used;
  double-booking slows fill-finish) before the network model runs the truth; a
  later gate surfaces the triaged burst. Everything goes to the evidence record
  as simulated rows, with the hidden truth held back except for its hash. The
  after-action review rebuilds the record from the evidence record, reveals and
  hash-checks the truth, scores the nine rubric dimensions (any zero fails the
  exercise, whatever the total), attributes each shortfall to a model, software,
  agent, human or data gap, and logs findings as PROPOSED actions with synthetic
  owners. Timeliness and behaviour realism are automated proxies for assessor
  judgement, and the players are scripts, not people; there is no interactive
  player interface yet.
- The exercise measures the human decision load (design failure mode 5,
  "human overload"; see [decision load](decision-load.md)). Each proposal maps
  to the agent-group lead who holds `approver:<group>` in the dashboard role
  book, with the exercise director as fallback, and `simulation/day0/decision_load.py`
  counts per role and per simulated day the decisions required, put to the role
  (a batch counts once), delayed and deferred, the queue at the end of each day,
  the peak, and every breach of a registered, illustrative envelope
  (`decision_load.*` in the register). The burst triage is a choice of three
  policies: a global priority cap (the default, today's behaviour), a per-role
  daily cap that rolls the excess to later days, and a rule that batches
  low-priority items into one decision. The load goes to the outcome row and
  the after-action review. Delay also costs simulated time
  (`simulation/day0/decision_delay.py`): a burst item may name the activity its
  decision unblocks, a late decision holds that activity by its delay (a
  deferred one by a registered, illustrative escalation wait), and the same
  discrete-event truth run is recomputed with those holds, so float absorbs
  off-path delays and critical-path delays reach the first GMP lot and the
  illustrative doses by day 100. Days lost in total, per role and per item go
  to the outcome row and the review. The rubric's overload-handling score reads
  both (0 for an untriaged breach, 1 for a triaged breach, 2 when a critical
  item is missed, delayed or batched or decision delay cost days, 3 otherwise),
  and `simulation/day0/compare_triage.py`
  compares the policies for one seed and the three scripted players. The
  envelope is a governance choice, not a measured human limit, and gate-1
  proposals are never triaged.
- By default one scripted player decides for every role. A team
  (`simulation/day0/team.py`, `simulation/fixtures/day0/teams/`, `--team`; see
  [per-role players](day0-teams.md)) puts a different scripted player at each
  accountable role, and each proposal or batch is decided by the player of the
  role the decision-load routing sends it to. The outcome row records per role
  who decided and what (no hidden truth); after the truth is revealed the
  rubric keeps its nine dimensions and adds per-role decision quality
  (decisions matching the truth, false-readiness approvals, double-booked
  lines), names the role(s) behind each human-decision dimension below 3 in
  the verdict and findings, and `simulation/day0/compare_teams.py` compares
  mixed teams. The single-player path is unchanged byte for byte.
- A simulation-mode MCP server (`simulation/mcp_server/server.py`, see
  [MCP simulation server](mcp-simulation.md)) is the tool layer for the agent
  groups: the public scenario, the synthetic node list, attested status, the
  strict planner's assessment, critical path and single points of failure, an
  evidence-record summary, and `propose_action`, which appends a PROPOSED action
  attributed to one of the nine agent groups. It never returns sampled partner
  parameters or the hidden scenario truth, and no tool can move an action
  beyond PROPOSED.
- A partner connector contract (version 0.2.0, see
  [connector contract](connector-contract.md)) fixes what one partner site's
  adapter exposes: four read-only MCP tools (`describe_connector`,
  `get_attested_status`, `get_capacity_presence` and `request_records`, which
  always refuses), closed Pydantic payloads with provenance labels and UTC
  evidence timestamps (`services/connector_contract/models.py`), structured
  refusal codes, and fields that must never be returned (raw batch records,
  process parameters, personal data). A conformance suite
  (`services/connector_contract/conformance.py`) checks any MCP server command
  against it; a reference connector backed by one synthetic virtual partner
  (`simulation/partner_connector/server.py`) passes, and its attested status
  equals the simulation server's view of the same node. Attested status is
  signed: each synthetic site has a deterministic synthetic Ed25519 key derived
  from the seed (`simulation/twin/signing_keys.py`, never a real key); the
  attested-status adapter's evidence and every connector response carry a
  signature over a canonical payload; and a control-layer key registry with
  rotation and revocation (`services/connector_contract/signatures.py`)
  verifies them. The conformance suite fails a tampered payload, a wrong,
  unknown or revoked key and (with `--verify-at`) an expired attestation. The
  planner's `Evidence` and the simulation server's federation view are
  unchanged and carry no signature. No real connector, partner-held key, key
  distribution, authentication or transport security is implemented; a
  conforming, correctly signed connector is well-formed and attributable to a
  registered key, not proven truthful.
- Nine agent groups (`simulation/agents/`) call that server as MCP clients:
  threat intelligence, vaccine and platform readiness, CMC and quality,
  manufacturing and supply, clinical readiness, regulatory and ethics, financing
  and access, mission planning, and evidence assurance. Each has a manifest
  (`simulation/fixtures/agents/groups.json`: mandate, synthetic accountable owner,
  allowed tools, output schema) that a client wrapper enforces before any call
  reaches the server, and returns a fixed `GroupReport` of findings and the ids of
  the PROPOSED actions it filed. The groups are deterministic, with no language
  model; evidence assurance runs last and audits the others' proposals.
  Clinical readiness has no source in simulation mode and says so. A recorded
  test set for fixed seeds is the re-qualification contract: any change to a
  group, or a future model-backed group, must match it or be re-recorded
  deliberately. The runner works in process or over stdio against a spawned
  server.
- A "how many days?" query surface (`simulation/query/build.py`, published as
  `docs/query.html` and checked against the generator in CI) answers, for each
  synthetic scenario, how many days to a first GMP lot and an EUA dossier (a
  distribution from re-running the network model on that scenario with fresh
  duration draws), from which sites, and what is blocking. It shows the
  scenario as the control layer sees it, the operating-state plan, the nine
  agent groups' findings, and their PROPOSED actions as a decision queue. It
  has no approve control: human approval is not part of the public, synthetic
  build. `--print` gives the same answer in the terminal.
- A local control dashboard (`apps/control-dashboard/server.py`, see
  [dashboard](dashboard.md)) serves the query answer and a decision queue for
  synthetic scenarios. A person approves (PROPOSED to APPROVED through the action
  state machine) or declines each agent proposal with a reason; both are appended
  to the evidence record as simulated exercise decisions that never move the
  readiness metric. It binds to loopback, refuses non-local Host headers, and
  requires a custom header and JSON body on writes. Decisions are made under
  synthetic exercise identities whose roles the server enforces: each agent
  group's lead decides that group's proposals, the exercise director any, an
  auditor may read the full evidence record, an observer only reads. There is
  no authentication (identities are picked, not proven). A critical-path view
  draws the reference activity graph solved under each scenario's public state,
  marking the critical chain and the activities that depend on a single point of
  failure (with a text badge, not colour alone), with a table view. A first-cut
  supply-chain view (`/api/supply-chain/<seed>`) places the synthetic partner
  sites in stages (drug substance, fill-finish, then QC release and the dossier
  as process steps) with each site's Day-0 attested status and evidence age,
  offline, degraded and paper-only flags, the scenario's material shocks on the
  flow, and the usable drug-substance sites against the activity graph's two
  site slots. It reads only the public scenario and attested status (a test
  guards against sampled parameters and the hidden truth). It is a static Day-0
  view: no per-site material routing, quantities, or live network-model state.
- A command-line replay selects synthetic fixtures, runs allocation, and advances
  allocated actions through APPROVED and ACCEPTED. Included scenarios cover
  successful allocation, capacity shortage, and incompatible platforms.
- A separate commitment-change demonstration parses allowlisted synthetic CMO
  documents into validated events, processes them with Redis Streams, reruns the
  deterministic allocator, and persists event results and human-review proposals
  atomically in SQLite. It leaves actions `PROPOSED`; it does not call the FSM to
  authorize or execute them. See [delivery guarantees and limitations](commitment-change-demo.md).
- A strict fixed-window planning path uses explicit equipment identities and
  declared reservation inventory. It checks shared equipment, existing commitments,
  timing, opt-in formulation and fill-finish steps on exclusive lines, stated
  transit legs between facilities, stated drug-substance holds, cold-storage
  temperature/cumulative volume, and validity coverage. Six
  reproducible cases generate a standalone interactive report. Missing inputs
  remain unknown. See [the benchmark contract and boundaries](readiness-benchmark.md).
- A browser form exports a data-only scenario proposal against a pinned synthetic
  case/checkpoint. The contribution CLI validates allowlisted edits and the full
  plan before running the solver. It reports expectation matches or mismatches;
  it does not execute submitted code or authorize actions.

## Design requirements still to implement

The original allocator does not schedule within manufacturing date windows or
check cross-slot facility collisions or routing. It checks cold-chain, formulation,
fill-finish, transit and hold dependencies only when a caller passes the opt-in
`dependencies` argument, reusing the strict planner's checks. The new
strict planner selects fixed reservations with equipment, opt-in formulation,
fill-finish, transit-leg, drug-substance hold and cold-storage checks; flexible
scheduling, lane capacity, geography-based transit times, hold-time stability
modelling, and a general dependency graph remain unimplemented. Integration of that planner into the Redis runtime is future work. The state
machine does not authenticate actors, enforce allocation checks at approval, or
persist its audit log. The evidence record's verification guard checks signed
attestations, but only against synthetic keys derived from public seeds, so
nothing here independently verifies real evidence. Placeholder evidence
strings in fixtures are not cryptographic proofs.

A deterministic [commitment-decay pass](commitment-decay.md) marks capacity slots
whose commitment evidence has lapsed as `EXPIRED`, with an audit record per
transition. By default it reads `evidence_expires_at` only. A caller can also
pass signed attestations; a verified attestation's validity end counts only
when it is earlier, and a failed signature never extends a slot. A signature
does not prove the attested fact. The synthetic replay runs it before
allocation, and the synthetic Redis runtime can run it as an idempotent decay-tick
event from a deterministic scheduler (opt-in). Federated vault connectors, production decay scheduling, general agent execution, production
event processing, operational dashboards, and authorization are future work. Keep these
requirements separate from claims about current behavior when extending the
project.

## Allocation timestamps and reproducible replays

Manufacturing `window_start`, `window_end`, and `evidence_expires_at` are normalized
to UTC during validation. For compatibility with existing fixtures, a timestamp
without an offset is interpreted as UTC; explicit offsets are converted to UTC.
Mixed naive and aware inputs therefore compare on the same timeline. A window
whose normalized end is not later than its start raises a validation error.
This policy covers allocation timestamps; action audit timestamp modernization
is separate work.

`BioreactorAllocationSolver.solve(..., as_of=timestamp)` accepts an explicit
evaluation time using the same UTC policy. Omitting it uses the current UTC clock.
Evidence expiring exactly at that time is expired. A future expiry never overrides
an unavailable status, incompatible platform, or insufficient capacity.

The replay accepts `--fixture PATH` and `--as-of ISO_TIMESTAMP`. Evaluation time
comes from the CLI override, then the fixture's optional `evaluation_time`, then
the current UTC clock. Included fixtures specify a fixed historical evaluation
time so their results remain reproducible as wall-clock time advances. These
results describe the synthetic scenario at that time, not current readiness.

Invalid files, JSON structure, model fields, and timestamps produce a nonzero
exit with a diagnostic. A valid scenario with unallocated candidates exits zero
and reports a conflict; it is an expected simulation outcome.
