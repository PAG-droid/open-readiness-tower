"""The sharing ladder, and the ask and response records that move a partner on it.

Design Part VI section 5.2. A synthetic partner sits on one of four rungs:

1. ``local_tool``: the local tool pays off first; nothing is shared.
2. ``low_sensitivity``: low-sensitivity artifacts, such as a summary.
3. ``attested_status``: attested status and summaries.
4. ``federated_query``: federated queries; raw records never leave the node.

A rung is a ceiling on what the partner may release (``RUNG_CEILING``). Raw
records are above every ceiling: no rung allows ``share_raw``. Each request kind
needs a minimum rung before it can be satisfied (``REQUIRED_RUNG``); a raw-records
request is answered at most by a federated query, so it needs rung 4 and is
satisfied by attested output, never by raw data.

Every value that drives logic is a closed literal. ``Response.rationale`` is a
short note for after-action logs and is never read by any metric.
"""

from __future__ import annotations

from typing import Dict, FrozenSet, Literal, Tuple

from pydantic import BaseModel, ConfigDict, Field

Rung = int
RequestKind = Literal["attested_status", "summary", "raw_records", "federated_query"]
Decision = Literal["share_raw", "share_summary", "share_attested", "decline"]
ConditionCode = Literal[
    "needs_concrete_return",
    "needs_running_cost_funded",
    "needs_federation_terms",
    "needs_more_trust",
    "drop_bilateral_ip_requirement",
    "unavailable_under_disruption",
]

RUNG_NAMES: Dict[int, str] = {1: "local_tool", 2: "low_sensitivity", 3: "attested_status", 4: "federated_query"}

# What each rung allows a partner to release. ``share_raw`` is in no ceiling.
RUNG_CEILING: Dict[int, FrozenSet[str]] = {
    1: frozenset({"decline"}),
    2: frozenset({"decline", "share_summary"}),
    3: frozenset({"decline", "share_summary", "share_attested"}),
    4: frozenset({"decline", "share_summary", "share_attested"}),
}

# Lowest rung at which a request can be satisfied.
REQUIRED_RUNG: Dict[str, int] = {"summary": 2, "attested_status": 3, "federated_query": 4, "raw_records": 4}

# Decisions that satisfy a request. Raw records are satisfied only by attested
# output of a federated query; raw data itself never satisfies anything.
SATISFIES: Dict[str, FrozenSet[str]] = {
    "summary": frozenset({"share_summary", "share_attested"}),
    "attested_status": frozenset({"share_attested"}),
    "federated_query": frozenset({"share_attested"}),
    "raw_records": frozenset({"share_attested"}),
}

# Order of disclosure, least to most.
DECISION_ORDER: Tuple[str, ...] = ("decline", "share_summary", "share_attested", "share_raw")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Ask(_Strict):
    """What the host asks of one partner in one round, and what it offers in return."""

    request: RequestKind
    offers_return: bool = False
    funds_running_cost: bool = False
    federation_terms: bool = False
    requires_bilateral_ip: bool = False
    under_disruption: bool = False


class Response(_Strict):
    """A partner's answer to one ask."""

    decision: Decision
    rung_after: int = Field(ge=1, le=4)
    conditions: Tuple[ConditionCode, ...] = ()
    rationale: str = Field(default="", max_length=240)


def allowed(decision: str, rung: int) -> bool:
    return decision in RUNG_CEILING[rung]


def best_allowed(rung: int, at_most: str = "share_raw") -> str:
    """The most disclosing decision the rung allows, no higher than ``at_most``."""
    cap = DECISION_ORDER.index(at_most)
    return max((d for d in RUNG_CEILING[rung] if DECISION_ORDER.index(d) <= cap), key=DECISION_ORDER.index)


def satisfies(request: str, decision: str) -> bool:
    return decision in SATISFIES[request]


def target_decision(request: str) -> str:
    """The decision a partner gives when it fully meets a request (never ``share_raw``)."""
    return "share_summary" if request == "summary" else "share_attested"


__all__ = [
    "Ask",
    "ConditionCode",
    "Decision",
    "DECISION_ORDER",
    "REQUIRED_RUNG",
    "RUNG_CEILING",
    "RUNG_NAMES",
    "RequestKind",
    "Response",
    "allowed",
    "best_allowed",
    "satisfies",
    "target_decision",
]
