"""Deterministic critical-path and single-point-of-failure analysis.

An activity graph is a DAG of activities with durations, dependencies and
resource requirements. Each requirement is satisfied by *any one* of its listed
resources, so redundancy is explicit. ``solve`` computes earliest finish days
in dependency order; an activity with an unsatisfied requirement, or with an
infeasible predecessor, is infeasible, and so is every milestone that depends on
it. ``spof_sweep`` removes or degrades one resource at a time and re-solves.

This is intended as the one critical-path engine for both simulated and live
use. It holds no partner data, and its outputs are only as good as the durations
and availability it is given. A single point of failure found here is a
hypothesis about a network under stated assumptions, not a finding about it.
"""

from __future__ import annotations

from typing import Dict, List, Literal, Mapping, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from open_readiness_schemas.simulation import Dist

Identifier = str

DEFAULT_WINDOW_DAYS = 100


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Requirement(_Strict):
    """Satisfied when any one listed resource is available."""

    any_of: List[Identifier] = Field(min_length=1)


class Activity(_Strict):
    activity_id: Identifier = Field(min_length=1, max_length=80, pattern=r"^[a-z0-9_]+$")
    duration_days: float = Field(ge=0, le=10_000, allow_inf_nan=False,
                                 description="expected duration, used by the deterministic solve")
    duration: Optional[Dist] = Field(default=None, description="optional distribution sampled by simulations")
    depends_on: List[Identifier] = Field(default_factory=list)
    requires: List[Requirement] = Field(default_factory=list)


class ActivityGraph(_Strict):
    graph_id: str = Field(min_length=1)
    synthetic_only: Literal[True] = True
    note: str = Field(min_length=1)
    activities: List[Activity] = Field(min_length=1)
    milestones: Dict[str, Identifier] = Field(min_length=1)

    @model_validator(mode="after")
    def _well_formed(self) -> "ActivityGraph":
        ids = [a.activity_id for a in self.activities]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate activity_id")
        known = set(ids)
        for activity in self.activities:
            missing = set(activity.depends_on) - known
            if missing:
                raise ValueError(f"{activity.activity_id}: unknown dependencies {sorted(missing)}")
            if activity.activity_id in activity.depends_on:
                raise ValueError(f"{activity.activity_id}: depends on itself")
        for name, target in self.milestones.items():
            if target not in known:
                raise ValueError(f"milestone {name!r} references unknown activity {target!r}")
        self.topological_order()  # raises on cycles
        return self

    def by_id(self) -> Dict[str, Activity]:
        return {a.activity_id: a for a in self.activities}

    def topological_order(self) -> List[str]:
        activities = self.by_id()
        indegree = {a: len(set(act.depends_on)) for a, act in activities.items()}
        children: Dict[str, List[str]] = {a: [] for a in activities}
        for a, act in activities.items():
            for dep in set(act.depends_on):
                children[dep].append(a)
        ready = sorted(a for a, d in indegree.items() if d == 0)
        order: List[str] = []
        while ready:
            current = ready.pop(0)
            order.append(current)
            for child in sorted(children[current]):
                indegree[child] -= 1
                if indegree[child] == 0:
                    ready.append(child)
            ready.sort()
        if len(order) != len(activities):
            raise ValueError("activity graph contains a cycle")
        return order

    def resources(self) -> List[str]:
        return sorted({r for a in self.activities for req in a.requires for r in req.any_of})


class ResourceState(_Strict):
    """Availability and slow-down of resources. Unlisted resources are available at multiplier 1."""

    unavailable: List[Identifier] = Field(default_factory=list)
    multipliers: Dict[Identifier, float] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _positive(self) -> "ResourceState":
        if any(not (0 < m < float("inf")) for m in self.multipliers.values()):
            raise ValueError("multipliers must be positive and finite")
        return self

    def available(self, resource: str) -> bool:
        return resource not in set(self.unavailable)

    def multiplier(self, resource: str) -> float:
        return self.multipliers.get(resource, 1.0)

    def without(self, resource: str) -> "ResourceState":
        return self.model_copy(update={"unavailable": sorted(set(self.unavailable) | {resource})})

    def degraded(self, resource: str, factor: float) -> "ResourceState":
        multipliers = dict(self.multipliers)
        multipliers[resource] = self.multiplier(resource) * factor
        return ResourceState(unavailable=list(self.unavailable), multipliers=multipliers)


class ActivityResult(_Strict):
    activity_id: str
    feasible: bool
    start_day: Optional[float] = None
    finish_day: Optional[float] = None
    effective_duration_days: Optional[float] = None
    blocked_by: List[str] = Field(default_factory=list, description="unsatisfied requirements or infeasible predecessors")


