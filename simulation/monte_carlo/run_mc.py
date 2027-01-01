"""Monte-Carlo runner over synthetic outbreak scenarios.

    python simulation/monte_carlo/run_mc.py --n 280 --base-seed 7 \\
        --arm simulation/fixtures/monte_carlo/arm_4_nodes.json \\
        --arm simulation/fixtures/monte_carlo/arm_4_plus_20_nodes.json \\
        --arm simulation/fixtures/monte_carlo/arm_4_plus_20_gated.json

Each replicate composes the arm's federation, generates a scenario, runs the
discrete-event network model, then solves the critical path and sweeps single
points of failure on that replicate's sampled durations.

Design choices:

- Common random numbers. Every draw comes from a named stream keyed by
  (base seed, replicate, name): scenario axes, per-node draws and activity
  durations. All arms run the same replicates, so a difference between arms
  reflects the change under test. Federations are composed in tranches that
  continue the node numbering, so a larger arm keeps the smaller arm's node ids
  and their draws. Which nodes go offline on Day 0 is drawn from the arm's own
  node list, so that draw is shared only between arms with the same nodes.
- Stratified sampling over pathogen archetype x Day-0 offline count, with equal
  allocation, so rare strata (a novel pathogen, three sites down) are not
  swamped. Each replicate is weighted by its stratum's probability over the
  replicates drawn in it, so weighted summaries estimate the unstratified
  distribution. ``--sampling simple`` turns this off.
- Convergence. Replicates run in batches (one per stratum); the run stops
  when the weighted p50 and p90 of the primary milestone move by no more than
  ``--tolerance-days`` between batches in every arm, or at ``--n``.
- The static critical path maps the graph's site slots to the arm's eligible
  sites in the order the network model would choose them, and treats a site
  offline for the whole horizon as unavailable. Outages that end are captured
  by the network model's milestone days, not by the static path.

- Reachable capacity. Each replicate negotiates, with the rule-based
  sharing-ladder policy and the arm's envelope (default from
  ``simulation/fixtures/behaviour_policy.json``), with every node that has
  drug-substance capacity; a node offline on Day 0 or with degraded
  connectivity negotiates under disruption. The fraction counts only
  agreements reached within the agreement window. By default the outcome
  does not restrict which sites the network model may use. An arm with
  ``negotiation_gates_sites`` passes the network model and the static critical
  path a copy of the federation in which every node that did not join within
  the window has no drug-substance and no fill-finish capacity, so it can never
  be the bound site or the fill-finish node; it stays in the list so its
  scenario offline windows still resolve. Only the site set changes: per-node
  draws, scenario and durations are those of the ungated arm, so common random
  numbers still hold. The negotiation runs before the network model and draws
  no random numbers. Fill-finish-only nodes negotiate too.
- The static critical path marks the fill-finish resource unavailable only when
  no eligible fill-finish node is up for some of the horizon; it does not follow
  the network model's attested-status choice of one node.

- Several programmes (opt-in: an arm's ``programmes`` above 1, or
  ``--programmes K`` for every arm). The network model runs K programmes that
  compete for the same sites and fill-finish nodes (see
  ``simulation/twin/des.py``). The arm's top-level metrics, the static critical
  path and the existing comparisons describe programme 1; a ``programmes``
  block adds per-programme milestones, doses and contention waits, and the
  aggregate share of programmes within the window, the latest first lot across
  programmes, total doses and total waits. Comparisons between arms with the
  same K add paired per-programme differences. With K = 1 nothing is added, so
  existing reports keep their bytes. Convergence still tracks programme 1.
- Allocation policy (an arm's ``allocation_policy``, or ``--allocation-policy``
  for every arm): who binds a contested node first. The default
  ``fixed_priority`` adds nothing to the report; another policy is recorded on
  the arm, and ``mission_priority`` also records its registered weights under
  ``config.allocation`` (and needs them in the register). Durations and draws
  do not depend on the policy, so runs under different policies share common
  random numbers; ``compare_policies.py`` compares them.

- Assumption set (opt-in: ``--assumption-set NAME``, or ``assumption_set`` on
  ``run_experiment``): a named overlay from ``simulation/fixtures/assumption_sets/``
  replaces chosen archetype fields and activity durations before the run (see
  ``simulation/assumption_sets/overlay.py`` and ``docs/literature-priors.md``).
  Patched parameters are checked against their own register ids
  (``assumption_set.<name>.<id>``) and the report records the set under
  ``config.assumption_set``. Without it nothing is added, so existing reports
  keep their bytes. Changing a distribution's parameters within the same family
  keeps every random stream aligned, so a run with and without a set shares
  common random numbers.

- Authorisation step (opt-in: an arm's ``authorisation_step``, or
  ``--authorisation-step`` for every arm): the network model adds
  ``days_to_authorisation``, the EUA-dossier day plus the bound site's review
  time, or for a reliance archetype a programme-level reference review plus the
  site's reliance review (``simulation/twin/authorisation.py``). Each replicate
  row gains the milestone and its pathway; the arm gains an ``authorisation``
  block (p10/p50/p90, share authorised within the registered
  ``authorisation.window_days``, pathway shares) and comparisons a paired
  difference. Its inputs (``simulation/fixtures/authorisation_step.json``) are
  registered and recorded under ``config.authorisation``. It describes
  programme 1 and does not drive convergence. Without it nothing is added, so
  existing reports keep their bytes.
- Fill-finish reservation (opt-in: an arm's ``fill_finish_reserved_share``, or
  ``--fill-finish-reserved-share S`` for every arm). The default treats all
  fill-finish capacity as pre-reserved. With a share, each fill-finish node is
  pre-reserved with that probability (one uniform draw per node from its own
  stream, so shares nest and arms sharing node ids share reservations); any
  other node, once bound, waits an acquisition lead time drawn from the
  registered prior ``simulation/fixtures/fill_finish_reservation.json``
  (docs/literature-priors.md section 4), counted from binding (default) or from
  Day 0 (``fill_finish_lead_time_clock: arrival``). Binding prefers reserved
  nodes after attested status. When that lead time delays the first fill, the
  static critical path includes the pseudo-activity ``fill_finish_acquisition``
  (``apply_fill_finish_acquisition``), and the arm summary's bottleneck
  frequencies count it; the single-point-of-failure sweep names it when the
  base milestone is still inside the window. A lead time absorbed by slack is
  omitted. Without a share, or with every fill-finish node reserved, nothing
  is added to the chain, so those figures keep their bytes;
  ``compare_fill_finish_reservation.py`` compares shares.
- Fill-finish activation lag (opt-in: an arm's ``fill_finish_activation_lag``,
  or ``--fill-finish-activation-lag`` for every arm). Off by default: reserved
  capacity is usable at once. On, a reserved node, once bound, waits an
  activation lag drawn from the same fixture (triangular 7/30/60 days) on
  ``fill_finish_activation_lag:<node>``, on the same clock as the acquisition
  lead time (default ``binding``). The central reading of the lag is the Day-0
  clock (``--fill-finish-lead-time-clock arrival``): switch-on starts at the
  call-off, in parallel with drug-substance work. Binding-clock lag is an
  upper bound. Without a reserved share the default still treats every node as
  reserved, so the lag applies to every fill-finish node. When the lag delays
  the first fill, the static critical path includes ``fill_finish_activation``.
  Without the flag nothing is added, so default reports keep their bytes.
- Fill-finish reserved failure (opt-in: an arm's ``fill_finish_reserved_failure P``,
  or ``--fill-finish-reserved-failure P`` for every arm). Off by default (the
  registered ``fill_finish_reservation.reserved_failure_probability`` is 0).
  With P above 0 each reserved node fails to activate with probability P (one
  draw per node from ``fill_finish_reserved_failure:<node>``) and then waits
  the acquisition lead time like an unreserved node, with no activation lag.
  No published failure rate was found: P is an uncalibrated scenario lever
  (what-if), not an estimate (docs/literature-priors.md section 4). Without a
  reserved share every node is treated as reserved, so the lever then applies
  to every fill-finish node. At P = 0 nothing is drawn or added, so reports
  keep their bytes; at P = 1 with every node reserved the milestones match
  the 0%-reserved run.
- Fill-finish reserved backups (opt-in mitigation: an arm's
  ``fill_finish_reserved_backups N``, or ``--fill-finish-reserved-backups N``
  for every arm; needs the failure lever above 0). Off by default (the
  registered ``fill_finish_reservation.reserved_backups`` is 0). With N above
  0, when the bound reserved node fails to activate, up to N other reserved
  nodes are tried first, in binding order, each with its own failure draw
  (and activation lag when that lever is on); the programme rebinds to the
  first that activates, and only when every backup also fails, or none is
  available, does it wait the acquisition lead time. A mitigation lever for
  the failure what-if, not a measured quantity. The spare reservations are
  counted, not priced (option D, #163): backup arms report
  ``spare_reservations_held`` (= N) and ``spare_reserved_node_days_unused``
  (mean per replicate of days held spare nodes were reserved but not used
  for a fill, counted from day 0 -- reserved capacity is reserved in
  advance, so it is held from the start of the run -- to the programme's
  first fill, or the horizon if there is none); their cost is not modelled and nothing new is
  registered. At N = 0 nothing is drawn or added, so reports keep bytes.
- Fill-finish correlated failure (opt-in: an arm's
  ``fill_finish_reserved_common_cause Q``, or
  ``--fill-finish-reserved-common-cause Q`` for every arm). Off by default
  (the registered ``fill_finish_reservation.reserved_common_cause_probability``
  is 0). Groups are by illustrative region only: a reserved node fails if
  its region's common-cause draw fails (probability Q, one draw per region
  from ``fill_finish_reserved_common_cause:<region>``) or its own per-node
  draw fails (P, above), so a primary and a backup in the same region share
  the common cause and backups in another region do not. No published rate
  was found: Q is an uncalibrated scenario lever (what-if), not an estimate
  (docs/literature-priors.md section 4). At Q = 0 nothing extra is drawn or
  added, so reports keep their bytes; at Q = 1 with every backup in the
  primary's region, backups recover nothing.
- Multi-programme spare contention (several programmes with reserved
  backups above 0; no new arm field, #165): each programme holds up to N
  reserved spare nodes from Day 0 (programme order, ranks 2 to N+1 of its
  eligible reserved order by attested status then id, skipping nodes
  already held as another programme's spare and leaving rank 1 free for
  its primary), removed from the pool other programmes can bind and
  released at the holder's first fill (or when the spare itself takes
  that fill); a holder that never fills
  keeps them to the horizon, and a holder with no primary left in the pool
  binds its own first spare as the primary. Per-programme rows then carry
  ``spare_reservations_held`` (the spares actually held),
  ``spare_reserved_node_days_unused`` (day 0 to first fill or horizon, a
  spare that took the fill excluded) and ``spare_contention_wait_days``
  (days its fill step was ready but it could not bind and an eligible node
  was another programme's held spare); the programmes aggregate totals
  them. The capacity cost to other programmes is modelled in their days;
  any monetary cost is not, and nothing new is registered. At one
  programme or N = 0 nothing is held or added, so reports keep bytes.
- Site-licensure step (opt-in: an arm's ``site_licensure_step``, or
  ``--site-licensure-step`` for every arm): the network model adds
  ``days_to_site_licensure`` (approval of the bound site, a sampled time after
  process set-up) and ``days_to_first_supply_lot`` (the later of the first GMP
  lot and that approval) (``simulation/twin/site_licensure.py``). Each
  replicate row gains both milestones, the pathway and
  ``supply_doses_by_day_100``; the arm gains a ``site_licensure`` block and
  comparisons paired differences. Existing milestones and
  ``doses_by_day_100`` are unchanged. Inputs
  (``simulation/fixtures/site_licensure_step.json``) are registered and
  recorded under ``config.site_licensure``. Without it nothing is added, so
  existing reports keep their bytes.

Doses by day 100 come from the network model's lots (illustrative doses; zero
when the first lot comes after day 100). They are reported as ``not_modelled``
only when the twin config does not model lots.
``report.json`` is a pure function of the inputs (same seed, same bytes);
wall-clock per replicate goes to ``timing.json`` (decision T6). Everything is
synthetic, illustrative and simulated. It is not a forecast and authorizes nothing.
"""

from __future__ import annotations

import argparse
from hashlib import sha256
import html
import json
import math
from pathlib import Path
import sys
import time
import uuid
from typing import Dict, List, Literal, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import BaseModel, ConfigDict, Field, model_validator  # noqa: E402

from open_readiness_schemas.models import ProductionPlatform  # noqa: E402

