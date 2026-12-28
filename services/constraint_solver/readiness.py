"""Fixed-window allocation with equipment, formulation, fill-finish, cold-storage, and explicit unknowns.

The historical allocator remains a separate compatibility demonstration. This
planner never silently falls back to its weaker eligibility checks.
"""

from time import monotonic
from typing import NamedTuple

from ortools.linear_solver import pywraplp
from open_readiness_schemas.planning import EXCLUSIVE_KINDS, Plan


def overlap(a, b):
    """Half-open [start, end): adjacent reservations do not overlap."""
    return a.start < b.end and b.start < a.end


def issue(code, detail, unknown=False):
    return {"code": code, "detail": detail, "classification": "UNKNOWN" if unknown else "BLOCKED"}


def evidence_issues(evidence, as_of, use_end, label):
    if (evidence is None or not evidence.digest or evidence.observed_at is None
            or evidence.valid_until is None):
        return [issue("MISSING_EVIDENCE", f"{label}: incomplete evidence metadata", True)]
    if evidence.observed_at > as_of:
        return [issue("FUTURE_EVIDENCE", f"{label}: observation is later than evaluation", True)]
    if evidence.valid_until <= as_of:
        return [issue("EXPIRED_COMMITMENT", f"{label}: evidence validity expired")]
    if evidence.valid_until < use_end:
        return [issue("INSUFFICIENT_VALIDITY", f"{label}: validity does not cover the reserved interval")]
    return []


def assess_pair(plan, demand, offer, resources):
    reasons = []
    uses = []
    if plan.reservation_inventory_complete is not True:
        reasons.append(issue("UNKNOWN_RESERVATIONS", "Existing reservation inventory is not declared complete", True))
    if demand.platform not in offer.platforms:
        reasons.append(issue("INCOMPATIBLE_PLATFORM", "Offer does not support the candidate platform"))
    if offer.status != "AVAILABLE":
        reasons.append(issue("SLOT_UNAVAILABLE", f"Slot status: {offer.status}", offer.status == "UNKNOWN"))
    if (offer.start < max(plan.as_of, plan.horizon_start, demand.earliest_start)
            or offer.end > min(plan.horizon_end, demand.latest_end)
            or (offer.end - offer.start).total_seconds() < demand.production_hours * 3600):
        reasons.append(issue("TIMING_MISMATCH", "Fixed slot cannot meet the requested start, duration, deadline, or horizon"))
    reasons += evidence_issues(offer.evidence, plan.as_of, offer.end, offer.slot_id)
    reactor = resources.get(offer.resource_id)
    if reactor is None:
        reasons.append(issue("MISSING_RESOURCE", "Underlying equipment identity is unresolved", True))
    elif reactor.kind != "BIOREACTOR":
        reasons.append(issue("WRONG_RESOURCE_KIND", "Manufacturing offer must reference a bioreactor"))
    else:
        reasons += resource_issues(reactor, offer, plan.as_of)
        if reactor.capacity_liters < demand.volume_liters:
            reasons.append(issue("INSUFFICIENT_CAPACITY", "Bioreactor volume is insufficient"))
        if any(r.resource_id == reactor.resource_id and overlap(r, offer) for r in plan.reservations):
            reasons.append(issue("EXISTING_COMMITMENT", f"{reactor.resource_id}: overlaps an existing reservation"))
        uses.append((reactor.resource_id, offer, 1))
    reasons_after, uses_after = assess_dependencies(plan, demand, offer, resources, offer.end,
                                                    reactor.facility_id if reactor is not None else None)
    return reasons + reasons_after, uses + uses_after


