# Can the plan actually use the backup slot?

[Explore the interactive report](https://PAG-droid.github.io/open-readiness-tower/).
It runs without installation and displays precomputed, synthetic solver results.
The report is a Phase 2 evaluation artifact; the Phase 3 operational dashboard,
institutional authorization, and independent proof verification remain future work.

## Reproduce

Use Python 3.12+ and the README workspace installation steps, then run:

```bash
python simulation/readiness_benchmark/run_benchmark.py
```

Open `artifacts/readiness-benchmark/index.html` in a browser. It is self-contained,
works offline, and includes a JSON download. `report.json` contains every evaluated
plan, allocation, reason code, source-fixture digest, proposal, and creation event.

The runner fails if a checkpoint's expected allocation count or specified reason
is missing. CI checks that the committed `docs/index.html` exactly matches the
generated output, and exercises browser navigation, downloads, keyboard activation,
and the mobile layout. To regenerate the published page after changing a fixture,
solver, or `simulation/readiness_benchmark/report.html`, copy the generated
`index.html` to `docs/index.html`. Do not hand-edit the generated page.

## Six reference cases

| Case | Allocated programs | Expected observation |
| --- | ---: | --- |
| Expired commitment | 1 of 2 | A commitment expiring at evaluation time is ineligible. |
| Shared equipment | 1 of 2 | Different slot names cannot double-book one reactor. |
| Incompatible platform | 1 of 2 | Nominal volume does not override platform incompatibility. |
| Unavailable cold chain | 1 of 2 | Backup manufacturing is available; storage blocks its use. |
| Missing evidence | 1 of 2 | The other program is UNKNOWN, not silently available. |
| Successful recovery | 2 → 1 → 1 → 2 | Days 0/30/45/50: initial feasibility, expiry, blocked backup, storage recovery. |

All plans fall within the same 100-day reference horizon. The recovery case creates
one `PROPOSED` action at day 30. The same action remains proposed at day 50, even
when modeled feasibility returns. The report records its creation; it does not
simulate authorization or advance the action lifecycle. Re-running the benchmark
reconstructs deterministic artifacts, not a live queue or new institutional action.

## Model decisions

`open_readiness_schemas.planning.Plan` is an explicit input contract for
`services.constraint_solver.readiness.solve_plan`. The original
`BioreactorAllocationSolver` and Redis commitment-change demonstration retain their
documented behavior. They do not automatically gain these stricter checks. An
integration into the event runtime needs its own versioned event contract and tests.

**Opt-in dependency checks in the original allocator.** `BioreactorAllocationSolver.solve`
accepts a keyword-only `dependencies` argument (`AllocatorDependencies`: per-candidate
`DependencyRequirements`, per-slot `SlotDependencies`, the planner `Resource`s,
`Reservation`s and `reservation_inventory_complete`). Without it, every result is
unchanged. With it, every candidate-slot pair that passes the original platform,
capacity, status and evidence filters also runs the planner's own cold-storage,
formulation, fill-finish, transit and hold checks below (the same code, not a copy):

- production is the slot's fixed window, so the chain starts at `window_end`, at the
  slot's `facility_id`; the candidate supplies platform, drug-substance volume and
  storage temperature, and the requirements state everything else, including a
  deadline (`latest_end`);
- a pair with any BLOCKED or UNKNOWN reason gets no allocation variable; there is no
  fallback to the weaker checks;
- a candidate without stated requirements is UNKNOWN
  (`MISSING_DEPENDENCY_REQUIREMENTS`); a slot without stated dependencies offers none,
  so any required step is UNKNOWN; a pair that would use a dependency resource while
  the reservation inventory is not declared complete is UNKNOWN
  (`UNKNOWN_RESERVATIONS`);
- formulation and fill-finish lines are exclusive and cold storage cumulative across
  candidates and reservations, with the planner's interval-boundary constraints;
- each unallocated candidate's conflict message names the reason codes per slot,
  and `AllocationResult.dependency_assessments` lists every assessed pair.

The allocator keeps its own objective (maximum count, no lexicographic tie-break) and
does not check that a slot's window lies inside a horizon or after evaluation time.

- **Equipment identity:** Offers reference a canonical `resource_id`, distinct from
  `facility_id`. Separate bioreactors at one facility may operate simultaneously.
  The planner trusts supplied identity mappings; it cannot discover that two
  different IDs secretly refer to the same physical asset.
- **Fixed reservations:** Each selected manufacturing offer occupies its whole
  interval. Requested duration must fit; the whole offer must lie between the
  requested earliest start and deadline, inside the horizon, and not start before
  evaluation. The planner selects offers; it does not move them or pack multiple
  jobs inside one offer. Intervals are half-open `[start, end)`, so adjacent uses
  do not collide. Timestamps normalize to UTC; naive values are treated as UTC.
- **Existing commitments:** Explicit reservations consume equipment or storage
  capacity. An omitted or false `reservation_inventory_complete` declaration makes
  eligibility unknown. This declaration is a synthetic input assertion, not an
  independently checked completeness proof. Existing overloads are reported and
  admit no additional usage during the overloaded interval.
- **Formulation (opt-in):** A demand with `formulation_required: true` must name a
  `FORMULATION_LINE` resource (`formulation_resource_id`) and interval
  (`formulation_window`) on its offer, and a `formulation_hours` duration. The step
  starts exactly at production end (or at the end of a stated hold), lasts
  at least the stated duration, and ends by the deadline/horizon. The line must
  declare the platforms it processes; an undeclared list is UNKNOWN, never assumed
  compatible, and a missing platform is BLOCKED. Its batch volume must cover the
  drug-substance volume, its evidence must cover the interval, and like a
  bioreactor it serves one programme at a time, so shared lines and existing
  reservations collide. Missing line, interval or duration is UNKNOWN. The six
  published cases do not use this step; it is off by default and their results are
  unchanged. Formulation chemistry, yield, release testing and process
  validation are not modeled.
- **Fill-finish (opt-in):** A demand with `fill_finish_required: true` must name a
  `FILL_FINISH_LINE` resource (`fill_finish_resource_id`) and interval
  (`fill_finish_window`), a `fill_finish_hours` duration and a drug-product volume
  `fill_volume_liters`. The volume is stated, never inferred from drug-substance
  liters, because drug product is often diluted. The step starts exactly when
  formulation ends, or when production ends if formulation is not required, and
  follows the same rules as formulation: duration, deadline, declared platforms
  (undeclared is UNKNOWN), batch volume, evidence, status and exclusive use. When
  formulation timing is unknown, the fill-finish start is not judged against a
  guess. Vial or container format, line clearance, media fills, inspection,
  release testing and yield are not modeled.
- **Transit between facilities:** When two consecutive steps (production,
  formulation, fill-finish, storage) use resources at different `facility_id`s, the
  offer must state a transit leg into the later step (`transit_legs`, one per
  destination `to_step`). A missing leg is UNKNOWN; transit time is never
  inferred from geography or distance. A leg leaves exactly when the previous step
  ends, lasts at least its stated `min_hours`, arrives by the deadline/horizon, and
  the next step starts exactly on arrival. The product's `storage_temp_c` must lie
  inside the leg's temperature envelope (either side unknown is UNKNOWN), and the
  leg's evidence must cover the shipment. A leg supplied within one facility is
  checked the same way. Lanes have no capacity, so shipments never compete.
  Excursions, customs, routing and carrier performance are not modeled.
- **Drug-substance hold (opt-in):** An offer may state at most one hold before
  each of formulation, fill-finish and storage (`holds`, each with `before_step`,
  a window, a `COLD_STORAGE` `resource_id` and evidence). The chain then reads
  previous step -> hold -> transit leg (if any) -> next step. The hold starts
  exactly when the previous step ends, lasts no longer than the demand's stated
  stability limit `hold_max_hours`, and ends by the deadline/horizon
  (`HOLD_TIMING_MISMATCH`, `HOLD_TOO_LONG`); the leg or next step must start at its
  end, using the existing timing codes. It sits at the facility where the previous
  step ran when both are known (`HOLD_FACILITY_MISMATCH`), in cold storage whose
  envelope includes `hold_temp_c` (`HOLD_TEMPERATURE_MISMATCH`; an unknown envelope
  is UNKNOWN) and whose capacity covers `hold_volume_liters` (`HOLD_CAPACITY`); a
  non-cold-storage resource is `WRONG_RESOURCE_KIND`. Resource status, availability
  and evidence are checked as for storage, and the held volume shares the room's
  cumulative liter capacity with storage and reservations. A hold supplied while
  the demand's limit, temperature or volume, or the hold resource, is unresolved
  is UNKNOWN (`MISSING_HOLD`); none is ever inferred. Without a hold, timing is
  unchanged. A hold stated before a step the demand does not require is not
  checked, like a transit leg into such a step. Stability kinetics, freeze-thaw,
  and hold-time validation are not modeled.
- **Cold storage:** Required storage starts immediately when the last upstream
  step ends (production, formulation or fill-finish), at the end of a stated hold,
  or on arrival of a transit leg into storage, and ends by the deadline/horizon. Its resource must cover the interval, temperature, and
  declared product volume. Concurrent uses and existing reservations share its
  cumulative liter capacity. Product storage volume is supplied explicitly; it is
  not inferred from bioreactor liters or target doses. Geography,
  temperature excursions, and validated process compatibility are not modeled. Temperature containment is a simplified fixture assumption.
- **Evidence metadata:** Offer and resource metadata must contain a digest,
  observation time, and validity end. Observations cannot be in the future. Validity
  must be fresh at evaluation and cover the full reserved interval. Missing
  metadata is UNKNOWN; expiry or insufficient coverage is BLOCKED. A digest does
  not prove authenticity, completeness, or operational validity.
- **Allocation policy:** Maximize allocated program count. Ties prefer candidate
  and slot IDs lexicographically, solely for reproducibility. This is not a medical,
  equity, funding, or institutional-priority policy. Humans retain those decisions.
  Non-optimal/time-limited solves raise an error and emit no readiness result.

An option with both a known blocker and missing information is shown as BLOCKED,
with both reason classifications retained. A program is UNKNOWN when at least one
otherwise unresolved option is UNKNOWN; a program with no offers is also UNKNOWN.
An unselected feasible alternative may be omitted by the maximum-count allocation
or tie-break. Conflict explanations describe the selected plan; they are not a
minimal infeasibility proof or a claim that no other equally sized plan exists.

The report is neither a complete medical-countermeasure response model nor a
production decision system. The original FSM still only checks a nonempty evidence
string before VERIFIED; independent verification and actor authentication are not
implemented. This benchmark does not invoke that transition.

## Domain reference and review

To create a counterexample, use the report's authoring form and follow the
[scenario contribution guide](contribution-challenge.md). The proposal is a small
data-only edit, pinned to a source fixture and checkpoint. Full validation and
allocation run in Python, not in the browser.

Rapid-response manufacturing depends on coordinated activities across CMC and
related functions, which is why the cases ask about missing dependencies rather
than capacity alone. These synthetic cases are design choices made for this
repository. They are not validated by, or an implementation of, any
organization's framework.

The [reviewer guide](reviewer-guide.md) includes three targeted review briefs.
Use the report's counterexample link to open a prefilled issue for a particular
case and checkpoint. Please include an expected observation and synthetic inputs;
do not submit confidential contracts, real commitments, or personal information.
