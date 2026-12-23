"""Opt-in authorisation step: emergency regulatory review as a milestone after the dossier.

The network model's ``days_to_eua_dossier`` is the day the dossier is ready, not
an authorisation. With the step switched on (``simulate_response(...,
authorisation=config)``, ``run_mc.py --authorisation-step``) the network model
adds the milestone ``days_to_authorisation``:

- **Whose review counts.** The authority of the bound drug-substance site's
  jurisdiction, represented by that site's archetype
  (``capability.regulatory_maturity``). Its review time is the site's sampled
  ``review_time_days`` (already drawn for every node; no new draw). One
  authorisation per programme; no other jurisdiction is modelled.
- **Independent first review** (every archetype by default): the authorisation
  falls on the dossier day plus that review time.
- **Reliance** (archetypes listed in ``reliance_archetypes``; none by default,
  five under the opt-in ``pandemic_observed`` set): reliance needs a reference
  authorisation of the same product. The model gives each programme one
  programme-level *reference authority* that starts an independent first review
  when the dossier is ready, taking ``reference_review_time_days`` (drawn from
  the named stream ``authorisation:reference_review``, programme 2 onwards
  ``programme:<n>:authorisation:reference_review``, so no existing draw shifts).
  The site's ``review_time_days`` is then read as the reliance review, counted
  from the reference authorisation. Authorisation = dossier + reference review +
  reliance review.
- A milestone that falls after the run's horizon is not reached (``None``),
  like every other milestone. ``window_days`` is the reporting threshold for
  the share authorised within a window.

The reference authority is not a node: it has no capacity, no queue, no outage
and no attestation. Rolling review (review starting before the dossier is
complete), requests for information, and authorisation in further
jurisdictions are not modelled. Every value is an illustrative, uncalibrated
assumption over synthetic archetypes; nothing here describes a real regulator.
"""

from __future__ import annotations

from pathlib import Path
import sys
from typing import List, Literal

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import BaseModel, ConfigDict, Field, model_validator  # noqa: E402

from open_readiness_schemas.partners import ArchetypeName  # noqa: E402
from open_readiness_schemas.simulation import Dist  # noqa: E402

DEFAULT_AUTHORISATION_CONFIG = ROOT / "simulation/fixtures/authorisation_step.json"
MILESTONE = "days_to_authorisation"
FROM_MILESTONE = "days_to_eua_dossier"
INDEPENDENT = "independent_first_review"
RELIANCE = "reliance"
Pathway = Literal["independent_first_review", "reliance"]


class AuthorisationConfig(BaseModel):
    """Illustrative inputs of the opt-in authorisation step."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    assumptions_note: str = Field(min_length=1)
    # Independent first review by the programme-level reference authority (reliance only).
    reference_review_time_days: Dist
    # Archetypes whose authority relies on a reference authorisation; all others review independently.
    reliance_archetypes: List[ArchetypeName] = Field(default_factory=list)
    # Reporting threshold: share of replicates authorised on or before this day.
    window_days: int = Field(ge=1, le=365)

    @model_validator(mode="after")
    def _unique(self) -> "AuthorisationConfig":
        if len(set(self.reliance_archetypes)) != len(self.reliance_archetypes):
            raise ValueError("reliance_archetypes must not repeat an archetype")
        if list(self.reliance_archetypes) != sorted(self.reliance_archetypes):
            raise ValueError("reliance_archetypes must be sorted, so its registered value is canonical")
        return self

    def pathway(self, archetype: str) -> Pathway:
        """The authorising pathway of a site of this archetype."""
        return RELIANCE if archetype in self.reliance_archetypes else INDEPENDENT


def load_authorisation_config(path: Path = DEFAULT_AUTHORISATION_CONFIG) -> AuthorisationConfig:
    return AuthorisationConfig.model_validate_json(Path(path).read_text(encoding="utf-8"))


def reference_stream(programme_index: int) -> str:
    """Stream of the reference review draw; ``programme_index`` is 0-based."""
    name = "authorisation:reference_review"
    return name if programme_index == 0 else f"programme:{programme_index + 1}:{name}"
