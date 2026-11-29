"""Validate a small, data-only scenario proposal and evaluate its expected outcome."""

import argparse
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
from typing import Literal

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator
from open_readiness_schemas.planning import Plan
from services.constraint_solver.readiness import solve_plan
from simulation.readiness_benchmark.run_benchmark import FIXTURES

MAX_BYTES = 32768
FIELDS = {
    "resources": {"status", "capacity_liters", "temperature_min_c", "temperature_max_c", "evidence_missing", "evidence_valid_until"},
    "offers": {"status", "resource_id", "evidence_missing", "evidence_valid_until"},
}


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    collection: Literal["resources", "offers"]
    record_id: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")
    field: str
    value: JsonValue

    @model_validator(mode="after")
    def allowed_value(self):
        if self.field not in FIELDS[self.collection]:
            raise ValueError("field is not editable in this collection")
        if self.field == "status" and self.value not in ("AVAILABLE", "UNAVAILABLE", "UNKNOWN"):
            raise ValueError("invalid status")
        if self.field in {"capacity_liters", "temperature_min_c", "temperature_max_c"}:
            if type(self.value) not in (int, float) or abs(self.value) > 1e9 or not math.isfinite(self.value):
                raise ValueError("a finite number is required")
            if self.field == "capacity_liters" and self.value <= 0:
                raise ValueError("capacity must be positive")
        if self.field == "evidence_missing" and self.value is not True:
            raise ValueError("evidence_missing must be true")
        if self.field == "evidence_valid_until":
            if not isinstance(self.value, str):
                raise ValueError("validity requires an ISO timestamp")
            datetime.fromisoformat(self.value)
        if self.field == "resource_id" and self.value is not None:
            if not isinstance(self.value, str) or len(self.value) > 80 or not self.value.replace("_", "").replace("-", "").isalnum():
                raise ValueError("resource identity must be a simple identifier or null")
        return self


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1]
    synthetic_only: Literal[True]
    base_case: str = Field(pattern=r"^[0-9]{2}_[a-z_]+$")
    base_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    checkpoint_day: int = Field(strict=True, ge=0, le=100)
    title: str = Field(min_length=1, max_length=120)
    explanation: str = Field(min_length=1, max_length=2000)
    expected_allocated: int = Field(strict=True, ge=0, le=20)
    changes: list[Change] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def no_repeated_edits(self):
        keys = [(c.collection, c.record_id, c.field) for c in self.changes]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate edit")
        if not self.title.strip() or not self.explanation.strip():
            raise ValueError("title and explanation must contain text")
        return self


def expand(proposal: Proposal):
    # Select only a known fixture; a proposal can never choose arbitrary files.
    paths = {path.stem: path for path in FIXTURES.glob("*.json")}
    if proposal.base_case not in paths:
        raise ValueError("unknown base case")
    raw = paths[proposal.base_case].read_bytes()
    if sha256(raw).hexdigest() != proposal.base_sha256:
        raise ValueError("base fixture changed; export a new proposal from the current report")
    source = json.loads(raw)
    checkpoints = [item for item in source["checkpoints"] if item["day"] == proposal.checkpoint_day]
    if len(checkpoints) != 1:
        raise ValueError("unknown or ambiguous checkpoint")
    data = deepcopy(checkpoints[0]["plan"])
    for change in proposal.changes:
        key = "resource_id" if change.collection == "resources" else "slot_id"
        matches = [item for item in data[change.collection] if item[key] == change.record_id]
        if len(matches) != 1:
            raise ValueError("unknown edit target")
        record = matches[0]
        if change.field == "evidence_missing":
            record["evidence"] = None
        elif change.field == "evidence_valid_until":
            if record.get("evidence") is None:
                raise ValueError("cannot change validity on a missing evidence record")
            record["evidence"]["valid_until"] = change.value
        else:
            record[change.field] = change.value
    plan = Plan.model_validate(data)
    if proposal.expected_allocated > len(plan.demands):
        raise ValueError("expected allocations exceed the number of programs")
    return plan


def evaluate(proposal: Proposal):
    plan = expand(proposal)
    result = solve_plan(plan)
    observed = len(result["allocations"])
    return plan, {"schema_version": 1, "synthetic_only": True,
                  "expected_allocated": proposal.expected_allocated, "observed_allocated": observed,
                  "expectation_matches": observed == proposal.expected_allocated,
                  "result": result}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("proposal", type=Path)
    parser.add_argument("--output", type=Path, default=Path("artifacts/contributions"))
    args = parser.parse_args(argv)
    try:
        with args.proposal.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("proposal exceeds 32 KiB")
        proposal = Proposal.model_validate_json(raw)
        plan, observation = evaluate(proposal)
        digest = sha256(raw).hexdigest()[:16]
        directory = args.output / digest
        directory.mkdir(parents=True, exist_ok=True)
        fixture = {"case_id": "contribution_" + digest, "title": proposal.title,
                   "question": proposal.explanation, "checkpoints": [{"day": proposal.checkpoint_day,
                   "description": proposal.explanation, "plan": plan.model_dump(mode="json"),
                   "expected_allocated": proposal.expected_allocated, "expected_reasons": []}]}
        for name, content in (("fixture.json", fixture), ("result.json", observation)):
            (directory / name).write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(2, f"Proposal rejected: {exc}\n")
    matched = observation["expectation_matches"]
    print(f"{'MATCH' if matched else 'MISMATCH'}: expected {proposal.expected_allocated}, observed {observation['observed_allocated']} allocated.")
    print(f"Validated fixture and solver result: {directory.as_posix()}")
    print("A mismatch is a reviewable counterexample, not proof of a solver defect. No action is authorized.")
    return 0 if matched else 1


if __name__ == "__main__":
    raise SystemExit(main())
