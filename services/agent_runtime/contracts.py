"""Strict contracts for the Phase 2 synthetic demonstrator (not live partner data)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from open_readiness_schemas.models import CandidateIntervention, ManufacturingCapacitySlot, SlotStatus
from open_readiness_schemas.timestamps import as_utc


class CommitmentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    event_id: str = Field(pattern=r"^evt-[0-9a-f]{64}$")
    scenario_id: str = Field(min_length=1, max_length=80)
    source_name: str = Field(min_length=1, max_length=160)
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    effective_at: datetime
    slot_id: str = Field(min_length=1, max_length=80)
    status: SlotStatus
    evidence_expires_at: datetime

    @field_validator("effective_at", "evidence_expires_at")
    @classmethod
    def utc(cls, value: datetime) -> datetime:
        return as_utc(value)

    @model_validator(mode="after")
    def content_addressed_id(self):
        if self.event_id != f"evt-{self.source_sha256}":
            raise ValueError("event_id must match source_sha256")
        return self


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str = Field(min_length=1, max_length=80)
    start_at: datetime
    horizon_days: Literal[100] = 100
    accountable_human_owner: str = Field(min_length=1)
    candidates: list[CandidateIntervention] = Field(min_length=1, max_length=20)
    slots: list[ManufacturingCapacitySlot] = Field(min_length=1, max_length=50)

    @field_validator("start_at")
    @classmethod
    def utc(cls, value: datetime) -> datetime:
        return as_utc(value)

    @model_validator(mode="after")
    def unique_ids(self):
        for records, field in ((self.candidates, "candidate_id"), (self.slots, "slot_id")):
            ids = [getattr(record, field) for record in records]
            if len(ids) != len(set(ids)):
                raise ValueError(f"duplicate {field}")
        return self
