"""Opt-in site-licensure step: approval of a newly set-up site before its lots are released for supply.

A drug-substance site that has just received a process is not automatically
allowed to supply. Its authority must add it to the product's authorisation
(facility licensure, or a site-addition approval) first. With the step switched
on (``simulate_response(..., site_licensure=config)``, ``run_mc.py
--site-licensure-step``) the network model adds two milestones:

- ``days_to_site_licensure``: the day the bound site's authority approves the
  site. The application starts when the programme's ``start_activity``
  finishes (``process_setup`` by default: the process is set up at the site,
  so the site can be inspected and conformance lots made while the review
  runs) and takes a sampled approval time.
- ``days_to_first_supply_lot``: the first lot released for supply, the later
  of the first GMP lot and the site approval. A lot released by QC before the
  approval is held and released for supply on the approval day (a conformance
  lot made under the approved process); lots after the approval go to supply
  when released.

What it gates, and what it does not:

- It gates **supply only**. ``gmp_lot_released`` (``days_to_first_gmp_lot``),
  follow-on lots, the EUA dossier (which depends on the first GMP lot, not on
  supply) and the opt-in authorisation step are unchanged, so with the step
  off, or on, every existing milestone keeps its value.
- Supply doses by a day are the illustrative doses of every lot released on or
  before that day, counted only once the site is approved by that day (held
  lots are released at approval). The runner reports them beside the
  unchanged ``doses_by_day_100``.

Approval time:

- **Independent review** (every archetype by default): ``review_time_days``.
- **Reliance** (archetypes in ``reliance_archetypes``; none by default, the
  five lower-maturity archetypes under the opt-in ``pandemic_observed`` set):
  the site's authority relies on a reference authority's inspection or listing
  of the site, assumed already in place, and takes
  ``reliance_review_time_days``.
- One draw per programme from the named stream ``site_licensure:review``
  (programme 2 onwards ``programme:<n>:site_licensure:review``), so no existing
  draw shifts. A milestone after the run's horizon is not reached (``None``).

Not modelled: an inspection as a separate event, approval conditions or
requests for information, lots made before approval being unusable for supply,
licensure in further jurisdictions, and any link between the site approval and
the product authorisation. Every value is an illustrative, uncalibrated prior
over synthetic archetypes (docs/literature-priors.md, section "The
site-licensure step"); nothing here describes a real regulator or site.
"""

from __future__ import annotations

from pathlib import Path
import sys
from typing import List, Literal, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import BaseModel, ConfigDict, Field, model_validator  # noqa: E402

from open_readiness_schemas.partners import ArchetypeName  # noqa: E402
from open_readiness_schemas.simulation import Dist  # noqa: E402

DEFAULT_SITE_LICENSURE_CONFIG = ROOT / "simulation/fixtures/site_licensure_step.json"
LICENSURE_MILESTONE = "days_to_site_licensure"
SUPPLY_MILESTONE = "days_to_first_supply_lot"
FIRST_LOT_MILESTONE = "days_to_first_gmp_lot"
INDEPENDENT = "independent_review"
RELIANCE = "reliance"
Pathway = Literal["independent_review", "reliance"]


