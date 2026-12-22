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
  Doses are batches times the illustrative conversion. This is a cadence model
  for a single programme: no pipelining, per-lot QC, yield, failures or
  contention. It draws no random numbers, so no existing draw shifts.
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
- The run stops at the first event after ``until_day``.

Weekly observations call the existing planner on the attested states over a
rolling 100-day window, so runs may extend past day 100 while every plan keeps
the 100-day reference window. Everything here is simulated, rests on synthetic
nodes, and authorizes nothing. Not yet modelled: lot failures, human decision
points, re-binding to another site or fill-finish node, and contention between
programmes.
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
from open_readiness_schemas.simulation import RandomStreams  # noqa: E402
from services.constraint_solver.critical_path import Activity, ActivityGraph  # noqa: E402
from simulation.twin.attestation import AttestationConfig, AttestedState, assess, attests  # noqa: E402

DEFAULT_TWIN_CONFIG = ROOT / "simulation/fixtures/twin_config.json"
GRAPHS_DIR = ROOT / "simulation/fixtures/activity_graphs"

PRIORITY = {"activity_finish": 0, "recovery": 1, "shock": 2, "arrival": 3, "sequence_available": 4, "status_update": 5,
            "observation": 6}
STATUS_RANK = {"AVAILABLE": 0, "UNKNOWN": 1, "UNAVAILABLE": 2}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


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


