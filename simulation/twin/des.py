"""Discrete-event network model: true versus attested state over simulated time.

    python simulation/twin/des.py --seed 7

The model advances the *true* state of synthetic nodes (online or offline) with
scheduled shocks and recoveries, and keeps a separate *attested* state that
changes only when a node emits a status update. Paper-only or non-machine-readable
nodes never attest. Before Day 0 every attesting node's last attestation reads
available, so an outage stays invisible to the control layer until that node's
next update. Each such contradiction is logged as a gap incident (false
readiness).

Critical-path activities from an ``ActivityGraph`` run over the clock:

- Durations are sampled from the activity's distribution when present, else the
  expected value. Site-bound activities are scaled by the site's sampled
  tech-transfer speed; activities needing a shocked material are scaled by the
  scenario's lead-time multiplier.
- The site is chosen once, from what the control layer can see (attested status,
  then sampled platform fit, then id). Work progresses only while the site is
  truly online: a shock pauses in-flight work, a recovery resumes it with the
  remaining duration, and work waiting on a down site stays pending.
- Activities needing a resource in the twin config's ``fill_finish_resources``
  (the reference graphs' ``gmp_lot_released`` step) need a fill-finish node: one
  with ``fill_finish_capacity_per_day`` and the selected platform installed. It
  is chosen once, when that step is first ready, from attested status, then id
  (no sampled fit); the step waits while that node is truly offline, and a
  blocker names it. Its duration is not scaled by tech-transfer speed.
- Lots (when the twin config sets ``drug_substance_run_days`` and
  ``doses_per_illustrative_batch``): the first GMP lot is one drug-substance run
  of the bound site, ``drug_substance_capacity_per_run`` illustrative batches.
  Each later lot follows the previous one by the bottleneck interval,
  ``max(drug_substance_run_days, batches / fill_finish_capacity_per_day)``, and
  progresses only while both the site and the fill-finish node are truly online.
  Doses are batches times the illustrative conversion. This is a cadence model:
  no pipelining, per-lot QC, yield or failures. It draws no random numbers, so
  no existing draw shifts.
- Several programmes (``simulate_programmes``, opt-in; one programme is
  exactly ``simulate_response``): each runs the graph on its own platform
  (``programme_platforms``) and binds its own site and fill-finish node, in a
  fixed priority order on a shared clock. A site is held by one programme's
  set-up campaign, from binding until its last site-bound step finishes, and
  runs one programme's follow-on lot at a time; a fill-finish node is held by
  one programme's fill-finish step. Binding skips nodes held by another
  programme and prefers idle sites to sites running another programme's lot,
  then attested status, fit and id as above; with nothing free the programme
  waits and reports a contention blocker. Set-up work goes before follow-on
  lots on a freed site; lots on a shared site alternate, fewest lots first.
  By default follow-on lots share fill-finish nodes (filling a lot is a
  fraction of the interval). With ``lot_fill_finish_contention=True`` (opt-in,
  off by default), each follow-on lot also holds its bound fill-finish node
  exclusively for its lot interval (one lot at a time per node, symmetric to
  ``lot_at_site``; no pre-emption of an in-flight lot by a set-up fill step,
  and waiting follow-on lots are ordered by the active ``allocation_policy``).
  Programme 1 draws durations from the original streams, later ones
  from ``programme:<n>:duration:<activity>``.
- Who binds a contested node first is an explicit *allocation policy*
  (``allocation_policy``; see ``ALLOCATION_POLICIES``), applied whenever
  several programmes request a site or fill-finish node at the same moment,
  including programmes already waiting when a held node frees:
  ``fixed_priority`` (the default and the original rule: programme number),
  ``first_ready`` (earliest request first, then programme number),
  ``mission_priority`` (highest registered illustrative weight in
  ``simulation/fixtures/allocation_policy.json``, then earliest request, then
  programme number), ``fewest_options`` (fewest free eligible nodes, then
  fewest eligible nodes, then earliest request, then programme number) and
  ``most_delayed`` (most set-up contention days already lost, then earliest
  request, then programme number). A programme ready earlier still binds
  earlier when nobody else is asking. The policy changes binding order only:
  no pre-emption, no reservation, and follow-on lot alternation is the same
  under every policy.
- The response clock starts at Day 0 (arrival), but work waits for the
  pathogen's sequence. Root activities named in the twin config's
  ``sequence_gated_activities`` are released by a ``sequence_available`` event
  on the scenario's ``pathogen.sequence_available_day`` and cannot start
  before it; everything downstream shifts with them. Day 0 reproduces the
  ungated run exactly.
- Same-day ordering: activity finish, recovery, shock, arrival, sequence
  available, status update, observation. An activity finishing on a shock's
  day completes first, and new work starts only after all of a day's events,
  so nothing starts on a site that goes down that day, and a gated activity
  released that day starts that same day.
- Activity holds (``activity_holds``, opt-in; empty by default and in every
  Monte-Carlo run): an activity named there cannot start before its hold day,
  even when its predecessors are done. A ``hold_release`` event on that day
  re-runs the start check. The mock Day-0 exercise uses this to push back work
  whose unblocking decision triage delayed (``simulation/day0/decision_delay.py``).
  Without holds no event is added and the run is unchanged.
- Authorisation step (``authorisation``, opt-in; None by default and in every
  default Monte-Carlo run): when a programme's EUA dossier is ready, the bound
  site's authority reviews it and the milestone ``days_to_authorisation`` is
  reached at dossier plus the site's sampled ``review_time_days``; for a
  reliance archetype only after a programme-level reference authorisation
  (``reference_authorisation`` event). See ``simulation/twin/authorisation.py``.
  If authorisation is still pending at the horizon, the blockers name the
  stage still running (dossier not ready, independent, reference or reliance
  review, with the review's expected day). Off, no event is added and the
  run is unchanged.
- Site-licensure step (``site_licensure``, opt-in; None by default and in
  every default Monte-Carlo run): when a programme's ``start_activity``
  (``process_setup``) finishes, the bound site's authority starts approving the
  site, and ``days_to_site_licensure`` is reached a sampled approval time later
  (``site_licensure`` event; own named stream). ``days_to_first_supply_lot`` is
  the later of the first GMP lot and that approval. It gates supply only: no
  activity, lot or other milestone waits for it. See
  ``simulation/twin/site_licensure.py``. Off, no event or draw is added.
- Fill-finish reservation (``fill_finish_reservation``, opt-in; None by
  default and in every default Monte-Carlo run): the default treats all
  fill-finish capacity as pre-reserved. With a ``FillFinishReservation``, a
  fill-finish node not in its ``reserved_nodes`` becomes usable only after an
  acquisition lead time (registered prior ``simulation/fixtures/
  fill_finish_reservation.json``, triangular 30/60/150 days; see
  docs/literature-priors.md section 4), drawn once per node from
  ``fill_finish_lead_time:<node>`` and counted from when the node is first
  bound (``clock="binding"``) or from Day 0 (``clock="arrival"``). A reserved
  node is usable at once unless ``activation_lag`` is set: then it waits an
  activation lag (same fixture, triangular 7/30/60 days) drawn once per node
  from ``fill_finish_activation_lag:<node>``, on the same clock, before its
  first fill. With ``reserved_failure_probability`` above 0, a reserved node
  instead fails to activate with that probability (one draw per node from
  ``fill_finish_reserved_failure:<node>``; registered default 0, uncalibrated,
  a scenario lever, not an estimated rate) and then behaves like an
  unreserved node: it waits the acquisition lead time on the same clock, and
  no activation lag is drawn for it. With
  ``reserved_common_cause_probability`` Q above 0, failures can also share a
  cause by illustrative region only: a reserved node fails if its region's
  common-cause draw fails (probability Q, one draw per region from
  ``fill_finish_reserved_common_cause:<region>``) or its own per-node draw
  fails (P); a primary and a backup in the same region share the common
  cause, backups in another region do not. Q is likewise an uncalibrated
  what-if (registered default 0); at Q = 0 nothing extra is drawn. With
  ``reserved_backups`` above 0, up to
  that many other reserved nodes are tried first, in binding order, each with
  its own failure draw (and activation lag when that lever is on); only when
  every backup also fails, or none is available, does the bound node wait the
  lead time. With several programmes and ``reserved_backups`` above 0
  (multi-programme contention, #165), each programme also holds up to that
  many reserved spare nodes from Day 0, chosen in programme order as ranks
  2 to N+1 of its eligible reserved order (attested status, then id,
  skipping nodes already held as another programme's spare), leaving rank 1
  free for its primary, as in the single-programme backup order: a held
  spare is removed from the pool other programmes can bind, and is released
  at the holder's first fill (or when
  the spare itself activates as the backup and takes that fill); a holder
  that never fills keeps its spares held to the horizon. That is the same
  span the option-D count charges (day 0 to first fill), so the capacity
  cost to other programmes is modelled in their days, while any monetary
  cost is not. A programme whose fill step is ready but which cannot bind
  because every eligible node is held (by a fill step or as a spare) and at
  least one eligible node is another programme's held spare accrues
  ``spare_contention_wait_days``. At one programme or ``reserved_backups``
  0 nothing is held and the run is unchanged. The fill step waits for either wait;
  follow-on lots come after
  the first fill, so they are never delayed by it. Binding then prefers
  reserved nodes after attested status. When a wait delays the first fill,
  ``apply_fill_finish_acquisition`` adds a pseudo-activity for the static
  critical path (``fill_finish_acquisition`` for an unreserved node,
  ``fill_finish_activation`` for a reserved one): in series after the fill's
  predecessors on the binding clock, or in parallel from Day 0 on the arrival
  clock, so a wait that finishes first is absorbed by slack and is not on the
  chain. Without a reservation no draw, event, ordering or critical-path
  activity is added.
- The run stops at the first event after ``until_day``.

Weekly observations call the existing planner on the attested states over a
rolling 100-day window, so runs may extend past day 100 while every plan keeps
the 100-day reference window. Everything here is simulated, rests on synthetic
nodes, and authorizes nothing. Not yet modelled: lot failures, human decision
points beyond the opt-in activity holds, re-binding to another site or fill-finish node, pre-emption or
reservation between programmes, and per-line capacity within a site.
"""

from __future__ import annotations

import argparse
import heapq
import itertools
import json
from pathlib import Path
import sys
from typing import Dict, List, Literal, Mapping, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import BaseModel, ConfigDict, Field, model_validator  # noqa: E402

from open_readiness_schemas.models import ProductionPlatform  # noqa: E402
from open_readiness_schemas.outbreak import MaterialCategory, OfflineWindow, OutbreakScenario  # noqa: E402
from open_readiness_schemas.partners import PartnerParameterDraw, VirtualPartner  # noqa: E402
from open_readiness_schemas.simulation import BaseDist, RandomStreams  # noqa: E402
from services.constraint_solver.critical_path import (  # noqa: E402
    Activity,
    ActivityGraph,
    Requirement,
    ResourceState,
    solve,
)
from simulation.twin.attestation import AttestationConfig, AttestedState, assess, attests  # noqa: E402

DEFAULT_TWIN_CONFIG = ROOT / "simulation/fixtures/twin_config.json"
DEFAULT_ALLOCATION_CONFIG = ROOT / "simulation/fixtures/allocation_policy.json"
DEFAULT_FF_RESERVATION_CONFIG = ROOT / "simulation/fixtures/fill_finish_reservation.json"
GRAPHS_DIR = ROOT / "simulation/fixtures/activity_graphs"

