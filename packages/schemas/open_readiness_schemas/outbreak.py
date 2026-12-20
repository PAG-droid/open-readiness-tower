"""Synthetic outbreak scenarios: the public scenario, its hidden truth, and the axes.

An ``OutbreakScenario`` is what agents and operators may see during a simulated
run. A ``ScenarioTruth`` holds ground truth (for example, how well each candidate
platform actually fits) that the simulator uses only for scoring after the run.
They are separate types so the public object cannot carry truth fields.

Pathogens are described by coarse archetype labels only. No sequence, biology,
transmission, or tractability detail belongs in these objects. Every weight and
distribution in ``ScenarioAxes`` is an uncalibrated modelling assumption.
"""

from __future__ import annotations

from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .models import ProductionPlatform
from .simulation import Dist


PathogenArchetype = Literal[
    "arenavirus_like",
    "paramyxovirus_like",
    "phenuivirus_like",
    "nairovirus_like",
    "coronavirus_like",
    "filovirus_like",
    "novel_no_family",
]
Novelty = Literal["known", "partial", "unknown"]
PlatformFit = Literal["good", "poor", "unknown"]
SelectionMode = Literal["forced", "agent_choice"]
MaterialCategory = Literal["excipient", "fill_finish_capacity", "cold_chain", "single_source_reagent"]
DataMaturity = Literal["paper_only", "separate_systems", "too_little_data", "science_unsettled", "ready"]
SignalTiming = Literal["cold_day0", "enhanced_assessment_14d", "standby_escalation"]
ScenarioMetric = Literal["days_to_first_gmp_lot", "days_to_eua_dossier", "doses_by_day_100", "blocking_count"]

NOVEL_ARCHETYPE = "novel_no_family"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- Public scenario --------------------------------------------------------


class PathogenProfile(_Strict):
    archetype: PathogenArchetype
    novelty: Novelty
    sequence_available_day: int = Field(ge=0)

    @model_validator(mode="after")
    def _novel_is_unknown(self) -> "PathogenProfile":
        if self.archetype == NOVEL_ARCHETYPE and self.novelty != "unknown":
            raise ValueError("a pathogen with no family must have novelty 'unknown'")
        return self


class PlatformDecision(_Strict):
    selection_mode: SelectionMode
    candidate_platforms: List[ProductionPlatform] = Field(min_length=1)
    forced_platform: Optional[ProductionPlatform] = None

    @model_validator(mode="after")
    def _forced_consistent(self) -> "PlatformDecision":
        if len(set(self.candidate_platforms)) != len(self.candidate_platforms):
            raise ValueError("candidate_platforms must be unique")
        if self.selection_mode == "forced":
            if self.forced_platform not in self.candidate_platforms:
                raise ValueError("a forced decision needs forced_platform among the candidates")
        elif self.forced_platform is not None:
            raise ValueError("forced_platform is only set when selection_mode is 'forced'")
        return self


class OfflineWindow(_Strict):
    node: str = Field(min_length=1)
    from_day: int = Field(ge=0)
    to_day: Optional[int] = Field(default=None, description="Day the node returns; None if not within the run")

    @model_validator(mode="after")
    def _ordered(self) -> "OfflineWindow":
        if self.to_day is not None and self.to_day <= self.from_day:
            raise ValueError("to_day must be after from_day")
        return self


class NetworkState(_Strict):
    offline_schedule: List[OfflineWindow] = Field(default_factory=list)
    degraded_connectivity: List[str] = Field(default_factory=list)

    @property
    def offline_nodes(self) -> List[str]:
        """Nodes offline on Day 0."""
        return [w.node for w in self.offline_schedule if w.from_day == 0]

    @model_validator(mode="after")
    def _unique(self) -> "NetworkState":
        nodes = [w.node for w in self.offline_schedule]
        if len(set(nodes)) != len(nodes):
            raise ValueError("a node may appear once in offline_schedule")
        if len(set(self.degraded_connectivity)) != len(self.degraded_connectivity):
            raise ValueError("degraded_connectivity must be unique")
        return self


class MaterialShock(_Strict):
    material: MaterialCategory
    lead_time_multiplier: float = Field(gt=1, le=20, allow_inf_nan=False)


class ScenarioTiming(_Strict):
    declaration_day: Literal[0] = 0
    window_target_days: Literal[100] = 100
    signal: SignalTiming
    enhanced_assessment_trigger: Optional[int] = Field(default=None, lt=0)


class ScenarioObjectives(_Strict):
    primary_metric: ScenarioMetric = "days_to_first_gmp_lot"
    secondary_metrics: List[ScenarioMetric] = Field(
        default_factory=lambda: ["days_to_eua_dossier", "doses_by_day_100", "blocking_count"]
    )