class _Run:
    def __init__(self, scenario, nodes, draws, graph, twin, att, streams, extra_shocks, observe_planner):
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
        self.records: Dict[str, dict] = {a: {"activity_id": a} for a in self.order}
        self.running: Dict[str, dict] = {}
        self.finished: Dict[str, float] = {}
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
        self.platform = choose_platform(scenario, nodes)
        self.site_node: Optional[str] = None
        self.site_choice_failed = False
        self.ff_node: Optional[str] = None
        self.ff_choice_failed = False
        for activity in graph.activities:
            if self.site_bound(activity) and self.ff_bound(activity):
                raise ValueError(f"activity {activity.activity_id} cannot need both a site and a fill-finish node")
        self.first_lot_activity = graph.milestones.get("days_to_first_gmp_lot")
        self.lots: List[dict] = []
        self.lot_interval: Optional[float] = None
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

    def eligible_sites(self) -> List[str]:
        return [n for n, node in sorted(self.nodes.items())
                if self.platform in node.capacity.platforms_installed and node.capacity.drug_substance_capacity_per_run]

    def bind_site(self, day) -> Optional[str]:
        if self.site_node or self.site_choice_failed:
            return self.site_node
        candidates = self.eligible_sites()
        if not candidates:
            self.site_choice_failed = True
            self.log(day, "site_binding", "-", f"no eligible site for {self.platform.value}")
            return None
        def key(n):
            fit = self.draws[n].platform_fit.get(self.platform, 0.0)
            return (STATUS_RANK[self.attested[n].status], -fit, n)
        self.site_node = sorted(candidates, key=key)[0]
        self.log(day, "site_binding", self.site_node,
                 f"chosen on attested status {self.attested[self.site_node].status}")
        return self.site_node

    def ff_bound(self, activity: Activity) -> bool:
        resources = set(self.twin.fill_finish_resources)
        return any(r in resources for req in activity.requires for r in req.any_of)

    def eligible_fill_finish(self) -> List[str]:
        return [n for n, node in sorted(self.nodes.items())
                if self.platform in node.capacity.platforms_installed and node.capacity.fill_finish_capacity_per_day]

    def bind_fill_finish(self, day) -> Optional[str]:
        """Choose the fill-finish node once, from what the control layer can see: attested status, then id."""
        if self.ff_node or self.ff_choice_failed:
            return self.ff_node
        candidates = self.eligible_fill_finish()
        if not candidates:
            self.ff_choice_failed = True
            self.log(day, "fill_finish_binding", "-", f"no eligible fill-finish node for {self.platform.value}")
            return None
        self.ff_node = sorted(candidates, key=lambda n: (STATUS_RANK[self.attested[n].status], n))[0]
        self.log(day, "fill_finish_binding", self.ff_node,
                 f"chosen on attested status {self.attested[self.ff_node].status}")
        return self.ff_node

    def duration(self, activity: Activity, node_id: Optional[str]) -> float:
        """Sampled duration; ``node_id`` is the drug-substance site whose tech-transfer speed scales it."""
        rng = self.streams.stream(f"duration:{activity.activity_id}")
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

    # -- activity engine -----------------------------------------------------
    def try_start(self, day):
        for aid in self.order:
            if aid in self.finished or aid in self.running:
                continue
            activity = self.activities[aid]
            if any(d not in self.finished for d in activity.depends_on):
                continue
            if aid in self.gated and not self.sequence_released:
                continue  # pending: the pathogen's sequence is not yet available
            node_id, scale_node = None, None
            if self.site_bound(activity):
                node_id = scale_node = self.bind_site(day)
                if node_id is None or self.offline(node_id):
                    continue  # pending: no site, or site truly down
            elif self.ff_bound(activity):
                node_id = self.bind_fill_finish(day)
                if node_id is None or self.offline(node_id):
                    continue  # pending: no fill-finish node, or it is truly down
            duration = self.duration(activity, scale_node)
            self.records[aid].update(node=node_id, start_day=day, sampled_duration_days=duration, paused_days=0.0)
            self.running[aid] = {"nodes": (node_id,) if node_id else (), "node": node_id, "remaining": duration,
                                 "resumed_at": day, "version": 0, "paused_since": None}
            self.log(day, "activity_start", aid, f"{duration:.2f} d" + (f" at {node_id}" if node_id else ""))
            self.push(day + duration, "activity_finish", activity=aid, version=0)
        self.try_start_lot(day)

    # -- lots after the first GMP lot ------------------------------------------
    def lot_size(self) -> float:
        return self.nodes[self.site_node].capacity.drug_substance_capacity_per_run.value

    def record_lot(self, day):
        batches = self.lot_size()
        self.lots.append({"index": len(self.lots) + 1, "release_day": day, "illustrative_batches": batches,
                          "illustrative_doses": batches * self.twin.doses_per_illustrative_batch})
        self.log(day, "lot_released", f"lot:{len(self.lots)}", f"{batches:g} illustrative batch(es)")

    def try_start_lot(self, day):
        """Next lot at the cadence of the bottleneck: the drug-substance run, or filling its batches.

        Starts once the first GMP lot is released, needs both the bound site and the
        fill-finish node truly online, and pauses while either is down.
        """
        if not self.twin.lots_modelled or not self.lots or any(k.startswith("lot:") for k in self.running):
            return
        if self.site_node is None or self.ff_node is None:
            return
        nodes = (self.site_node, self.ff_node) if self.ff_node != self.site_node else (self.site_node,)
        if any(self.offline(n) for n in nodes):
            return
        if self.lot_interval is None:
            ff = self.nodes[self.ff_node].capacity.fill_finish_capacity_per_day.value
            self.lot_interval = max(self.twin.drug_substance_run_days, self.lot_size() / ff)
        key = f"lot:{len(self.lots) + 1}"
        self.running[key] = {"nodes": nodes, "node": None, "remaining": self.lot_interval, "resumed_at": day,
                             "version": 0, "paused_since": None}
        self.push(day + self.lot_interval, "activity_finish", activity=key, version=0)

    def finish(self, day, aid, version):
        run = self.running.get(aid)
        if run is None or run["version"] != version or run["paused_since"] is not None:
            return False
        del self.running[aid]
        if aid.startswith("lot:"):
            self.record_lot(day)
            return True
        self.finished[aid] = day
        self.records[aid]["finish_day"] = day
        self.log(day, "activity_finish", aid)
        if aid == self.first_lot_activity and self.twin.lots_modelled and self.site_node and self.ff_node:
            self.record_lot(day)
        return True

    def shock(self, day, node_id):
        self.offline_count[node_id] += 1
        self.log(day, "shock", node_id, "offline")
        if self.offline_count[node_id] != 1:
            return
        for aid, run in sorted(self.running.items()):
            if node_id in run["nodes"] and run["paused_since"] is None:
                run["remaining"] -= day - run["resumed_at"]
                run["paused_since"] = day
                run["version"] += 1
                self.log(day, "activity_paused", aid, f"{run['remaining']:.2f} d remaining")

    def recovery(self, day, node_id):
        self.offline_count[node_id] = max(0, self.offline_count[node_id] - 1)
        self.log(day, "recovery", node_id, "online" if not self.offline(node_id) else "still offline")
        if self.offline(node_id):
            return
        for aid, run in sorted(self.running.items()):
            if (node_id in run["nodes"] and run["paused_since"] is not None
                    and not any(self.offline(n) for n in run["nodes"])):
                if aid in self.records:
                    self.records[aid]["paused_days"] += day - run["paused_since"]
                run["paused_since"] = None
                run["resumed_at"] = day
                self.log(day, "activity_resumed", aid)
                self.push(day + run["remaining"], "activity_finish", activity=aid, version=run["version"])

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
    def run(self) -> Timeline:
        while self.queue:
            day, _, _, kind, payload = heapq.heappop(self.queue)
            if day > self.twin.until_day:
                break
            if kind == "activity_finish":
                if not self.finish(day, payload["activity"], payload["version"]):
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
            elif kind == "observation":
                self.check_gaps(day)
                self.observe(day)
            if kind != "observation":
                self.check_gaps(day)
            # New work starts only once every event of the day is processed, so a
            # site that goes down that day does not start anything.
            if not self.queue or self.queue[0][0] > day:
                self.try_start(day)
        return self.timeline()

    def timeline(self) -> Timeline:
        blockers = []
        for aid in self.order:
            if aid in self.finished:
                continue
            activity = self.activities[aid]
            if aid in self.running:
                run = self.running[aid]
                state = "paused" if run["paused_since"] is not None else "in progress"
                where = "fill-finish node" if self.ff_bound(activity) else "site"
                blockers.append(f"{aid}: {state} at horizon" + (f" ({where} {run['node']})" if run["node"] else ""))
            elif all(d in self.finished for d in activity.depends_on):
                if self.site_bound(activity):
                    reason = (f"no eligible site for {self.platform.value}" if self.site_node is None
                              else f"waiting for site {self.site_node} (offline)")
                elif self.ff_bound(activity):
                    reason = (f"no eligible fill-finish node for {self.platform.value}" if self.ff_node is None
                              else f"waiting for fill-finish node {self.ff_node} (offline)")
                elif aid in self.gated and not self.sequence_released:
                    reason = "waiting for the pathogen sequence"
                else:
                    reason = "not started"
                blockers.append(f"{aid}: {reason}")
        milestones = {name: self.finished.get(target) for name, target in sorted(self.graph.milestones.items())}
        return Timeline(
            scenario_id=self.scenario.scenario_id,
            seed=self.streams.base_seed,
            replicate=self.streams.replicate,
            until_day=self.twin.until_day,
            selected_platform=self.platform,
            site_node=self.site_node,
            fill_finish_node=self.ff_node,
            lots_modelled=self.twin.lots_modelled,
            lot_interval_days=self.lot_interval,
            lots=[LotRecord(**lot) for lot in self.lots],
            milestones=milestones,
            activities={a: ActivityRecord(**r) for a, r in self.records.items()},
            blockers=blockers,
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
) -> Timeline:
    """Run one simulated response. ``extra_shocks`` are injects beyond the scenario's schedule."""
    missing = sorted(set(n.id for n in nodes) - set(draws))
    if missing:
        raise ValueError(f"missing parameter draws for {missing}")
    return _Run(scenario, nodes, draws, graph, twin, att, streams, extra_shocks, observe_planner).run()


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
    args = parser.parse_args(argv)

    population = {k: int(v) for k, _, v in (item.partition("=") for item in args.population)}
    streams = RandomStreams(args.seed, args.replicate)
    nodes = compose_federation(FederationSpec(population=population), load_archetypes(), streams)
    draws = {n.id: sample_parameters(n, streams) for n in nodes}
    scenario, _truth = generate_scenario(load_axes(), args.seed, args.replicate, [n.id for n in nodes])
    twin = load_twin_config()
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