PRIORITY = {"activity_finish": 0, "recovery": 1, "shock": 2, "arrival": 3, "sequence_available": 4, "status_update": 5,
            "observation": 6, "hold_release": 7, "reference_authorisation": 8, "authorisation": 9,
            "fill_finish_ready": 10, "site_licensure": 11}
STATUS_RANK = {"AVAILABLE": 0, "UNKNOWN": 1, "UNAVAILABLE": 2}
MAX_PROGRAMMES = 5

# Rules deciding which programme binds a contested drug-substance site or
# fill-finish node first. A governance choice, not a modelling fact; see
# docs/allocation-policies.md.
AllocationPolicy = Literal["fixed_priority", "first_ready", "mission_priority", "fewest_options", "most_delayed"]
ALLOCATION_POLICIES: Tuple[str, ...] = ("fixed_priority", "first_ready", "mission_priority", "fewest_options",
                                        "most_delayed")
DEFAULT_ALLOCATION_POLICY = "fixed_priority"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AllocationConfig(_Strict):
    """Illustrative inputs of the allocation policies. Only ``mission_priority`` reads them.

    ``mission_priority_weights`` gives each programme number (``"1"`` to
    ``"5"``) an illustrative priority weight. Only the order of the weights
    matters (higher binds first); they are not shares of capacity.
    """

    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    assumptions_note: str = Field(min_length=1)
    mission_priority_weights: Dict[str, float]

    @model_validator(mode="after")
    def _weights(self) -> "AllocationConfig":
        expected = {str(i) for i in range(1, MAX_PROGRAMMES + 1)}
        if set(self.mission_priority_weights) != expected:
            raise ValueError(f"mission_priority_weights needs one weight per programme {sorted(expected)}")
        for key, value in self.mission_priority_weights.items():
            if not (0 < value <= 100) or value != value:
                raise ValueError(f"mission priority weight of programme {key} must be in (0, 100]")
        return self

    def weight(self, programme: int) -> float:
        """Weight of a 1-based programme number."""
        return self.mission_priority_weights[str(programme)]


def load_allocation_config(path: Path = DEFAULT_ALLOCATION_CONFIG) -> AllocationConfig:
    return AllocationConfig.model_validate_json(Path(path).read_text(encoding="utf-8"))


# -- fill-finish capacity reservation (opt-in) ---------------------------------------
FillFinishLeadTimeClock = Literal["binding", "arrival"]
FILL_FINISH_LEAD_TIME_CLOCKS: Tuple[str, ...] = ("binding", "arrival")


class FillFinishReservationConfig(_Strict):
    """Registered priors of the opt-in fill-finish waits (docs/literature-priors.md section 4).

    ``acquisition_lead_time_days`` is how long fill-finish capacity that was not
    reserved in advance takes to become usable for a first fill. Read only when a
    run opts in (an arm's ``fill_finish_reserved_share``).
    ``activation_lag_days`` is how long reserved fill-finish capacity takes to
    switch on before its first fill. Read only when a run opts in (an arm's
    ``fill_finish_activation_lag``). ``reserved_failure_probability`` is the
    registered default (0: off) of the scenario lever that a reserved node
    fails to activate; a run sets its own value with an arm's
    ``fill_finish_reserved_failure``. No published failure rate was found, so
    any non-zero value is an uncalibrated what-if, not an estimate.
    ``reserved_backups`` is the registered default (0: off) of how many other
    reserved nodes a run may try when the bound one fails to activate; a run
    sets its own value with an arm's ``fill_finish_reserved_backups``. It is a
    mitigation lever for the failure what-if, not a measured quantity.
    ``reserved_common_cause_probability`` is the registered default (0: off)
    of the correlated-failure what-if Q: a reserved node fails if its
    illustrative region's common-cause draw fails (probability Q, one draw
    per region) or its own per-node draw fails (P); a run sets its own value
    with an arm's ``fill_finish_reserved_common_cause``. No published rate
    was found, so any non-zero Q is an uncalibrated what-if, not an estimate.
    """

    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    assumptions_note: str = Field(min_length=1)
    acquisition_lead_time_days: BaseDist
    activation_lag_days: BaseDist
    reserved_failure_probability: float = Field(default=0.0, ge=0, le=1, allow_inf_nan=False)
    reserved_backups: int = Field(default=0, ge=0)
    reserved_common_cause_probability: float = Field(default=0.0, ge=0, le=1, allow_inf_nan=False)


def load_fill_finish_reservation_config(path: Path = DEFAULT_FF_RESERVATION_CONFIG) -> FillFinishReservationConfig:
    return FillFinishReservationConfig.model_validate_json(Path(path).read_text(encoding="utf-8"))


class FillFinishReservation(_Strict):
    """One run's reservation state: which fill-finish nodes are pre-reserved, and the waits of each kind.

    A node in ``reserved_nodes`` is usable at once unless ``activation_lag`` is
    set: then, once bound, it waits an activation lag drawn from
    ``activation_lag`` on the stream ``fill_finish_activation_lag:<node>``.
    With ``reserved_failure_probability`` above 0 a reserved node first draws
    once from ``fill_finish_reserved_failure:<node>``; below the probability
    it fails to activate and waits the acquisition lead time exactly like an
    unreserved node (no activation lag), unless ``reserved_backups`` is above
    0: then up to that many other reserved nodes are tried first, in binding
    order, each with its own failure draw and, when set, activation lag, and
    the programme rebinds to the first that activates. With
    ``reserved_common_cause_probability`` Q above 0 a reserved node fails if
    its illustrative region's common-cause draw fails (probability Q, one
    draw per region from ``fill_finish_reserved_common_cause:<region>``) or
    its own per-node draw fails (P), so a primary and a backup in the same
    region share the common cause and backups in another region do not; Q is
    an uncalibrated what-if, and at Q = 0 nothing extra is drawn. Any
    other fill-finish node, once bound, is usable only after a lead time drawn
    from ``lead_time`` on the stream ``fill_finish_lead_time:<node>``. The clock
    starts when the node is first bound (``binding``: the programme starts the
    wait when its fill step is ready) or at Day 0 (``arrival``: the wait of
    every node that needs one started at the response's start).
    """

    reserved_nodes: List[str] = Field(default_factory=list)
    lead_time: BaseDist
    clock: FillFinishLeadTimeClock = "binding"
    activation_lag: Optional[BaseDist] = None
    reserved_failure_probability: float = Field(default=0.0, ge=0, le=1, allow_inf_nan=False)
    reserved_backups: int = Field(default=0, ge=0)
    reserved_common_cause_probability: float = Field(default=0.0, ge=0, le=1, allow_inf_nan=False)


def reserved_fill_finish_nodes(nodes: Sequence[VirtualPartner], share: float, streams: RandomStreams) -> List[str]:
    """Fill-finish nodes pre-reserved under an expected ``share``, independently per node.

    Each node with fill-finish capacity draws one uniform number from its own
    stream ``fill_finish_reserved:<node>`` and is reserved when it is below
    ``share``. Share 0 reserves none, share 1 all; a node reserved at one share is
    reserved at every higher share, and a node keeps its draw across arms.
    """
    if not 0.0 <= share <= 1.0:
        raise ValueError("the reserved share must be in [0, 1]")
    return sorted(n.id for n in nodes if n.capacity.fill_finish_capacity_per_day
                  and streams.stream(f"fill_finish_reserved:{n.id}").random() < share)


FILL_FINISH_ACQUISITION = "fill_finish_acquisition"
FILL_FINISH_ACTIVATION = "fill_finish_activation"


def fill_finish_lead_stream(node_id: str) -> str:
    """Named stream of one fill-finish node's acquisition lead time. One draw per node."""
    return f"fill_finish_lead_time:{node_id}"


def fill_finish_activation_stream(node_id: str) -> str:
    """Named stream of one reserved fill-finish node's activation lag. One draw per node."""
    return f"fill_finish_activation_lag:{node_id}"


def fill_finish_reserved_failure_stream(node_id: str) -> str:
    """Named stream of one reserved fill-finish node's activation-failure draw. One draw per node."""
    return f"fill_finish_reserved_failure:{node_id}"


def fill_finish_reserved_common_cause_stream(region: str) -> str:
    """Named stream of one illustrative region's common-cause draw. One draw per region."""
    return f"fill_finish_reserved_common_cause:{region}"


def reserved_region_common_cause_fails(region: str, probability: float, streams: RandomStreams) -> bool:
    """Whether ``region``'s common cause fails under Q ``probability`` (its own named stream).

    Probability 0 draws nothing and never fails, so an opted-in run at Q = 0
    is unchanged; probability 1 always fails. The draw nests across Q: a
    region that fails at one Q fails at every higher one, and keeps its draw
    across arms. Groups are by illustrative region only.
    """
    if not 0.0 <= probability <= 1.0:
        raise ValueError("the reserved common-cause probability must be in [0, 1]")
    # The region's one draw, read from a fresh stream so every node in the
    # region sees the same value however often it is asked (the shared
    # stream would advance and give each node a different draw).
    draw = RandomStreams(streams.base_seed, streams.replicate).stream(
        fill_finish_reserved_common_cause_stream(region)).random()
    return probability > 0.0 and draw < probability


def reserved_fill_finish_node_fails(node_id: str, probability: float, streams: RandomStreams,
                                    region: Optional[str] = None,
                                    common_cause_probability: float = 0.0) -> bool:
    """Whether reserved ``node_id`` fails to activate (its own named stream).

    A reserved node fails if its illustrative region's common-cause draw
    fails (probability Q, ``common_cause_probability``, one draw per region
    from ``fill_finish_reserved_common_cause:<region>``) or its own per-node
    draw fails (probability P, ``probability``, from
    ``fill_finish_reserved_failure:<node>``). A primary and a backup in the
    same region share the common cause; backups in another region do not.
    Both probabilities are uncalibrated what-ifs, not estimates. Probability
    0 draws nothing and never fails, so an opted-in run at P = 0 and Q = 0 is
    unchanged; probability 1 always fails. Each draw nests: a node (or
    region) that fails at one probability fails at every higher one, and
    keeps its draw across arms.
    """
    if not 0.0 <= probability <= 1.0:
        raise ValueError("the reserved failure probability must be in [0, 1]")
    if common_cause_probability and region is None:
        raise ValueError("a common-cause probability needs the node's illustrative region")
    common = region is not None and reserved_region_common_cause_fails(
        region, common_cause_probability, streams)
    own = probability > 0.0 and streams.stream(fill_finish_reserved_failure_stream(node_id)).random() < probability
    return common or own


def fill_finish_activity_ids(graph: ActivityGraph, resources: Sequence[str]) -> List[str]:
    """Activities that need a fill-finish resource (the reference graphs' ``gmp_lot_released``)."""
    needed = set(resources)
    return [a.activity_id for a in graph.activities
            if any(r in needed for req in a.requires for r in req.any_of)]


