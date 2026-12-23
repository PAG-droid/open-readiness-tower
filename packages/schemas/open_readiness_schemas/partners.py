"""Virtual partners: synthetic manufacturer nodes with no real-world counterpart.

A virtual partner is parameterised by four blocks (capacity, capability, data
maturity, behaviour) plus provenance and calibration. Every numeric field is a
distribution or a labelled assumption in an illustrative unit; the schema has no
field that can hold a real capacity figure.

The schema is also closed to free text. Archetypes are a fixed list, labels are
generated from the archetype name, regions are ``illustrative_region_A`` ...
``illustrative_region_Z``, and node ids are ``VP-01`` style. A real organisation
or site name therefore has nowhere to go, without the repository having to
publish a list of names to reject.

Virtual partners are never real capacity. Anything computed from them must carry
their provenance and may not be reported as if a synthetic node were a committed
site.
"""

from __future__ import annotations

from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .models import ProductionPlatform
from .outbreak import DataMaturity
from .simulation import Dist, FractionDist


ArchetypeName = Literal[
    "regional_mrna_dcvm",
    "regional_protein_site",
    "established_dcvm_highvolume",
    "paper_records_site",
    "thin_data_site",
    "unsettled_science_site",
    "cmo_fillfinish",
    "physics_informed_site",
    "reluctant_sharer",
]
MachineReadable = Literal["full", "partial", "none"]
NegotiationStyle = Literal["eager", "pragmatic", "cautious", "reluctant"]
CostSensitivity = Literal["low", "medium", "high"]
DisruptionResponse = Literal["steady", "degrades", "drops_out"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class IllustrativeQuantity(_Strict):
    """A labelled assumption in an illustrative unit, never a real-world figure."""

    value: float = Field(gt=0, le=1000, allow_inf_nan=False)
    unit: Literal["illustrative_batch"] = "illustrative_batch"


class CapacityBlock(_Strict):
    platforms_installed: List[ProductionPlatform] = Field(min_length=1)
    drug_substance_capacity_per_run: Optional[IllustrativeQuantity] = None
    fill_finish_capacity_per_day: Optional[IllustrativeQuantity] = None
    lines: int = Field(ge=1, le=50)
    changeover_days: Dist
    surge_multiplier: Dist

    @model_validator(mode="after")
    def _some_capacity(self) -> "CapacityBlock":
        if len(set(self.platforms_installed)) != len(self.platforms_installed):
            raise ValueError("platforms_installed must be unique")
        if self.drug_substance_capacity_per_run is None and self.fill_finish_capacity_per_day is None:
            raise ValueError("a node needs drug-substance or fill-finish capacity")
        return self


class RegulatoryMaturity(_Strict):
    review_time_days: Dist


class CapabilityBlock(_Strict):
    platform_fit: Dict[ProductionPlatform, FractionDist]
    process_yield: Dict[ProductionPlatform, FractionDist]
    deviation_rate: Dist
    tech_transfer_speed: Dist
    regulatory_maturity: RegulatoryMaturity


class DataMaturityBlock(_Strict):
    state: DataMaturity
    attestation_latency_days: Dist
    completeness_fraction: FractionDist
    machine_readable: MachineReadable


class BehaviourBlock(_Strict):
    sharing_ladder_rung: int = Field(ge=1, le=4)
    willingness_to_federate: FractionDist
    negotiation_style: NegotiationStyle
    running_cost_sensitivity: CostSensitivity
    trust_in_host: FractionDist
    responsiveness_under_disruption: DisruptionResponse


class Calibration(_Strict):
    """Public material is always uncalibrated; calibration is a gated activity."""

    source: Literal["uncalibrated"] = "uncalibrated"
    calibrated_against: None = None


class PartnerProfile(_Strict):
    capacity: CapacityBlock
    capability: CapabilityBlock
    data_maturity: DataMaturityBlock
    behaviour: BehaviourBlock
    calibration: Calibration = Field(default_factory=Calibration)

    @model_validator(mode="after")
    def _capability_matches_platforms(self) -> "PartnerProfile":
        installed = set(self.capacity.platforms_installed)
        for name in ("platform_fit", "process_yield"):
            keys = set(getattr(self.capability, name))
            if keys != installed:
                raise ValueError(f"capability.{name} must cover exactly the installed platforms")
        return self


class PartnerArchetype(PartnerProfile):
    """A template from which virtual partners are instantiated."""

    archetype: ArchetypeName


class VirtualPartner(PartnerProfile):
    """One synthetic node in a federation."""

    id: str = Field(pattern=r"^VP-\d{2,4}$")
    provenance: Literal["synthetic"] = "synthetic"
    archetype: ArchetypeName
    region: str = Field(pattern=r"^illustrative_region_[A-Z]$")

    @property
    def label(self) -> str:
        return "Illustrative " + self.archetype.replace("_", " ")


class PartnerParameterDraw(_Strict):
    """Concrete values sampled once from a partner's distributions for one replicate."""

    partner_id: str
    provenance: Literal["simulated"] = "simulated"
    changeover_days: float
    surge_multiplier: float
    platform_fit: Dict[ProductionPlatform, float]
    process_yield: Dict[ProductionPlatform, float]
    deviation_rate: float
    tech_transfer_speed: float
    review_time_days: float
    attestation_latency_days: float
    completeness_fraction: float
    willingness_to_federate: float
    trust_in_host: float


class FederationSpec(_Strict):
    """How many nodes of each archetype to compose, across illustrative regions."""

    population: Dict[ArchetypeName, int]
    regions: int = Field(default=3, ge=1, le=26)

    @model_validator(mode="after")
    def _counts(self) -> "FederationSpec":
        if any(c < 0 for c in self.population.values()):
            raise ValueError("population counts must be non-negative")
        total = sum(self.population.values())
        if not 1 <= total <= 1000:
            raise ValueError("a federation needs between 1 and 1000 nodes")
        return self


__all__ = [
    "ArchetypeName",
    "FederationSpec",
    "IllustrativeQuantity",
    "PartnerArchetype",
    "PartnerParameterDraw",
    "VirtualPartner",
]
