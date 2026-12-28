"""Transactional synthetic scenario state, impact records, and human-review proposals."""

from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from open_readiness_schemas.models import ActionRecord, ActionState, ManufacturingCapacitySlot, SlotStatus
from open_readiness_schemas.timestamps import as_utc
from services.commitment_decay.decay import decay_slots
from services.constraint_solver.solver import BioreactorAllocationSolver

from .contracts import CommitmentUpdate, DecayTick, Scenario


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


class OutOfOrderEvent(ValueError):
    def __init__(self, *, is_tick: bool):
        super().__init__("out-of-order event requires human investigation")
        self.is_tick = is_tick


class ScenarioEngine:
    def __init__(self, scenario: Scenario, database: Path):
        self.scenario = scenario
        self.db = sqlite3.connect(database, timeout=5, isolation_level=None)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY CHECK(id=1), config_hash TEXT NOT NULL, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events (event_id TEXT PRIMARY KEY, payload_hash TEXT NOT NULL, result TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS proposals (action_id TEXT PRIMARY KEY, body TEXT NOT NULL);
        """)
        configuration = scenario.model_dump(mode="json", exclude={"candidates": {"__all__": {"timestamp_emitted"}}})
        digest = sha256(canonical(configuration).encode()).hexdigest()
        initial = {"as_of": scenario.start_at.isoformat(), "slots": [s.model_dump(mode="json") for s in scenario.slots]}
        self.db.execute("INSERT OR IGNORE INTO state VALUES (1, ?, ?)", (digest, canonical(initial)))
        if self.db.execute("SELECT config_hash FROM state WHERE id=1").fetchone()[0] != digest:
            self.close()
            raise ValueError("database belongs to a different scenario configuration")

    def close(self):
        self.db.close()

    def _state(self):
        return json.loads(self.db.execute("SELECT body FROM state WHERE id=1").fetchone()[0])

    def _evaluate(self, state, as_of):
        slots = [ManufacturingCapacitySlot.model_validate(s) for s in state["slots"]]
        result = BioreactorAllocationSolver.solve(self.scenario.candidates, slots, as_of=as_of)
        return {"as_of": as_of.isoformat(), "allocations": result.allocations,
                "unallocated_candidates": result.unallocated_candidates, "conflicts": result.conflicts}

    def snapshot(self, as_of):
        as_of = as_utc(as_of)
        state = self._state()
        if as_of < as_utc(datetime.fromisoformat(state["as_of"])):
            raise ValueError("cannot evaluate past state after later updates")
        return self._evaluate(state, as_of)

    def proposals(self):
        return [json.loads(row[0]) for row in self.db.execute("SELECT body FROM proposals ORDER BY action_id")]

    def results(self):
        return [json.loads(row[0]) for row in self.db.execute("SELECT result FROM events ORDER BY rowid")]

    def decay_transitions(self):
        """Audit records of every slot a decay tick moved to EXPIRED, in commit order."""
        return [t for r in self.results() if r.get("event_type") == "decay_tick" for t in r["transitions"]]

    def apply(self, event: CommitmentUpdate | DecayTick):
        payload_hash = sha256(canonical(event.model_dump(mode="json")).encode()).hexdigest()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            previous = self.db.execute("SELECT payload_hash, result FROM events WHERE event_id=?", (event.event_id,)).fetchone()
            if previous:
                if previous[0] != payload_hash:
                    raise ValueError("event ID reused with a different payload")
                self.db.execute("COMMIT")
                return json.loads(previous[1]), True
            state = self._state()
            if event.scenario_id != self.scenario.scenario_id:
                raise ValueError("event belongs to another scenario")
            if isinstance(event, DecayTick):
                report = self._apply_decay(event, state)
            else:
                report = self._apply_commitment(event, state)
            self.db.execute("UPDATE state SET body=? WHERE id=1", (canonical(state),))
            self.db.execute("INSERT INTO events VALUES (?, ?, ?)", (event.event_id, payload_hash, canonical(report)))
            self.db.execute("COMMIT")
            return report, False
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def _check_time(self, state, at, *, is_tick=False):
        if not self.scenario.start_at <= at <= self.scenario.start_at + timedelta(days=100):
            raise ValueError("event is outside the 100-day scenario horizon")
        if at < as_utc(datetime.fromisoformat(state["as_of"])):
            raise OutOfOrderEvent(is_tick=is_tick)

    def _apply_commitment(self, event: CommitmentUpdate, state):
        self._check_time(state, event.effective_at)
        matches = [s for s in state["slots"] if s["slot_id"] == event.slot_id]
        if len(matches) != 1:
            raise ValueError("event refers to an unknown slot")
        before = self._evaluate(state, as_utc(datetime.fromisoformat(state["as_of"])))
        # Parsed changes remain synthetic claims; no source authenticity is asserted.
        matches[0].update(status=event.status.value, evidence_expires_at=event.evidence_expires_at.isoformat(), evidence_hash=event.source_sha256)
        state["as_of"] = event.effective_at.isoformat()
        after = self._evaluate(state, event.effective_at)
        newly_unallocated = sorted(set(after["unallocated_candidates"]) - set(before["unallocated_candidates"]))
        changes = sorted(c.candidate_id for c in self.scenario.candidates
                         if before["allocations"].get(c.candidate_id) != after["allocations"].get(c.candidate_id))
        actions = []
        for candidate_id in newly_unallocated:
            action = ActionRecord(
                action_id=f"review-{sha256((event.event_id + ':' + candidate_id).encode()).hexdigest()[:24]}",
                domain="MANUFACTURING", state=ActionState.PROPOSED,
                title=f"Review lost allocation for {candidate_id}",
                description="Review the commitment evidence and assess an alternative slot. This proposal does not reserve capacity or authorize operations.",
                assigned_human_owner=self.scenario.accountable_human_owner,
                executing_partner_id="UNASSIGNED_PENDING_HUMAN_REVIEW",
                created_at=event.effective_at, updated_at=event.effective_at,
            ).model_dump(mode="json")
            actions.append(action)
            self.db.execute("INSERT INTO proposals VALUES (?, ?)", (action["action_id"], canonical(action)))
        return {"event_id": event.event_id, "scenario_id": event.scenario_id,
                "source_sha256": event.source_sha256, "source_name": event.source_name,
                "slot_id": event.slot_id, "effective_at": event.effective_at.isoformat(),
                "before": before, "after": after, "allocation_changed_candidates": changes,
                "newly_unallocated_candidates": newly_unallocated, "proposals_created": actions,
                "human_authorization": False, "independent_evidence_verification": False}

    def _apply_decay(self, tick: DecayTick, state):
        """Run the commitment-decay pass at the tick's instant.

        This call does not pass attestations, so it reads ``evidence_expires_at`` only.

        Only the status of each slot decay moved to EXPIRED changes, in place, so slot
        order and every other field are untouched. Decay never overwrites a status a
        person set and never restores an expired slot (see services/commitment_decay).
        Warnings and allocation changes are reported; no proposal is created.
        """
        self._check_time(state, tick.as_of, is_tick=True)
        before = self._evaluate(state, as_utc(datetime.fromisoformat(state["as_of"])))
        slots = [ManufacturingCapacitySlot.model_validate(s) for s in state["slots"]]
        result = decay_slots(slots, as_of=tick.as_of, warn_within=timedelta(days=tick.warn_within_days))
        expired = {t.slot_id for t in result.transitions}
        for slot in state["slots"]:
            if slot["slot_id"] in expired:
                slot["status"] = SlotStatus.EXPIRED.value
        state["as_of"] = tick.as_of.isoformat()
        after = self._evaluate(state, tick.as_of)
        newly_unallocated = sorted(set(after["unallocated_candidates"]) - set(before["unallocated_candidates"]))
        changes = sorted(c.candidate_id for c in self.scenario.candidates
                         if before["allocations"].get(c.candidate_id) != after["allocations"].get(c.candidate_id))
        return {"event_type": "decay_tick", "event_id": tick.event_id, "scenario_id": tick.scenario_id,
                "as_of": tick.as_of.isoformat(), "warn_within_days": tick.warn_within_days,
                "transitions": [t.model_dump(mode="json") for t in result.transitions],
                "warnings": [w.model_dump(mode="json") for w in result.warnings],
                "before": before, "after": after, "allocation_changed_candidates": changes,
                "newly_unallocated_candidates": newly_unallocated, "proposals_created": [],
                "human_authorization": False, "independent_evidence_verification": False}
