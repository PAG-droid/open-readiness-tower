from datetime import UTC, datetime
from types import SimpleNamespace
from typing import List, Dict, NamedTuple, Tuple
from ortools.linear_solver import pywraplp
from open_readiness_schemas.models import CandidateIntervention, ManufacturingCapacitySlot, SlotStatus
from open_readiness_schemas.planning import AllocatorDependencies, SlotDependencies
from open_readiness_schemas.timestamps import as_utc
from .readiness import add_capacity_constraints, assess_dependencies, capacity_conflicts, issue


class AllocationResult:
    def __init__(self, is_feasible: bool, allocations: Dict[str, str], unallocated_candidates: List[str], conflicts: List[str],
                 dependency_assessments: List[dict] | None = None):
        self.is_feasible = is_feasible
        self.allocations = allocations  # candidate_id -> slot_id
        self.unallocated_candidates = unallocated_candidates
        self.conflicts = conflicts
        # Only set when solve() is given dependencies: one row per candidate-slot
        # pair that passed the original filters, with the planner's reason codes.
        self.dependency_assessments = dependency_assessments


class DependencyContext(NamedTuple):
    """What the shared planner checks read from a ``Plan``; the allocator has no horizon of its own."""
    as_of: datetime
    horizon_end: datetime
    reservations: list


def dependency_reasons(candidate, slot, dependencies, context, resources):
    """Run the strict planner's dependency checks for one candidate-slot pair; return (reasons, uses).

    Production is the slot's fixed window, so the chain starts at its end, at the
    slot's facility. Platform, drug-substance volume and storage temperature come
    from the candidate. A candidate without stated requirements is UNKNOWN; a slot
    without stated dependencies offers none, so any required step is UNKNOWN.
    """
    requirements = next((r for r in dependencies.requirements if r.candidate_id == candidate.candidate_id), None)
    if requirements is None:
        return [issue("MISSING_DEPENDENCY_REQUIREMENTS",
                      f"{candidate.candidate_id}: downstream requirements are not stated", True)], []
    offer = next((o for o in dependencies.slots if o.slot_id == slot.slot_id), None) or SlotDependencies(slot_id=slot.slot_id)
    demand = SimpleNamespace(**dict(requirements), platform=candidate.platform,
                             volume_liters=candidate.bioreactor_volume_liters_required,
                             storage_temp_c=candidate.storage_temp_celsius)
    reasons, uses = assess_dependencies(context, demand, offer, resources, as_utc(slot.window_end), slot.facility_id)
    if uses and dependencies.reservation_inventory_complete is not True:
        reasons.insert(0, issue("UNKNOWN_RESERVATIONS", "Existing reservation inventory is not declared complete", True))
    return reasons, uses


def classify(reasons):
    return "BLOCKED" if any(r["classification"] == "BLOCKED" for r in reasons) else "UNKNOWN"


