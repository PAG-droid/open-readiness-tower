"""Explicit, synthetic fixed-window planning contracts; no authorization or proofs."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .models import ProductionPlatform
from .timestamps import as_utc

Identifier = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")]
Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    @field_validator("*", mode="after")
    @classmethod
    def normalize_dates(cls, value):
        return as_utc(value) if isinstance(value, datetime) else value


class Evidence(Contract):
    digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    observed_at: datetime | None = None
    valid_until: datetime | None = None


class Window(Contract):
    start: datetime
    end: datetime

    @model_validator(mode="after")
    def ordered(self):
        if self.end <= self.start:
            raise ValueError("end must be after start")
        return self


# Equipment used by one programme at a time. Cold storage is shared by volume.
EXCLUSIVE_KINDS = frozenset({"BIOREACTOR", "FORMULATION_LINE", "FILL_FINISH_LINE"})


class Resource(Window):
    resource_id: Identifier
    facility_id: Identifier
    kind: Literal["BIOREACTOR", "COLD_STORAGE", "FORMULATION_LINE", "FILL_FINISH_LINE"]
    capacity_liters: Positive
    status: Literal["AVAILABLE", "UNAVAILABLE", "UNKNOWN"]
    evidence: Evidence | None = None
    temperature_min_c: float | None = None
    temperature_max_c: float | None = None
    # Platforms a formulation or fill-finish line can process (e.g. LNP
    # encapsulation for mRNA, containment for viral vectors). Unset means
    # unknown; the planner never assumes a line is platform-agnostic.
    platforms: list[ProductionPlatform] | None = None

    @model_validator(mode="after")
    def temperature_range(self):
        if (self.temperature_min_c is not None and self.temperature_max_c is not None
                and self.temperature_min_c > self.temperature_max_c):
            raise ValueError("temperature minimum must not exceed maximum")
        return self


class Demand(Contract):
    candidate_id: Identifier
    platform: ProductionPlatform
    volume_liters: Positive
    earliest_start: datetime
    latest_end: datetime
    production_hours: Positive
    cold_chain_required: bool
    cold_volume_liters: Positive | None = None
    storage_temp_c: float | None = None
    # Opt-in formulation step between drug-substance production and storage.
    formulation_required: bool = False
    formulation_hours: Positive | None = None
    # Opt-in fill-finish step after formulation (or production). Drug-product
    # volume is stated, never inferred from drug-substance liters.
    fill_finish_required: bool = False
    fill_finish_hours: Positive | None = None
    fill_volume_liters: Positive | None = None
    # Drug-substance hold between steps (used only when an offer states a hold):
    # the stability limit, holding temperature and held volume are stated, never inferred.
    hold_max_hours: Positive | None = None
    hold_temp_c: float | None = None
    hold_volume_liters: Positive | None = None

    @model_validator(mode="after")
    def ordered(self):
        if self.latest_end <= self.earliest_start:
            raise ValueError("latest_end must be after earliest_start")
        return self


class TransitLeg(Window):
    """A stated shipment into one step: no geography, distance or lane capacity is inferred."""
    to_step: Literal["formulation", "fill_finish", "storage"]
    min_hours: Positive
    temperature_min_c: float | None = None
    temperature_max_c: float | None = None
    evidence: Evidence | None = None

    @model_validator(mode="after")
    def temperature_range(self):
        if (self.temperature_min_c is not None and self.temperature_max_c is not None
                and self.temperature_min_c > self.temperature_max_c):
            raise ValueError("temperature minimum must not exceed maximum")
        return self


class Hold(Window):
    """A stated drug-substance hold in cold storage before one step, at the previous step's facility."""
    before_step: Literal["formulation", "fill_finish", "storage"]
    resource_id: Identifier
    evidence: Evidence | None = None


def one_per_step(items, attribute, label):
    steps = [getattr(item, attribute) for item in items]
    if len(steps) != len(set(steps)):
        raise ValueError(f"at most one {label} per destination step")


class Offer(Window):
    slot_id: Identifier
    resource_id: Identifier | None = None
    platforms: list[ProductionPlatform] = Field(min_length=1)
    evidence: Evidence | None = None
    status: Literal["AVAILABLE", "UNAVAILABLE", "UNKNOWN"]
    cold_resource_id: Identifier | None = None
    cold_window: Window | None = None
    formulation_resource_id: Identifier | None = None
    formulation_window: Window | None = None
    fill_finish_resource_id: Identifier | None = None
    fill_finish_window: Window | None = None
    # Required when consecutive steps sit at different facilities; optional otherwise.
    transit_legs: list[TransitLeg] = Field(default_factory=list, max_length=3)
    # Optional; none means every step starts when the previous one ends (or on arrival).
    holds: list[Hold] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def one_leg_per_step(self):
        one_per_step(self.transit_legs, "to_step", "transit leg")
        return self

    @model_validator(mode="after")
    def one_hold_per_step(self):
        one_per_step(self.holds, "before_step", "hold")
        return self


