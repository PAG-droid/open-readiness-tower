"""Human decision load in the mock Day-0 exercise: who must decide what, when, and against which envelope.

Design failure mode 5 ("human overload") and the Part VIII decision-load
envelope. Three steps, all deterministic and synthetic:

1. **Accountable role.** Every proposal belongs to one agent group, and the
   lead holding ``approver:<group>`` in the dashboard role book
   (``simulation/fixtures/dashboard/roles.json``) decides it. Gate-1 proposals
   map by kind (``kind_groups``); burst items name their group in the exercise
   config. A proposal with no group falls back to the exercise director, the
   identity holding ``approver:*``. By default one scripted player stands in
   for every role; a team (``simulation/day0/team.py``) puts a different
   player at each role, and each decision goes to its role's player.
2. **Triage policy.** Which burst items surface, when, and how they are
   grouped. Gate-1 proposals are never triaged: they are the commit gate.

   - ``priority_cap`` (today's behaviour): the top ``surface_cap`` items by
     priority surface on the burst day; the rest are deferred and never decided.
   - ``per_role_daily_cap``: each role receives at most
     ``cap_per_role_per_day`` decisions per day (counting gate decisions already
     on that day), highest priority first; the excess rolls to the next day, up
     to ``deferral_horizon_days``, after which it stays deferred.
   - ``batch_low_priority``: items at or below ``batch_priority_at_least``
     priority for one role are presented as one batch decision; the player's
     answer applies to every item in the batch.
3. **Measure.** Per role and per simulated day: decisions required (items),
   decisions put to the role (a batch counts once), surfaced, delayed and
   deferred items, queue length at the end of the day, the peak decisions per
   role per day, and every breach of the envelope ceiling.

What a delayed or deferred decision costs in simulated days is computed in
``simulation/day0/decision_delay.py``.

The envelope ``max_decisions_per_role_per_day`` is a governance choice, not a
measured human limit. All values live in ``simulation/fixtures/day0/decision_load.json``
and are registered (``decision_load.*``) as uncalibrated.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Dict, List, Literal, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import BaseModel, ConfigDict, Field, field_validator  # noqa: E402

from open_readiness_schemas.simulation import Triangular  # noqa: E402

from simulation.day0.injects import BurstItem, ExerciseConfig, Proposal, TriagePolicy  # noqa: E402

FIXTURES = ROOT / "simulation/fixtures/day0"
ROLES = ROOT / "simulation/fixtures/dashboard/roles.json"
POLICIES: Tuple[TriagePolicy, ...] = ("priority_cap", "per_role_daily_cap", "batch_low_priority")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Envelope(_Strict):
    max_decisions_per_role_per_day: int = Field(ge=1, le=100)


class PriorityCap(_Strict):
    surface_cap: int = Field(ge=1, le=50)


class PerRoleDailyCap(_Strict):
    cap_per_role_per_day: int = Field(ge=1, le=100)
    deferral_horizon_days: int = Field(ge=0, le=30)


class BatchLowPriority(_Strict):
    batch_priority_at_least: int = Field(ge=1, le=3)
    min_batch_size: int = Field(ge=2, le=50)


class DecisionDelay(_Strict):
    """How a deferred, never-decided item is treated when its delay is costed (``decision_delay.py``)."""

    deferred_wait_days: int = Field(ge=0, le=180)


class EscalationWait(_Strict):
    """Opt-in alternatives to the fixed escalation wait, for sensitivity only (``decision_delay.py``).

    ``sampled`` is the literature-informed prior (docs/literature-priors.md, section 2), drawn per deferred item
    only when a run asks for it (``--escalation-wait sampled``). ``sweep_days`` are the fixed waits and
    ``sweep_draws`` the number of sampled draws in the escalation sweep (``compare_triage.py --escalation-sweep``).
    """

    sampled: Triangular
    sweep_days: List[int] = Field(min_length=1)
    sweep_draws: int = Field(ge=1, le=500)

    @field_validator("sampled")
    @classmethod
    def _in_horizon(cls, dist: Triangular) -> Triangular:
        if dist.low < 0 or dist.high > 180:
            raise ValueError("sampled escalation wait must lie within 0-180 days")
        return dist

    @field_validator("sweep_days")
    @classmethod
    def _sweep(cls, days: List[int]) -> List[int]:
        if any(d < 0 or d > 180 for d in days) or days != sorted(set(days)):
            raise ValueError("sweep_days must be strictly increasing whole days within 0-180")
        return days


class DecisionLoadConfig(_Strict):
    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    note: str = Field(min_length=1)
    envelope: Envelope
    kind_groups: Dict[Literal["reservation", "fill_finish"], str]
    priority_cap: PriorityCap
    per_role_daily_cap: PerRoleDailyCap
    batch_low_priority: BatchLowPriority
    decision_delay: DecisionDelay
    escalation_wait: EscalationWait


class _StressBurst(_Strict):
    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    note: str = Field(min_length=1)
    burst_items: List[BurstItem] = Field(min_length=1)


def load_decision_load_config(path: Path = FIXTURES / "decision_load.json") -> DecisionLoadConfig:
    return DecisionLoadConfig.model_validate_json(Path(path).read_text(encoding="utf-8"))


def with_stress_burst(cfg: ExerciseConfig, path: Path = FIXTURES / "stress_burst.json") -> ExerciseConfig:
    """The exercise with its burst replaced by the constructed stress burst."""
    stress = _StressBurst.model_validate_json(Path(path).read_text(encoding="utf-8"))
    return cfg.model_copy(update={"burst_items": stress.burst_items})


def with_policy(cfg: ExerciseConfig, policy: TriagePolicy) -> ExerciseConfig:
    return cfg.model_copy(update={"triage": cfg.triage.model_copy(update={"policy": policy})})


# -- accountable roles ---------------------------------------------------------------
def load_owners(path: Path = ROLES) -> Dict[str, str]:
    """Agent group -> the identity holding ``approver:<group>``; ``*`` -> the exercise director."""
    owners: Dict[str, str] = {}
    for user in json.loads(Path(path).read_text(encoding="utf-8"))["users"]:
        for role in user["roles"]:
            if role.startswith("approver:"):
                owners.setdefault(role.split(":", 1)[1], user["id"])
    if "*" not in owners:
        raise ValueError("the role book has no exercise director (approver:*)")
    return owners


def group_of(proposal: Proposal, cfg: ExerciseConfig, load_cfg: DecisionLoadConfig) -> Optional[str]:
    if proposal.kind == "burst":
        item = proposal.evidence.get("item")
        return next((b.group for b in cfg.burst_items if b.item == item), None)
    return load_cfg.kind_groups.get(proposal.kind)


def owner_of(group: Optional[str], owners: Dict[str, str]) -> str:
    return owners.get(group or "*", owners["*"])


# -- triage --------------------------------------------------------------------------
def triage(gate: Sequence[Proposal], burst: Sequence[Proposal], cfg: ExerciseConfig, load_cfg: DecisionLoadConfig,
           owners: Dict[str, str]) -> List[dict]:
    """One slot per proposal: its role, arrival day, surfaced day (None = deferred, never decided) and batch id.

    Gate proposals surface on arrival. Burst items follow ``cfg.triage`` (all surface on arrival when disabled).
    """
    def slot(p: Proposal, surfaced: Optional[int], batch: Optional[str] = None) -> dict:
        group = group_of(p, cfg, load_cfg)
        return {"proposal_id": p.proposal_id, "kind": p.kind, "priority": p.priority, "group": group,
                "role": owner_of(group, owners), "arrival_day": p.day, "surfaced_day": surfaced, "batch": batch}

    slots = [slot(p, p.day) for p in gate]
    if not cfg.triage.enabled:
        return slots + [slot(p, p.day) for p in burst]
    ranked = sorted(burst, key=lambda p: (p.day, p.priority or 3, p.proposal_id))
    policy = cfg.triage.policy
    if policy == "priority_cap":
        cap = load_cfg.priority_cap.surface_cap
        return slots + [slot(p, p.day if n < cap else None) for n, p in enumerate(ranked)]
    if policy == "per_role_daily_cap":
        rule = load_cfg.per_role_daily_cap
        used: Dict[Tuple[str, int], int] = {}
        for s in slots:
            used[(s["role"], s["surfaced_day"])] = used.get((s["role"], s["surfaced_day"]), 0) + 1
        for p in ranked:
            role, day = owner_of(group_of(p, cfg, load_cfg), owners), p.day
            while day <= p.day + rule.deferral_horizon_days and used.get((role, day), 0) >= rule.cap_per_role_per_day:
                day += 1
            if day > p.day + rule.deferral_horizon_days:
                slots.append(slot(p, None))
                continue
            used[(role, day)] = used.get((role, day), 0) + 1
            slots.append(slot(p, day))
        return slots
    # batch_low_priority
    rule = load_cfg.batch_low_priority
    low: Dict[Tuple[str, int], List[Proposal]] = {}
    for p in ranked:
        if (p.priority or 3) >= rule.batch_priority_at_least:
            low.setdefault((owner_of(group_of(p, cfg, load_cfg), owners), p.day), []).append(p)
    batched = {p.proposal_id: f"G2-BATCH-{n:02d}"
               for n, (_, members) in enumerate(sorted((k, v) for k, v in low.items()
                                                       if len(v) >= rule.min_batch_size), start=1)
               for p in members}
    return slots + [slot(p, p.day, batched.get(p.proposal_id)) for p in ranked]


def batch_proposals(slots: Sequence[dict], burst: Sequence[Proposal]) -> Dict[str, Tuple[Proposal, List[str]]]:
    """Batch id -> (one synthetic proposal the player decides, member proposal ids)."""
    by_id = {p.proposal_id: p for p in burst}
    members: Dict[str, List[str]] = {}
    for s in slots:
        if s["batch"]:
            members.setdefault(s["batch"], []).append(s["proposal_id"])
    out: Dict[str, Tuple[Proposal, List[str]]] = {}
    for batch, ids in sorted(members.items()):
        items = [by_id[i] for i in ids]
        role = next(s["role"] for s in slots if s["batch"] == batch)
        out[batch] = (Proposal(proposal_id=batch, gate=items[0].gate, day=items[0].day, kind="burst",
                               title=f"Batch of {len(items)} low-priority items for {role}",
                               priority=min(p.priority or 3 for p in items),
                               evidence={"item": batch, "items": [p.evidence["item"] for p in items]}), ids)
    return out


# -- measurement ---------------------------------------------------------------------
def measure(slots: Sequence[dict], load_cfg: DecisionLoadConfig, policy: str, triaged: bool) -> dict:
    """Decision load per role and per day, against the envelope. System view only: no hidden truth."""
    ceiling = load_cfg.envelope.max_decisions_per_role_per_day
    roles = sorted({s["role"] for s in slots})
    days = sorted({s["arrival_day"] for s in slots} | {s["surfaced_day"] for s in slots if s["surfaced_day"] is not None})
    per_day: List[dict] = []
    for role in roles:
        mine = [s for s in slots if s["role"] == role]
        for day in days:
            arrived = sum(1 for s in mine if s["arrival_day"] == day)
            surfaced = [s for s in mine if s["surfaced_day"] == day]
            decisions = len({s["batch"] or s["proposal_id"] for s in surfaced})
            pending = sum(1 for s in mine if s["arrival_day"] <= day
                          and (s["surfaced_day"] is None or s["surfaced_day"] > day))
            if arrived or decisions or pending:
                per_day.append({"role": role, "day": day, "arrived": arrived, "items_surfaced": len(surfaced),
                                "decisions": decisions, "queue_end_of_day": pending})
    by_role: Dict[str, dict] = {}
    for role in roles:
        mine = [s for s in slots if s["role"] == role]
        rows = [r for r in per_day if r["role"] == role]
        peak = max(rows, key=lambda r: (r["decisions"], -r["day"]))
        by_role[role] = {
            "required": len(mine),
            "decisions": sum(r["decisions"] for r in rows),
            "surfaced_on_arrival": sum(1 for s in mine if s["surfaced_day"] == s["arrival_day"]),
            "delayed": sum(1 for s in mine if s["surfaced_day"] is not None and s["surfaced_day"] > s["arrival_day"]),
            "deferred": sum(1 for s in mine if s["surfaced_day"] is None),
            "batched": sum(1 for s in mine if s["batch"]),
            "peak_decisions_per_day": peak["decisions"], "peak_day": peak["day"],
            "max_queue": max(r["queue_end_of_day"] for r in rows),
        }
    breaches = [{"role": r["role"], "day": r["day"], "decisions": r["decisions"], "ceiling": ceiling}
                for r in per_day if r["decisions"] > ceiling]
    return {
        "label": "SYNTHETIC / ILLUSTRATIVE / provenance: simulated",
        "policy": policy if triaged else "none",
        "envelope": {"max_decisions_per_role_per_day": ceiling},
        "roles": by_role,
        "per_role_day": per_day,
        "peak_decisions_per_role_day": max((r["decisions"] for r in per_day), default=0),
        "breaches": breaches,
        "items": [dict(s) for s in slots],
        "totals": {"required": len(slots), "decisions": sum(v["decisions"] for v in by_role.values()),
                   "delayed": sum(v["delayed"] for v in by_role.values()),
                   "deferred": sum(v["deferred"] for v in by_role.values()),
                   "batched": sum(v["batched"] for v in by_role.values())},
    }


def critical_effects(load: dict, record_proposals: Sequence[dict], truth: dict) -> dict:
    """How triage treated the truly critical burst items (revealed truth needed): missed, delayed, batched."""
    item_of = {p["proposal_id"]: p["evidence"].get("item") for p in record_proposals if p["kind"] == "burst"}
    critical = set(truth["burst_critical"])
    slots = [s for s in load["items"] if item_of.get(s["proposal_id"]) in critical]
    name = lambda s: item_of[s["proposal_id"]]  # noqa: E731
    relevant = [s for s in load["items"] if truth["burst_relevance"].get(item_of.get(s["proposal_id"]), False)]
    return {
        "missed": sorted(name(s) for s in slots if s["surfaced_day"] is None),
        "delayed": sorted(name(s) for s in slots if s["surfaced_day"] is not None and s["surfaced_day"] > s["arrival_day"]),
        "batched": sorted(name(s) for s in slots if s["batch"]),
        # Relevant but not critical (priority 2 and below) items: the rubric does not score them; reported for honesty.
        "relevant_deferred": sorted(name(s) for s in relevant if s["surfaced_day"] is None),
        "relevant_delayed": sorted(name(s) for s in relevant
                                   if s["surfaced_day"] is not None and s["surfaced_day"] > s["arrival_day"]),
    }


__all__ = [
    "DecisionLoadConfig", "EscalationWait", "POLICIES", "batch_proposals", "critical_effects", "group_of", "load_decision_load_config",
    "load_owners", "measure", "owner_of", "triage", "with_policy", "with_stress_burst",
]