from open_readiness_schemas.outbreak import OutbreakScenario, ScenarioAxes  # noqa: E402
from open_readiness_schemas.partners import (  # noqa: E402
    ArchetypeName,
    FederationSpec,
    PartnerArchetype,
    PartnerParameterDraw,
    VirtualPartner,
)
from open_readiness_schemas.simulation import Poisson, RandomStreams  # noqa: E402
from services.constraint_solver.critical_path import (  # noqa: E402
    DEFAULT_WINDOW_DAYS,
    ActivityGraph,
    ResourceState,
    solve,
    spof_sweep,
)
from services.evidence_record.ledger import EvidenceLedger  # noqa: E402
from simulation.assumption_sets.overlay import (  # noqa: E402
    AssumptionSet,
    apply as apply_assumption_set,
    apply_authorisation,
    apply_site_licensure,
    load_assumption_set,
    registered_parameters,
)
from simulation.behaviour.negotiation import (  # noqa: E402
    BehaviourConfig,
    NegotiationEnvelope,
    load_behaviour_config,
    reachable_capacity,
    rule_policy,
)
from simulation.monte_carlo import metrics  # noqa: E402
from simulation.register.check import (  # noqa: E402
    Register,
    calibration_counts,
    collect_parameters,
    load_register,
    require_registered,
)
from simulation.scenarios.generator import axes_digest, generate_scenario, load_axes  # noqa: E402
from simulation.twin.attestation import AttestationConfig, attests, load_config  # noqa: E402
from simulation.twin.authorisation import (  # noqa: E402
    MILESTONE as AUTHORISATION_MILESTONE,
    AuthorisationConfig,
    load_authorisation_config,
)
from simulation.twin.des import (  # noqa: E402
    ALLOCATION_POLICIES,
    DEFAULT_ALLOCATION_POLICY,
    FILL_FINISH_ACTIVATION,
    FILL_FINISH_LEAD_TIME_CLOCKS,
    MAX_PROGRAMMES,
    STATUS_RANK,
    AllocationConfig,
    AllocationPolicy,
    FillFinishLeadTimeClock,
    FillFinishReservation,
    FillFinishReservationConfig,
    NetworkTimeline,
    TwinConfig,
    apply_fill_finish_acquisition,
    choose_platform,
    fill_finish_activation_stream,
    fill_finish_activity_ids,
    fill_finish_lead_stream,
    load_allocation_config,
    load_fill_finish_reservation_config,
    load_graph,
    load_twin_config,
    simulate_programmes,
    reserved_fill_finish_node_fails,
    reserved_fill_finish_nodes,
    simulate_response,
)
from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters  # noqa: E402
from simulation.twin import site_licensure as licensure  # noqa: E402

TEMPLATE = Path(__file__).with_name("report.html")
OFFLINE_STRATA = ("0", "1", "2", "3+")
PRIMARY_MILESTONE = "days_to_first_gmp_lot"
WEIGHT_SAMPLES = 20000
MAX_REJECTION_DRAWS = 100000