class Reservation(Window):
    reservation_id: Identifier
    resource_id: Identifier
    # Bioreactor, formulation-line and fill-finish-line reservations occupy the
    # entire equipment; cold storage uses liters.
    volume_liters: Positive | None = None


class Plan(Contract):
    scenario_id: Identifier
    as_of: datetime
    horizon_start: datetime
    horizon_end: datetime
    human_owner: Identifier
    reservation_inventory_complete: bool | None = None
    demands: list[Demand] = Field(min_length=1, max_length=20)
    resources: list[Resource] = Field(max_length=50)
    offers: list[Offer] = Field(max_length=50)
    reservations: list[Reservation] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def consistent(self):
        if not self.horizon_start <= self.as_of < self.horizon_end:
            raise ValueError("as_of must fall within the planning horizon")
        if (self.horizon_end - self.horizon_start).total_seconds() > 100 * 86400:
            raise ValueError("reference horizon must not exceed 100 days")
        unique_and_referenced(((self.demands, "candidate_id"), (self.resources, "resource_id"),
                               (self.offers, "slot_id"), (self.reservations, "reservation_id")),
                              self.resources, self.reservations)
        return self


def unique_and_referenced(groups, resources, reservations):
    """Reject duplicate IDs and reservations on undeclared resources or without cold-storage liters."""
    for records, key in groups:
        values = [getattr(record, key) for record in records]
        if len(values) != len(set(values)):
            raise ValueError(f"duplicate {key}")
    resource_map = {r.resource_id: r for r in resources}
    for reservation in reservations:
        resource = resource_map.get(reservation.resource_id)
        if resource is None:
            raise ValueError("reservation references unknown resource")
        if resource.kind == "COLD_STORAGE" and reservation.volume_liters is None:
            raise ValueError("cold-storage reservation requires volume_liters")


# Opt-in dependency inputs for the original BioreactorAllocationSolver. The
# strict planner's checks are reused; only the shape of the inputs differs.

class DependencyRequirements(Contract):
    """What one allocator candidate needs after drug-substance production.

    Platform, drug-substance volume and storage temperature are read from the
    candidate itself; every other value is stated here and never inferred.
    """
    candidate_id: Identifier
    latest_end: datetime
    cold_chain_required: bool
    cold_volume_liters: Positive | None = None
    formulation_required: bool = False
    formulation_hours: Positive | None = None
    fill_finish_required: bool = False
    fill_finish_hours: Positive | None = None
    fill_volume_liters: Positive | None = None
    hold_max_hours: Positive | None = None
    hold_temp_c: float | None = None
    hold_volume_liters: Positive | None = None


class SlotDependencies(Contract):
    """The dependency resources and windows offered with one capacity slot (same fields as ``Offer``)."""
    slot_id: Identifier
    cold_resource_id: Identifier | None = None
    cold_window: Window | None = None
    formulation_resource_id: Identifier | None = None
    formulation_window: Window | None = None
    fill_finish_resource_id: Identifier | None = None
    fill_finish_window: Window | None = None
    transit_legs: list[TransitLeg] = Field(default_factory=list, max_length=3)
    holds: list[Hold] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def one_per_destination(self):
        one_per_step(self.transit_legs, "to_step", "transit leg")
        one_per_step(self.holds, "before_step", "hold")
        return self


class AllocatorDependencies(Contract):
    """Opt-in input to ``BioreactorAllocationSolver.solve(..., dependencies=...)``."""
    requirements: list[DependencyRequirements] = Field(max_length=50)
    slots: list[SlotDependencies] = Field(max_length=50)
    resources: list[Resource] = Field(max_length=50)
    reservations: list[Reservation] = Field(default_factory=list, max_length=100)
    reservation_inventory_complete: bool | None = None

    @model_validator(mode="after")
    def consistent(self):
        unique_and_referenced(((self.requirements, "candidate_id"), (self.slots, "slot_id"),
                               (self.resources, "resource_id"), (self.reservations, "reservation_id")),
                              self.resources, self.reservations)
        return self