class SiteLicensureConfig(BaseModel):
    """Illustrative inputs of the opt-in site-licensure step."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    assumptions_note: str = Field(min_length=1)
    # The application starts when this activity of the graph finishes.
    start_activity: str = Field(pattern=r"^[a-z0-9_]+$")
    # Approval time under an independent review by the site's authority.
    review_time_days: Dist
    # Approval time when the site's authority relies on a reference authority's inspection or listing.
    reliance_review_time_days: Dist
    # Archetypes whose authority relies on a reference inspection; all others review independently.
    reliance_archetypes: List[ArchetypeName] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self) -> "SiteLicensureConfig":
        if len(set(self.reliance_archetypes)) != len(self.reliance_archetypes):
            raise ValueError("reliance_archetypes must not repeat an archetype")
        if list(self.reliance_archetypes) != sorted(self.reliance_archetypes):
            raise ValueError("reliance_archetypes must be sorted, so its registered value is canonical")
        return self

    def pathway(self, archetype: str) -> Pathway:
        """The licensing pathway of a site of this archetype."""
        return RELIANCE if archetype in self.reliance_archetypes else INDEPENDENT

    def approval_time(self, archetype: str):
        """The approval-time distribution of a site of this archetype."""
        return self.reliance_review_time_days if self.pathway(archetype) == RELIANCE else self.review_time_days


def load_site_licensure_config(path: Path = DEFAULT_SITE_LICENSURE_CONFIG) -> SiteLicensureConfig:
    return SiteLicensureConfig.model_validate_json(Path(path).read_text(encoding="utf-8"))


def licensure_stream(programme_index: int) -> str:
    """Stream of the approval-time draw; ``programme_index`` is 0-based."""
    name = "site_licensure:review"
    return name if programme_index == 0 else f"programme:{programme_index + 1}:{name}"


def first_supply_lot(first_lot: Optional[float], licensed: Optional[float]) -> Optional[float]:
    """The first lot released for supply: the later of the first GMP lot and the site approval."""
    if first_lot is None or licensed is None:
        return None
    return max(first_lot, licensed)


def supply_doses(doses_by_day: Optional[float], licensed: Optional[float], day: float) -> Optional[float]:
    """Illustrative doses released for supply by ``day``: every lot released by then, once the site is approved."""
    if doses_by_day is None:
        return None
    return doses_by_day if licensed is not None and licensed <= day + 1e-9 else 0.0


# -- Monte-Carlo summary (used by simulation/monte_carlo/run_mc.py) ----------------------
DEFINITION = (
    "per replicate (programme 1), the network model's opt-in site-licensure step: the bound drug-substance site's "
    "authority approves the site a sampled approval time after the start activity finishes (independent review, or "
    "reliance on a reference inspection for archetypes on the reliance pathway). days_to_first_supply_lot is the "
    "later of the first GMP lot and that approval (lots released earlier are held until it); supply doses by the "
    "window day count every lot released by then only if the site is approved by then. The first GMP lot, the "
    "dossier and doses_by_day_100 are unchanged. Null when not reached by the horizon. Illustrative; not a "
    "forecast of any real regulatory decision")


def summary(rows: Sequence[dict], weights: Sequence[float], horizon: int, window: int, metrics) -> dict:
    """The arm's ``site_licensure`` block: both milestones, supply doses and pathway shares."""
    out = {"label": metrics.LABEL, "definition": DEFINITION, "window_days": window}
    for name in (LICENSURE_MILESTONE, SUPPLY_MILESTONE):
        out[name] = metrics.duration_summary([r["milestones"][name] for r in rows], weights, horizon, window)
    out["share_first_supply_lot_within_window"] = out[SUPPLY_MILESTONE]["fraction_within_window"]
    doses = [r["supply_doses_by_day_100"] for r in rows]
    if all(d is not None for d in doses):
        out["supply_doses_by_day_100"] = dict(metrics.quantity_summary(doses, weights), unit="illustrative_dose",
                                              window_day=window)
    out["pathway_frequency"] = metrics.frequency([[r["site_licensure_pathway"]] if r["site_licensure_pathway"]
                                                  else [] for r in rows], weights)
    return out


def paired(base_rows: Sequence[dict], other_rows: Sequence[dict], weights: Sequence[float], metrics) -> dict:
    """Paired differences of both milestones and supply doses, when both arms use the step."""
    out = {name: metrics.paired_difference([r["milestones"][name] for r in base_rows],
                                           [r["milestones"][name] for r in other_rows], weights)
           for name in (LICENSURE_MILESTONE, SUPPLY_MILESTONE)}
    base = [r["supply_doses_by_day_100"] for r in base_rows]
    other = [r["supply_doses_by_day_100"] for r in other_rows]
    if None not in base and None not in other:
        out["supply_doses_by_day_100"] = dict(metrics.paired_quantity_difference(base, other, weights),
                                              unit="illustrative_dose")
    return out


def html_tables(block: dict, cfg: dict, table) -> str:
    """The run report's site-licensure tables."""
    pathways = ", ".join(f"{k} {v:g}" for k, v in block["pathway_frequency"].items()) or "none"
    rows = []
    for name in (LICENSURE_MILESTONE, SUPPLY_MILESTONE):
        d = block[name]
        rows.append([name, d["p10"], d["p50"], d["p90"], d["fraction_within_window"],
                     d["fraction_not_reached_by_horizon"]])
    parts = [table("Site licensure (opt-in step; — = beyond the horizon)",
                   ["Milestone", "p10", "p50", "p90", f"Share within {block['window_days']} d",
                    f"Share not reached by day {cfg['twin']['until_day']}"], rows)]
    doses = block.get("supply_doses_by_day_100")
    extra = [["Pathway shares", pathways]]
    if doses is not None:
        extra.insert(0, [f"Illustrative supply doses by day {block['window_days']} (p10 / p50 / p90)",
                         f"{doses['p10']:g} / {doses['p50']:g} / {doses['p90']:g}"])
    parts.append(table("Site licensure: supply", ["Metric", "Value"], extra))
    parts.append(table(f"Distribution of {SUPPLY_MILESTONE}", ["Days", "Weighted share"],
                       list(block[SUPPLY_MILESTONE]["histogram"]["weighted_share"].items())))
    return "\n".join(parts)