class ArmConfig(BaseModel):
    """One experimental arm: the federation under test."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    name: str = Field(min_length=1, max_length=80)
    note: str = Field(min_length=1)
    regions: int = Field(default=3, ge=1, le=26)
    tranches: List[Dict[ArchetypeName, int]] = Field(min_length=1)
    spof_degradations: Dict[str, float] = Field(default_factory=dict)
    envelope: Optional[NegotiationEnvelope] = None  # None: the behaviour fixture's default envelope
    # True: only nodes that joined within the agreement window keep their
    # drug-substance capacity for the network model and the static critical path.
    negotiation_gates_sites: bool = False
    # More than one: that many programmes, in fixed priority order, compete for
    # the same drug-substance sites and fill-finish nodes in the network model.
    programmes: int = Field(default=1, ge=1, le=MAX_PROGRAMMES)
    # One platform per programme; None: forced platform, or the ranked candidates.
    programme_platforms: Optional[List[ProductionPlatform]] = None
    # Who binds a contested site or fill-finish node first when several programmes
    # compete (simulation/twin/des.py ALLOCATION_POLICIES); a governance choice.
    allocation_policy: AllocationPolicy = DEFAULT_ALLOCATION_POLICY
    # Opt-in: follow-on lots also contend for fill-finish nodes (one lot at a time per node),
    # ordered by allocation_policy. False by default so existing reports stay byte-identical.
    lot_fill_finish_contention: bool = False
    # Opt-in: the network model adds days_to_authorisation (simulation/twin/authorisation.py).
    # False by default so existing reports stay byte-identical.
    authorisation_step: bool = False
    # Opt-in: expected share of fill-finish nodes pre-reserved; the others wait an acquisition lead time
    # once bound. None (default): every node treated as pre-reserved, reports byte-identical.
    fill_finish_reserved_share: Optional[float] = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    # When the lead time of an unreserved node starts: when it is bound, or at Day 0.
    fill_finish_lead_time_clock: FillFinishLeadTimeClock = "binding"
    # Opt-in: reserved fill-finish nodes wait an activation lag before their first fill.
    # False (default): reserved capacity is usable at once, reports byte-identical.
    fill_finish_activation_lag: bool = False
    # Opt-in scenario lever: probability a reserved fill-finish node fails to activate and waits the
    # acquisition lead time like an unreserved node. None or 0 (default): never fails, reports byte-identical.
    # Uncalibrated what-if; no published failure rate was found (docs/literature-priors.md section 4).
    fill_finish_reserved_failure: Optional[float] = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    # Opt-in mitigation for the failure lever: other reserved nodes tried when the bound one fails.
    # 0 (default): no backup, reports byte-identical. Needs a failure lever (P or Q) above 0.
    fill_finish_reserved_backups: int = Field(default=0, ge=0)
    # Opt-in correlated-failure what-if Q: probability an illustrative region's common cause fails
    # every reserved node in it (one draw per region); a node fails if that draw or its own P draw
    # fails. None or 0 (default): no common cause, reports byte-identical. Uncalibrated what-if.
    fill_finish_reserved_common_cause: Optional[float] = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    # Opt-in: the network model adds days_to_site_licensure and days_to_first_supply_lot
    # (simulation/twin/site_licensure.py). False by default so existing reports stay byte-identical.
    site_licensure_step: bool = False

    @model_validator(mode="after")
    def _platforms(self) -> "ArmConfig":
        if self.programme_platforms is not None and len(self.programme_platforms) != self.programmes:
            raise ValueError("programme_platforms needs one platform per programme")
        if (self.fill_finish_lead_time_clock != "binding" and self.fill_finish_reserved_share is None
                and not self.fill_finish_activation_lag and not self.fill_finish_reserved_failure
                and not self.fill_finish_reserved_common_cause):
            raise ValueError("fill_finish_lead_time_clock needs fill_finish_reserved_share, "
                             "fill_finish_activation_lag, fill_finish_reserved_failure or "
                             "fill_finish_reserved_common_cause")
        if self.fill_finish_reserved_backups and not (self.fill_finish_reserved_failure
                                                      or self.fill_finish_reserved_common_cause):
            raise ValueError("fill_finish_reserved_backups needs fill_finish_reserved_failure or "
                             "fill_finish_reserved_common_cause above 0")
        return self


def gate_sites(nodes: Sequence[VirtualPartner], negotiation: dict) -> Tuple[List[VirtualPartner], List[str]]:
    """Copy of ``nodes`` where capacity-holding nodes that did not join in the window lose it.

    Both drug-substance and fill-finish capacity are removed from non-joiners.
    Returns ``(gated_nodes, gated_out_ids)``. Nodes keep their order and ids, so
    scenario offline windows and per-node draws still resolve.
    """
    joined = set(negotiation["joined_nodes"])
    ff_joined = set(negotiation["fill_finish_joined_nodes"])
    gated, out = [], []
    for node in nodes:
        strip = {}
        if node.capacity.drug_substance_capacity_per_run is not None and node.id not in joined:
            strip["drug_substance_capacity_per_run"] = None
        if node.capacity.fill_finish_capacity_per_day is not None and node.id not in ff_joined:
            strip["fill_finish_capacity_per_day"] = None
        if strip:  # model_copy skips validation, so a node may end with no capacity at all
            node = node.model_copy(update={"capacity": node.capacity.model_copy(update=strip)})
            out.append(node.id)
        gated.append(node)
    return gated, sorted(out)


def load_arm(path: Path) -> ArmConfig:
    return ArmConfig.model_validate_json(Path(path).read_text(encoding="utf-8"))


# -- federation ---------------------------------------------------------------
def compose_arm(arm: ArmConfig, archetypes: Dict[str, PartnerArchetype], streams: RandomStreams) -> List[VirtualPartner]:
    specs = [FederationSpec(population=t, regions=arm.regions) for t in arm.tranches]
    total = sum(sum(s.population.values()) for s in specs)
    if total > 1000:
        raise ValueError("an arm needs at most 1000 nodes")
    width = max(2, len(str(total)))
    nodes: List[VirtualPartner] = []
    for spec in specs:
        nodes += compose_federation(spec, archetypes, streams, first_index=len(nodes) + 1, width=width)
    return nodes


# -- strata -------------------------------------------------------------------
def _offline_label(count: int) -> str:
    return str(count) if count < 3 else "3+"


def offline_probabilities(axes: ScenarioAxes) -> Dict[str, float]:
    """Probability of each Day-0 offline-count stratum (before capping at the node count)."""
    dist = axes.network.offline_count
    if isinstance(dist, Poisson):
        pmf = [math.exp(-dist.lam) * dist.lam ** k / math.factorial(k) for k in range(3)]
        probs = {"0": pmf[0], "1": pmf[1], "2": pmf[2], "3+": max(0.0, 1.0 - sum(pmf))}
    else:  # estimated from a fixed stream, so weights never depend on the base seed
        rng = RandomStreams(0, 0).stream("strata:offline_count")
        counts = {label: 0 for label in OFFLINE_STRATA}
        for _ in range(WEIGHT_SAMPLES):
            counts[_offline_label(int(dist.sample(rng)))] += 1
        probs = {k: v / WEIGHT_SAMPLES for k, v in counts.items()}
    return {k: v for k, v in probs.items() if v > 0}


def build_strata(axes: ScenarioAxes) -> List[dict]:
    weights = {k: v for k, v in axes.pathogen_archetypes.items() if v > 0}
    wsum = math.fsum(weights.values())
    offline = offline_probabilities(axes)
    strata = []
    for archetype in sorted(weights):
        for label in OFFLINE_STRATA:
            if label in offline:
                strata.append({
                    "key": f"{archetype}|offline={label}",
                    "archetype": archetype,
                    "offline": label,
                    "probability": weights[archetype] / wsum * offline[label],
                })
    return strata


def forced_offline_count(axes: ScenarioAxes, label: str, base_seed: int, replicate: int) -> int:
    if label != "3+":
        return int(label)
    rng = RandomStreams(base_seed, replicate).stream("stratum:offline_count")
    for _ in range(MAX_REJECTION_DRAWS):
        value = int(axes.network.offline_count.sample(rng))
        if value >= 3:
            return value
    raise RuntimeError("could not draw an offline count of 3 or more")


# -- one replicate --------------------------------------------------------------
def _initial_rank(node: VirtualPartner, scenario: OutbreakScenario) -> int:
    if not attests(node, scenario) or node.id in scenario.network_state.degraded_connectivity:
        return STATUS_RANK["UNKNOWN"]
    return STATUS_RANK["AVAILABLE"]


def static_view(scenario: OutbreakScenario, nodes: Sequence[VirtualPartner], draws: Dict[str, PartnerParameterDraw],
                graph: ActivityGraph, twin: TwinConfig, streams: RandomStreams) -> Tuple[ActivityGraph, ResourceState, dict]:
    """Per-replicate graph (sampled durations) and resource state for the critical path."""
    platform = choose_platform(scenario, nodes)
    eligible = [n for n in sorted(nodes, key=lambda n: n.id)
                if platform in n.capacity.platforms_installed and n.capacity.drug_substance_capacity_per_run]
    eligible.sort(key=lambda n: (_initial_rank(n, scenario), -draws[n.id].platform_fit.get(platform, 0.0), n.id))
    down_all_horizon = {w.node for w in scenario.network_state.offline_schedule
                        if w.from_day <= 0 and (w.to_day is None or w.to_day > twin.until_day)}
    unavailable, multipliers, slots = [], {}, {}
    for i, resource in enumerate(twin.site_resources):
        node = eligible[i] if i < len(eligible) else None
        slots[resource] = node.id if node else None
        if node is None or node.id in down_all_horizon:
            unavailable.append(resource)
        else:
            multipliers[resource] = draws[node.id].tech_transfer_speed
    # Fill-finish: available if some eligible fill-finish node is not down for the whole horizon.
    # The network model binds one node later, on attested status; this static view does not
    # follow that choice, so a stale attestation can make the two differ (documented).
    if twin.fill_finish_resources:
        usable_ff = [n.id for n in nodes if platform in n.capacity.platforms_installed
                     and n.capacity.fill_finish_capacity_per_day and n.id not in down_all_horizon]
        if not usable_ff:
            unavailable += [r for r in twin.fill_finish_resources if r not in unavailable]
    shocks ={s.material: s.lead_time_multiplier for s in scenario.material_shocks}
    for resource, category in sorted(twin.material_resources.items()):
        if category in shocks:
            multipliers[resource] = shocks[category]
    activities = [
        a.model_copy(update={"duration_days": a.duration.sample(streams.stream(f"duration:{a.activity_id}")),
                             "duration": None}) if a.duration is not None else a
        for a in graph.activities
    ]
    return graph.model_copy(update={"activities": activities}), ResourceState(unavailable=unavailable, multipliers=multipliers), slots


def _chain_resources(graph: ActivityGraph, state: ResourceState, chain: Sequence[str]) -> List[str]:
    by_id, used = graph.by_id(), set()
    for aid in chain:
        for requirement in by_id[aid].requires:
            options = [r for r in requirement.any_of if state.available(r)]
            if options:
                used.add(min(options, key=lambda r: (state.multiplier(r), r)))
    return sorted(used)


def run_replicate(arm: ArmConfig, replicate: int, ctx: dict, stratum: Optional[dict]) -> Tuple[dict, float]:
    base_seed = ctx["base_seed"]
    streams = RandomStreams(base_seed, replicate)
    nodes = compose_arm(arm, ctx["archetypes"], streams)
    draws = {n.id: sample_parameters(n, streams) for n in nodes}
    force = {}
    if stratum is not None:
        force = {"force_archetype": stratum["archetype"],
                 "force_offline_count": forced_offline_count(ctx["axes"], stratum["offline"], base_seed, replicate)}
    scenario, _truth = generate_scenario(ctx["axes"], base_seed, replicate, [n.id for n in nodes], **force)
    started = time.perf_counter()
    # The negotiation draws no random numbers, so running it first leaves every stream unchanged.
    behaviour: BehaviourConfig = ctx["behaviour"]
    disrupted = set(scenario.network_state.offline_nodes) | set(scenario.network_state.degraded_connectivity)
    negotiation = reachable_capacity(nodes, draws, disrupted, arm.envelope or behaviour.default_envelope,
                                     ctx["policy"], behaviour.agreement_window_days)
    site_nodes, gated_out = gate_sites(nodes, negotiation) if arm.negotiation_gates_sites else (nodes, [])
    reservation = None
    if (arm.fill_finish_reserved_share is not None or arm.fill_finish_activation_lag
            or arm.fill_finish_reserved_failure or arm.fill_finish_reserved_common_cause):
        # opt-in; draws use their own named streams. Lag or failure without a share treats every node as reserved.
        share = 1.0 if arm.fill_finish_reserved_share is None else arm.fill_finish_reserved_share
        reservation = FillFinishReservation(
            reserved_nodes=reserved_fill_finish_nodes(site_nodes, share, streams),
            lead_time=ctx["ff_reservation"].acquisition_lead_time_days, clock=arm.fill_finish_lead_time_clock,
            activation_lag=(ctx["ff_reservation"].activation_lag_days if arm.fill_finish_activation_lag else None),
            reserved_failure_probability=arm.fill_finish_reserved_failure or 0.0,
            reserved_backups=arm.fill_finish_reserved_backups,
            reserved_common_cause_probability=arm.fill_finish_reserved_common_cause or 0.0)
    network = None
    authorisation = ctx["authorisation"] if arm.authorisation_step else None
    site_licensure = ctx["site_licensure"] if arm.site_licensure_step else None
    if arm.programmes > 1:
        network = simulate_programmes(scenario, site_nodes, draws, ctx["graph"], ctx["twin"], ctx["att"], streams,
                                      programmes=arm.programmes, platforms=arm.programme_platforms,
                                      observe_planner=ctx["observe_planner"],
                                      allocation_policy=arm.allocation_policy, allocation=ctx["allocation"],
                                      lot_fill_finish_contention=arm.lot_fill_finish_contention,
                                      authorisation=authorisation, fill_finish_reservation=reservation,
                                      site_licensure=site_licensure)
        timeline = network.programmes[0]  # top-level fields describe programme 1 (first to bind under fixed_priority)
    else:
        timeline = simulate_response(scenario, site_nodes, draws, ctx["graph"], ctx["twin"], ctx["att"], streams,
                                     observe_planner=ctx["observe_planner"], authorisation=authorisation,
                                     fill_finish_reservation=reservation, site_licensure=site_licensure)
    graph_r, state, slots = static_view(scenario, site_nodes, draws, ctx["graph"], ctx["twin"],
                                        RandomStreams(base_seed, replicate))
    bound_ff = timeline.fill_finish_node
    fill_ids = fill_finish_activity_ids(graph_r, ctx["twin"].fill_finish_resources)
    bound_failed = (reservation is not None and bound_ff is not None
                    and bound_ff in reservation.reserved_nodes
                    and reserved_fill_finish_node_fails(
                        bound_ff, reservation.reserved_failure_probability,
                        RandomStreams(streams.base_seed, streams.replicate),
                        region=next(n.region for n in site_nodes if n.id == bound_ff),
                        common_cause_probability=reservation.reserved_common_cause_probability))
    if reservation is not None and bound_ff is not None and (
            bound_ff not in reservation.reserved_nodes or bound_failed):
        # A fresh stream reproduces the network model's one draw of this node's lead time.
        # Sampling ``streams`` again would take a second value.
        lead = reservation.lead_time.sample(
            RandomStreams(streams.base_seed, streams.replicate).stream(fill_finish_lead_stream(bound_ff)))
        graph_r = apply_fill_finish_acquisition(graph_r, state, lead, reservation.clock, fill_ids)
    elif (reservation is not None and bound_ff is not None and bound_ff in reservation.reserved_nodes
          and reservation.activation_lag is not None):
        wait = reservation.activation_lag.sample(
            RandomStreams(streams.base_seed, streams.replicate).stream(fill_finish_activation_stream(bound_ff)))
        graph_r = apply_fill_finish_acquisition(graph_r, state, wait, reservation.clock, fill_ids,
                                                activity_id=FILL_FINISH_ACTIVATION)
    path = solve(graph_r, state)
    spofs = spof_sweep(graph_r, state, window_days=ctx["window_days"], degradations=arm.spof_degradations or None)
    elapsed = time.perf_counter() - started
    milestones = sorted(ctx["graph"].milestones)
    spof_by = {m: sorted({s.resource for s in spofs if s.milestone == m}) for m in milestones}
    row = {
        "replicate": replicate,
        "stratum": stratum["key"] if stratum else None,
        "scenario_id": scenario.scenario_id,
        "pathogen_archetype": scenario.pathogen.archetype,
        "offline_on_day0": len(scenario.network_state.offline_schedule),
        "platform": timeline.selected_platform.value,
        "site_node": timeline.site_node,
        "fill_finish_node": timeline.fill_finish_node,
        "site_slots": slots,
        "milestones": {m: metrics.rnd(timeline.milestones.get(m)) for m in milestones},
        "doses_by_day_100": metrics.rnd(network.doses_by_day(ctx["window_days"], 1) if network is not None
                                        else timeline.doses_by_day(ctx["window_days"])),
        "lots_by_day_100": sum(1 for lot in timeline.lots if lot.release_day <= ctx["window_days"] + 1e-9),
        "blockers": len(timeline.blockers),
        "gap_incidents": len((network or timeline).gap_incidents),
        "bottlenecks": {m: _chain_resources(graph_r, state, path.milestones[m].critical_chain)
                        if path.milestones[m].feasible else [] for m in milestones},
        "critical_activities": {m: list(path.milestones[m].critical_chain) for m in milestones},
        "spof": spof_by,
        "baseline_not_attributable": [m for m in milestones if not path.milestones[m].feasible
                                      or path.milestones[m].days > ctx["window_days"]],
        "negotiation": negotiation,
    }
    if arm.negotiation_gates_sites:  # only on gated arms, so ungated reports keep their exact bytes
        row["sites_gated_out"] = len(gated_out)
        row["gated_out_nodes"] = gated_out
    if authorisation is not None:  # only with the opt-in authorisation step, so other reports keep their bytes
        row["milestones"][AUTHORISATION_MILESTONE] = metrics.rnd(timeline.milestones.get(AUTHORISATION_MILESTONE))
        site = next((n for n in site_nodes if n.id == timeline.site_node), None)
        row["authorisation_pathway"] = None if site is None else authorisation.pathway(site.archetype)
    if site_licensure is not None:  # only with the opt-in site-licensure step, so other reports keep their bytes
        for name in (licensure.LICENSURE_MILESTONE, licensure.SUPPLY_MILESTONE):
            row["milestones"][name] = metrics.rnd(timeline.milestones.get(name))
        site = next((n for n in site_nodes if n.id == timeline.site_node), None)
        row["site_licensure_pathway"] = None if site is None else site_licensure.pathway(site.archetype)
        doses = (network.doses_by_day(ctx["window_days"], 1) if network is not None
                 else timeline.doses_by_day(ctx["window_days"]))
        row["supply_doses_by_day_100"] = metrics.rnd(licensure.supply_doses(
            doses, timeline.milestones.get(licensure.LICENSURE_MILESTONE), ctx["window_days"]))
    if reservation is not None:  # only when opted in, so default reports keep their bytes
        row["fill_finish_reservation"] = fill_finish_reservation_row(
            site_nodes, reservation, timeline.fill_finish_node,
            bound_failed=bound_failed if (reservation.reserved_failure_probability > 0
                                          or reservation.reserved_common_cause_probability > 0) else None,
            spare=(programme_spare_counts(timeline) if network is not None
                   else spare_reservation_counts(timeline, fill_ids, reservation.reserved_backups))
            if reservation.reserved_backups else None)
    if network is not None:  # only with several programmes, so single-programme reports keep their bytes
        spare_contention = bool(reservation is not None and reservation.reserved_backups)
        row["programmes"] = [programme_row(network, prog.programme, milestones, ctx["window_days"],
                                           spare_contention=spare_contention)
                             for prog in network.programmes]
    return row, elapsed


def programme_spare_counts(prog) -> dict:
    """One programme's held-spare count under multi-programme contention (#165).

    The network model held the spares from Day 0, so the counts it recorded
    on the programme timeline are the actual held spares (fewer than N when
    the reserved pool ran out) and their unused node-days.
    """
    return {"spare_reservations_held": prog.spare_reservations_held,
            "spare_reserved_node_days_unused": metrics.rnd(prog.spare_reserved_node_days_unused)}


def spare_reservation_counts(timeline, fill_ids: Sequence[str], backups: int) -> dict:
    """Physical spare-reservation count for one replicate (option D, #163); never priced.

    ``spare_reservations_held`` is N, the backup reservations held per
    programme. ``spare_reserved_node_days_unused`` counts, for each held spare
    not used for a fill, the days from day 0 to the programme's first fill
    (the first fill-finish activity's start), or to the horizon when there
    is no fill: reserved capacity is reserved in advance, so it is held from
    the start of the run, not from binding (which happens only when the fill
    step is ready). A spare that activated as the backup and took the first
    fill is used, so it contributes nothing; a spare that activated but
    never filled, and spares never tried, count for the whole span.
    """
    starts = [timeline.activities[a].start_day for a in fill_ids
              if a in timeline.activities and timeline.activities[a].start_day is not None]
    first_fill = min(starts) if starts else None
    used = 1 if first_fill is not None and any(
        e.type == "fill_finish_backup" and not e.detail.startswith("P")
        for e in timeline.events) else 0
    end = first_fill if first_fill is not None else float(timeline.until_day)
    span = max(0.0, end)  # from day 0: the spares are held from the start of the run
    return {"spare_reservations_held": backups,
            "spare_reserved_node_days_unused": metrics.rnd(max(0, backups - used) * span)}


def fill_finish_reservation_row(nodes: Sequence[VirtualPartner], reservation: FillFinishReservation,
                                bound: Optional[str], bound_failed: Optional[bool] = None,
                                spare: Optional[dict] = None) -> dict:
    """Per-replicate reservation record: fill-finish nodes eligible and reserved, and whether programme 1's was.

    ``bound_node_failed_activation`` is written only when the failure lever is
    on, so reports at P = 0 keep their bytes. The spare-reservation counts
    are written only when backups are on, so reports at N = 0 keep theirs.
    """
    row = {"eligible_nodes": sum(1 for n in nodes if n.capacity.fill_finish_capacity_per_day),
           "reserved_nodes": len(reservation.reserved_nodes),
           "bound_node_reserved": None if bound is None else bound in reservation.reserved_nodes}
    if bound_failed is not None:
        row["bound_node_failed_activation"] = None if bound is None else bound_failed
    if spare is not None:
        row.update(spare)
    return row


def programme_row(network: NetworkTimeline, index: int, milestones: Sequence[str], window: int,
                  spare_contention: bool = False) -> dict:
    """One programme's per-replicate record (``index`` is 1-based).

    ``spare_contention`` (several programmes with reserved backups, #165)
    adds the held-spare counts and spare-contention wait; without it the row
    is exactly as before.
    """
    prog = network.programmes[index - 1]
    row = {
        "programme": prog.programme,
        "platform": prog.selected_platform.value,
        "site_node": prog.site_node,
        "fill_finish_node": prog.fill_finish_node,
        "milestones": {m: metrics.rnd(prog.milestones.get(m)) for m in milestones},
        "doses_by_day_100": metrics.rnd(network.doses_by_day(window, index)),
        "lots_by_day_100": sum(1 for lot in prog.lots if lot.release_day <= window + 1e-9),
        "blockers": len(prog.blockers),
        "contention_blockers": sum(1 for b in prog.blockers if "(contention:" in b),
        "contention_wait_days": metrics.rnd(prog.contention_wait_days),
        "lot_contention_wait_days": metrics.rnd(prog.lot_contention_wait_days),
    }
    if spare_contention:
        row.update(programme_spare_counts(prog))
        row["spare_contention_wait_days"] = metrics.rnd(prog.spare_contention_wait_days)
    return row


# -- aggregation ------------------------------------------------------------------
def replicate_weights(rows: Sequence[dict], strata: Dict[str, dict]) -> List[float]:
    if not strata:
        return [1.0 / len(rows)] * len(rows)
    counts: Dict[str, int] = {}
    for row in rows:
        counts[row["stratum"]] = counts.get(row["stratum"], 0) + 1
    return [strata[r["stratum"]]["probability"] / counts[r["stratum"]] for r in rows]


def summarise_arm(rows: Sequence[dict], weights: Sequence[float], horizon: int, window: int,
                  milestones: Sequence[str], gates_sites: bool = False,
                  allocation_policy: str = DEFAULT_ALLOCATION_POLICY,
                  authorisation_window: Optional[int] = None) -> dict:
    out = {m: metrics.duration_summary([r["milestones"][m] for r in rows], weights, horizon, window) for m in milestones}
    doses = [r.get("doses_by_day_100") for r in rows]
    if any(d is None for d in doses):
        out["doses_by_day_100"] = metrics.not_modelled(
            "The network model's twin config does not model lots; no dose count is reported.")
    else:
        out["doses_by_day_100"] = dict(
            metrics.quantity_summary(doses, weights),
            unit="illustrative_dose",
            window_day=window,
            lots=metrics.count_summary([r["lots_by_day_100"] for r in rows], weights),
            definition=("per replicate, illustrative doses in lots released by the network model on or before "
                        "the window day: the first GMP lot, then one lot per bottleneck interval (the bound site's "
                        "drug-substance run, or filling its batches at the fill-finish node), each lot being the "
                        "site's drug_substance_capacity_per_run illustrative batches times the registered "
                        "doses_per_illustrative_batch; zero when the first lot comes after the window. Single "
                        "programme, no contention, yield or lot failure; not a real dose count"))
    out["bottleneck_frequency"] = {
        "label": metrics.LABEL,
        "definition": "weighted share of replicates in which the resource is on the static critical chain",
        "resources": {m: metrics.frequency([r["bottlenecks"][m] for r in rows], weights) for m in milestones},
        "activities": {m: metrics.frequency([r["critical_activities"][m] for r in rows], weights) for m in milestones},
    }
    out["spof_frequency"] = {
        "label": metrics.LABEL,
        "definition": f"weighted share of replicates in which losing the resource breaks the {window}-day window",
        "window_days": window,
        "resources": {m: metrics.frequency([r["spof"][m] for r in rows], weights) for m in milestones},
        "baseline_not_attributable_share": {
            m: metrics.rnd(math.fsum(w for r, w in zip(rows, weights) if m in r["baseline_not_attributable"])
                           / math.fsum(weights), 4) for m in milestones},
    }
    out["blocking_count"] = metrics.count_summary([r["blockers"] for r in rows], weights)
    out["true_attested_gap_incidents"] = {
        "label": metrics.LABEL,
        "share_with_incident": metrics.rnd(math.fsum(w for r, w in zip(rows, weights) if r["gap_incidents"])
                                           / math.fsum(weights), 4),
        "count": metrics.count_summary([r["gap_incidents"] for r in rows], weights),
    }
    negotiation = [r["negotiation"] for r in rows]
    out["reachable_capacity_fraction"] = dict(
        metrics.fraction_summary([n["reachable_capacity_fraction"] for n in negotiation], weights),
        definition=("per replicate, illustrative drug-substance capacity of nodes that joined (rule-based "
                    "sharing-ladder policy, harness-validated) within the agreement window, over the capacity of "
                    "all nodes with drug-substance capacity; does not yet restrict the sites the network model uses"),
        nodes_joined=metrics.count_summary([n["nodes_joined_in_window"] for n in negotiation], weights),
        validator_overrides=dict(metrics.count_summary([n["validator_overrides"] for n in negotiation], weights),
                                 total=sum(n["validator_overrides"] for n in negotiation)),
        conditions_unmet_frequency=metrics.frequency([n["conditions_unmet"] for n in negotiation], weights),
    )
    if all("fill_finish_reachable_fraction" in n for n in negotiation):
        out["reachable_capacity_fraction"]["fill_finish"] = dict(
            metrics.fraction_summary([n["fill_finish_reachable_fraction"] for n in negotiation], weights),
            definition=("per replicate, illustrative fill-finish capacity of nodes that joined within the agreement "
                        "window over that of all nodes with fill-finish capacity (fill-finish-only nodes negotiate "
                        "too)"))
    if gates_sites:  # ungated arms keep their pre-existing text and bytes
        reach = out["reachable_capacity_fraction"]
        reach["definition"] = (
            "per replicate, illustrative drug-substance capacity of nodes that joined (rule-based sharing-ladder "
            "policy, harness-validated) within the agreement window, over the capacity of all nodes with "
            "drug-substance capacity; this arm gates sites, so only joined nodes keep their drug-substance and "
            "fill-finish capacity for the network model and the static critical path")
        reach["sites_gated_out"] = metrics.count_summary([r["sites_gated_out"] for r in rows], weights)
    if rows and "authorisation_pathway" in rows[0]:  # opt-in authorisation step only
        out["authorisation"] = authorisation_summary(rows, weights, horizon, authorisation_window)
    if rows and "site_licensure_pathway" in rows[0]:  # opt-in site-licensure step only
        out["site_licensure"] = licensure.summary(rows, weights, horizon, window, metrics)
    if rows and "fill_finish_reservation" in rows[0]:  # opt-in reservation; absent otherwise
        res = [r["fill_finish_reservation"] for r in rows]
        bound = [(r, w) for r, w in zip(res, weights) if r["bound_node_reserved"] is not None]
        bound_total = math.fsum(w for _, w in bound)
        out["fill_finish_reservation"] = {
            "label": metrics.LABEL,
            "definition": ("per replicate, fill-finish nodes pre-reserved (each independently with the arm's "
                           "reserved share) out of those eligible; programme 1's bound node waits an acquisition "
                           "lead time unless reserved. share_bound_node_reserved is over replicates that bound one"),
            "reserved_nodes": metrics.count_summary([r["reserved_nodes"] for r in res], weights),
            "eligible_nodes": metrics.count_summary([r["eligible_nodes"] for r in res], weights),
            "share_bound_node_reserved": (metrics.rnd(math.fsum(w for r, w in bound if r["bound_node_reserved"])
                                                      / bound_total, 4) if bound_total else None),
        }
        if res and "bound_node_failed_activation" in res[0]:  # failure lever on only; P = 0 keeps its bytes
            failed = [(r, w) for r, w in zip(res, weights) if r["bound_node_failed_activation"] is not None]
            failed_total = math.fsum(w for _, w in failed)
            out["fill_finish_reservation"]["share_bound_node_failed_activation"] = (
                metrics.rnd(math.fsum(w for r, w in failed if r["bound_node_failed_activation"]) / failed_total, 4)
                if failed_total else None)
        if res and "spare_reservations_held" in res[0]:  # backups on only; N = 0 keeps its bytes
            total_w = math.fsum(weights)
            contention = bool(rows and "programmes" in rows[0]
                              and "spare_reservations_held" in rows[0]["programmes"][0])
            out["fill_finish_reservation"]["spare_reservations_held"] = (
                metrics.rnd(math.fsum(w * r["spare_reservations_held"] for r, w in zip(res, weights)) / total_w, 4)
                if contention else res[0]["spare_reservations_held"])
            out["fill_finish_reservation"]["spare_reserved_node_days_unused"] = metrics.rnd(
                math.fsum(w * r["spare_reserved_node_days_unused"] for r, w in zip(res, weights)) / total_w, 4)
            out["fill_finish_reservation"]["spare_cost_definition"] = (
                "physical count only, never priced: spare_reservations_held is the weighted mean number of "
                "backup reservations programme 1 actually held from day 0 under multi-programme contention "
                "(#165; up to N, fewer when the reserved pool ran out); spare_reserved_node_days_unused is "
                "the weighted mean, per replicate, of days held spare nodes were reserved but not used for "
                "a fill, counted from day 0 to the programme's first fill (or the horizon if there is "
                "none), when the spares are released. A held spare is out of the pool other programmes can "
                "bind, so the capacity cost to other programmes is modelled in their days "
                "(spare_contention_wait_days per programme); any monetary cost is not"
                if contention else
                "physical count only, never priced (option D): spare_reservations_held is the number of backup "
                "reservations held per programme (= N); spare_reserved_node_days_unused is the weighted mean, "
                "per replicate, of days held spare nodes were reserved but not used for a fill, counted from "
                "day 0 (reserved capacity is held from the start of the run) to the programme's first fill "
                "(or the horizon if there is none). The cost of holding "
                "the spare reservations is not modelled")
    if rows and "programmes" in rows[0]:  # several programmes; absent otherwise, so old reports keep their bytes
        out["programmes"] = summarise_programmes(rows, weights, horizon, window, milestones, allocation_policy)
        if "definition" in out["doses_by_day_100"]:
            out["doses_by_day_100"]["definition"] = out["doses_by_day_100"]["definition"].replace(
                "Single programme, no contention, yield or lot failure",
                "Programme 1 of several competing for sites (see programmes); no yield or lot failure")
    return out


AUTHORISATION_DEFINITION = (
    "per replicate (programme 1), the day the network model's opt-in authorisation step authorises the product: the "
    "EUA-dossier day plus the sampled review_time_days of the bound drug-substance site's archetype (independent "
    "first review), or, for an archetype on the reliance pathway, the dossier day plus a programme-level reference "
    "authority's independent first review plus the site's review_time_days read as the reliance review. Null when "
    "not reached by the horizon. Illustrative; not a forecast of any real regulatory decision")


def authorisation_summary(rows: Sequence[dict], weights: Sequence[float], horizon: int, window: int) -> dict:
    """Distribution of the opt-in authorisation milestone, with the share within its registered window."""
    summary = metrics.duration_summary([r["milestones"][AUTHORISATION_MILESTONE] for r in rows], weights, horizon,
                                       window)
    return {
        "label": metrics.LABEL,
        "definition": AUTHORISATION_DEFINITION,
        "window_days": window,
        "share_authorised_within_window": summary["fraction_within_window"],
        AUTHORISATION_MILESTONE: summary,
        "pathway_frequency": metrics.frequency([[r["authorisation_pathway"]] if r["authorisation_pathway"] else []
                                                for r in rows], weights),
    }


PROGRAMMES_DEFINITION = (
    "several programmes, in fixed priority order, each run the reference activity graph on its own platform over "
    "the same synthetic nodes. A drug-substance site is held by one programme's set-up campaign (from binding to "
    "its last site-bound step) and runs one programme's follow-on lot at a time; a fill-finish node is held by one "
    "programme's fill-finish step at a time. Binding skips nodes held by another programme (attested status, then "
    "fit, then id); a programme with none free waits. contention_wait_days counts days on which a programme's "
    "set-up work was ready but blocked only by another programme; lot_contention_wait_days the same for its "
    "follow-on lots. The arm's top-level metrics describe programme 1. Illustrative, not real capacity")


def _primary(milestones: Sequence[str]) -> str:
    return PRIMARY_MILESTONE if PRIMARY_MILESTONE in milestones else sorted(milestones)[0]


def programmes_definition(allocation_policy: str = DEFAULT_ALLOCATION_POLICY,
                          spare_contention: bool = False) -> str:
    """The programmes block's definition; unchanged text under the default policy, so old reports keep their bytes.

    ``spare_contention`` (#165) appends the held-spare rule; without it the
    text is exactly as before.
    """
    text = PROGRAMMES_DEFINITION
    if allocation_policy != DEFAULT_ALLOCATION_POLICY:
        text = text.replace(
            "several programmes, in fixed priority order,",
            f"several programmes, binding contested nodes under the {allocation_policy} allocation policy,")
    if spare_contention:
        text = text.replace(
            " Illustrative, not real capacity",
            ". With reserved backups, each programme also holds up to N reserved spare fill-finish nodes "
            "from day 0, out of the pool other programmes can bind, released at the holder's first fill; "
            "spare_reservations_held and spare_reserved_node_days_unused count them per programme (day 0 "
            "to first fill or horizon, a spare that took the fill excluded) and "
            "spare_contention_wait_days counts days a programme's fill step was ready but it could not "
            "bind while an eligible node was another programme's held spare. The capacity cost to other "
            "programmes is modelled in their days; any monetary cost is not. "
            "Illustrative, not real capacity")
    return text


def summarise_programmes(rows: Sequence[dict], weights: Sequence[float], horizon: int, window: int,
                         milestones: Sequence[str], allocation_policy: str = DEFAULT_ALLOCATION_POLICY) -> dict:
    """Per-programme and aggregate metrics of a multi-programme arm."""
    count = len(rows[0]["programmes"])
    primary = _primary(milestones)
    total = math.fsum(weights)
    lots_modelled = all(p["doses_by_day_100"] is not None for r in rows for p in r["programmes"])
    per = []
    for i in range(count):
        progs = [r["programmes"][i] for r in rows]
        entry = {
            "programme": i + 1,
            "platform_frequency": metrics.frequency([[p["platform"]] for p in progs], weights),
            "milestones": {m: metrics.duration_summary([p["milestones"][m] for p in progs], weights, horizon, window)
                           for m in milestones},
            "contention_wait_days": metrics.quantity_summary([p["contention_wait_days"] for p in progs], weights),
            "lot_contention_wait_days": metrics.quantity_summary([p["lot_contention_wait_days"] for p in progs],
                                                                 weights),
            "share_with_contention_blocker": metrics.rnd(
                math.fsum(w for p, w in zip(progs, weights) if p["contention_blockers"]) / total, 4),
        }
        if lots_modelled:
            entry["doses_by_day_100"] = dict(metrics.quantity_summary([p["doses_by_day_100"] for p in progs], weights),
                                             unit="illustrative_dose")
        if progs and "spare_reservations_held" in progs[0]:  # spare contention only (#165)
            entry["spare_reservations_held"] = metrics.quantity_summary(
                [p["spare_reservations_held"] for p in progs], weights)
            entry["spare_reserved_node_days_unused"] = metrics.quantity_summary(
                [p["spare_reserved_node_days_unused"] for p in progs], weights)
            entry["spare_contention_wait_days"] = metrics.quantity_summary(
                [p["spare_contention_wait_days"] for p in progs], weights)
        per.append(entry)

    def last_first_lot(r):
        days = [p["milestones"][primary] for p in r["programmes"]]
        return None if any(d is None for d in days) else max(days)

    aggregate = {
        "share_of_programmes_within_window": dict(
            metrics.fraction_summary([sum(1 for p in r["programmes"] if p["milestones"][primary] is not None
                                          and p["milestones"][primary] <= window) / count for r in rows], weights),
            definition=f"per replicate, the share of programmes whose {primary} is on or before day {window}"),
        "all_programmes_" + primary: dict(
            metrics.duration_summary([last_first_lot(r) for r in rows], weights, horizon, window),
            definition=f"per replicate, the latest {primary} across programmes (null when any is not reached)"),
        "contention_wait_days_total": metrics.quantity_summary(
            [math.fsum(p["contention_wait_days"] for p in r["programmes"]) for r in rows], weights),
        "lot_contention_wait_days_total": metrics.quantity_summary(
            [math.fsum(p["lot_contention_wait_days"] for p in r["programmes"]) for r in rows], weights),
    }
    if lots_modelled:
        aggregate["doses_by_day_100_total"] = dict(
            metrics.quantity_summary([math.fsum(p["doses_by_day_100"] for p in r["programmes"]) for r in rows],
                                     weights), unit="illustrative_dose")
    spare_contention = bool(rows and rows[0]["programmes"]
                            and "spare_reservations_held" in rows[0]["programmes"][0])
    if spare_contention:  # network totals of the held spares and their wait (#165)
        aggregate["spare_reservations_held_total"] = metrics.quantity_summary(
            [math.fsum(p["spare_reservations_held"] for p in r["programmes"]) for r in rows], weights)
        aggregate["spare_reserved_node_days_unused_total"] = metrics.quantity_summary(
            [math.fsum(p["spare_reserved_node_days_unused"] for p in r["programmes"]) for r in rows], weights)
        aggregate["spare_contention_wait_days_total"] = metrics.quantity_summary(
            [math.fsum(p["spare_contention_wait_days"] for p in r["programmes"]) for r in rows], weights)
    return {"label": metrics.LABEL, "count": count,
            "definition": programmes_definition(allocation_policy, spare_contention),
            "per_programme": per, "aggregate": aggregate}


def compare_programmes(base_rows: Sequence[dict], other_rows: Sequence[dict], weights: Sequence[float],
                       milestones: Sequence[str]) -> dict:
    """Paired differences (other minus base) per programme and in aggregate, for arms with the same count."""
    count = len(base_rows[0]["programmes"])
    lots_modelled = all(p["doses_by_day_100"] is not None
                        for rows in (base_rows, other_rows) for r in rows for p in r["programmes"])
    per = []
    for i in range(count):
        b = [r["programmes"][i] for r in base_rows]
        o = [r["programmes"][i] for r in other_rows]
        entry = {
            "programme": i + 1,
            "milestones": {m: metrics.paired_difference([p["milestones"][m] for p in b],
                                                        [p["milestones"][m] for p in o], weights) for m in milestones},
            "contention_wait_days": metrics.paired_quantity_difference(
                [p["contention_wait_days"] for p in b], [p["contention_wait_days"] for p in o], weights),
        }
        if lots_modelled:
            entry["doses_by_day_100"] = dict(metrics.paired_quantity_difference(
                [p["doses_by_day_100"] for p in b], [p["doses_by_day_100"] for p in o], weights),
                unit="illustrative_dose")
        per.append(entry)
    out = {"label": metrics.LABEL, "count": count, "common_random_numbers": True, "per_programme": per,
           "contention_wait_days_total": metrics.paired_quantity_difference(
               [math.fsum(p["contention_wait_days"] for p in r["programmes"]) for r in base_rows],
               [math.fsum(p["contention_wait_days"] for p in r["programmes"]) for r in other_rows], weights)}
    if lots_modelled:
        out["doses_by_day_100_total"] = dict(metrics.paired_quantity_difference(
            [math.fsum(p["doses_by_day_100"] for p in r["programmes"]) for r in base_rows],
            [math.fsum(p["doses_by_day_100"] for p in r["programmes"]) for r in other_rows], weights),
            unit="illustrative_dose")
    return out


def run_experiment(arms: Sequence[ArmConfig], base_seed: int, n: int, *, sampling: str = "stratified",
                   batch: Optional[int] = None, tolerance_days: float = 2.0, early_stop: bool = True,
                   observe_planner: bool = False, axes: Optional[ScenarioAxes] = None,
                   twin: Optional[TwinConfig] = None, att: Optional[AttestationConfig] = None,
                   archetypes: Optional[Dict[str, PartnerArchetype]] = None, graph: Optional[ActivityGraph] = None,
                   register: Optional[Register] = None, check_register: bool = True,
                   ledger: Optional[EvidenceLedger] = None, run_id: Optional[str] = None,
                   behaviour: Optional[BehaviourConfig] = None,
                   behaviour_policy: Optional[object] = None,
                   allocation: Optional[AllocationConfig] = None,
                   assumption_set: Optional[AssumptionSet] = None,
                   authorisation: Optional[AuthorisationConfig] = None,
                   fill_finish_reservation: Optional[FillFinishReservationConfig] = None,
                   site_licensure: Optional[licensure.SiteLicensureConfig] = None) -> Tuple[dict, dict]:
    """Return ``(report, timing)``. ``report`` is deterministic in its inputs.

    ``assumption_set`` (opt-in) patches the archetype library and the graph
    before the run; its patched parameters must be registered under
    ``assumption_set.<name>.<id>``. ``fill_finish_reservation`` overrides the
    lead-time prior fixture; it is read only when an arm sets
    ``fill_finish_reserved_share``, ``fill_finish_activation_lag``, ``fill_finish_reserved_failure``,
    ``fill_finish_reserved_common_cause`` or ``fill_finish_reserved_backups`` (which needs a failure lever).

    ``authorisation`` overrides the authorisation-step inputs (default
    ``simulation/fixtures/authorisation_step.json``); they are read, registered
    and recorded only when an arm has ``authorisation_step``. ``site_licensure`` likewise overrides
    ``simulation/fixtures/site_licensure_step.json``, used only when an arm has ``site_licensure_step``.

    Unless ``check_register`` is false (sensitivity variants only), every
    parameter the run uses must be in the simulation register with an unchanged
    value; otherwise ``RegisterError`` names the parameters. With ``ledger``, the
    run and every replicate are appended to the evidence record as
    ``simulated`` rows, enough to rebuild the report with ``replay_report``.
    """
    if not arms:
        raise ValueError("at least one arm is required")
    if len({a.name for a in arms}) != len(arms):
        raise ValueError("arm names must be unique")
    if n < 1:
        raise ValueError("n must be at least 1")
    axes = axes or load_axes()
    twin = twin or load_twin_config()
    att = att or load_config()
    graph = graph or load_graph(twin.graph)
    library = archetypes or load_archetypes()
    if assumption_set is not None:
        library, graph = apply_assumption_set(assumption_set, library, graph)
    behaviour = behaviour or load_behaviour_config()
    used_archetypes = sorted({name for arm in arms for t in arm.tranches for name, c in t.items() if c > 0})
    missing = [a for a in used_archetypes if a not in library]
    if missing:
        raise ValueError(f"unknown archetypes: {missing}")
    # The allocation-policy inputs are used, and so must be registered, only when an arm reads them.
    uses_allocation = any(a.allocation_policy == "mission_priority" for a in arms)
    allocation = (allocation or load_allocation_config()) if uses_allocation else None
    # Likewise the authorisation-step inputs, only when an arm switches the step on.
    uses_authorisation = any(a.authorisation_step for a in arms)
    authorisation = (authorisation or load_authorisation_config()) if uses_authorisation else None
    if authorisation is not None and assumption_set is not None:
        authorisation = apply_authorisation(assumption_set, authorisation)
    # Likewise the fill-finish wait priors, only when an arm sets a reserved share or the activation lag.
    uses_reservation = any(a.fill_finish_reserved_share is not None or a.fill_finish_activation_lag
                           or a.fill_finish_reserved_failure or a.fill_finish_reserved_common_cause
                           for a in arms)
    ff_reservation = (fill_finish_reservation or load_fill_finish_reservation_config()) if uses_reservation else None
    # Likewise the site-licensure inputs, only when an arm switches the step on.
    uses_licensure = any(a.site_licensure_step for a in arms)
    site_licensure = (site_licensure or licensure.load_site_licensure_config()) if uses_licensure else None
    if site_licensure is not None and assumption_set is not None:
        site_licensure = apply_site_licensure(assumption_set, site_licensure)
    params = collect_parameters(axes, {a: library[a] for a in used_archetypes}, graph, twin, att, behaviour,
                                allocation=allocation, authorisation=authorisation,
                                fill_finish_reservation=ff_reservation, site_licensure=site_licensure)
    if assumption_set is not None:
        params = registered_parameters(params, assumption_set)
    if check_register:
        register = register or load_register()
        require_registered(register, params)
        counts = calibration_counts(register, params)
        uncalibrated = counts.get("uncalibrated", 0)
        confidence = {
            "level": "low" if uncalibrated else "not_assessed",
            "reason": (f"rests on {uncalibrated} of {len(params)} registered parameters that are uncalibrated"
                       if uncalibrated else "all parameters calibrated; validation protocol not yet run"),
        }
        register_info = {"sha256": register.sha256(), "parameters_used": len(params), "calibration": counts}
    else:
        confidence = {"level": "not_assessed", "reason": "register not checked (sensitivity variant)"}
        register_info = {"checked": False, "parameters_used": len(params)}
    policy = behaviour_policy or rule_policy(behaviour)
    if any(a.negotiation_gates_sites for a in arms) and policy_identity(policy).get("kind") != "rule_based":
        # Decision T1: a language-model persona's answers must never move a simulated milestone.
        raise ValueError("an arm with negotiation_gates_sites needs the rule-based behaviour policy; "
                         "language-model persona answers may not gate the sites of the network model")
    ctx = {
        "base_seed": base_seed, "axes": axes, "twin": twin, "att": att,
        "graph": graph, "archetypes": library, "observe_planner": observe_planner,
        "window_days": DEFAULT_WINDOW_DAYS, "behaviour": behaviour,
        "policy": policy, "allocation": allocation, "authorisation": authorisation,
        "ff_reservation": ff_reservation, "site_licensure": site_licensure,
    }
    strata_list = build_strata(axes) if sampling == "stratified" else []
    strata = {s["key"]: s for s in strata_list}
    if sampling == "stratified":
        batch = len(strata_list)
    elif sampling == "simple":
        batch = batch or 25
    else:
        raise ValueError("sampling must be 'stratified' or 'simple'")
    max_n = math.ceil(n / batch) * batch
    primary = PRIMARY_MILESTONE if PRIMARY_MILESTONE in ctx["graph"].milestones else sorted(ctx["graph"].milestones)[0]

    rows: Dict[str, List[dict]] = {a.name: [] for a in arms}
    seconds: Dict[str, List[float]] = {a.name: [] for a in arms}
    trace, previous, converged = [], None, False
    for start in range(0, max_n, batch):
        for replicate in range(start, start + batch):
            stratum = strata_list[replicate % len(strata_list)] if strata_list else None
            for arm in arms:
                row, elapsed = run_replicate(arm, replicate, ctx, stratum)
                rows[arm.name].append(row)
                seconds[arm.name].append(elapsed)
        current = {}
        for arm in arms:
            w = replicate_weights(rows[arm.name], strata)
            current[arm.name] = metrics.tail_quantiles([r["milestones"][primary] for r in rows[arm.name]], w)
        trace.append({"replicates": start + batch,
                      "arms": {k: {"p50": None if math.isinf(v[0]) else metrics.rnd(v[0]),
                                   "p90": None if math.isinf(v[1]) else metrics.rnd(v[1])} for k, v in current.items()}})
        if previous is not None and all(metrics.stable(previous[k], current[k], tolerance_days) for k in current):
            converged = True
            if early_stop:
                break
        else:
            converged = False
        previous = current

    raw = {
        "base_seed": base_seed, "sampling": sampling, "n": n, "max_n": max_n, "batch": batch,
        "tolerance_days": tolerance_days, "early_stop": early_stop, "converged": converged, "primary": primary,
        "observe_planner": observe_planner, "window_days": ctx["window_days"], "axes_sha256": axes_digest(axes),
        "graph_id": graph.graph_id, "milestones": sorted(graph.milestones), "twin": json.loads(twin.model_dump_json()),
        "behaviour": json.loads(behaviour.model_dump_json()),
        # Computed after every replicate, so a recording run reports the finished store.
        "behaviour_policy": policy_identity(ctx["policy"]),
        "register": register_info, "confidence": confidence, "trace": trace, "strata": strata_list,
        "arms": [arm_record(a, behaviour) for a in arms],
        "rows": rows,
    }
    if allocation is not None:  # only when an arm reads it, so other reports keep their bytes
        raw["allocation"] = json.loads(allocation.model_dump_json())
    if authorisation is not None:  # only when an arm uses the authorisation step
        raw["authorisation"] = json.loads(authorisation.model_dump_json())
    if ff_reservation is not None:  # only when an arm opts in, so default reports keep their bytes
        raw["fill_finish_reservation"] = json.loads(ff_reservation.model_dump_json())
    if site_licensure is not None:  # only when an arm uses the site-licensure step
        raw["site_licensure"] = json.loads(site_licensure.model_dump_json())
    if assumption_set is not None:  # only when a run opts in, so default reports keep their bytes
        raw["assumption_set"] = assumption_set.record(
            [p for p in params if p.startswith(f"assumption_set.{assumption_set.name}.")])
    report = assemble_report(raw)
    if ledger is not None:
        write_run(ledger, raw, report, run_id or uuid.uuid4().hex)
    timing = {
        "label": metrics.LABEL,
        "note": "Wall-clock seconds per replicate (network model, critical path and SPOF sweep). Machine-dependent; kept out of report.json so the report stays reproducible.",
        "observe_planner": observe_planner,
        "python": sys.version.split()[0],
        "arms": {name: {"replicates": len(s), "mean_seconds": round(sum(s) / len(s), 6),
                        "max_seconds": round(max(s), 6), "total_seconds": round(sum(s), 3),
                        "per_replicate_seconds": [round(x, 6) for x in s]} for name, s in seconds.items()},
    }
    return report, timing


def arm_record(arm: ArmConfig, behaviour: BehaviourConfig) -> dict:
    """The arm as recorded in the raw run and the report.

    ``negotiation_gates_sites`` is written only when true, so reports of
    ungated arms keep the bytes they had before the option existed; an absent
    key means false.
    """
    record = {"name": arm.name, "note": arm.note, "tranches": [dict(sorted(t.items())) for t in arm.tranches],
              "node_count": sum(sum(t.values()) for t in arm.tranches),
              "spof_degradations": dict(sorted(arm.spof_degradations.items())),
              "envelope": json.loads((arm.envelope or behaviour.default_envelope).model_dump_json())}
    if arm.negotiation_gates_sites:
        record["negotiation_gates_sites"] = True
    if arm.programmes > 1:  # likewise written only when several programmes compete
        record["programmes"] = arm.programmes
        if arm.programme_platforms is not None:
            record["programme_platforms"] = [p.value for p in arm.programme_platforms]
    if arm.allocation_policy != DEFAULT_ALLOCATION_POLICY:  # likewise written only for a non-default policy
        record["allocation_policy"] = arm.allocation_policy
    if arm.lot_fill_finish_contention:  # written only when opted in, keeping default reports byte-identical
        record["lot_fill_finish_contention"] = True
    if arm.authorisation_step:  # likewise written only when opted in
        record["authorisation_step"] = True
    if arm.fill_finish_reserved_share is not None:  # likewise written only when opted in
        record["fill_finish_reserved_share"] = arm.fill_finish_reserved_share
        record["fill_finish_lead_time_clock"] = arm.fill_finish_lead_time_clock
    if arm.fill_finish_activation_lag:  # written only when opted in, keeping default reports byte-identical
        record["fill_finish_activation_lag"] = True
        if arm.fill_finish_reserved_share is None:
            record["fill_finish_lead_time_clock"] = arm.fill_finish_lead_time_clock
    if arm.fill_finish_reserved_failure:  # P = 0 is off, so it writes nothing and keeps the bytes
        record["fill_finish_reserved_failure"] = arm.fill_finish_reserved_failure
        if arm.fill_finish_reserved_share is None and not arm.fill_finish_activation_lag:
            record["fill_finish_lead_time_clock"] = arm.fill_finish_lead_time_clock
    if arm.fill_finish_reserved_backups:  # N = 0 is off, so it writes nothing and keeps the bytes
        record["fill_finish_reserved_backups"] = arm.fill_finish_reserved_backups
    if arm.fill_finish_reserved_common_cause:  # Q = 0 is off, so it writes nothing and keeps the bytes
        record["fill_finish_reserved_common_cause"] = arm.fill_finish_reserved_common_cause
        if (arm.fill_finish_reserved_share is None and not arm.fill_finish_activation_lag
                and not arm.fill_finish_reserved_failure):
            record["fill_finish_lead_time_clock"] = arm.fill_finish_lead_time_clock
    if arm.site_licensure_step:  # likewise written only when opted in
        record["site_licensure_step"] = True
    return record


def policy_identity(policy) -> dict:
    """Which behaviour policy produced the negotiation results (recorded in the report)."""
    identity = getattr(policy, "identity", None)
    if callable(identity):
        return dict(identity(), malformed_responses=getattr(policy, "malformed", 0))
    return {"kind": "rule_based"}


def assemble_report(raw: dict) -> dict:
    """Build the report from the raw run record alone (used by both the run and its replay)."""
    strata = {st["key"]: st for st in raw["strata"]}
    rows = raw["rows"]
    horizon, window, milestones = raw["twin"]["until_day"], raw["window_days"], raw["milestones"]
    confidence = raw["confidence"]
    first = raw["arms"][0]["name"]
    arm_reports = []
    for arm in raw["arms"]:
        w = replicate_weights(rows[arm["name"]], strata)
        arm_reports.append(dict(
            arm, label=metrics.LABEL,
            metrics={k: dict(v, confidence=confidence)
                     for k, v in summarise_arm(rows[arm["name"]], w, horizon, window, milestones,
                                               arm.get("negotiation_gates_sites", False),
                                               arm.get("allocation_policy", DEFAULT_ALLOCATION_POLICY),
                                               raw.get("authorisation", {}).get("window_days")).items()},
            replicates=[dict(r, weight=metrics.rnd(wi, 8)) for r, wi in zip(rows[arm["name"]], w)],
        ))
    comparisons = []
    for arm in raw["arms"][1:]:
        w = replicate_weights(rows[first], strata)
        comparison = {
            "base": first, "other": arm["name"], "label": metrics.LABEL,
            "common_random_numbers": True, "confidence": confidence,
            "milestones": {m: metrics.paired_difference([r["milestones"][m] for r in rows[first]],
                                                        [r["milestones"][m] for r in rows[arm["name"]]], w)
                           for m in milestones},
        }
        if rows[first] and all(AUTHORISATION_MILESTONE in r["milestones"]
                               for r in (rows[first][0], rows[arm["name"]][0])):  # both arms use the step
            comparison["milestones"][AUTHORISATION_MILESTONE] = metrics.paired_difference(
                [r["milestones"][AUTHORISATION_MILESTONE] for r in rows[first]],
                [r["milestones"][AUTHORISATION_MILESTONE] for r in rows[arm["name"]]], w)
        if rows[first] and all("site_licensure_pathway" in r
                               for r in (rows[first][0], rows[arm["name"]][0])):  # both arms use the step
            comparison["site_licensure"] = licensure.paired(rows[first], rows[arm["name"]], w, metrics)
        base_doses = [r.get("doses_by_day_100") for r in rows[first]]
        other_doses = [r.get("doses_by_day_100") for r in rows[arm["name"]]]
        if None not in base_doses and None not in other_doses:  # absent in runs recorded before lots existed
            comparison["doses_by_day_100"] = dict(metrics.paired_quantity_difference(base_doses, other_doses, w),
                                                  unit="illustrative_dose")
        base_rows, other_rows = rows[first], rows[arm["name"]]
        if (base_rows and "programmes" in base_rows[0] and "programmes" in other_rows[0]
                and len(base_rows[0]["programmes"]) == len(other_rows[0]["programmes"])):
            comparison["programmes"] = compare_programmes(base_rows, other_rows, w, milestones)
        comparisons.append(comparison)
    report = {
        "label": metrics.LABEL,
        "provenance": "simulated",
        "rests_on_synthetic_nodes": True,
        "notice": "Synthetic, illustrative and uncalibrated. Not a forecast, not real capacity, authorizes nothing.",
        "register": raw["register"],
        "confidence": confidence,
        "config": {
            "base_seed": raw["base_seed"], "sampling": raw["sampling"], "replicates_requested": raw["n"],
            "replicates_max": raw["max_n"], "replicates_run": len(rows[first]), "batch_size": raw["batch"],
            "tolerance_days": raw["tolerance_days"], "early_stop": raw["early_stop"], "converged": raw["converged"],
            "primary_milestone": raw["primary"], "observe_planner": raw["observe_planner"], "window_days": window,
            "axes_sha256": raw["axes_sha256"], "graph_id": raw["graph_id"], "twin": raw["twin"],
            "behaviour": raw["behaviour"],
            "behaviour_policy": raw.get("behaviour_policy", {"kind": "rule_based"}),
        },
        "convergence_trace": raw["trace"],
        "strata": [dict(st, probability=metrics.rnd(st["probability"], 6),
                        replicates=sum(1 for r in rows[first] if r["stratum"] == st["key"]))
                   for st in raw["strata"]],
        "arms": arm_reports,
        "comparisons": comparisons,
    }
    if "allocation" in raw:  # mission_priority weights, recorded only when an arm used them
        report["config"]["allocation"] = raw["allocation"]
    if "authorisation" in raw:  # authorisation-step inputs, recorded only when an arm used the step
        report["config"]["authorisation"] = raw["authorisation"]
    if "fill_finish_reservation" in raw:  # wait priors, recorded only when an arm opted in
        report["config"]["fill_finish_reservation"] = raw["fill_finish_reservation"]
    if "site_licensure" in raw:  # site-licensure inputs, recorded only when an arm used the step
        report["config"]["site_licensure"] = raw["site_licensure"]
    if "assumption_set" in raw:  # opt-in alternative assumptions, recorded only when used
        report["config"]["assumption_set"] = raw["assumption_set"]
        report["notice"] += (f" Run under the opt-in assumption set {raw['assumption_set']['name']!r} "
                             f"({raw['assumption_set']['source']}): it informs priors and calibrates nothing.")
    return report


# -- evidence record ---------------------------------------------------------------
def write_run(ledger: EvidenceLedger, raw: dict, report: dict, run_id: str) -> str:
    """Append the run and its replicates as simulated rows, atomically."""
    header = {k: v for k, v in raw.items() if k != "rows"}
    header["run_id"] = run_id
    header["report_sha256"] = report_sha256(report)
    header["replicate_counts"] = {name: len(r) for name, r in raw["rows"].items()}
    with ledger.transaction():
        ledger.append("run", "simulated", header, scenario_id=f"battery:{run_id}", subject=run_id, record_id=run_id)
        for arm in raw["arms"]:
            for index, row in enumerate(raw["rows"][arm["name"]]):
                ledger.append("replicate", "simulated",
                              {"run_id": run_id, "arm": arm["name"], "index": index, "row": row},
                              scenario_id=row["scenario_id"], subject=run_id)
    return run_id


def replay_report(ledger: EvidenceLedger, run_id: str) -> dict:
    """Rebuild a run's report from the evidence record alone; raises if it does not match the recorded hash."""
    runs = ledger.rows("run", record_id=run_id)
    if not runs:
        raise ValueError(f"no run {run_id!r} in the evidence record")
    header = dict(runs[0].body)
    expected, counts = header.pop("report_sha256"), header.pop("replicate_counts")
    header.pop("run_id")
    collected: Dict[str, List[Tuple[int, dict]]] = {arm["name"]: [] for arm in header["arms"]}
    for rec in ledger.rows("replicate", subject=run_id):
        if rec.provenance != "simulated":
            raise ValueError(f"replicate row {rec.seq} is not simulated")
        collected[rec.body["arm"]].append((rec.body["index"], rec.body["row"]))
    rows: Dict[str, List[dict]] = {}
    for name, items in collected.items():
        ordered = sorted(items, key=lambda x: x[0])
        if [i for i, _ in ordered] != list(range(counts[name])):
            raise ValueError(f"replicates missing for arm {name!r}")
        rows[name] = [r for _, r in ordered]
    report = assemble_report(dict(header, rows=rows))
    if report_sha256(report) != expected:
        raise ValueError("replayed report does not match the recorded report hash")
    return report


def report_bytes(report: dict) -> bytes:
    return (json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8")


def report_sha256(report: dict) -> str:
    return sha256(report_bytes(report)).hexdigest()


# -- HTML -------------------------------------------------------------------------
def _table(caption: str, headers: Sequence[str], rows: Sequence[Sequence[object]], confidence: str = "") -> str:
    esc = html.escape
    head = "".join(f"<th>{esc(str(h))}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{esc('—' if c is None else str(c))}</td>" for c in row) + "</tr>"
                   for row in rows)
    flag = f' <span class="label">confidence: {esc(confidence)}</span>' if confidence else ""
    return (f'<table><caption>{esc(caption)} <span class="label">{esc(metrics.LABEL)}</span>{flag}</caption>'
            f"<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")


def _programmes_table(block: dict, cfg: dict, table) -> str:
    prim = cfg["primary_milestone"]
    rows = []
    for p in block["per_programme"]:
        d = p["milestones"][prim]
        doses = p.get("doses_by_day_100")
        rows.append([f"P{p['programme']}", d["p50"], d["p90"], d["fraction_within_window"],
                     None if doses is None else doses["p50"], p["contention_wait_days"]["mean"],
                     p["lot_contention_wait_days"]["mean"], p["share_with_contention_blocker"]])
    agg = block["aggregate"]
    total = agg.get("doses_by_day_100_total")
    rows.append(["All", agg["all_programmes_" + prim]["p50"], agg["all_programmes_" + prim]["p90"],
                 agg["share_of_programmes_within_window"]["mean"], None if total is None else total["p50"],
                 agg["contention_wait_days_total"]["mean"], agg["lot_contention_wait_days_total"]["mean"], None])
    return table(f"{block['count']} competing programmes ({prim}; All: latest across programmes, mean share "
                 f"within {cfg['window_days']} d, total doses, total waits)",
                 ["Programme", "p50", "p90", f"Share within {cfg['window_days']} d", "Doses by day 100 (p50)",
                  "Mean set-up contention wait (d)", "Mean lot contention wait (d)",
                  "Share with a contention blocker"], rows)


def _authorisation_tables(block: dict, cfg: dict, table) -> str:
    d = block[AUTHORISATION_MILESTONE]
    pathways = ", ".join(f"{k} {v:g}" for k, v in block["pathway_frequency"].items()) or "none"
    summary = table("Authorisation (opt-in step; — = beyond the horizon)",
                    ["Milestone", "p10", "p50", "p90", f"Share authorised within {block['window_days']} d",
                     f"Share not reached by day {cfg['twin']['until_day']}", "Pathway shares"],
                    [[AUTHORISATION_MILESTONE, d["p10"], d["p50"], d["p90"], block["share_authorised_within_window"],
                      d["fraction_not_reached_by_horizon"], pathways]])
    hist = table(f"Distribution of {AUTHORISATION_MILESTONE}", ["Days", "Weighted share"],
                 list(d["histogram"]["weighted_share"].items()))
    return summary + "\n" + hist


def render_html(report: dict) -> str:
    cfg = report["config"]
    conf = report["confidence"]["level"]

    def table(*args):
        return _table(*args, confidence=conf)

    parts = [f"<p>Base seed {cfg['base_seed']}, {cfg['replicates_run']} replicates per arm "
             f"({cfg['sampling']} sampling, converged: {'yes' if cfg['converged'] else 'no'}). "
             f"{html.escape(report['notice'])}</p>"]
    for arm in report["arms"]:
        m = arm["metrics"]
        gated = ", sites gated by the negotiation" if arm.get("negotiation_gates_sites") else ""
        if arm.get("allocation_policy"):
            gated += f", allocation policy {arm['allocation_policy']}"
        if "fill_finish_reserved_share" in arm:  # opt-in only, so default pages keep their bytes
            gated += (f", fill-finish reserved share {arm['fill_finish_reserved_share']:g} "
                      f"(lead time from {arm['fill_finish_lead_time_clock']})")
        if arm.get("fill_finish_activation_lag"):
            gated += ", fill-finish activation lag"
        if arm.get("fill_finish_reserved_failure"):
            gated += f", fill-finish reserved failure P={arm['fill_finish_reserved_failure']:g} (what-if)"
        if arm.get("fill_finish_reserved_backups"):
            gated += f", fill-finish reserved backups {arm['fill_finish_reserved_backups']}"
        if arm.get("fill_finish_reserved_common_cause"):
            gated += (f", fill-finish reserved common cause Q="
                      f"{arm['fill_finish_reserved_common_cause']:g} (what-if)")
        parts.append(f"<h2>{html.escape(arm['name'])} <small>{arm['node_count']} synthetic nodes{gated}</small></h2>")
        milestone_rows = []
        for name in sorted(k for k in m if k.startswith("days_to_")):
            d = m[name]
            milestone_rows.append([name, d["p10"], d["p50"], d["p90"], d["fraction_within_window"],
                                   d["fraction_not_reached_by_horizon"]])
        parts.append(table("Days to milestone (weighted; — = beyond the horizon)",
                            ["Milestone", "p10", "p50", "p90", f"Share within {cfg['window_days']} d",
                             f"Share not reached by day {cfg['twin']['until_day']}"], milestone_rows))
        for name in sorted(k for k in m if k.startswith("days_to_")):
            hist = m[name]["histogram"]["weighted_share"]
            parts.append(table(f"Distribution of {name}", ["Days", "Weighted share"], list(hist.items())))
        prim = cfg["primary_milestone"]
        parts.append(table(f"Bottleneck frequency ({prim})", ["Resource", "Share on critical chain"],
                            list(m["bottleneck_frequency"]["resources"][prim].items()) or [["none", 0]]))
        parts.append(table(f"Single-point-of-failure frequency ({prim})", ["Resource", "Share breaking the window"],
                            list(m["spof_frequency"]["resources"][prim].items()) or [["none", 0]]))
        summary_rows = [
            ["Mean blockers per replicate", m["blocking_count"]["mean"]],
            ["Max blockers", m["blocking_count"]["max"]],
            ["Share with a true/attested gap incident", m["true_attested_gap_incidents"]["share_with_incident"]],
            ["Illustrative doses by day 100 (p10 / p50 / p90)",
             m["doses_by_day_100"]["status"] if "status" in m["doses_by_day_100"] else
             f"{m['doses_by_day_100']['p10']:g} / {m['doses_by_day_100']['p50']:g} / {m['doses_by_day_100']['p90']:g}"],
            ["Mean reachable-capacity fraction (within the agreement window)", m["reachable_capacity_fraction"]["mean"]],
            ["Validator overrides (total)", m["reachable_capacity_fraction"]["validator_overrides"]["total"]],
        ]
        if arm.get("negotiation_gates_sites"):
            summary_rows.append(["Mean sites gated out by the negotiation (network model and critical path)",
                                 m["reachable_capacity_fraction"]["sites_gated_out"]["mean"]])
        parts.append(table("Blocking count and false readiness", ["Metric", "Value"], summary_rows))
        if "authorisation" in m:
            parts.append(_authorisation_tables(m["authorisation"], cfg, table))
        if "site_licensure" in m:
            parts.append(licensure.html_tables(m["site_licensure"], cfg, table))
        if "programmes" in m:
            parts.append(_programmes_table(m["programmes"], cfg, table))
    for comp in report["comparisons"]:
        rows = [[name, d["mean_difference_days"], d["std_error_days"], d["replicates_differing"],
                 d["replicates_reachability_changed"]] for name, d in comp["milestones"].items()]
        parts.append(f"<h2>{html.escape(comp['other'])} versus {html.escape(comp['base'])}</h2>")
        parts.append(table("Paired difference under common random numbers (other minus base)",
                            ["Milestone", "Mean difference (d)", "Std error (d)", "Replicates differing",
                             "Reachability changed"], rows))
        if "site_licensure" in comp:
            sl = comp["site_licensure"]
            parts.append(table("Paired difference, site-licensure step (other minus base)",
                                ["Milestone", "Mean difference (d)", "Std error (d)", "Replicates differing",
                                 "Reachability changed"],
                                [[name, sl[name]["mean_difference_days"], sl[name]["std_error_days"],
                                  sl[name]["replicates_differing"], sl[name]["replicates_reachability_changed"]]
                                 for name in (licensure.LICENSURE_MILESTONE, licensure.SUPPLY_MILESTONE)]))
        if "doses_by_day_100" in comp:
            d = comp["doses_by_day_100"]
            parts.append(table("Paired difference in illustrative doses by day 100 (other minus base)",
                                ["Mean difference", "Std error", "Replicates differing"],
                                [[d["mean_difference"], d["std_error"], d["replicates_differing"]]]))
        if "programmes" in comp:
            prim = cfg["primary_milestone"]
            rows = []
            for p in comp["programmes"]["per_programme"]:
                d = p["milestones"][prim]
                rows.append([f"P{p['programme']}", d["mean_difference_days"], d["replicates_reachability_changed"],
                             p["contention_wait_days"]["mean_difference"],
                             p.get("doses_by_day_100", {}).get("mean_difference")])
            parts.append(table(f"Paired difference per programme (other minus base; {prim})",
                                ["Programme", "Mean difference (d)", "Reachability changed",
                                 "Contention wait difference (d)", "Doses by day 100 difference"], rows))
    return TEMPLATE.read_text(encoding="utf-8").replace("__BODY__", "\n".join(parts))


# -- CLI ------------------------------------------------------------------------
def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Monte-Carlo over synthetic outbreak scenarios")
    parser.add_argument("--n", type=int, required=True, help="maximum replicates per arm (rounded up to a whole batch)")
    parser.add_argument("--base-seed", type=int, required=True)
    parser.add_argument("--arm", type=Path, action="append", required=True, help="arm config JSON; repeat for more arms")
    parser.add_argument("--sampling", choices=["stratified", "simple"], default="stratified")
    parser.add_argument("--batch", type=int, help="batch size under simple sampling (default 25)")
    parser.add_argument("--tolerance-days", type=float, default=2.0)
    parser.add_argument("--no-early-stop", action="store_true", help="run all --n replicates even after convergence")
    parser.add_argument("--observe-planner", action="store_true", help="also run the weekly planner observations (slow; T6)")
    parser.add_argument("--register", type=Path, help="simulation register (default simulation/register/register.json)")
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts/monte-carlo")
    parser.add_argument("--ledger", type=Path, help="append the run to this evidence record (SQLite)")
    parser.add_argument("--behaviour-store", type=Path,
                        help="use the language-model persona policy, replaying responses recorded in this store")
    parser.add_argument("--record-with-model", action="store_true",
                        help="with --behaviour-store: ask the live model for prompts missing from the store and "
                             "save them (needs `pip install .[llm]` and credentials); otherwise replay only")
    parser.add_argument("--programmes", type=int,
                        help=f"run every arm with this many competing programmes (1 to {MAX_PROGRAMMES}); "
                             "default: each arm's own setting (1 unless the arm file says otherwise)")
    parser.add_argument("--allocation-policy", choices=ALLOCATION_POLICIES,
                        help="run every arm under this allocation policy (who binds a contested node first); "
                             "default: each arm's own setting (fixed_priority unless the arm file says otherwise)")
    parser.add_argument("--lot-fill-finish-contention", action="store_true",
                        help="opt-in: follow-on lots also contend for fill-finish nodes (one lot at a time per node), "
                             "ordered by the active allocation policy")
    parser.add_argument("--authorisation-step", action="store_true",
                        help="opt-in: add the days_to_authorisation milestone (dossier plus the bound site's review, "
                             "or reliance on a reference authorisation; simulation/twin/authorisation.py)")
    parser.add_argument("--site-licensure-step", action="store_true",
                        help="opt-in: add days_to_site_licensure and days_to_first_supply_lot (approval of the bound "
                             "site before its lots go to supply; simulation/twin/site_licensure.py)")
    parser.add_argument("--fill-finish-reserved-share", type=float, metavar="S",
                        help="opt-in: run every arm with this expected share (0 to 1) of fill-finish nodes "
                             "pre-reserved; the others wait an acquisition lead time once bound "
                             "(simulation/fixtures/fill_finish_reservation.json; docs/literature-priors.md); "
                             "default: each arm's own setting (all capacity treated as pre-reserved)")
    parser.add_argument("--fill-finish-lead-time-clock", choices=FILL_FINISH_LEAD_TIME_CLOCKS,
                        help="with a reserved share or the activation lag: start the wait when the node is bound "
                             "(binding, the default) or at Day 0 (arrival)")
    parser.add_argument("--fill-finish-reserved-failure", type=float, metavar="P",
                        help="opt-in scenario lever: run every arm with this probability (0 to 1) that a reserved "
                             "fill-finish node fails to activate and waits the acquisition lead time like an "
                             "unreserved node; uncalibrated what-if, no published failure rate was found "
                             "(docs/literature-priors.md section 4); without a reserved share every node is "
                             "treated as reserved; default: each arm's own setting (never fails)")
    parser.add_argument("--fill-finish-reserved-backups", type=int, metavar="N",
                        help="opt-in mitigation: with --fill-finish-reserved-failure P, run every arm trying "
                             "up to N other reserved fill-finish nodes when the bound one fails to activate, "
                             "before waiting the acquisition lead time; spare reservations are counted "
                             "(held, and unused node-days), not priced, and their cost is not modelled "
                             "(docs/literature-priors.md section 4); default: each arm's own setting (no backup)")
    parser.add_argument("--fill-finish-reserved-common-cause", type=float, metavar="Q",
                        help="opt-in correlated-failure what-if: run every arm with this probability (0 to 1) "
                             "that an illustrative region's common cause fails every reserved fill-finish "
                             "node in it (one draw per region; a node fails if that draw or its own "
                             "--fill-finish-reserved-failure P draw fails, so same-region backups share "
                             "the common cause and other-region backups do not); uncalibrated what-if, no "
                             "published rate was found (docs/literature-priors.md section 4); without a "
                             "reserved share every node is treated as reserved; default: each arm's own "
                             "setting (no common cause)")
    parser.add_argument("--fill-finish-activation-lag", action="store_true",
                        help="opt-in: reserved fill-finish nodes wait an activation lag before their first fill "
                             "(simulation/fixtures/fill_finish_reservation.json; docs/literature-priors.md); "
                             "without a reserved share every node is treated as reserved")
    parser.add_argument("--assumption-set", metavar="NAME",
                        help="opt-in: run under a named alternative assumption set from "
                             "simulation/fixtures/assumption_sets/ (for example pandemic_observed; "
                             "see docs/literature-priors.md); default: the default fixtures")
    args = parser.parse_args(argv)
    if args.programmes is not None and not 1 <= args.programmes <= MAX_PROGRAMMES:
        parser.error(f"--programmes must be between 1 and {MAX_PROGRAMMES}")
    run_id = uuid.uuid4().hex
    ledger = None
    policy = store = None
    if args.record_with_model and not args.behaviour_store:
        parser.error("--record-with-model needs --behaviour-store")
    if args.behaviour_store:
        from simulation.behaviour.llm_policy import AnthropicRecorder, LLMBehaviourPolicy, ResponseStore
        store = ResponseStore.load(args.behaviour_store) if args.behaviour_store.exists() else ResponseStore()
        policy = LLMBehaviourPolicy(store, AnthropicRecorder(store.model) if args.record_with_model else None)
    try:
        arms = [load_arm(p) for p in args.arm]
        if args.programmes is not None:
            arms = [ArmConfig.model_validate(dict(a.model_dump(), programmes=args.programmes,
                                                  programme_platforms=None)) for a in arms]
        if args.allocation_policy is not None:
            arms = [a.model_copy(update={"allocation_policy": args.allocation_policy}) for a in arms]
        if args.lot_fill_finish_contention:
            arms = [a.model_copy(update={"lot_fill_finish_contention": True}) for a in arms]
        if args.authorisation_step:
            arms = [a.model_copy(update={"authorisation_step": True}) for a in arms]
        if args.site_licensure_step:
            arms = [a.model_copy(update={"site_licensure_step": True}) for a in arms]
        if (args.fill_finish_reserved_share is not None or args.fill_finish_lead_time_clock is not None
                or args.fill_finish_activation_lag or args.fill_finish_reserved_failure is not None
                or args.fill_finish_reserved_backups is not None
                or args.fill_finish_reserved_common_cause is not None):
            update = {}
            if args.fill_finish_reserved_share is not None:
                update["fill_finish_reserved_share"] = args.fill_finish_reserved_share
            if args.fill_finish_lead_time_clock is not None:
                update["fill_finish_lead_time_clock"] = args.fill_finish_lead_time_clock
            if args.fill_finish_activation_lag:
                update["fill_finish_activation_lag"] = True
            if args.fill_finish_reserved_failure is not None:
                update["fill_finish_reserved_failure"] = args.fill_finish_reserved_failure
            if args.fill_finish_reserved_backups is not None:
                update["fill_finish_reserved_backups"] = args.fill_finish_reserved_backups
            if args.fill_finish_reserved_common_cause is not None:
                update["fill_finish_reserved_common_cause"] = args.fill_finish_reserved_common_cause
            arms = [ArmConfig.model_validate(dict(a.model_dump(), **update)) for a in arms]
        register = load_register(args.register) if args.register else None
        aset = load_assumption_set(args.assumption_set) if args.assumption_set else None
        if args.ledger:
            args.ledger.parent.mkdir(parents=True, exist_ok=True)
            ledger = EvidenceLedger(args.ledger)
        report, timing = run_experiment(arms, args.base_seed, args.n, sampling=args.sampling, batch=args.batch,
                                        tolerance_days=args.tolerance_days, early_stop=not args.no_early_stop,
                                        observe_planner=args.observe_planner, register=register,
                                        ledger=ledger, run_id=run_id, behaviour_policy=policy,
                                        assumption_set=aset)
    except (ValueError, LookupError) as exc:
        parser.error(str(exc))
    finally:
        if ledger is not None:
            ledger.close()
        if store is not None and args.record_with_model:
            store.save(args.behaviour_store)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "report.json").write_bytes(report_bytes(report))
    (args.out / "timing.json").write_text(json.dumps(timing, indent=2) + "\n", encoding="utf-8")
    (args.out / "report.html").write_text(render_html(report), encoding="utf-8")
    cfg = report["config"]
    print(f"{metrics.LABEL}")
    print(f"  {cfg['replicates_run']} replicates per arm, converged: {cfg['converged']}, report sha256 {report_sha256(report)[:16]}")
    if "assumption_set" in cfg:
        print(f"  assumption set {cfg['assumption_set']['name']} (opt-in; {cfg['assumption_set']['source']}): "
              f"{len(cfg['assumption_set']['patched_parameters'])} patched parameters used")
    for arm in report["arms"]:
        d = arm["metrics"][cfg["primary_milestone"]]
        t = timing["arms"][arm["name"]]
        print(f"  {arm['name']}: {cfg['primary_milestone']} p50 {d['p50']} p90 {d['p90']}, "
              f"share within {cfg['window_days']} d {d['fraction_within_window']}, {t['mean_seconds'] * 1000:.1f} ms/replicate")
        reach = arm["metrics"]["reachable_capacity_fraction"]
        gated = f", sites gated out mean {reach['sites_gated_out']['mean']}" if arm.get("negotiation_gates_sites") else ""
        if arm.get("allocation_policy"):
            gated += f", allocation policy {arm['allocation_policy']}"
        if "fill_finish_reserved_share" in arm:
            gated += (f", fill-finish reserved share {arm['fill_finish_reserved_share']:g} "
                      f"(lead time from {arm['fill_finish_lead_time_clock']})")
        if arm.get("fill_finish_activation_lag"):
            gated += ", fill-finish activation lag"
        if arm.get("fill_finish_reserved_failure"):
            gated += f", fill-finish reserved failure P={arm['fill_finish_reserved_failure']:g} (what-if)"
        if arm.get("fill_finish_reserved_backups"):
            gated += f", fill-finish reserved backups {arm['fill_finish_reserved_backups']}"
        if arm.get("fill_finish_reserved_common_cause"):
            gated += (f", fill-finish reserved common cause Q="
                      f"{arm['fill_finish_reserved_common_cause']:g} (what-if)")
        print(f"    reachable capacity mean {reach['mean']}{gated}")
        doses = arm["metrics"]["doses_by_day_100"]
        if "status" not in doses:
            print(f"    illustrative doses by day {cfg['window_days']}: p10 {doses['p10']:g} p50 {doses['p50']:g} "
                  f"p90 {doses['p90']:g} (share zero {doses['share_zero']})")
        auth = arm["metrics"].get("authorisation")
        if auth:
            ad = auth[AUTHORISATION_MILESTONE]
            print(f"    {AUTHORISATION_MILESTONE} p50 {ad['p50']} p90 {ad['p90']}, share authorised within "
                  f"{auth['window_days']} d {auth['share_authorised_within_window']}")
        lic = arm["metrics"].get("site_licensure")
        if lic:
            sd = lic[licensure.SUPPLY_MILESTONE]
            ld = lic[licensure.LICENSURE_MILESTONE]
            sdoses = lic.get("supply_doses_by_day_100")
            print(f"    {licensure.LICENSURE_MILESTONE} p50 {ld['p50']}; {licensure.SUPPLY_MILESTONE} p50 {sd['p50']} "
                  f"p90 {sd['p90']}, share within {lic['window_days']} d {lic['share_first_supply_lot_within_window']}"
                  + (f", supply doses p50 {sdoses['p50']:g} mean {sdoses['mean']}" if sdoses else ""))
        progs = arm["metrics"].get("programmes")
        if progs:
            prim = cfg["primary_milestone"]
            for p in progs["per_programme"]:
                d = p["milestones"][prim]
                pd = p.get("doses_by_day_100")
                print(f"    P{p['programme']}: {prim} p50 {d['p50']} p90 {d['p90']}, share within "
                      f"{cfg['window_days']} d {d['fraction_within_window']}"
                      + (f", doses by day {cfg['window_days']} mean {pd['mean']}" if pd else "")
                      + f", contention wait mean {p['contention_wait_days']['mean']} d"
                      + f" (lots {p['lot_contention_wait_days']['mean']} d)")
            agg = progs["aggregate"]
            total = agg.get("doses_by_day_100_total")
            print(f"    all {progs['count']} programmes: share within {cfg['window_days']} d mean "
                  f"{agg['share_of_programmes_within_window']['mean']}, latest {prim} p50 "
                  f"{agg['all_programmes_' + prim]['p50']} p90 {agg['all_programmes_' + prim]['p90']}"
                  + (f", total doses mean {total['mean']}" if total else "")
                  + f", total contention wait mean {agg['contention_wait_days_total']['mean']} d")
    for comp in report["comparisons"]:
        d = comp["milestones"][cfg["primary_milestone"]]
        extra = ""
        if "doses_by_day_100" in comp:
            extra = f"; doses by day {cfg['window_days']} mean {comp['doses_by_day_100']['mean_difference']}"
        print(f"  {comp['other']} - {comp['base']}: mean {d['mean_difference_days']} d over paired replicates{extra}")
        if "programmes" in comp:
            for p in comp["programmes"]["per_programme"]:
                pd = p["milestones"][cfg["primary_milestone"]]
                dd = p.get("doses_by_day_100")
                print(f"    P{p['programme']}: mean {pd['mean_difference_days']} d (reachability changed "
                      f"{pd['replicates_reachability_changed']})"
                      + (f", doses mean {dd['mean_difference']}" if dd else "")
                      + f", contention wait mean {p['contention_wait_days']['mean_difference']} d")
    print(f"  wrote {args.out}")
    if args.ledger:
        print(f"  appended run {run_id} to the evidence record {args.ledger} (provenance: simulated)")
    print("Illustrative only: not a forecast, not real capacity, no authorization.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