class BioreactorAllocationSolver:
    """
    Deterministic Mixed-Integer Linear Programming (MILP) solver using Google OR-Tools.
    Matches CandidateInterventions to qualified ManufacturingCapacitySlots without resource collisions.
    """

    @staticmethod
    def solve(
        candidates: List[CandidateIntervention],
        slots: List[ManufacturingCapacitySlot],
        *,
        as_of: datetime | None = None,
        dependencies: AllocatorDependencies | dict | None = None,
    ) -> AllocationResult:
        """Allocate against evidence fresh at as_of (defaults to the current UTC time).

        Naive evaluation times are interpreted as UTC, matching slot timestamps.
        Freshness is a metadata check, not independent evidence verification.

        ``dependencies`` (opt-in) applies the strict planner's cold-storage,
        formulation, fill-finish, transit and hold checks to every pair that
        passes the original filters. A pair with any BLOCKED or UNKNOWN reason is
        not allocatable; shared lines stay exclusive and cold storage cumulative
        across candidates. Without it, behaviour is unchanged.
        """
        evaluation_time = as_utc(as_of) if as_of is not None else datetime.now(UTC)
        if dependencies is not None and not isinstance(dependencies, AllocatorDependencies):
            dependencies = AllocatorDependencies.model_validate(dependencies)
        resources = {r.resource_id: r for r in dependencies.resources} if dependencies is not None else {}
        context = DependencyContext(evaluation_time, datetime.max.replace(tzinfo=UTC),
                                    dependencies.reservations if dependencies is not None else [])
        evaluations: Dict[Tuple[str, str], list] = {}
        usage: Dict[Tuple[str, str], list] = {}
        solver = pywraplp.Solver.CreateSolver("SCIP")
        if not solver:
            raise RuntimeError("OR-Tools SCIP solver unavailable.")

        # x[c_id, s_id] = 1 if candidate c is assigned to slot s, else 0
        x: Dict[Tuple[str, str], pywraplp.Variable] = {}
        candidate_map = {c.candidate_id: c for c in candidates}
        # Filter available slots with non-expired evidence
        active_slots = [
            s for s in slots
            if s.status == SlotStatus.AVAILABLE
            and as_utc(s.evidence_expires_at) > evaluation_time
        ]

        for c in candidates:
            for s in active_slots:
                # Platform compatibility and capacity constraints
                if c.platform in s.supported_platforms and s.bioreactor_capacity_liters >= c.bioreactor_volume_liters_required:
                    if dependencies is not None:
                        reasons, uses = dependency_reasons(c, s, dependencies, context, resources)
                        evaluations[c.candidate_id, s.slot_id] = reasons
                        if reasons:
                            continue
                        usage[c.candidate_id, s.slot_id] = uses
                    x[c.candidate_id, s.slot_id] = solver.BoolVar(f"x_{c.candidate_id}_{s.slot_id}")

        # Constraint 1: Each candidate is assigned to AT MOST one slot
        for c_id in candidate_map:
            assigned_slots = [x[c_id, s.slot_id] for s in active_slots if (c_id, s.slot_id) in x]
            if assigned_slots:
                solver.Add(solver.Sum(assigned_slots) <= 1)

        # Constraint 2: Each slot is assigned to AT MOST one candidate (No double-booking)
        for s in active_slots:
            assigned_candidates = [x[c.candidate_id, s.slot_id] for c in candidates if (c.candidate_id, s.slot_id) in x]
            if assigned_candidates:
                solver.Add(solver.Sum(assigned_candidates) <= 1)

        # Constraint 3 (opt-in): dependency lines are exclusive and cold storage is
        # cumulative across candidates, with the planner's interval boundaries.
        resource_constraints = (add_capacity_constraints(solver, x, usage, resources, dependencies.reservations)
                                if dependencies is not None else [])

        # Objective: Maximize total number of allocated candidates
        all_vars = list(x.values())
        if all_vars:
            solver.Maximize(solver.Sum(all_vars))
            status = solver.Solve()
        else:
            status = pywraplp.Solver.OPTIMAL

        allocations: Dict[str, str] = {}
        conflicts: List[str] = []

        if status in (pywraplp.Solver.OPTIMAL, pywraplp.Solver.FEASIBLE):
            for (c_id, s_id), var in x.items():
                if var.solution_value() > 0.5:
                    allocations[c_id] = s_id

        unallocated = [c_id for c_id in candidate_map if c_id not in allocations]

        assessments = None
        if dependencies is not None:
            selected = set(allocations.items())
            assessments = []
            for key, reasons in evaluations.items():
                reasons = list(reasons)
                if key in selected:
                    state = "ALLOCATED"
                else:
                    if not reasons:
                        reasons = capacity_conflicts(key, selected, resource_constraints, resources) or [
                            issue("ALTERNATIVE_NOT_SELECTED", "Feasible alternative omitted by the maximum-count allocation")]
                    state = classify(reasons)
                assessments.append({"candidate_id": key[0], "slot_id": key[1], "state": state, "reasons": reasons})

        if unallocated:
            for u in unallocated:
                cand = candidate_map[u]
                if dependencies is None:
                    conflicts.append(
                        f"Candidate '{u}' ({cand.platform.value}, {cand.bioreactor_volume_liters_required}L) "
                        "has no allocation among available slots with fresh evidence, "
                        "compatible platforms, and sufficient capacity."
                    )
                    continue
                rows = [row for row in assessments if row["candidate_id"] == u]
                detail = "; ".join(
                    f"{row['slot_id']} [{row['state']}]: "
                    + ", ".join(sorted({reason['code'] for reason in row['reasons']}))
                    for row in rows
                ) or "no slot passed the platform, capacity, status and evidence filters"
                conflicts.append(
                    f"Candidate '{u}' ({cand.platform.value}, {cand.bioreactor_volume_liters_required}L) "
                    "has no allocation among available slots with fresh evidence, "
                    f"compatible platforms, sufficient capacity, and satisfied dependencies. Reasons: {detail}."
                )

        is_feasible = (len(unallocated) == 0)
        return AllocationResult(
            is_feasible=is_feasible,
            allocations=allocations,
            unallocated_candidates=unallocated,
            conflicts=conflicts,
            dependency_assessments=assessments,
        )