def assess_dependencies(context, demand, offer, resources, production_end, facility):
    """Check the opt-in chain after drug-substance production; return (reasons, uses).

    Shared by the strict planner and the original allocator's opt-in dependency
    checks. ``context`` supplies ``as_of``, ``horizon_end`` and ``reservations``
    (a ``Plan`` does); ``demand`` and ``offer`` supply the planner's dependency
    fields; ``facility`` is where production ran, or None when unresolved.
    """
    # Opt-in process steps run back to back after drug-substance production:
    # production -> [formulation] -> [fill-finish] -> storage. Each starts when
    # the previous one ends, after a stated hold, or when a transit leg into it
    # arrives; a leg is required between facilities. An unresolved end (None)
    # is never guessed.
    reasons, uses = [], []
    step_end, last_step = production_end, "production"
    for step in PROCESS_STEPS:
        if getattr(demand, step.required):
            line = resources.get(getattr(offer, step.resource))
            hold_reasons, hold_uses, step_end, last_step = hold_before(context, demand, offer, resources, step.leg,
                                                                       step_end, last_step, facility)
            reasons += hold_reasons
            uses += hold_uses
            leg_reasons, step_end, last_step = arrive(context, demand, offer, step.leg, step_end, last_step, facility,
                                                       line.facility_id if line is not None else None)
            reasons += leg_reasons
            step_reasons, step_uses, step_end = assess_step(step, context, demand, offer, resources, step_end, last_step)
            reasons += step_reasons
            uses += step_uses
            last_step = step.label
            facility = line.facility_id if line is not None else None
    storage_start = step_end
    if demand.cold_chain_required:
        hold_reasons, hold_uses, storage_start, last_step = hold_before(context, demand, offer, resources, "storage",
                                                                        storage_start, last_step, facility)
        reasons += hold_reasons
        uses += hold_uses
        cold = resources.get(offer.cold_resource_id)
        leg_reasons, storage_start, last_step = arrive(context, demand, offer, "storage", storage_start, last_step,
                                                        facility, cold.facility_id if cold is not None else None)
        reasons += leg_reasons
    if demand.cold_chain_required:
        cold = resources.get(offer.cold_resource_id)
        window = offer.cold_window
        if cold is None or window is None or demand.cold_volume_liters is None or demand.storage_temp_c is None:
            reasons.append(issue("MISSING_COLD_CHAIN", "Required cold resource, interval, volume, or temperature is unresolved", True))
        elif cold.kind != "COLD_STORAGE":
            reasons.append(issue("WRONG_RESOURCE_KIND", "Cold-chain dependency must reference cold storage"))
        else:
            reasons += resource_issues(cold, window, context.as_of)
            if storage_start is not None and (window.start != storage_start
                                              or window.end > min(context.horizon_end, demand.latest_end)):
                reasons.append(issue("COLD_TIMING_MISMATCH", f"Storage must begin at {last_step} end and finish by the deadline"))
            if cold.temperature_min_c is None or cold.temperature_max_c is None:
                reasons.append(issue("MISSING_TEMPERATURE", "Cold-storage temperature envelope is unresolved", True))
            elif not cold.temperature_min_c <= demand.storage_temp_c <= cold.temperature_max_c:
                reasons.append(issue("COLD_TEMPERATURE_MISMATCH", "Storage envelope excludes the required temperature"))
            if cold.capacity_liters < demand.cold_volume_liters:
                reasons.append(issue("COLD_CAPACITY", "Cold-storage volume is insufficient"))
            uses.append((cold.resource_id, window, demand.cold_volume_liters))
    return reasons, uses


class ProcessStep(NamedTuple):
    label: str          # human label in messages
    code: str           # reason-code stem, e.g. FORMULATION -> FORMULATION_TIMING_MISMATCH
    kind: str           # required resource kind
    required: str       # Demand flag
    hours: str          # Demand minimum duration
    volume: str         # Demand volume the line's batch capacity must cover
    resource: str       # Offer resource id
    window: str         # Offer interval
    leg: str            # TransitLeg.to_step for a shipment into this step


PROCESS_STEPS = (
    ProcessStep("formulation", "FORMULATION", "FORMULATION_LINE", "formulation_required", "formulation_hours",
                "volume_liters", "formulation_resource_id", "formulation_window", "formulation"),
    ProcessStep("fill-finish", "FILL_FINISH", "FILL_FINISH_LINE", "fill_finish_required", "fill_finish_hours",
                "fill_volume_liters", "fill_finish_resource_id", "fill_finish_window", "fill_finish"),
)