class OutbreakScenario(_Strict):
    """The public scenario. Contains no ground truth."""

    scenario_id: str
    seed: int = Field(ge=0)
    replicate: int = Field(ge=0)
    provenance: Literal["simulated"] = "simulated"
    axes_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    label: str
    pathogen: PathogenProfile
    platform: PlatformDecision
    network_state: NetworkState
    material_shocks: List[MaterialShock] = Field(default_factory=list)
    data_maturity_overlay: Dict[str, DataMaturity] = Field(default_factory=dict)
    timing: ScenarioTiming
    objectives: ScenarioObjectives = Field(default_factory=ScenarioObjectives)


class ScenarioTruth(_Strict):
    """Ground truth for scoring only. Never passed to agents or operators during a run."""

    scenario_id: str
    provenance: Literal["simulated"] = "simulated"
    platform_fit: Dict[ProductionPlatform, PlatformFit]


# --- Axes configuration -------------------------------------------------------


Weights = Dict[str, float]


def _check_weights(weights: Weights, allowed: tuple, name: str) -> Weights:
    unknown = set(weights) - set(allowed)
    if unknown:
        raise ValueError(f"{name}: unknown values {sorted(unknown)}")
    if any(w < 0 or w != w or w == float("inf") for w in weights.values()):
        raise ValueError(f"{name}: weights must be finite and non-negative")
    if not any(w > 0 for w in weights.values()):
        raise ValueError(f"{name}: at least one weight must be positive")
    return weights


def _literal_values(literal) -> tuple:
    return literal.__args__


class PlatformAxis(_Strict):
    candidates: List[ProductionPlatform] = Field(min_length=1)
    forced_probability: float = Field(ge=0, le=1)
    fit_weights: Weights

    @field_validator("fit_weights")
    @classmethod
    def _fit(cls, v: Weights) -> Weights:
        return _check_weights(v, _literal_values(PlatformFit), "platform.fit_weights")

    @field_validator("candidates")
    @classmethod
    def _unique(cls, v: List[ProductionPlatform]) -> List[ProductionPlatform]:
        if len(set(v)) != len(v):
            raise ValueError("platform.candidates must be unique")
        return v


class NetworkAxis(_Strict):
    offline_count: Dist
    return_probability: float = Field(ge=0, le=1)
    return_day: Dist
    degraded_probability: float = Field(ge=0, le=1)


class MaterialAxis(_Strict):
    per_material_probability: float = Field(ge=0, le=1)
    materials: List[MaterialCategory] = Field(min_length=1)
    lead_time_multiplier: Dist


class DataMaturityAxis(_Strict):
    per_node_override_probability: float = Field(ge=0, le=1)
    weights: Weights

    @field_validator("weights")
    @classmethod
    def _w(cls, v: Weights) -> Weights:
        return _check_weights(v, _literal_values(DataMaturity), "data_maturity.weights")


class SignalAxis(_Strict):
    weights: Weights
    lead_days: Dict[SignalTiming, Optional[int]]

    @field_validator("weights")
    @classmethod
    def _w(cls, v: Weights) -> Weights:
        return _check_weights(v, _literal_values(SignalTiming), "signal.weights")

    @model_validator(mode="after")
    def _leads(self) -> "SignalAxis":
        missing = {k for k, w in self.weights.items() if w > 0} - set(self.lead_days)
        if missing:
            raise ValueError(f"signal.lead_days missing {sorted(missing)}")
        if any(d is not None and d >= 0 for d in self.lead_days.values()):
            raise ValueError("signal.lead_days must be negative (before Day 0) or null")
        return self


class ScenarioAxes(_Strict):
    """Independent axes the generator samples. All values are illustrative assumptions."""

    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    assumptions_note: str = Field(min_length=1)
    pathogen_archetypes: Weights
    novelty: Weights
    sequence_available_day: Dist
    platform: PlatformAxis
    network: NetworkAxis
    material_shocks: MaterialAxis
    data_maturity: DataMaturityAxis
    signal: SignalAxis

    @field_validator("pathogen_archetypes")
    @classmethod
    def _archetypes(cls, v: Weights) -> Weights:
        return _check_weights(v, _literal_values(PathogenArchetype), "pathogen_archetypes")

    @field_validator("novelty")
    @classmethod
    def _novelty(cls, v: Weights) -> Weights:
        return _check_weights(v, _literal_values(Novelty), "novelty")


__all__ = [
    "DataMaturity",
    "MaterialCategory",
    "MaterialShock",
    "NetworkState",
    "Novelty",
    "OfflineWindow",
    "OutbreakScenario",
    "PathogenArchetype",
    "PathogenProfile",
    "PlatformDecision",
    "PlatformFit",
    "ScenarioAxes",
    "ScenarioObjectives",
    "ScenarioTiming",
    "ScenarioTruth",
    "SignalTiming",
]