def apply_fill_finish_acquisition(graph: ActivityGraph, state: ResourceState, lead_days: float,
                                  clock: FillFinishLeadTimeClock, fill_ids: Sequence[str],
                                  activity_id: str = FILL_FINISH_ACQUISITION) -> ActivityGraph:
    """Graph plus a pseudo-activity for a fill-finish wait, when that wait delays the fill.

    The wait is time until fill-finish capacity can be used, so it is its own
    activity (``fill_finish_acquisition`` for an unreserved node's lead time,
    ``fill_finish_activation`` for a reserved node's activation lag). The
    critical-path solver then names it only when it is what the first fill
    waits on.

    - ``binding``: the activity starts when the fill step's predecessors finish
      (acquisition begins once a lot is waiting). A positive lead time extends
      the fill and sits on its critical chain.
    - ``arrival``: the activity starts at Day 0, in parallel with the rest of
      the graph. The fill starts at the later of its other predecessors and the
      lead time, so a lead time that finishes first is absorbed by slack.

    The pseudo-activity requires a resource of the same name, so a bottleneck
    list of resources on the chain names the wait, and a single-point-of-failure
    sweep can too: removing the resource makes the fill infeasible, which the
    sweep counts only while the base milestone is still inside its window.

    Returns ``graph`` itself when the lead time is absent, non-positive, the
    fill cannot start, or slack absorbs the wait. No activity is added then, and
    a later solve is unchanged.
    """
    if not (lead_days > 0) or not fill_ids:
        return graph
    solved = solve(graph, state)
    by_id = graph.by_id()
    delayed = []
    for fid in fill_ids:
        record = solved.activities[fid]
        if not record.feasible:
            continue
        ready = max((solved.activities[d].finish_day for d in by_id[fid].depends_on), default=0.0)
        acquired = ready + lead_days if clock == "binding" else lead_days
        if acquired > ready:
            delayed.append(fid)
    if not delayed:
        return graph
    return _graph_with_fill_finish_acquisition(graph, lead_days, clock, delayed, activity_id)


def _graph_with_fill_finish_acquisition(graph: ActivityGraph, lead_days: float, clock: FillFinishLeadTimeClock,
                                        fill_ids: Sequence[str],
                                        activity_id: str = FILL_FINISH_ACQUISITION) -> ActivityGraph:
    by_id = graph.by_id()
    # One pseudo-activity. The reference graphs have a single fill step; with
    # several, a binding-clock wait starts at the latest of their predecessors.
    preds = (sorted({d for fid in fill_ids for d in by_id[fid].depends_on}) if clock == "binding" else [])
    pseudo = Activity(
        activity_id=activity_id,
        duration_days=lead_days,
        depends_on=preds,
        requires=[Requirement(any_of=[activity_id])],
    )
    wanted = set(fill_ids)
    activities = []
    for activity in graph.activities:
        if activity.activity_id in wanted:
            activity = activity.model_copy(update={"depends_on": [*activity.depends_on, activity_id]})
        activities.append(activity)
    activities.append(pseudo)
    return graph.model_copy(update={"activities": activities})


class TwinConfig(_Strict):
    """Illustrative network-model assumptions."""

    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    assumptions_note: str = Field(min_length=1)
    graph: str = Field(pattern=r"^[a-z0-9_]+$")
    site_resources: List[str] = Field(min_length=1)
    material_resources: Dict[str, MaterialCategory] = Field(default_factory=dict)
    sequence_gated_activities: List[str] = Field(default_factory=list)
    # Activities requiring one of these resources need a fill-finish node (a node
    # with ``fill_finish_capacity_per_day``) that is truly online. Empty: unbound.
    fill_finish_resources: List[str] = Field(default_factory=list)
    # Lot cadence after the first GMP lot (illustrative). Both None: lots not modelled.
    drug_substance_run_days: Optional[float] = Field(default=None, gt=0, le=180, allow_inf_nan=False)
    doses_per_illustrative_batch: Optional[float] = Field(default=None, gt=0, le=1e6, allow_inf_nan=False)
    until_day: int = Field(default=180, ge=1, le=365)
    attestation_interval_days: int = Field(default=7, ge=1, le=90)
    observation_interval_days: int = Field(default=7, ge=1, le=90)

    @model_validator(mode="after")
    def _lots(self) -> "TwinConfig":
        if (self.drug_substance_run_days is None) != (self.doses_per_illustrative_batch is None):
            raise ValueError("drug_substance_run_days and doses_per_illustrative_batch go together")
        if self.doses_per_illustrative_batch is not None and not self.fill_finish_resources:
            raise ValueError("modelling lots needs fill_finish_resources, so each lot has a fill-finish node")
        if set(self.fill_finish_resources) & set(self.site_resources):
            raise ValueError("a resource cannot be both a drug-substance site and a fill-finish resource")
        return self

    @property
    def lots_modelled(self) -> bool:
        return self.doses_per_illustrative_batch is not None


def load_twin_config(path: Path = DEFAULT_TWIN_CONFIG) -> TwinConfig:
    return TwinConfig.model_validate_json(Path(path).read_text(encoding="utf-8"))


def load_graph(name: str) -> ActivityGraph:
    return ActivityGraph.model_validate_json((GRAPHS_DIR / f"{name}.json").read_text(encoding="utf-8"))


class TimelineEvent(_Strict):
    day: float
    type: str
    subject: str
    detail: str = ""


class ActivityRecord(_Strict):
    activity_id: str
    node: Optional[str] = None
    start_day: Optional[float] = None
    finish_day: Optional[float] = None
    sampled_duration_days: Optional[float] = None
    paused_days: float = 0.0


class GapIncident(_Strict):
    """Attested AVAILABLE while the node was truly offline."""

    node: str
    start_day: float
    end_day: Optional[float] = None


class Observation(_Strict):
    day: int
    true_offline: List[str]
    attested: Dict[str, str]
    open_gaps: List[str]
    allocations: Dict[str, str] = Field(default_factory=dict)
    unresolved: List[str] = Field(default_factory=list)


class LotRecord(_Strict):
    """One released lot: illustrative batches and illustrative doses, never a real quantity."""

    index: int = Field(ge=1)
    release_day: float
    illustrative_batches: float
    illustrative_doses: float


class Timeline(_Strict):
    scenario_id: str
    seed: int
    replicate: int
    provenance: Literal["simulated"] = "simulated"
    rests_on_synthetic_nodes: Literal[True] = True
    until_day: int
    selected_platform: ProductionPlatform
    site_node: Optional[str]
    fill_finish_node: Optional[str] = None
    lots_modelled: bool = False
    lot_interval_days: Optional[float] = None
    lots: List[LotRecord] = Field(default_factory=list)
    milestones: Dict[str, Optional[float]]
    activities: Dict[str, ActivityRecord]
    blockers: List[str]
    gap_incidents: List[GapIncident]
    observations: List[Observation]
    events: List[TimelineEvent]

    def doses_by_day(self, day: float) -> Optional[float]:
        """Illustrative doses in lots released on or before ``day``; None when lots are not modelled."""
        if not self.lots_modelled:
            return None
        return float(sum(lot.illustrative_doses for lot in self.lots if lot.release_day <= day + 1e-9))


class ProgrammeTimeline(_Strict):
    """One programme's run when several programmes compete for the same synthetic nodes."""

    programme: int = Field(ge=1)  # 1-based; under fixed_priority programme 1 binds first
    selected_platform: ProductionPlatform
    site_node: Optional[str]
    fill_finish_node: Optional[str] = None
    lot_interval_days: Optional[float] = None
    lots: List[LotRecord] = Field(default_factory=list)
    milestones: Dict[str, Optional[float]]
    activities: Dict[str, ActivityRecord]
    blockers: List[str]
    # Days on which this programme had set-up work (a site-bound or fill-finish
    # step) ready that could not start only because another programme held the
    # node it needed; open waits count to the horizon.
    contention_wait_days: float = 0.0
    # Days on which its next follow-on lot was ready but its site was in use by another programme.
    lot_contention_wait_days: float = 0.0
    # Multi-programme spare contention (#165), only when several programmes run
    # with reserved backups: spares this programme held from Day 0, their
    # unused node-days (day 0 to its first fill or the horizon, a spare that
    # took the fill excluded), and days it waited to bind because an eligible
    # node was another programme's held spare. Excluded from the dump so a
    # run at one programme or N = 0 keeps its exact bytes; run_mc reads them
    # and writes them only on contention arms.
    spare_reservations_held: int = Field(default=0, exclude=True)
    spare_reserved_node_days_unused: float = Field(default=0.0, exclude=True)
    spare_contention_wait_days: float = Field(default=0.0, exclude=True)


class NetworkTimeline(_Strict):
    """Several programmes over one network: per-programme runs, shared gaps, observations and events."""

    scenario_id: str
    seed: int
    replicate: int
    provenance: Literal["simulated"] = "simulated"
    rests_on_synthetic_nodes: Literal[True] = True
    until_day: int
    lots_modelled: bool = False
    programmes: List[ProgrammeTimeline] = Field(min_length=1)
    gap_incidents: List[GapIncident]
    observations: List[Observation]
    events: List[TimelineEvent]

    def doses_by_day(self, day: float, programme: Optional[int] = None) -> Optional[float]:
        """Illustrative doses released on or before ``day``, for one programme (1-based) or all of them."""
        if not self.lots_modelled:
            return None
        chosen = self.programmes if programme is None else [self.programmes[programme - 1]]
        return float(sum(lot.illustrative_doses for p in chosen for lot in p.lots if lot.release_day <= day + 1e-9))


def choose_platform(scenario: OutbreakScenario, nodes: Sequence[VirtualPartner]) -> ProductionPlatform:
    """Forced platform, else a placeholder policy: the candidate with most eligible sites.

    The policy uses no hidden truth. Agent-group platform proposals replace it later.
    """
    decision = scenario.platform
    if decision.selection_mode == "forced":
        return decision.forced_platform
    def eligible_count(p):
        return sum(1 for n in nodes if p in n.capacity.platforms_installed and n.capacity.drug_substance_capacity_per_run)
    return sorted(decision.candidate_platforms, key=lambda p: (-eligible_count(p), p.value))[0]


def programme_platforms(scenario: OutbreakScenario, nodes: Sequence[VirtualPartner], count: int,
                        platforms: Optional[Sequence[ProductionPlatform]] = None) -> List[ProductionPlatform]:
    """Platform of each of ``count`` programmes, in priority order.

    ``platforms`` (one per programme) wins when given. Otherwise a forced
    decision puts every programme on the forced platform, and an open decision
    gives programme 1 the platform ``choose_platform`` picks and the others the
    next candidates in the same ranking (most eligible sites, then name),
    cycling when there are more programmes than candidates.
    """
    if count < 1:
        raise ValueError("at least one programme is required")
    if platforms is not None:
        if len(platforms) != count:
            raise ValueError(f"{count} programme(s) need {count} platform(s), got {len(platforms)}")
        return [ProductionPlatform(p) for p in platforms]
    decision = scenario.platform
    if decision.selection_mode == "forced":
        return [decision.forced_platform] * count
    def eligible_count(p):
        return sum(1 for n in nodes if p in n.capacity.platforms_installed and n.capacity.drug_substance_capacity_per_run)
    ranked = sorted(decision.candidate_platforms, key=lambda p: (-eligible_count(p), p.value))
    # ranked[0] is what choose_platform returns, so programme 1 matches a single-programme run.
    return [ranked[i % len(ranked)] for i in range(count)]