def assess_step(step, plan, demand, offer, resources, previous_end, previous_label):
    """Check one opt-in process step; return (reasons, uses, step end).

    The step must start when the previous step, stated hold or transit leg ends,
    last at least its stated hours and finish by the deadline. Its line serves
    one programme at a time, must declare the candidate's platform and must
    hold the step's volume. Missing line, interval, duration or volume is
    UNKNOWN and returns no end, so later timing is not judged against a guess.
    When the previous end is unknown, this step's start is not judged either.
    """
    line = resources.get(getattr(offer, step.resource))
    window = getattr(offer, step.window)
    hours, volume = getattr(demand, step.hours), getattr(demand, step.volume)
    if line is None or window is None or hours is None or volume is None:
        return [issue(f"MISSING_{step.code}",
                      f"Required {step.label} line, interval, duration, or volume is unresolved", True)], [], None
    if line.kind != step.kind:
        return [issue("WRONG_RESOURCE_KIND", f"{step.label.capitalize()} dependency must reference a "
                                             f"{step.label} line")], [], window.end
    reasons = resource_issues(line, window, plan.as_of)
    if ((previous_end is not None and window.start != previous_end)
            or window.end > min(plan.horizon_end, demand.latest_end)
            or (window.end - window.start).total_seconds() < hours * 3600):
        reasons.append(issue(f"{step.code}_TIMING_MISMATCH",
                             f"{step.label.capitalize()} must begin at {previous_label} end, meet its duration, "
                             "and finish by the deadline"))
    if line.platforms is None:
        reasons.append(issue(f"MISSING_{step.code}_PLATFORM", f"{line.resource_id}: supported platforms are unresolved", True))
    elif demand.platform not in line.platforms:
        reasons.append(issue(f"{step.code}_PLATFORM_MISMATCH", f"{line.resource_id}: does not process the candidate platform"))
    if line.capacity_liters < volume:
        reasons.append(issue(f"{step.code}_CAPACITY", f"{line.resource_id}: batch volume is insufficient"))
    if any(r.resource_id == line.resource_id and overlap(r, window) for r in plan.reservations):
        reasons.append(issue("EXISTING_COMMITMENT", f"{line.resource_id}: overlaps an existing reservation"))
    return reasons, [(line.resource_id, window, 1)], window.end


def hold_before(plan, demand, offer, resources, to_step, previous_end, previous_label, facility):
    """Check a stated drug-substance hold before ``to_step``; return (reasons, uses, hold end, label).

    No stated hold leaves timing unchanged. A hold starts when the previous step
    ends, lasts no longer than the demand's stability limit, finishes by the
    deadline, and sits in cold storage at the previous step's facility (judged
    only when both facilities are known). The next leg or step must start at its
    end, which the existing timing checks enforce. Its cold-storage volume
    competes with storage for cumulative capacity. A hold supplied without the
    demand's limit, temperature or volume, or with an unresolved resource, is
    UNKNOWN; its stated end still times the next step.
    """
    hold = next((item for item in offer.holds if item.before_step == to_step), None)
    if hold is None:
        return [], [], previous_end, previous_label
    label = f"hold before {to_step.replace('_', '-')}"
    cold = resources.get(hold.resource_id)
    if (cold is None or demand.hold_max_hours is None or demand.hold_temp_c is None
            or demand.hold_volume_liters is None):
        return [issue("MISSING_HOLD", f"{label}: hold resource, stability limit, temperature, or volume is unresolved",
                      True)], [], hold.end, "hold"
    if cold.kind != "COLD_STORAGE":
        return [issue("WRONG_RESOURCE_KIND", f"{label.capitalize()} must reference cold storage")], [], hold.end, "hold"
    reasons = evidence_issues(hold.evidence, plan.as_of, hold.end, label) + resource_issues(cold, hold, plan.as_of)
    if ((previous_end is not None and hold.start != previous_end)
            or hold.end > min(plan.horizon_end, demand.latest_end)):
        reasons.append(issue("HOLD_TIMING_MISMATCH",
                             f"{label.capitalize()} must begin at {previous_label} end and finish by the deadline"))
    if (hold.end - hold.start).total_seconds() > demand.hold_max_hours * 3600:
        reasons.append(issue("HOLD_TOO_LONG", f"{label}: exceeds the stated drug-substance hold limit"))
    if facility is not None and cold.facility_id != facility:
        reasons.append(issue("HOLD_FACILITY_MISMATCH", f"{label}: {cold.resource_id} is not at {facility}, "
                                                       f"where {previous_label} ran"))
    if cold.temperature_min_c is None or cold.temperature_max_c is None:
        reasons.append(issue("MISSING_TEMPERATURE", f"{label}: cold-storage temperature envelope is unresolved", True))
    elif not cold.temperature_min_c <= demand.hold_temp_c <= cold.temperature_max_c:
        reasons.append(issue("HOLD_TEMPERATURE_MISMATCH", f"{label}: storage envelope excludes the hold temperature"))
    if cold.capacity_liters < demand.hold_volume_liters:
        reasons.append(issue("HOLD_CAPACITY", f"{label}: cold-storage volume is insufficient"))
    return reasons, [(cold.resource_id, hold, demand.hold_volume_liters)], hold.end, "hold"


