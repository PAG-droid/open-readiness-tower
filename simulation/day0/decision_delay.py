"""What a delayed or deferred decision costs the simulated response in the mock Day-0 exercise.

Triage (``simulation/day0/decision_load.py``) decides when each burst item is
put to a human. This module turns that timing into simulated days:

1. **Which work an item unblocks.** A burst item may name one activity of the
   activity graph (``unblocks`` in the exercise config); most name none. It is
   an exercise-design input, like the item's priority and relevance.
2. **Delay.** An item decided ``d`` days after it arrived is delayed ``d``
   days. An item triage deferred and never put to a human is treated as
   escalated outside the exercise after ``decision_delay.deferred_wait_days``
   (registered, uncalibrated): the blocked work stalls, its owner raises it, and
   it is decided then. A batched item is decided on the batch's day. Two opt-in
   alternatives exist for sensitivity, and the record names which was used
   (``escalation_wait`` in the block; absent for the default): a wait drawn per
   deferred item from the registered prior ``escalation_wait.sampled``
   (triangular, informed by docs/literature-priors.md section 2), rounded up to
   whole days, on the named stream ``day0:escalation_wait:<proposal id>`` of
   ``RandomStreams(seed, draw)``; or a fixed override taken from the registered
   ``escalation_wait.sweep_days``. Each deferred item has its own stream, so an
   item's draw does not depend on which other items were deferred, and draw
   ``k`` gives every policy and player the same wait for the same item (common
   random numbers). The world itself is drawn from ``RandomStreams(seed, 0)``
   and does not change with ``draw``.
3. **Hold.** In the undelayed run (the network model's truth run, which knows
   nothing of the burst) every unblocking decision is taken to land just in
   time for its activity. A delay of ``d`` days on an item therefore holds its
   activity's start to ``d`` days after the activity's start in the undelayed
   run. If the activity had already started before the item arrived, the item
   cannot hold it and costs nothing. Several holds on one activity keep the
   latest; holds on a chain do not add, because each is a start-no-earlier-than
   constraint.
4. **Recompute.** The existing discrete-event model (``simulate_response``)
   re-runs the response with those holds (``activity_holds``), same seed and
   same draws, so the critical path, float, the mid-response outage and the lot
   cadence decide whether a hold costs anything. An activity with float absorbs
   a hold; one on the critical path passes it to the first GMP lot and to the
   illustrative doses by day 100.

Attribution: days lost in total is the delayed run against the undelayed run.
Per role and per item, the response is re-run with only that role's (item's)
holds; these marginal costs need not add up to the total, because holds can
overlap on one chain. Only the timing of a decision costs days here: what the
player decided (approve or decline) is scored by the rubric, not simulated.

Synthetic, illustrative and uncalibrated throughout; not a forecast.
"""

from __future__ import annotations

import math
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Union

from open_readiness_schemas.simulation import RandomStreams, Triangular
from simulation.day0.injects import ExerciseConfig, Proposal

Respond = Callable[[Mapping[str, float]], object]  # activity holds -> Timeline
Wait = Union[int, Callable[[str], int]]  # days, or proposal id -> days
MILESTONE = "days_to_first_gmp_lot"
ESCALATION_STREAM = "day0:escalation_wait"


def sampled_wait(dist: Triangular, seed: int, draw: int = 0) -> Callable[[str], int]:
    """Proposal id -> escalation wait in whole days, drawn from ``dist`` on the item's own named stream.

    Rounded up: a wait of 7.2 days is decided on the eighth day. Deterministic for (seed, draw, proposal id).
    """
    streams = RandomStreams(seed, draw)
    return lambda proposal_id: math.ceil(dist.sample(streams.stream(f"{ESCALATION_STREAM}:{proposal_id}")))


def _r(value: Optional[float]) -> Optional[float]:
    return None if value is None else round(float(value), 3)


def delayed_items(slots: Sequence[dict], burst: Sequence[Proposal], cfg: ExerciseConfig,
                  deferred_wait_days: Wait) -> List[dict]:
    """One row per burst item that unblocks an activity: its role, arrival, decision day and delay in days.

    ``deferred_wait_days`` is the escalation wait of a deferred item: a number of days, or a function of the
    item's proposal id (``sampled_wait``).
    """
    wait_of = deferred_wait_days if callable(deferred_wait_days) else (lambda _pid: deferred_wait_days)
    unblocks = {b.item: b.unblocks for b in cfg.burst_items}
    item_of = {p.proposal_id: str(p.evidence["item"]) for p in burst}
    rows = []
    for s in slots:
        item = item_of.get(s["proposal_id"])
        if item is None or not unblocks.get(item):
            continue
        deferred = s["surfaced_day"] is None
        delay = wait_of(s["proposal_id"]) if deferred else s["surfaced_day"] - s["arrival_day"]
        rows.append({"item": item, "proposal_id": s["proposal_id"], "role": s["role"], "activity": unblocks[item],
                     "arrival_day": s["arrival_day"], "decided_day": s["arrival_day"] + delay if deferred
                     else s["surfaced_day"], "deferred": deferred, "delay_days": delay})
    return sorted(rows, key=lambda r: r["proposal_id"])


