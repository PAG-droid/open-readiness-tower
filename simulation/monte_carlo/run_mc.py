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

from pydantic import BaseModel, ConfigDict, Field  # noqa: E402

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
from simulation.twin.des import (  # noqa: E402
    STATUS_RANK,
    TwinConfig,
    choose_platform,
    load_graph,
    load_twin_config,
    simulate_response,
)
from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters  # noqa: E402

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
    timeline = simulate_response(scenario, site_nodes, draws, ctx["graph"], ctx["twin"], ctx["att"], streams,
                                 observe_planner=ctx["observe_planner"])
    graph_r, state, slots = static_view(scenario, site_nodes, draws, ctx["graph"], ctx["twin"],
                                        RandomStreams(base_seed, replicate))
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
        "doses_by_day_100": metrics.rnd(timeline.doses_by_day(ctx["window_days"])),
        "lots_by_day_100": sum(1 for lot in timeline.lots if lot.release_day <= ctx["window_days"] + 1e-9),
        "blockers": len(timeline.blockers),
        "gap_incidents": len(timeline.gap_incidents),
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
    return row, elapsed


# -- aggregation ------------------------------------------------------------------
def replicate_weights(rows: Sequence[dict], strata: Dict[str, dict]) -> List[float]:
    if not strata:
        return [1.0 / len(rows)] * len(rows)
    counts: Dict[str, int] = {}
    for row in rows:
        counts[row["stratum"]] = counts.get(row["stratum"], 0) + 1
    return [strata[r["stratum"]]["probability"] / counts[r["stratum"]] for r in rows]


def summarise_arm(rows: Sequence[dict], weights: Sequence[float], horizon: int, window: int,
                  milestones: Sequence[str], gates_sites: bool = False) -> dict:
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
    return out


def run_experiment(arms: Sequence[ArmConfig], base_seed: int, n: int, *, sampling: str = "stratified",
                   batch: Optional[int] = None, tolerance_days: float = 2.0, early_stop: bool = True,
                   observe_planner: bool = False, axes: Optional[ScenarioAxes] = None,
                   twin: Optional[TwinConfig] = None, att: Optional[AttestationConfig] = None,
                   archetypes: Optional[Dict[str, PartnerArchetype]] = None, graph: Optional[ActivityGraph] = None,
                   register: Optional[Register] = None, check_register: bool = True,
                   ledger: Optional[EvidenceLedger] = None, run_id: Optional[str] = None,
                   behaviour: Optional[BehaviourConfig] = None,
                   behaviour_policy: Optional[object] = None) -> Tuple[dict, dict]:
    """Return ``(report, timing)``. ``report`` is deterministic in its inputs.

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
    behaviour = behaviour or load_behaviour_config()
    used_archetypes = sorted({name for arm in arms for t in arm.tranches for name, c in t.items() if c > 0})
    missing = [a for a in used_archetypes if a not in library]
    if missing:
        raise ValueError(f"unknown archetypes: {missing}")
    params = collect_parameters(axes, {a: library[a] for a in used_archetypes}, graph, twin, att, behaviour)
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
        "policy": policy,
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
                                               arm.get("negotiation_gates_sites", False)).items()},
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
        base_doses = [r.get("doses_by_day_100") for r in rows[first]]
        other_doses = [r.get("doses_by_day_100") for r in rows[arm["name"]]]
        if None not in base_doses and None not in other_doses:  # absent in runs recorded before lots existed
            comparison["doses_by_day_100"] = dict(metrics.paired_quantity_difference(base_doses, other_doses, w),
                                                  unit="illustrative_dose")
        comparisons.append(comparison)
    return {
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
    for comp in report["comparisons"]:
        rows = [[name, d["mean_difference_days"], d["std_error_days"], d["replicates_differing"],
                 d["replicates_reachability_changed"]] for name, d in comp["milestones"].items()]
        parts.append(f"<h2>{html.escape(comp['other'])} versus {html.escape(comp['base'])}</h2>")
        parts.append(table("Paired difference under common random numbers (other minus base)",
                            ["Milestone", "Mean difference (d)", "Std error (d)", "Replicates differing",
                             "Reachability changed"], rows))
        if "doses_by_day_100" in comp:
            d = comp["doses_by_day_100"]
            parts.append(table("Paired difference in illustrative doses by day 100 (other minus base)",
                                ["Mean difference", "Std error", "Replicates differing"],
                                [[d["mean_difference"], d["std_error"], d["replicates_differing"]]]))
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
    args = parser.parse_args(argv)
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
        register = load_register(args.register) if args.register else None
        if args.ledger:
            args.ledger.parent.mkdir(parents=True, exist_ok=True)
            ledger = EvidenceLedger(args.ledger)
        report, timing = run_experiment(arms, args.base_seed, args.n, sampling=args.sampling, batch=args.batch,
                                        tolerance_days=args.tolerance_days, early_stop=not args.no_early_stop,
                                        observe_planner=args.observe_planner, register=register,
                                        ledger=ledger, run_id=run_id, behaviour_policy=policy)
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
    for arm in report["arms"]:
        d = arm["metrics"][cfg["primary_milestone"]]
        t = timing["arms"][arm["name"]]
        print(f"  {arm['name']}: {cfg['primary_milestone']} p50 {d['p50']} p90 {d['p90']}, "
              f"share within {cfg['window_days']} d {d['fraction_within_window']}, {t['mean_seconds'] * 1000:.1f} ms/replicate")
        reach = arm["metrics"]["reachable_capacity_fraction"]
        gated = f", sites gated out mean {reach['sites_gated_out']['mean']}" if arm.get("negotiation_gates_sites") else ""
        print(f"    reachable capacity mean {reach['mean']}{gated}")
        doses = arm["metrics"]["doses_by_day_100"]
        if "status" not in doses:
            print(f"    illustrative doses by day {cfg['window_days']}: p10 {doses['p10']:g} p50 {doses['p50']:g} "
                  f"p90 {doses['p90']:g} (share zero {doses['share_zero']})")
    for comp in report["comparisons"]:
        d = comp["milestones"][cfg["primary_milestone"]]
        extra = ""
        if "doses_by_day_100" in comp:
            extra = f"; doses by day {cfg['window_days']} mean {comp['doses_by_day_100']['mean_difference']}"
        print(f"  {comp['other']} - {comp['base']}: mean {d['mean_difference_days']} d over paired replicates{extra}")
    print(f"  wrote {args.out}")
    if args.ledger:
        print(f"  appended run {run_id} to the evidence record {args.ledger} (provenance: simulated)")
    print("Illustrative only: not a forecast, not real capacity, no authorization.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