def arrive(plan, demand, offer, to_step, previous_end, previous_label, from_facility, to_facility):
    """Check the transit leg into ``to_step``; return (reasons, arrival time, label for the next check).

    A leg is required when both facilities are known and differ; a missing one is
    UNKNOWN. A supplied leg is checked even within one facility. The leg must
    leave when the previous step ends, last at least its stated hours, arrive by
    the deadline, keep the product's storage temperature inside its envelope and
    carry evidence covering the shipment. Lanes have no capacity in this model.
    """
    leg = next((item for item in offer.transit_legs if item.to_step == to_step), None)
    target = to_step.replace("_", "-")
    if leg is None:
        if from_facility is not None and to_facility is not None and from_facility != to_facility:
            return [issue("MISSING_TRANSIT", f"No transit leg from {from_facility} to {to_facility} ({target})", True)], None, "transit"
        return [], previous_end, previous_label
    label = f"transit to {target}"
    reasons = evidence_issues(leg.evidence, plan.as_of, leg.end, label)
    if ((previous_end is not None and leg.start != previous_end)
            or leg.end > min(plan.horizon_end, demand.latest_end)
            or (leg.end - leg.start).total_seconds() < leg.min_hours * 3600):
        reasons.append(issue("TRANSIT_TIMING_MISMATCH",
                             f"{label.capitalize()} must leave at {previous_label} end, meet its stated duration, "
                             "and arrive by the deadline"))
    if demand.storage_temp_c is None or leg.temperature_min_c is None or leg.temperature_max_c is None:
        reasons.append(issue("MISSING_TRANSIT_TEMPERATURE", f"{label}: product temperature or shipping envelope is unresolved", True))
    elif not leg.temperature_min_c <= demand.storage_temp_c <= leg.temperature_max_c:
        reasons.append(issue("TRANSIT_TEMPERATURE_MISMATCH", f"{label}: shipping envelope excludes the product temperature"))
    return reasons, leg.end, "transit"


def resource_issues(resource, window, as_of):
    reasons = evidence_issues(resource.evidence, as_of, window.end, resource.resource_id)
    if resource.status != "AVAILABLE":
        reasons.append(issue("RESOURCE_UNAVAILABLE", f"{resource.resource_id}: {resource.status}", resource.status == "UNKNOWN"))
    if window.start < resource.start or window.end > resource.end:
        reasons.append(issue("RESOURCE_WINDOW", f"{resource.resource_id}: availability does not cover the reservation"))
    return reasons


def add_capacity_constraints(solver, variables, usage, resources, reservations):
    """Add interval-boundary capacity constraints; return them for conflict explanations.

    Every start/end boundary partitions time into constant-usage intervals.
    Bioreactors and formulation/fill-finish lines are exclusive; cold storage
    has cumulative liter capacity. ``usage`` maps a variable key to its
    (resource_id, interval, quantity) records. Shared by the strict planner and
    the original allocator's opt-in dependency checks.
    """
    resource_constraints = []
    for resource_id, resource in sorted(resources.items()):
        uses = [(key, interval, quantity) for key, records in usage.items()
                for rid, interval, quantity in records if rid == resource_id]
        held = [r for r in reservations if r.resource_id == resource_id]
        boundaries = sorted({date for _, interval, _ in uses for date in (interval.start, interval.end)}
                            | {date for r in held for date in (r.start, r.end)})
        exclusive = resource.kind in EXCLUSIVE_KINDS
        capacity = 1 if exclusive else resource.capacity_liters
        for time in boundaries[:-1]:
            active = [(key, amount) for key, interval, amount in uses if interval.start <= time < interval.end]
            reserved = sum(1 if exclusive else r.volume_liters
                           for r in held if r.start <= time < r.end)
            # Existing overload cannot be repaired by this planner. It prevents new
            # usage in the affected interval and is explicitly reported by the caller.
            remaining = max(0, capacity - reserved)
            if active:
                solver.Add(solver.Sum(variables[key] * amount for key, amount in active) <= remaining)
                resource_constraints.append((resource_id, time, active, remaining))
    return resource_constraints


def capacity_conflicts(key, selected, resource_constraints, resources):
    """Explain why a feasible, unselected key does not fit beside the selected plan."""
    reasons = []
    for rid, time, active, remaining in resource_constraints:
        own = next((amount for item, amount in active if item == key), None)
        if own is not None:
            others = sum(amount for item, amount in active if item in selected and item != key)
            if own + others > remaining:
                code = "SHARED_EQUIPMENT_COLLISION" if resources[rid].kind in EXCLUSIVE_KINDS else "COLD_CAPACITY_CONFLICT"
                reason = issue(code, f"{rid}: capacity exhausted at {time.isoformat()} in the selected plan")
                if reason not in reasons:
                    reasons.append(reason)
    return reasons