class _Programme:
    """Per-programme state: its platform, bindings, activity progress, lots and contention waits."""

    def __init__(self, index: int, platform: ProductionPlatform, multi: bool, order: Sequence[str]):
        self.index = index
        self.platform = platform
        self.prefix = f"P{index + 1}:" if multi else ""
        self.records: Dict[str, dict] = {a: {"activity_id": a} for a in order}
        self.finished: Dict[str, float] = {}
        self.site_node: Optional[str] = None
        self.site_choice_failed = False
        self.ff_node: Optional[str] = None
        self.ff_choice_failed = False
        self.lots: List[dict] = []
        self.lot_interval: Optional[float] = None
        # Contention bookkeeping (never touched with a single programme).
        self.setup_wait = 0.0
        self.setup_since: Optional[float] = None
        self.lot_wait = 0.0
        self.lot_since: Optional[float] = None
        # Held spare fill-finish nodes (#165; empty unless several programmes
        # run with reserved backups), whether one took the first fill, the
        # first-fill day, and spare-contention wait bookkeeping.
        self.spare_nodes: List[str] = []
        self.spare_used = False
        self.first_fill_day: Optional[float] = None
        self.spare_wait = 0.0
        self.spare_since: Optional[float] = None
        # Day its pending site or fill-finish request became ready (allocation policies only).
        self.request_since: Optional[float] = None
        # Day its next follow-on lot became ready (lot_fill_finish_contention only).
        self.lot_request_since: Optional[float] = None
        # Authorisation day (opt-in authorisation step only).
        self.authorised: Optional[float] = None
        # Pending authorisation stage and its expected day (opt-in step only):
        # ("independent" | "reference" | "reliance", expected day), or
        # ("no_bound_site", None) when no authority can review the dossier.
        self.authorisation_stage: Optional[Tuple[str, Optional[float]]] = None
        # Site-approval day (opt-in site-licensure step only).
        self.licensed: Optional[float] = None