def holds_for(rows: Sequence[dict], undelayed) -> Dict[str, float]:
    """Activity -> earliest start, from each delayed item's delay over the activity's undelayed start.

    Annotates each row in place with ``undelayed_start_day`` and ``effect``: ``held``, ``no_delay``,
    ``already_started`` (began before the item arrived) or ``not_started_in_horizon``.
    """
    holds: Dict[str, float] = {}
    for row in rows:
        start = undelayed.activities[row["activity"]].start_day
        row["undelayed_start_day"] = _r(start)
        if row["delay_days"] <= 0:
            row["effect"] = "no_delay"
        elif start is None:
            row["effect"] = "not_started_in_horizon"
        elif start < row["arrival_day"]:
            row["effect"] = "already_started"
        else:
            row["effect"] = "held"
            holds[row["activity"]] = max(holds.get(row["activity"], start), start + row["delay_days"])
    return dict(sorted(holds.items()))


def _view(timeline, window: int) -> dict:
    return {MILESTONE: _r(timeline.milestones.get(MILESTONE)),
            "days_to_eua_dossier": _r(timeline.milestones.get("days_to_eua_dossier")),
            f"illustrative_doses_by_day_{window}": _r(timeline.doses_by_day(window))}


def _lost(base: Optional[float], late: Optional[float]) -> Optional[float]:
    """Days lost on the first GMP lot; None when the delayed run reached no first lot by the horizon."""
    if late is None:
        return None if base is not None else 0.0
    return round(late - base, 3) if base is not None else 0.0


def time_cost(rows: List[dict], undelayed, respond: Respond, roles: Sequence[str],
              deferred_wait_days: Optional[int], window: int, escalation: Optional[dict] = None) -> tuple:
    """(record block, delayed timeline). ``respond(holds)`` re-runs the response with those activity holds.

    ``escalation`` describes an opt-in escalation wait (sampled or a sweep override) and is recorded as
    ``escalation_wait``; with the default fixed wait it is None and the block is unchanged.
    """
    holds = holds_for(rows, undelayed)
    delayed = respond(holds) if holds else undelayed
    base = undelayed.milestones.get(MILESTONE)

    def marginal(selected: Sequence[dict]) -> Optional[float]:
        sub = holds_for([dict(r) for r in selected], undelayed)
        if not sub:
            return 0.0
        if sub == holds:
            return _lost(base, delayed.milestones.get(MILESTONE))
        return _lost(base, respond(sub).milestones.get(MILESTONE))

    for row in rows:
        row["days_lost_alone"] = marginal([row]) if row["effect"] == "held" else 0.0
    by_role = {role: marginal([r for r in rows if r["role"] == role]) for role in sorted(roles)}
    total = _lost(base, delayed.milestones.get(MILESTONE))
    causes = sorted(r["item"] for r in rows if r["days_lost_alone"] is None or r["days_lost_alone"] > 0)
    block = {
        "label": "SYNTHETIC / ILLUSTRATIVE / provenance: simulated",
        "deferred_wait_days": deferred_wait_days,
        "undelayed": _view(undelayed, window),
        "delayed": _view(delayed, window),
        "days_lost_first_gmp_lot": total,
        "first_lot_beyond_horizon": delayed.milestones.get(MILESTONE) is None and base is not None,
        "days_lost_by_role": by_role,
        "items": rows,
        "holds": {a: _r(d) for a, d in holds.items()},
        "caused_by": causes,
    }
    if escalation is not None:
        block["escalation_wait"] = escalation
    return block, delayed


def costs_days(block: Optional[dict]) -> bool:
    """True when decision delay pushed the first GMP lot back (or past the horizon)."""
    if not block:
        return False
    lost = block["days_lost_first_gmp_lot"]
    return block["first_lot_beyond_horizon"] or (lost is not None and lost > 1e-9)


__all__ = ["ESCALATION_STREAM", "costs_days", "delayed_items", "holds_for", "sampled_wait", "time_cost"]