def solve_plan(plan: Plan):
    resources = {r.resource_id: r for r in plan.resources}
    solver = pywraplp.Solver.CreateSolver("SCIP")
    if solver is None:
        raise RuntimeError("SCIP solver unavailable")
    solver.SetTimeLimit(5000)
    deadline = monotonic() + 15
    def optimize():
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise RuntimeError("Planner time budget exceeded; no result emitted")
        solver.SetTimeLimit(max(1, int(min(5, remaining) * 1000)))
        return solver.Solve()
    evaluations, variables, usage = {}, {}, {}
    for demand in sorted(plan.demands, key=lambda d: d.candidate_id):
        for offer in sorted(plan.offers, key=lambda s: s.slot_id):
            key = (demand.candidate_id, offer.slot_id)
            reasons, uses = assess_pair(plan, demand, offer, resources)
            evaluations[key] = reasons
            if not reasons:
                variables[key] = solver.BoolVar(f"assignment_{len(variables)}")
                usage[key] = uses
    for demand in plan.demands:
        solver.Add(solver.Sum(v for (candidate, _), v in variables.items() if candidate == demand.candidate_id) <= 1)
    for offer in plan.offers:
        solver.Add(solver.Sum(v for (_, slot), v in variables.items() if slot == offer.slot_id) <= 1)

    resource_constraints = add_capacity_constraints(solver, variables, usage, resources, plan.reservations)

    selected = set()
    if variables:
        total = solver.Sum(variables.values())
        solver.Maximize(total)
        if optimize() != pywraplp.Solver.OPTIMAL:
            raise RuntimeError("Planner did not prove an optimum; no readiness result emitted")
        count = round(solver.Objective().Value())
        solver.Add(total == count)
        # Explicit reproducibility tie-break, not a health or funding priority:
        # lexicographically prefer candidate/slot IDs while preserving the maximum.
        for key, variable in variables.items():
            solver.Maximize(variable)
            if optimize() != pywraplp.Solver.OPTIMAL:
                raise RuntimeError("Planner tie-break did not complete; no result emitted")
            value = round(variable.solution_value())
            solver.Add(variable == value)
            if value:
                selected.add(key)

    assessments = []
    for key, reasons in evaluations.items():
        reasons = list(reasons)
        if key in variables and key not in selected:
            for reason in capacity_conflicts(key, selected, resource_constraints, resources):
                if reason not in reasons:
                    reasons.append(reason)
            if not reasons:
                reasons.append(issue("ALTERNATIVE_NOT_SELECTED", "Feasible alternative omitted by the maximum-count allocation and ID tie-break"))
        state = "ALLOCATED" if key in selected else ("BLOCKED" if any(r["classification"] == "BLOCKED" for r in reasons) else "UNKNOWN")
        assessments.append({"candidate_id": key[0], "slot_id": key[1], "state": state, "reasons": reasons})
    allocations = dict(sorted(selected))
    unresolved = []
    for demand in sorted(plan.demands, key=lambda d: d.candidate_id):
        if demand.candidate_id not in allocations:
            options = [item for item in assessments if item["candidate_id"] == demand.candidate_id]
            state = "UNKNOWN" if not options or any(item["state"] == "UNKNOWN" for item in options) else "BLOCKED"
            unresolved.append({"candidate_id": demand.candidate_id, "state": state})
    warnings = []
    for resource in plan.resources:
        reservations = [r for r in plan.reservations if r.resource_id == resource.resource_id]
        for time in sorted({r.start for r in reservations}):
            exclusive = resource.kind in EXCLUSIVE_KINDS
            used = sum((1 if exclusive else r.volume_liters)
                       for r in reservations if r.start <= time < r.end)
            capacity = 1 if exclusive else resource.capacity_liters
            if used > capacity:
                warnings.append(f"Existing commitments already exceed capacity for {resource.resource_id} at {time.isoformat()}")
    return {"allocations": allocations, "unresolved": unresolved, "assessments": assessments,
            "warnings": warnings, "as_of": plan.as_of.isoformat(), "solver_status": "OPTIMAL",
            "human_authorization": False, "independent_evidence_verification": False}