class _Run:
    def __init__(self, scenario, nodes, draws, graph, twin, att, streams, extra_shocks, observe_planner,
                 programmes=1, platforms=None, allocation_policy=DEFAULT_ALLOCATION_POLICY, allocation=None,
                 activity_holds=None, lot_fill_finish_contention=False,
                 authorisation=None, fill_finish_reservation=None, site_licensure=None):
        # Opt-in fill-finish reservation; None keeps every code path and output as before.
        self.ff_reservation: Optional[FillFinishReservation] = fill_finish_reservation
        self.ff_reserved = set(fill_finish_reservation.reserved_nodes) if fill_finish_reservation else set()
        self.ff_ready: Dict[str, float] = {}  # node -> day its fill-finish capacity becomes usable (opt-in wait)
        self.ff_failed: set = set()  # reserved nodes that failed to activate (opt-in failure lever only)
        # Opt-in authorisation step (simulation/twin/authorisation.py); None adds no event.
        self.authorisation = authorisation
        self.dossier_activity = None
        if authorisation is not None:
            from simulation.twin.authorisation import FROM_MILESTONE
            self.dossier_activity = graph.milestones.get(FROM_MILESTONE)
            if self.dossier_activity is None:
                raise ValueError(f"the authorisation step needs milestone {FROM_MILESTONE} in graph {graph.graph_id}")
        # Opt-in site-licensure step (simulation/twin/site_licensure.py); None adds no event or draw.
        self.site_licensure = site_licensure
        if site_licensure is not None and site_licensure.start_activity not in graph.by_id():
            raise ValueError(f"the site-licensure step starts at {site_licensure.start_activity}, "
                             f"which is not in graph {graph.graph_id}")
        if allocation_policy not in ALLOCATION_POLICIES:
            raise ValueError(f"unknown allocation policy {allocation_policy!r}; choose from {list(ALLOCATION_POLICIES)}")
        if allocation_policy == "mission_priority" and allocation is None:
            raise ValueError("the mission_priority policy needs an AllocationConfig with mission_priority_weights")
        self.allocation_policy = allocation_policy
        self.allocation = allocation
        self.lot_fill_finish_contention = bool(lot_fill_finish_contention)
        self.scenario, self.graph, self.twin, self.att = scenario, graph, twin, att
        self.nodes = {n.id: n for n in nodes}
        self.draws = draws
        self.streams = streams
        self.observe_planner = observe_planner
        self.queue: List[Tuple[float, int, int, str, dict]] = []
        self.seq = itertools.count()
        self.offline_count = {n: 0 for n in self.nodes}
        self.activities = graph.by_id()
        self.order = graph.topological_order()
        self.running: Dict[Tuple[int, str], dict] = {}
        self.events: List[TimelineEvent] = []
        self.gaps: List[dict] = []
        self.open_gap: Dict[str, dict] = {}
        self.observations: List[Observation] = []
        for aid in twin.sequence_gated_activities:
            if aid not in self.activities:
                raise ValueError(f"sequence-gated activity {aid} is not in graph {graph.graph_id}")
            if self.activities[aid].depends_on:
                raise ValueError(f"sequence-gated activity {aid} must have no predecessors")
        self.gated = set(twin.sequence_gated_activities)
        self.sequence_released = False
        # Activity -> earliest start day (decision holds); empty means no hold and no extra event.
        self.holds: Dict[str, float] = {}
        for aid, day in sorted((activity_holds or {}).items()):
            if aid not in self.activities:
                raise ValueError(f"held activity {aid} is not in graph {graph.graph_id}")
            self.holds[aid] = float(day)
        multi = programmes > 1
        self.programmes = [_Programme(i, p, multi, self.order)
                           for i, p in enumerate(programme_platforms(scenario, nodes, programmes, platforms))]
        # Contention: a drug-substance site or fill-finish node is held by one
        # programme's set-up campaign at a time, and a site runs one programme's
        # follow-on lot at a time. Node id -> programme index.
        self.site_holder: Dict[str, int] = {}
        self.ff_holder: Dict[str, int] = {}
        # Held spare fill-finish nodes (#165): node id -> programme index.
        # Empty unless several programmes run with reserved backups.
        self.spare_holder: Dict[str, int] = {}
        self.lot_at_site: Dict[str, int] = {}
        self.lot_at_ff: Dict[str, int] = {}
        for activity in graph.activities:
            if self.site_bound(activity) and self.ff_bound(activity):
                raise ValueError(f"activity {activity.activity_id} cannot need both a site and a fill-finish node")
        self.site_activities = [a for a in self.order if self.site_bound(self.activities[a])]
        self.ff_activities = [a for a in self.order if self.ff_bound(self.activities[a])]
        self.first_lot_activity = graph.milestones.get("days_to_first_gmp_lot")
        self.attested: Dict[str, AttestedState] = {}
        for node_id, node in sorted(self.nodes.items()):
            if attests(node, scenario):
                status = "UNKNOWN" if node_id in scenario.network_state.degraded_connectivity else "AVAILABLE"
                latency = round(draws[node_id].attestation_latency_days)
                self.attested[node_id] = AttestedState(status=status, observed_day=-1.0 - latency)
                first = 1 + min(twin.attestation_interval_days - 1, latency)
                self.push(first, "status_update", node=node_id)
            else:
                self.attested[node_id] = AttestedState(status="UNKNOWN", observed_day=None)
        self._hold_spares()
        for window in list(scenario.network_state.offline_schedule) + list(extra_shocks):
            if window.node not in self.nodes:
                raise ValueError(f"shock references unknown node {window.node}")
            self.push(window.from_day, "shock", node=window.node)
            if window.to_day is not None:
                self.push(window.to_day, "recovery", node=window.node)
        self.push(0, "arrival")
        self.push(scenario.pathogen.sequence_available_day, "sequence_available")
        for day in range(0, twin.until_day + 1, twin.observation_interval_days):
            self.push(day, "observation")
        for aid, day in sorted(self.holds.items()):
            self.push(day, "hold_release", activity=aid)

    # -- queue ---------------------------------------------------------------
    def push(self, day, kind, **payload):
        heapq.heappush(self.queue, (float(day), PRIORITY[kind], next(self.seq), kind, payload))

    def log(self, day, kind, subject, detail=""):
        self.events.append(TimelineEvent(day=day, type=kind, subject=subject, detail=detail))

    # -- state helpers -------------------------------------------------------
    def offline(self, node_id) -> bool:
        return self.offline_count[node_id] > 0

    def site_bound(self, activity: Activity) -> bool:
        sites = set(self.twin.site_resources)
        return any(r in sites for req in activity.requires for r in req.any_of)

    def eligible_sites(self, p: _Programme) -> List[str]:
        return [n for n, node in sorted(self.nodes.items())
                if p.platform in node.capacity.platforms_installed and node.capacity.drug_substance_capacity_per_run]

    def held_by_other(self, holders: Mapping[str, int], node_id: str, p: _Programme) -> bool:
        return holders.get(node_id, p.index) != p.index

    @property
    def spare_contention(self) -> bool:
        """Multi-programme spare contention (#165): several programmes, reserved backups on."""
        return (len(self.programmes) > 1 and self.ff_reservation is not None
                and self.ff_reservation.reserved_backups > 0)

    def _hold_spares(self) -> None:
        """Hold each programme's spare reservations from Day 0 (#165).

        In programme order, the spares are ranks 2 to N+1 of the
        programme's eligible reserved order (attested status, then id,
        skipping nodes already held as another programme's spare), as in
        #161: rank 1 is left free for its primary, so a programme's
        primary is its best node. Rank 1 is not held at day 0, so another
        programme can still bind it first under the allocation policy,
        exactly as today. A held spare is out of the pool other programmes
        can bind (and out of the holder's own primary choice: it is the
        backup, not the primary) until the holder's first fill. No draws:
        the choice is the binding order the control layer already sees.
        """
        if not self.spare_contention:
            return
        for p in self.programmes:
            candidates = [n for n in self.eligible_fill_finish(p)
                          if n in self.ff_reserved and n not in self.spare_holder]
            candidates.sort(key=lambda n: (STATUS_RANK[self.attested[n].status], n))
            p.spare_nodes = candidates[1:self.ff_reservation.reserved_backups + 1]
            for n in p.spare_nodes:
                self.spare_holder[n] = p.index
            if p.spare_nodes:
                self.log(0, "fill_finish_spares_held", ",".join(p.spare_nodes),
                         f"{p.prefix}spare reservations held from day 0")

    def _release_spares(self, p: _Programme, day) -> bool:
        """Release p's remaining held spares at its first fill (#165). True when any freed."""
        freed = [n for n in p.spare_nodes if self.spare_holder.get(n) == p.index]
        for n in freed:
            del self.spare_holder[n]
        if freed:
            self.log(day, "fill_finish_spares_released", ",".join(freed),
                     f"{p.prefix}spare reservations released at first fill")
        return bool(freed)

    def bind_site(self, p: _Programme, day) -> Optional[str]:
        """Choose the drug-substance site once, from what the control layer can see.

        Among eligible sites not held by another programme's set-up campaign: idle
        before running another programme's follow-on lot, then attested status,
        sampled platform fit and id. With none free the programme waits (None).
        """
        if p.site_node or p.site_choice_failed:
            return p.site_node
        candidates = self.eligible_sites(p)
        if not candidates:
            p.site_choice_failed = True
            self.log(day, "site_binding", "-", f"{p.prefix}no eligible site for {p.platform.value}")
            return None
        free = [n for n in candidates if not self.held_by_other(self.site_holder, n, p)]
        if not free:
            return None  # contention: every eligible site is held by another programme
        def key(n):
            fit = self.draws[n].platform_fit.get(p.platform, 0.0)
            return (int(self.held_by_other(self.lot_at_site, n, p)), STATUS_RANK[self.attested[n].status], -fit, n)
        p.site_node = sorted(free, key=key)[0]
        self.site_holder[p.site_node] = p.index
        self.log(day, "site_binding", p.site_node,
                 f"{p.prefix}chosen on attested status {self.attested[p.site_node].status}")
        return p.site_node

    def ff_bound(self, activity: Activity) -> bool:
        resources = set(self.twin.fill_finish_resources)
        return any(r in resources for req in activity.requires for r in req.any_of)

    def eligible_fill_finish(self, p: _Programme) -> List[str]:
        return [n for n, node in sorted(self.nodes.items())
                if p.platform in node.capacity.platforms_installed and node.capacity.fill_finish_capacity_per_day]

    def bind_fill_finish(self, p: _Programme, day) -> Optional[str]:
        """Choose the fill-finish node once, from what the control layer can see: attested status, then id.

        Nodes held by another programme's fill-finish step are skipped; with none
        free the programme waits (None).
        """
        if p.ff_node or p.ff_choice_failed:
            return p.ff_node
        candidates = self.eligible_fill_finish(p)
        if not candidates:
            p.ff_choice_failed = True
            self.log(day, "fill_finish_binding", "-", f"{p.prefix}no eligible fill-finish node for {p.platform.value}")
            return None
        free = [n for n in candidates if not self.held_by_other(self.ff_holder, n, p)
                and n not in self.spare_holder]
        if not free and self.spare_contention:
            # No primary left in the pool: the holder binds its own first
            # held spare as the primary rather than never filling; its
            # remaining spares stay held as backups.
            free = [n for n in p.spare_nodes if n in candidates
                    and not self.held_by_other(self.ff_holder, n, p)]
        if not free:
            return None  # contention: every eligible fill-finish node is held by another programme
        # Opt-in reservation: after attested status, prefer pre-reserved nodes (a contractual fact the
        # control layer knows). Off (empty set, constant 0), or with every node reserved, the order is unchanged.
        def unreserved(n):
            return int(self.ff_reservation is not None and n not in self.ff_reserved)
        if self.lot_fill_finish_contention:
            ordered = sorted(free, key=lambda n: (
                STATUS_RANK[self.attested[n].status], unreserved(n), int(self.held_by_other(self.lot_at_ff, n, p)), n
            ))
        else:
            ordered = sorted(free, key=lambda n: (STATUS_RANK[self.attested[n].status], unreserved(n), n))
        p.ff_node = ordered[0]
        if self.spare_holder.get(p.ff_node) == p.index:
            del self.spare_holder[p.ff_node]  # own spare bound as primary: it takes the fill
            p.spare_used = True
        self.ff_holder[p.ff_node] = p.index
        self.log(day, "fill_finish_binding", p.ff_node,
                 f"{p.prefix}chosen on attested status {self.attested[p.ff_node].status}")
        if self.ff_reservation is not None:
            # Under spare contention the backups tried are the holder's own
            # held spares, in the order they were held; otherwise binding order.
            backup_order = list(p.spare_nodes) if self.spare_contention else ordered
            bound = self.acquire_fill_finish(p, p.ff_node, day, backup_order)
            if bound != p.ff_node:  # a reserved backup activated in the bound node's place
                self.ff_holder.pop(p.ff_node, None)
                p.ff_node = bound
                self.ff_holder[p.ff_node] = p.index
        return p.ff_node

    def acquire_fill_finish(self, p: _Programme, node_id: str, day,
                            ordered: Sequence[str] = ()) -> str:
        """Opt-in: start a fill-finish node's wait before its first fill (once per node).

        An unreserved node waits an acquisition lead time. A reserved node waits
        an activation lag when that prior is set; otherwise it is usable at once.
        A reserved node that fails to activate (opt-in failure lever) waits the
        acquisition lead time like an unreserved node, with no activation lag,
        unless reserved backups are on: then up to that many other reserved
        nodes from ``ordered`` (binding order) are tried first, each with its
        own failure draw and, when set, activation lag, and the first that
        activates is returned as the node to bind. With no backup left, the
        bound node waits the lead time as before. Returns the bound node.
        """
        if node_id in self.ff_ready or node_id in self.ff_failed:
            return node_id
        if node_id in self.ff_reserved and reserved_fill_finish_node_fails(
                node_id, self.ff_reservation.reserved_failure_probability, self.streams,
                region=self.nodes[node_id].region,
                common_cause_probability=self.ff_reservation.reserved_common_cause_probability):
            self.ff_failed.add(node_id)
            backup = self.try_reserved_backups(p, node_id, day, ordered)
            if backup is not None:
                return backup
        if node_id in self.ff_reserved and node_id not in self.ff_failed:
            self.activate_reserved(p, node_id, day)
            return node_id
        lead = self.ff_reservation.lead_time.sample(self.streams.stream(fill_finish_lead_stream(node_id)))
        start = float(day) if self.ff_reservation.clock == "binding" else 0.0
        ready = start + lead
        self.ff_ready[node_id] = ready
        why = "reserved but failed to activate" if node_id in self.ff_failed else "not pre-reserved"
        self.log(day, "fill_finish_acquisition", node_id,
                 f"{p.prefix}{why}: {lead:.2f} d lead time from day {start:g}, usable from day {ready:.2f}")
        if ready > day:
            self.push(ready, "fill_finish_ready", node=node_id)
        return node_id

    def activate_reserved(self, p: _Programme, node_id: str, day) -> None:
        """Opt-in: a reserved node that activates waits its activation lag, when that prior is set."""
        if self.ff_reservation.activation_lag is None or node_id in self.ff_ready:
            return
        wait = self.ff_reservation.activation_lag.sample(
            self.streams.stream(fill_finish_activation_stream(node_id)))
        start = float(day) if self.ff_reservation.clock == "binding" else 0.0
        ready = start + wait
        self.ff_ready[node_id] = ready
        self.log(day, "fill_finish_activation", node_id,
                 f"{p.prefix}reserved: {wait:.2f} d activation lag from day {start:g}, "
                 f"usable from day {ready:.2f}")
        if ready > day:
            self.push(ready, "fill_finish_ready", node=node_id)

    def try_reserved_backups(self, p: _Programme, failed_node: str, day,
                             ordered: Sequence[str]) -> Optional[str]:
        """Opt-in mitigation: try other reserved nodes when the bound one fails to activate.

        Up to ``reserved_backups`` reserved nodes from ``ordered`` (binding
        order, skipping the failed node, nodes held by another programme and
        nodes already known to have failed) are tried in turn. Each draws its
        own failure outcome from ``fill_finish_reserved_failure:<node>``, plus
        its illustrative region's common-cause draw when Q is above 0 (so a
        same-region backup shares the primary's common cause and an
        other-region backup does not); a node
        already activated for an earlier programme needs no draw. The first
        that activates is logged as the backup and returned, with its
        activation lag started when that lever is on. None when backups are
        off, unavailable, or every one tried also fails.
        """
        backups = self.ff_reservation.reserved_backups
        if not backups:
            return None
        tried = 0
        for candidate in ordered:
            if tried >= backups:
                break
            if (candidate == failed_node or candidate not in self.ff_reserved
                    or candidate in self.ff_failed
                    or self.held_by_other(self.ff_holder, candidate, p)):
                continue
            tried += 1
            if candidate not in self.ff_ready and reserved_fill_finish_node_fails(
                    candidate, self.ff_reservation.reserved_failure_probability, self.streams,
                    region=self.nodes[candidate].region,
                    common_cause_probability=self.ff_reservation.reserved_common_cause_probability):
                self.ff_failed.add(candidate)
                self.log(day, "fill_finish_backup_failed", candidate,
                         f"{p.prefix}reserved backup for {failed_node} also failed to activate")
                continue
            self.log(day, "fill_finish_backup", candidate,
                     f"{p.prefix}reserved backup activated in place of {failed_node}, "
                     f"which failed to activate")
            if self.spare_holder.get(candidate) == p.index:
                del self.spare_holder[candidate]  # the spare takes the fill; it is no longer held spare
                p.spare_used = True
            self.activate_reserved(p, candidate, day)
            return candidate
        return None

    def duration(self, p: _Programme, activity: Activity, node_id: Optional[str]) -> float:
        """Sampled duration; ``node_id`` is the drug-substance site whose tech-transfer speed scales it.

        Programme 1 draws from the original ``duration:<activity>`` streams;
        later programmes draw from their own ``programme:<n>:duration:<activity>``
        streams, so adding programmes shifts no existing draw.
        """
        name = f"duration:{activity.activity_id}"
        rng = self.streams.stream(name if p.index == 0 else f"programme:{p.index + 1}:{name}")
        base = activity.duration.sample(rng) if activity.duration is not None else activity.duration_days
        factor = 1.0
        if node_id is not None:
            factor *= self.draws[node_id].tech_transfer_speed
        shocks = {s.material: s.lead_time_multiplier for s in self.scenario.material_shocks}
        categories = {self.twin.material_resources[r] for req in activity.requires for r in req.any_of
                      if r in self.twin.material_resources}
        for category in sorted(categories):
            factor *= shocks.get(category, 1.0)
        return base * factor

    # -- allocation policy -----------------------------------------------------
    def pending_request(self, p: _Programme) -> Optional[str]:
        """``"site"`` or ``"fill_finish"`` when p has a ready step needing a node it has not bound yet."""
        for aid in self.order:
            if aid in p.finished or (p.index, aid) in self.running:
                continue
            activity = self.activities[aid]
            if any(d not in p.finished for d in activity.depends_on):
                continue
            if aid in self.gated and not self.sequence_released:
                continue
            if self.site_bound(activity) and p.site_node is None and not p.site_choice_failed:
                return "site"
            if self.ff_bound(activity) and p.ff_node is None and not p.ff_choice_failed:
                return "fill_finish"
        return None

    def free_options(self, p: _Programme, kind: str) -> Tuple[int, int]:
        """(free, eligible) nodes of ``kind`` for p; free means not held by another programme's set-up work."""
        if kind == "site":
            eligible, holders = self.eligible_sites(p), self.site_holder
        else:
            eligible, holders = self.eligible_fill_finish(p), self.ff_holder
        free = sum(1 for n in eligible if not self.held_by_other(holders, n, p)
                   and not (kind == "fill_finish" and n in self.spare_holder))
        return free, len(eligible)

    def binding_order(self, day) -> List[_Programme]:
        """Order in which programmes may bind nodes this round, under the allocation policy.

        ``fixed_priority`` keeps programme order (the original rule). The others
        rank programmes with a pending request; programmes without one keep
        programme order behind them (they bind nothing this round).
        """
        if len(self.programmes) == 1 or self.allocation_policy == "fixed_priority":
            return self.programmes
        inf = float("inf")
        keys = {}
        for p in self.programmes:
            kind = self.pending_request(p)
            if kind is None:
                p.request_since = None
                keys[p.index] = (1, inf, inf, inf, inf, p.index)
                continue
            if p.request_since is None:
                p.request_since = day
            since = p.request_since
            if self.allocation_policy == "first_ready":
                keys[p.index] = (0, since, 0, 0, 0, p.index)
            elif self.allocation_policy == "mission_priority":
                keys[p.index] = (0, -self.allocation.weight(p.index + 1), since, 0, 0, p.index)
            elif self.allocation_policy == "fewest_options":
                free, eligible = self.free_options(p, kind)
                keys[p.index] = (0, free, eligible, since, 0, p.index)
            else:  # most_delayed: contention days already lost, closed waits plus the open one
                delay = p.setup_wait + (day - p.setup_since if p.setup_since is not None else 0.0)
                keys[p.index] = (0, -delay, since, 0, 0, p.index)
        return sorted(self.programmes, key=lambda q: keys[q.index])

    def pending_lot(self, p: _Programme) -> bool:
        """True when p has released its first GMP lot and is ready to start its next follow-on lot."""
        return (
            self.twin.lots_modelled
            and bool(p.lots)
            and p.site_node is not None
            and p.ff_node is not None
            and not any(k[0] == p.index and k[1].startswith("lot:") for k in self.running)
        )

    def lot_order(self, day) -> List[_Programme]:
        """Order in which programmes try to start follow-on lots under the active allocation policy.

        Used only when ``lot_fill_finish_contention`` is enabled; otherwise the
        original fewest-lots-first alternation applies.
        """
        if len(self.programmes) == 1:
            return self.programmes
        inf = float("inf")
        keys = {}
        for p in self.programmes:
            if not self.pending_lot(p):
                p.lot_request_since = None
                keys[p.index] = (1, inf, inf, inf, inf, p.index)
                continue
            if p.lot_request_since is None:
                p.lot_request_since = day
            since = p.lot_request_since
            if self.allocation_policy == "fixed_priority":
                keys[p.index] = (0, p.index, 0, 0, 0, p.index)
            elif self.allocation_policy == "first_ready":
                keys[p.index] = (0, since, 0, 0, 0, p.index)
            elif self.allocation_policy == "mission_priority":
                keys[p.index] = (0, -self.allocation.weight(p.index + 1), since, 0, 0, p.index)
            elif self.allocation_policy == "fewest_options":
                eligible = self.eligible_fill_finish(p)
                free = sum(
                    1 for n in eligible
                    if not self.held_by_other(self.ff_holder, n, p)
                    and not self.held_by_other(self.lot_at_ff, n, p)
                )
                keys[p.index] = (0, free, len(eligible), since, 0, p.index)
            else:  # most_delayed: total contention days lost so far (set-up + lot, closed + open)
                delay = (
                    p.setup_wait + (day - p.setup_since if p.setup_since is not None else 0.0)
                    + p.lot_wait + (day - p.lot_since if p.lot_since is not None else 0.0)
                )
                keys[p.index] = (0, -delay, since, 0, 0, p.index)
        return sorted(self.programmes, key=lambda q: keys[q.index])

    # -- activity engine -----------------------------------------------------
    def try_start(self, day):
        # A spare released at a holder's first fill (#165) can be bound the
        # same day by a programme that was tried earlier in the round, so
        # repeat while a release freed a node. Without spare contention no
        # release happens and this is exactly one pass, as before.
        while self._try_start_once(day):
            pass

    def _try_start_once(self, day) -> bool:
        setup_blocked, lot_blocked, spare_blocked = set(), set(), set()
        released = False
        for p in self.binding_order(day):
            for aid in self.order:
                if aid in p.finished or (p.index, aid) in self.running:
                    continue
                activity = self.activities[aid]
                if any(d not in p.finished for d in activity.depends_on):
                    continue
                if aid in self.gated and not self.sequence_released:
                    continue  # pending: the pathogen's sequence is not yet available
                if self.holds.get(aid, day) > day:
                    continue  # pending: held until the decision that unblocks it is made
                node_id, scale_node = None, None
                if self.site_bound(activity):
                    node_id = scale_node = self.bind_site(p, day)
                    if node_id is None:
                        if not p.site_choice_failed:
                            setup_blocked.add(p.index)  # every eligible site held by another programme
                        continue
                    if self.held_by_other(self.lot_at_site, node_id, p):
                        setup_blocked.add(p.index)  # the site finishes another programme's lot first
                        continue
                    if self.offline(node_id):
                        continue  # pending: site truly down
                elif self.ff_bound(activity):
                    node_id = self.bind_fill_finish(p, day)
                    if node_id is None:
                        if not p.ff_choice_failed:
                            setup_blocked.add(p.index)
                            if self.spare_contention and any(
                                    self.held_by_other(self.spare_holder, n, p)
                                    for n in self.eligible_fill_finish(p)):
                                spare_blocked.add(p.index)
                        continue
                    if self.lot_fill_finish_contention and self.held_by_other(self.lot_at_ff, node_id, p):
                        setup_blocked.add(p.index)  # fill-finish node finishes another programme's lot first
                        continue
                    if self.ff_ready.get(node_id, day) > day:
                        continue  # pending: fill-finish capacity still in its opt-in wait
                    if self.offline(node_id):
                        continue  # pending: the fill-finish node is truly down
                duration = self.duration(p, activity, scale_node)
                p.records[aid].update(node=node_id, start_day=day, sampled_duration_days=duration, paused_days=0.0)
                self.running[(p.index, aid)] = {"programme": p.index, "nodes": (node_id,) if node_id else (),
                                                "node": node_id, "remaining": duration, "resumed_at": day,
                                                "version": 0, "paused_since": None}
                self.log(day, "activity_start", p.prefix + aid,
                         f"{duration:.2f} d" + (f" at {node_id}" if node_id else ""))
                self.push(day + duration, "activity_finish", programme=p.index, activity=aid, version=0)
                if self.spare_contention and self.ff_bound(activity) and p.first_fill_day is None:
                    p.first_fill_day = float(day)
                    released = self._release_spares(p, day) or released
        # Follow-on lots: opt-in fill-finish contention uses the active allocation policy;
        # otherwise a programme with fewer lots goes first.
        lot_candidates = (
            self.lot_order(day)
            if self.lot_fill_finish_contention
            else sorted(self.programmes, key=lambda q: (len(q.lots), q.index))
        )
        for p in lot_candidates:
            self.try_start_lot(p, day, lot_blocked)
        if len(self.programmes) > 1:
            for p in self.programmes:
                p.setup_wait, p.setup_since = self._wait(p.setup_wait, p.setup_since, p.index in setup_blocked, day)
                p.lot_wait, p.lot_since = self._wait(p.lot_wait, p.lot_since, p.index in lot_blocked, day)
                if self.spare_contention:
                    p.spare_wait, p.spare_since = self._wait(
                        p.spare_wait, p.spare_since, p.index in spare_blocked, day)
        return released

    @staticmethod
    def _wait(total: float, since: Optional[float], blocked: bool, day: float) -> Tuple[float, Optional[float]]:
        if blocked:
            return total, day if since is None else since
        if since is not None:
            return total + day - since, None
        return total, None

    # -- lots after the first GMP lot ------------------------------------------
    def lot_size(self, p: _Programme) -> float:
        return self.nodes[p.site_node].capacity.drug_substance_capacity_per_run.value

    def record_lot(self, p: _Programme, day):
        batches = self.lot_size(p)
        p.lots.append({"index": len(p.lots) + 1, "release_day": day, "illustrative_batches": batches,
                       "illustrative_doses": batches * self.twin.doses_per_illustrative_batch})
        self.log(day, "lot_released", f"{p.prefix}lot:{len(p.lots)}", f"{batches:g} illustrative batch(es)")

    def try_start_lot(self, p: _Programme, day, blocked: set):
        """Next lot at the cadence of the bottleneck: the drug-substance run, or filling its batches.

        Starts once the first GMP lot is released, needs both the bound site and the
        fill-finish node truly online, and pauses while either is down. With
        several programmes the site must not be held by another programme's
        set-up campaign or running another programme's lot.
        """
        if not self.twin.lots_modelled or not p.lots:
            return
        if any(k[0] == p.index and k[1].startswith("lot:") for k in self.running):
            return
        if p.site_node is None or p.ff_node is None:
            return
        if (self.held_by_other(self.site_holder, p.site_node, p)
                or self.held_by_other(self.lot_at_site, p.site_node, p)):
            blocked.add(p.index)
            return
        if self.lot_fill_finish_contention and (
            self.held_by_other(self.ff_holder, p.ff_node, p)
            or self.held_by_other(self.lot_at_ff, p.ff_node, p)
        ):
            blocked.add(p.index)
            return
        nodes = (p.site_node, p.ff_node) if p.ff_node != p.site_node else (p.site_node,)
        if any(self.offline(n) for n in nodes):
            return
        if p.lot_interval is None:
            ff = self.nodes[p.ff_node].capacity.fill_finish_capacity_per_day.value
            p.lot_interval = max(self.twin.drug_substance_run_days, self.lot_size(p) / ff)
        key = f"lot:{len(p.lots) + 1}"
        self.running[(p.index, key)] = {"programme": p.index, "nodes": nodes, "node": None,
                                        "remaining": p.lot_interval, "resumed_at": day, "version": 0,
                                        "paused_since": None}
        self.lot_at_site[p.site_node] = p.index
        if self.lot_fill_finish_contention:
            self.lot_at_ff[p.ff_node] = p.index
            p.lot_request_since = None
        self.push(day + p.lot_interval, "activity_finish", programme=p.index, activity=key, version=0)

    def finish(self, day, index, aid, version):
        run = self.running.get((index, aid))
        if run is None or run["version"] != version or run["paused_since"] is not None:
            return False
        del self.running[(index, aid)]
        p = self.programmes[index]
        if aid.startswith("lot:"):
            self.lot_at_site.pop(p.site_node, None)
            if self.lot_fill_finish_contention:
                self.lot_at_ff.pop(p.ff_node, None)
            self.record_lot(p, day)
            return True
        p.finished[aid] = day
        p.records[aid]["finish_day"] = day
        self.log(day, "activity_finish", p.prefix + aid)
        # The set-up campaign releases its site (fill-finish node) once its last such step is done.
        if aid in self.site_activities and all(a in p.finished for a in self.site_activities):
            self.site_holder.pop(p.site_node, None)
        if aid in self.ff_activities and all(a in p.finished for a in self.ff_activities):
            self.ff_holder.pop(p.ff_node, None)
        if aid == self.first_lot_activity and self.twin.lots_modelled and p.site_node and p.ff_node:
            self.record_lot(p, day)
        if aid == self.dossier_activity:
            self.start_authorisation(p, day)
        if self.site_licensure is not None and aid == self.site_licensure.start_activity:
            self.start_site_licensure(p, day)
        return True

    # -- opt-in site-licensure step ---------------------------------------------
    def start_site_licensure(self, p: _Programme, day):
        """The start activity is done: the bound site's authority starts approving the site."""
        from simulation.twin.site_licensure import licensure_stream
        if p.site_node is None:
            self.log(day, "site_licensure_review", p.prefix + "-", "no bound site: nothing to license")
            return
        archetype = self.nodes[p.site_node].archetype
        review = self.site_licensure.approval_time(archetype).sample(self.streams.stream(licensure_stream(p.index)))
        self.log(day, "site_licensure_review", p.prefix + p.site_node,
                 f"{self.site_licensure.pathway(archetype)} {review:.2f} d")
        self.push(day + review, "site_licensure", programme=p.index)

    # -- opt-in authorisation step ----------------------------------------------
    def start_authorisation(self, p: _Programme, day):
        """The dossier is ready: the bound site's authority reviews it, directly or by reliance."""
        from simulation.twin.authorisation import RELIANCE, reference_stream
        if p.site_node is None:
            p.authorisation_stage = ("no_bound_site", None)
            self.log(day, "authorisation_review", p.prefix + "-", "no bound site: no authorising pathway")
            return
        if self.authorisation.pathway(self.nodes[p.site_node].archetype) == RELIANCE:
            rng = self.streams.stream(reference_stream(p.index))
            review = self.authorisation.reference_review_time_days.sample(rng)
            p.authorisation_stage = ("reference", day + review)
            self.log(day, "authorisation_review", p.prefix + "reference_authority",
                     f"independent first review {review:.2f} d; {p.site_node}'s authority relies on it")
            self.push(day + review, "reference_authorisation", programme=p.index)
        else:
            review = self.draws[p.site_node].review_time_days
            p.authorisation_stage = ("independent", day + review)
            self.log(day, "authorisation_review", p.prefix + p.site_node, f"independent first review {review:.2f} d")
            self.push(day + review, "authorisation", programme=p.index)

    def authorisation_event(self, day, kind, index):
        p = self.programmes[index]
        if kind == "reference_authorisation":
            review = self.draws[p.site_node].review_time_days
            p.authorisation_stage = ("reliance", day + review)
            self.log(day, "reference_authorisation", p.prefix + "reference_authority",
                     f"reliance review {review:.2f} d at {p.site_node}'s authority")
            self.push(day + review, "authorisation", programme=index)
        else:
            p.authorised = day
            p.authorisation_stage = None
            self.log(day, "authorisation", p.prefix + p.site_node, "authorised (simulated)")

    def subject(self, key: Tuple[int, str]) -> str:
        return self.programmes[key[0]].prefix + key[1]

    def shock(self, day, node_id):
        self.offline_count[node_id] += 1
        self.log(day, "shock", node_id, "offline")
        if self.offline_count[node_id] != 1:
            return
        for key, run in sorted(self.running.items()):
            if node_id in run["nodes"] and run["paused_since"] is None:
                run["remaining"] -= day - run["resumed_at"]
                run["paused_since"] = day
                run["version"] += 1
                self.log(day, "activity_paused", self.subject(key), f"{run['remaining']:.2f} d remaining")

    def recovery(self, day, node_id):
        self.offline_count[node_id] = max(0, self.offline_count[node_id] - 1)
        self.log(day, "recovery", node_id, "online" if not self.offline(node_id) else "still offline")
        if self.offline(node_id):
            return
        for key, run in sorted(self.running.items()):
            if (node_id in run["nodes"] and run["paused_since"] is not None
                    and not any(self.offline(n) for n in run["nodes"])):
                records = self.programmes[key[0]].records
                if key[1] in records:
                    records[key[1]]["paused_days"] += day - run["paused_since"]
                run["paused_since"] = None
                run["resumed_at"] = day
                self.log(day, "activity_resumed", self.subject(key))
                self.push(day + run["remaining"], "activity_finish", programme=key[0], activity=key[1],
                          version=run["version"])

    def status_update(self, day, node_id):
        if self.offline(node_id):
            status = "UNAVAILABLE"
        elif node_id in self.scenario.network_state.degraded_connectivity:
            status = "UNKNOWN"
        else:
            status = "AVAILABLE"
        self.attested[node_id] = AttestedState(status=status, observed_day=day)
        self.log(day, "status_update", node_id, status)
        self.push(day + self.twin.attestation_interval_days, "status_update", node=node_id)

    def check_gaps(self, day):
        for node_id in sorted(self.nodes):
            contradiction = self.attested[node_id].status == "AVAILABLE" and self.offline(node_id)
            if contradiction and node_id not in self.open_gap:
                incident = {"node": node_id, "start_day": day, "end_day": None}
                self.open_gap[node_id] = incident
                self.gaps.append(incident)
                self.log(day, "gap_incident", node_id, "attested AVAILABLE while truly offline")
            elif not contradiction and node_id in self.open_gap:
                self.open_gap.pop(node_id)["end_day"] = day

    def observe(self, day):
        obs = {
            "day": int(day),
            "true_offline": [n for n in sorted(self.nodes) if self.offline(n)],
            "attested": {n: s.status for n, s in sorted(self.attested.items())},
            "open_gaps": sorted(self.open_gap),
        }
        if self.observe_planner:
            out = assess(self.scenario, list(self.nodes.values()), self.draws, int(day), self.att,
                         attested=self.attested, horizon_start_day=int(day))
            obs["allocations"] = out["result"]["allocations"]
            obs["unresolved"] = [u["candidate_id"] for u in out["result"]["unresolved"]]
        self.observations.append(Observation(**obs))

    # -- main loop -------------------------------------------------------------
    def run(self) -> "_Run":
        while self.queue:
            day, _, _, kind, payload = heapq.heappop(self.queue)
            if day > self.twin.until_day:
                break
            if kind == "activity_finish":
                if not self.finish(day, payload["programme"], payload["activity"], payload["version"]):
                    continue
            elif kind == "shock":
                self.shock(day, payload["node"])
            elif kind == "recovery":
                self.recovery(day, payload["node"])
            elif kind == "arrival":
                self.log(day, "arrival", self.scenario.scenario_id, "response clock starts")
            elif kind == "sequence_available":
                self.sequence_released = True
                self.log(day, "sequence_available", self.scenario.scenario_id, "sequence-gated work may start")
            elif kind == "status_update":
                self.status_update(day, payload["node"])
            elif kind == "hold_release":
                self.log(day, "hold_release", payload["activity"], "decision hold lifted")
            elif kind in ("reference_authorisation", "authorisation"):
                self.authorisation_event(day, kind, payload["programme"])
            elif kind == "site_licensure":
                p = self.programmes[payload["programme"]]
                p.licensed = day
                self.log(day, "site_licensure", p.prefix + p.site_node, "site approved for supply (simulated)")
            elif kind == "fill_finish_ready":
                self.log(day, "fill_finish_ready", payload["node"], "fill-finish capacity usable")
            elif kind == "observation":
                self.check_gaps(day)
                self.observe(day)
            if kind != "observation":
                self.check_gaps(day)
            # New work starts only once every event of the day is processed, so a
            # site that goes down that day does not start anything.
            if not self.queue or self.queue[0][0] > day:
                self.try_start(day)
        return self

    def blockers(self, p: _Programme) -> List[str]:
        blockers = []
        for aid in self.order:
            if aid in p.finished:
                continue
            activity = self.activities[aid]
            if (p.index, aid) in self.running:
                run = self.running[(p.index, aid)]
                state = "paused" if run["paused_since"] is not None else "in progress"
                where = "fill-finish node" if self.ff_bound(activity) else "site"
                blockers.append(f"{aid}: {state} at horizon" + (f" ({where} {run['node']})" if run["node"] else ""))
            elif all(d in p.finished for d in activity.depends_on):
                if self.holds.get(aid, 0.0) > self.twin.until_day:
                    reason = f"held until day {self.holds[aid]:g} by a delayed decision"
                elif self.site_bound(activity):
                    if p.site_node is None and not p.site_choice_failed:
                        reason = (f"waiting for a drug-substance site for {p.platform.value} (contention: all "
                                  f"{len(self.eligible_sites(p))} eligible held by other programmes)")
                    elif p.site_node is None:
                        reason = f"no eligible site for {p.platform.value}"
                    elif self.held_by_other(self.lot_at_site, p.site_node, p):
                        reason = (f"waiting for site {p.site_node} (contention: running programme "
                                  f"P{self.lot_at_site[p.site_node] + 1}'s lot)")
                    else:
                        reason = f"waiting for site {p.site_node} (offline)"
                elif self.ff_bound(activity):
                    if p.ff_node is None and not p.ff_choice_failed:
                        reason = (f"waiting for a fill-finish node for {p.platform.value} (contention: all "
                                  f"{len(self.eligible_fill_finish(p))} eligible held by other programmes)")
                    elif p.ff_node is None:
                        reason = f"no eligible fill-finish node for {p.platform.value}"
                    elif self.lot_fill_finish_contention and self.held_by_other(self.lot_at_ff, p.ff_node, p):
                        reason = (f"waiting for fill-finish node {p.ff_node} (contention: running programme "
                                  f"P{self.lot_at_ff[p.ff_node] + 1}'s lot)")
                    elif self.ff_ready.get(p.ff_node, 0.0) > self.twin.until_day:
                        if p.ff_node in self.ff_failed:
                            reason = (f"waiting for fill-finish node {p.ff_node} (reserved but failed to "
                                      f"activate: acquired capacity usable from day {self.ff_ready[p.ff_node]:.1f})")
                        elif p.ff_node in self.ff_reserved:
                            reason = (f"waiting for fill-finish node {p.ff_node} (reserved: activation lag, "
                                      f"capacity usable from day {self.ff_ready[p.ff_node]:.1f})")
                        else:
                            reason = (f"waiting for fill-finish node {p.ff_node} (not pre-reserved: acquired capacity "
                                      f"usable from day {self.ff_ready[p.ff_node]:.1f})")
                    else:
                        reason = f"waiting for fill-finish node {p.ff_node} (offline)"
                elif aid in self.gated and not self.sequence_released:
                    reason = "waiting for the pathogen sequence"
                else:
                    reason = "not started"
                blockers.append(f"{aid}: {reason}")
        if p.lot_since is not None:
            site_others = sorted({h for h in (self.site_holder.get(p.site_node), self.lot_at_site.get(p.site_node))
                                  if h is not None and h != p.index})
            if site_others:
                blockers.append(f"follow-on lots: waiting for site {p.site_node} (contention: held by programme "
                                + ", ".join(f"P{h + 1}" for h in site_others) + ")")
            if self.lot_fill_finish_contention:
                ff_others = sorted({h for h in (self.ff_holder.get(p.ff_node), self.lot_at_ff.get(p.ff_node))
                                    if h is not None and h != p.index})
                if ff_others:
                    blockers.append(
                        f"follow-on lots: waiting for fill-finish node {p.ff_node} (contention: held by programme "
                        + ", ".join(f"P{h + 1}" for h in ff_others) + ")"
                    )
        if self.authorisation is not None and p.authorised is None:
            # One line naming the stage still pending at the horizon, like every
            # other unfinished milestone. Nothing is added once authorised, and
            # nothing at all when the step is off.
            if self.dossier_activity not in p.finished:
                reason = "dossier not ready at horizon"
            elif p.authorisation_stage is None:
                reason = "not reached at horizon"
            elif p.authorisation_stage[0] == "no_bound_site":
                reason = "no bound site, so no authorising pathway"
            else:
                stage, expected = p.authorisation_stage
                reason = f"{stage} review running at horizon (expected day {expected:.1f})"
            blockers.append(f"authorisation: {reason}")
        return blockers

    def wait_days(self, total: float, since: Optional[float]) -> float:
        return total + (self.twin.until_day - since if since is not None else 0.0)

    def milestones(self, p: _Programme) -> Dict[str, Optional[float]]:
        out = {name: p.finished.get(target) for name, target in self.graph.milestones.items()}
        if self.authorisation is not None:
            from simulation.twin.authorisation import MILESTONE
            out[MILESTONE] = p.authorised
        if self.site_licensure is not None:
            from simulation.twin.site_licensure import (FIRST_LOT_MILESTONE, LICENSURE_MILESTONE, SUPPLY_MILESTONE,
                                                        first_supply_lot)
            out[LICENSURE_MILESTONE] = p.licensed
            out[SUPPLY_MILESTONE] = first_supply_lot(out.get(FIRST_LOT_MILESTONE), p.licensed)
        return dict(sorted(out.items()))

    def timeline(self) -> Timeline:
        p = self.programmes[0]
        milestones = self.milestones(p)
        return Timeline(
            scenario_id=self.scenario.scenario_id,
            seed=self.streams.base_seed,
            replicate=self.streams.replicate,
            until_day=self.twin.until_day,
            selected_platform=p.platform,
            site_node=p.site_node,
            fill_finish_node=p.ff_node,
            lots_modelled=self.twin.lots_modelled,
            lot_interval_days=p.lot_interval,
            lots=[LotRecord(**lot) for lot in p.lots],
            milestones=milestones,
            activities={a: ActivityRecord(**r) for a, r in p.records.items()},
            blockers=self.blockers(p),
            gap_incidents=[GapIncident(**g) for g in self.gaps],
            observations=self.observations,
            events=self.events,
        )

    def network_timeline(self) -> "NetworkTimeline":
        programmes = []
        for p in self.programmes:
            programmes.append(ProgrammeTimeline(
                programme=p.index + 1,
                selected_platform=p.platform,
                site_node=p.site_node,
                fill_finish_node=p.ff_node,
                lot_interval_days=p.lot_interval,
                lots=[LotRecord(**lot) for lot in p.lots],
                milestones=self.milestones(p),
                activities={a: ActivityRecord(**r) for a, r in p.records.items()},
                blockers=self.blockers(p),
                contention_wait_days=self.wait_days(p.setup_wait, p.setup_since),
                lot_contention_wait_days=self.wait_days(p.lot_wait, p.lot_since),
                spare_reservations_held=len(p.spare_nodes),
                spare_reserved_node_days_unused=(
                    max(0, len(p.spare_nodes) - (1 if p.spare_used and p.first_fill_day is not None else 0))
                    * max(0.0, p.first_fill_day if p.first_fill_day is not None else float(self.twin.until_day))),
                spare_contention_wait_days=self.wait_days(p.spare_wait, p.spare_since),
            ))
        return NetworkTimeline(
            scenario_id=self.scenario.scenario_id,
            seed=self.streams.base_seed,
            replicate=self.streams.replicate,
            until_day=self.twin.until_day,
            lots_modelled=self.twin.lots_modelled,
            programmes=programmes,
            gap_incidents=[GapIncident(**g) for g in self.gaps],
            observations=self.observations,
            events=self.events,
        )