class MilestoneResult(_Strict):
    milestone: str
    activity_id: str
    feasible: bool
    days: Optional[float] = None
    critical_chain: List[str] = Field(default_factory=list)


class CriticalPathResult(_Strict):
    graph_id: str
    activities: Dict[str, ActivityResult]
    milestones: Dict[str, MilestoneResult]


def _effective_duration(activity: Activity, state: ResourceState) -> tuple[Optional[float], List[str]]:
    factor, blocked = 1.0, []
    for requirement in activity.requires:
        options = [r for r in requirement.any_of if state.available(r)]
        if not options:
            blocked.append("requires one of: " + ", ".join(requirement.any_of))
            continue
        factor *= min(state.multiplier(r) for r in options)  # the best available alternative
    if blocked:
        return None, blocked
    return activity.duration_days * factor, []


def solve(graph: ActivityGraph, state: ResourceState | None = None) -> CriticalPathResult:
    state = state or ResourceState()
    activities = graph.by_id()
    results: Dict[str, ActivityResult] = {}
    for activity_id in graph.topological_order():
        activity = activities[activity_id]
        blocked = [f"predecessor {d} infeasible" for d in sorted(set(activity.depends_on)) if not results[d].feasible]
        duration, unmet = _effective_duration(activity, state)
        blocked += unmet
        if blocked:
            results[activity_id] = ActivityResult(activity_id=activity_id, feasible=False, blocked_by=blocked)
            continue
        start = max((results[d].finish_day for d in activity.depends_on), default=0.0)
        results[activity_id] = ActivityResult(
            activity_id=activity_id, feasible=True, start_day=start,
            finish_day=start + duration, effective_duration_days=duration,
        )

    milestones = {}
    for name, target in sorted(graph.milestones.items()):
        result = results[target]
        chain = _chain(target, activities, results) if result.feasible else []
        milestones[name] = MilestoneResult(
            milestone=name, activity_id=target, feasible=result.feasible,
            days=result.finish_day, critical_chain=chain,
        )
    return CriticalPathResult(graph_id=graph.graph_id, activities=results, milestones=milestones)


def _chain(target: str, activities: Mapping[str, Activity], results: Mapping[str, ActivityResult]) -> List[str]:
    """Walk back through the binding predecessor (latest finish; ties broken by id)."""
    chain = [target]
    current = target
    while activities[current].depends_on:
        deps = sorted(set(activities[current].depends_on))
        current = max(deps, key=lambda d: (results[d].finish_day, [-ord(c) for c in d]))
        chain.append(current)
    return list(reversed(chain))


class SinglePointOfFailure(_Strict):
    resource: str
    milestone: str
    mode: Literal["removed", "degraded"]
    kind: Literal["infeasible", "late"]
    base_days: float
    alt_days: Optional[float] = None
    delta_days: Optional[float] = None
    factor: Optional[float] = None


def spof_sweep(
    graph: ActivityGraph,
    state: ResourceState | None = None,
    milestone: Optional[str] = None,
    window_days: float = DEFAULT_WINDOW_DAYS,
    degradations: Mapping[str, float] | None = None,
) -> List[SinglePointOfFailure]:
    """Remove each resource (and apply each listed degradation) one at a time and re-solve.

    A resource is a single point of failure for a milestone when the change makes
    the milestone infeasible, or moves it from within ``window_days`` to beyond.
    Milestones already infeasible or late in the base case are not attributed to
    any one resource.
    """
    state = state or ResourceState()
    base = solve(graph, state)
    names = [milestone] if milestone else sorted(graph.milestones)
    for name in names:
        if name not in base.milestones:
            raise ValueError(f"unknown milestone {name!r}")

    variants = [("removed", r, None, state.without(r)) for r in graph.resources() if state.available(r)]
    for resource, factor in sorted((degradations or {}).items()):
        if not (factor > 1 and factor < float("inf")):
            raise ValueError("degradation factors must be finite and greater than 1")
        variants.append(("degraded", resource, factor, state.degraded(resource, factor)))

    found: List[SinglePointOfFailure] = []
    for mode, resource, factor, variant in variants:
        alt = solve(graph, variant)
        for name in names:
            b, a = base.milestones[name], alt.milestones[name]
            if not b.feasible or b.days > window_days:
                continue
            if not a.feasible:
                kind = "infeasible"
            elif a.days > window_days:
                kind = "late"
            else:
                continue
            found.append(SinglePointOfFailure(
                resource=resource, milestone=name, mode=mode, kind=kind, base_days=b.days,
                alt_days=a.days, delta_days=None if a.days is None else a.days - b.days, factor=factor,
            ))
    return found


__all__ = [
    "Activity",
    "ActivityGraph",
    "CriticalPathResult",
    "Requirement",
    "ResourceState",
    "SinglePointOfFailure",
    "solve",
    "spof_sweep",
]