def simulate_response(
    scenario: OutbreakScenario,
    nodes: Sequence[VirtualPartner],
    draws: Mapping[str, PartnerParameterDraw],
    graph: ActivityGraph,
    twin: TwinConfig,
    att: AttestationConfig,
    streams: RandomStreams,
    extra_shocks: Sequence[OfflineWindow] = (),
    observe_planner: bool = True,
    activity_holds: Optional[Mapping[str, float]] = None,
    authorisation=None,
    fill_finish_reservation: Optional[FillFinishReservation] = None,
    site_licensure=None,
) -> Timeline:
    """Run one simulated response. ``extra_shocks`` are injects beyond the scenario's schedule.

    ``activity_holds`` maps an activity to the earliest day it may start (a decision hold); None or
    empty leaves the run exactly as before. ``authorisation`` (an ``AuthorisationConfig``; opt-in)
    adds the ``days_to_authorisation`` milestone; None leaves the run exactly as before.
    ``fill_finish_reservation`` (opt-in) gives fill-finish nodes that are not pre-reserved an
    acquisition lead time, and reserved nodes an activation lag when that prior is set; None
    leaves the run exactly as before. ``site_licensure`` (a
    ``SiteLicensureConfig``; opt-in) adds ``days_to_site_licensure`` and ``days_to_first_supply_lot``;
    None leaves the run exactly as before.
    """
    missing = sorted(set(n.id for n in nodes) - set(draws))
    if missing:
        raise ValueError(f"missing parameter draws for {missing}")
    return _Run(scenario, nodes, draws, graph, twin, att, streams, extra_shocks, observe_planner,
                activity_holds=activity_holds, authorisation=authorisation,
                fill_finish_reservation=fill_finish_reservation, site_licensure=site_licensure).run().timeline()


def simulate_programmes(
    scenario: OutbreakScenario,
    nodes: Sequence[VirtualPartner],
    draws: Mapping[str, PartnerParameterDraw],
    graph: ActivityGraph,
    twin: TwinConfig,
    att: AttestationConfig,
    streams: RandomStreams,
    programmes: int = 2,
    platforms: Optional[Sequence[ProductionPlatform]] = None,
    extra_shocks: Sequence[OfflineWindow] = (),
    observe_planner: bool = True,
    allocation_policy: str = DEFAULT_ALLOCATION_POLICY,
    allocation: Optional[AllocationConfig] = None,
    lot_fill_finish_contention: bool = False,
    authorisation=None,
    fill_finish_reservation: Optional[FillFinishReservation] = None,
    site_licensure=None,
) -> NetworkTimeline:
    """Run ``programmes`` programmes competing for the same nodes.

    Each programme runs ``graph`` on its own platform (see ``programme_platforms``).
    ``allocation_policy`` decides who binds a contested node first (see
    ``ALLOCATION_POLICIES``); ``mission_priority`` reads its weights from
    ``allocation`` (default: ``simulation/fixtures/allocation_policy.json``).
    When ``lot_fill_finish_contention`` is True (opt-in, default False),
    follow-on lots also contend for their bound fill-finish node (one lot at a
    time per node) and waiting lots are ordered by ``allocation_policy``.
    ``fill_finish_reservation`` (opt-in) is as in ``simulate_response``; a
    node's lead time or activation lag runs once, whichever programme binds it first.
    With one programme the result carries exactly the run ``simulate_response``
    gives, under every policy. ``authorisation`` (opt-in) adds each programme's
    ``days_to_authorisation`` milestone, with its own reference-review stream; ``site_licensure``
    (opt-in) each programme's site-licensure milestones, with its own approval-time stream.
    """
    if not 1 <= programmes <= MAX_PROGRAMMES:
        raise ValueError(f"programmes must be between 1 and {MAX_PROGRAMMES}")
    missing = sorted(set(n.id for n in nodes) - set(draws))
    if missing:
        raise ValueError(f"missing parameter draws for {missing}")
    if allocation_policy == "mission_priority" and allocation is None:
        allocation = load_allocation_config()
    return _Run(scenario, nodes, draws, graph, twin, att, streams, extra_shocks, observe_planner,
                programmes=programmes, platforms=platforms, allocation_policy=allocation_policy,
                allocation=allocation,
                lot_fill_finish_contention=lot_fill_finish_contention,
                authorisation=authorisation,
                fill_finish_reservation=fill_finish_reservation,
                site_licensure=site_licensure).run().network_timeline()


def main(argv: Sequence[str] | None = None) -> int:
    from open_readiness_schemas.partners import FederationSpec
    from simulation.scenarios.generator import generate_scenario, load_axes
    from simulation.twin.attestation import load_config
    from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters

    parser = argparse.ArgumentParser(description="Simulated response over a synthetic federation")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--replicate", type=int, default=0)
    parser.add_argument("--population", nargs="+", metavar="ARCHETYPE=COUNT",
                        default=["regional_mrna_dcvm=2", "established_dcvm_highvolume=1", "paper_records_site=1",
                                 "physics_informed_site=1", "reluctant_sharer=1"])
    parser.add_argument("--json", action="store_true", help="print the full timeline as JSON")
    parser.add_argument("--programmes", type=int, default=1,
                        help=f"programmes competing for the same nodes (1 to {MAX_PROGRAMMES}; default 1)")
    parser.add_argument("--allocation-policy", choices=ALLOCATION_POLICIES, default=DEFAULT_ALLOCATION_POLICY,
                        help="who binds a contested node first, with several programmes (default fixed_priority)")
    parser.add_argument("--lot-fill-finish-contention", action="store_true",
                        help="opt-in: follow-on lots contend for fill-finish nodes (one lot at a time per node), "
                             "ordered by --allocation-policy")
    args = parser.parse_args(argv)
    if not 1 <= args.programmes <= MAX_PROGRAMMES:
        parser.error(f"--programmes must be between 1 and {MAX_PROGRAMMES}")

    population = {k: int(v) for k, _, v in (item.partition("=") for item in args.population)}
    streams = RandomStreams(args.seed, args.replicate)
    nodes = compose_federation(FederationSpec(population=population), load_archetypes(), streams)
    draws = {n.id: sample_parameters(n, streams) for n in nodes}
    scenario, _truth = generate_scenario(load_axes(), args.seed, args.replicate, [n.id for n in nodes])
    twin = load_twin_config()
    if args.programmes > 1:
        network = simulate_programmes(scenario, nodes, draws, load_graph(twin.graph), twin, load_config(), streams,
                                      programmes=args.programmes, allocation_policy=args.allocation_policy,
                                      lot_fill_finish_contention=args.lot_fill_finish_contention)
        if args.json:
            print(network.model_dump_json(indent=2))
            return 0
        print(f"SIMULATED response, synthetic nodes only. {scenario.label}")
        if args.allocation_policy == DEFAULT_ALLOCATION_POLICY:
            print(f"  {args.programmes} programmes competing for the same nodes, in priority order")
        else:
            print(f"  {args.programmes} programmes competing for the same nodes, allocation policy "
                  f"{args.allocation_policy}")
        for prog in network.programmes:
            first = prog.milestones.get("days_to_first_gmp_lot")
            print(f"  P{prog.programme}: platform {prog.selected_platform.value}, site {prog.site_node or '-'}, "
                  f"fill-finish {prog.fill_finish_node or '-'}, first GMP lot "
                  f"{'not reached' if first is None else f'{first:.1f} d'}, contention wait "
                  f"{prog.contention_wait_days:.1f} d")
            doses = network.doses_by_day(100, prog.programme)
            if doses is not None:
                print(f"    illustrative doses released by day 100: {doses:g}")
            for blocker in prog.blockers:
                print(f"    BLOCKED {blocker}")
        print("Illustrative only: not a forecast, not real capacity, no authorization.")
        return 0
    timeline = simulate_response(scenario, nodes, draws, load_graph(twin.graph), twin, load_config(), streams)
    if args.json:
        print(timeline.model_dump_json(indent=2))
        return 0
    print(f"SIMULATED response, synthetic nodes only. {scenario.label}")
    print(f"  platform {timeline.selected_platform.value}, site {timeline.site_node or '-'}, "
          f"fill-finish {timeline.fill_finish_node or '-'}")
    for name, day in timeline.milestones.items():
        print(f"  {name}: {'not reached by day ' + str(timeline.until_day) if day is None else f'{day:.1f} d'}")
    doses = timeline.doses_by_day(100)
    if doses is not None:
        print(f"  illustrative doses released by day 100: {doses:g} ({len(timeline.lots)} lot(s) by day "
              f"{timeline.until_day})")
    for blocker in timeline.blockers:
        print(f"  BLOCKED {blocker}")
    for gap in timeline.gap_incidents:
        end = "open" if gap.end_day is None else f"day {gap.end_day:g}"
        print(f"  FALSE READINESS {gap.node}: attested available while offline, day {gap.start_day:g} to {end}")
    print("Illustrative only: not a forecast, not real capacity, no authorization.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
