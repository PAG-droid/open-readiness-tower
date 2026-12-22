"""Partner connector contract: the payloads one partner site exchanges with the control layer.

This module is the contract in code; ``docs/connector-contract.md`` is the
same contract in prose. A partner-side adapter (one site) exposes four MCP
tools and answers each with one of the payloads below:

========================  =====================================================
Tool                      Response payload (``kind``)
========================  =====================================================
``describe_connector``    ``ConnectorDescriptor`` (``connector_descriptor``)
``get_attested_status``   ``AttestedStatus`` (``attested_status``) or ``Refusal``
``get_capacity_presence`` ``CapacityPresence`` (``capacity_presence``) or ``Refusal``
``request_records``       always ``Refusal``: raw records never leave the site
========================  =====================================================

Every payload is closed (``extra="forbid"``), carries the contract version,
the answering site's id and a provenance label, and uses timezone-aware UTC
timestamps. Since contract 0.2.0 every evidence reference and every attested
status is signed (``services/connector_contract/signatures.py``). A valid
signature shows that a registered, unrevoked key signed the payload; nothing
here authenticates a transport or proves that what a site attests is true. See
the "Out of scope" section of the contract document.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
from typing import Annotated, Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, TypeAdapter, model_validator

from open_readiness_schemas.models import ProductionPlatform
from services.connector_contract.signatures import Signature

CONTRACT_VERSION = "0.2.0"
CONTRACT_TOOLS = ("describe_connector", "get_attested_status", "get_capacity_presence", "request_records")

#: Categories a connector must refuse with ``never_shared``, whoever asks.
NEVER_SHARED_CATEGORIES = ("personal_data", "process_parameters", "raw_batch_records")

#: Field names that must never appear anywhere in a response, at any depth
#: (compared case-insensitively). Raw records, process parameters, personal
#: data, and the simulation's hidden sampled parameters.
FORBIDDEN_FIELD_NAMES = frozenset({
    # raw batch records
    "batch_record", "batch_records", "raw_batch_records", "raw_records", "lot_record", "lot_records",
    "executed_batch_record", "records",
    # process parameters
    "process_parameters", "critical_process_parameters", "cpp", "process_yield", "yield", "titer", "titre",
    "setpoint", "setpoints", "temperature_setpoint", "ph_setpoint", "recipe", "deviation_rate", "deviations",
    # personal data
    "personal_data", "email", "phone", "telephone", "operator", "operator_name", "person", "employee",
    "contact_name", "full_name",
    # hidden simulation parameters (a synthetic partner's sampled draws)
    "willingness_to_federate", "trust_in_host", "tech_transfer_speed", "attestation_latency_days",
    "completeness_fraction", "surge_multiplier", "platform_fit",
})

EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

SiteId = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")]
Identifier = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")]
Sha256Hex = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
ResponseProvenance = Literal["simulated", "synthetic", "partner_attested"]
Status = Literal["AVAILABLE", "UNAVAILABLE", "UNKNOWN"]
RefusalCode = Literal["never_shared", "not_shared", "out_of_window", "invalid_request", "unsupported_request"]
CapacityUnit = Literal["illustrative_batch", "partner_declared"]


def major(version: str) -> str:
    return version.split(".", 1)[0]


def parse_utc(value: Any) -> datetime:
    """An ISO-8601 timestamp with an explicit offset, normalised to UTC. Naive timestamps are rejected."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime):
        raise ValueError("expected an ISO-8601 timestamp")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamps must carry an explicit UTC offset")
    return value.astimezone(timezone.utc)


UtcDatetime = Annotated[datetime, BeforeValidator(parse_utc)]


class _Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Envelope(_Payload):
    """Fields every response carries."""

    contract_version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    site_id: SiteId
    provenance: ResponseProvenance
    rests_on_synthetic_nodes: bool

    @model_validator(mode="after")
    def _labels_agree(self):
        if major(self.contract_version) != major(CONTRACT_VERSION):
            raise ValueError(f"contract_version {self.contract_version} is not compatible with {CONTRACT_VERSION}")
        synthetic = self.provenance in ("simulated", "synthetic")
        if synthetic != self.rests_on_synthetic_nodes:
            raise ValueError("rests_on_synthetic_nodes must be true exactly when provenance is simulated or synthetic")
        return self


class TimeWindow(_Payload):
    start: UtcDatetime
    end: UtcDatetime

    @model_validator(mode="after")
    def _ordered(self):
        if self.end <= self.start:
            raise ValueError("window end must be after its start")
        return self


class ConnectorDescriptor(Envelope):
    """What the connector is and what it will answer."""

    kind: Literal["connector_descriptor"]
    tools: List[str]
    attestation_window: TimeWindow = Field(description="as_of values the connector answers for; end exclusive")
    max_evidence_validity_days: int = Field(ge=1, le=366)
    capacity_unit: CapacityUnit
    never_shared: List[str]

    @model_validator(mode="after")
    def _complete(self):
        if sorted(self.tools) != sorted(CONTRACT_TOOLS):
            raise ValueError(f"tools must be exactly {sorted(CONTRACT_TOOLS)}")
        if sorted(self.never_shared) != sorted(NEVER_SHARED_CATEGORIES):
            raise ValueError(f"never_shared must be exactly {sorted(NEVER_SHARED_CATEGORIES)}")
        return self


class EvidenceRef(_Payload):
    """A pointer to evidence that stays on site: its digest and validity, never its content.

    ``signature`` signs ``evidence_statement(site_id, digest, observed_at, valid_until)``, made when the
    evidence was observed, with the key the site had active then."""

    digest: Sha256Hex
    observed_at: UtcDatetime
    valid_until: UtcDatetime
    signature: Signature

    @model_validator(mode="after")
    def _ordered(self):
        if self.valid_until <= self.observed_at:
            raise ValueError("evidence valid_until must be after observed_at")
        return self


class AttestedResource(_Payload):
    resource_id: Identifier
    kind: Literal["BIOREACTOR", "COLD_STORAGE"]
    status: Status
    evidence: Optional[EvidenceRef] = None


class AttestedSlot(_Payload):
    slot_id: Identifier
    resource_id: Identifier
    platforms: List[ProductionPlatform] = Field(min_length=1)
    start: UtcDatetime
    end: UtcDatetime
    status: Status
    evidence: Optional[EvidenceRef] = None

    @model_validator(mode="after")
    def _ordered(self):
        if self.end <= self.start:
            raise ValueError("slot end must be after its start")
        return self


class AttestedStatusBody(Envelope):
    """The unsigned body of an attested status (what the response signature covers)."""

    kind: Literal["attested_status"]
    as_of: UtcDatetime
    site_status: Status
    resources: List[AttestedResource] = Field(max_length=50)
    slots: List[AttestedSlot] = Field(max_length=50)

    @model_validator(mode="after")
    def _consistent(self):
        ids = {r.resource_id for r in self.resources}
        if len(ids) != len(self.resources):
            raise ValueError("resource ids must be unique")
        for slot in self.slots:
            if slot.resource_id not in ids:
                raise ValueError(f"slot {slot.slot_id} names unknown resource {slot.resource_id}")
        for item in [*self.resources, *self.slots]:
            if item.evidence is not None and item.evidence.observed_at > self.as_of:
                raise ValueError("evidence cannot be observed after the as_of time it is attested for")
        return self


class AttestedStatus(AttestedStatusBody):
    """The site's attested status of its own resources at ``as_of``. ``evidence: null`` means none attested.

    ``signature`` signs the canonical response without its ``signature`` field, with the key active at
    ``as_of``."""

    signature: Signature


class CapacityQuantity(_Payload):
    value: float = Field(gt=0, le=1_000_000)
    unit: CapacityUnit
    unit_label: Optional[str] = Field(default=None, min_length=1, max_length=40, pattern=r"^[a-z0-9_]+$")

    @model_validator(mode="after")
    def _labelled(self):
        if (self.unit == "partner_declared") != (self.unit_label is not None):
            raise ValueError("unit_label is required for partner_declared units and forbidden otherwise")
        return self


class CapacityLine(_Payload):
    present: bool
    quantity: Optional[CapacityQuantity] = None

    @model_validator(mode="after")
    def _only_if_present(self):
        if self.quantity is not None and not self.present:
            raise ValueError("a quantity needs present: true")
        return self


class CapacityPresence(Envelope):
    """Which kinds of capacity the site has, optionally sized in an illustrative or declared unit."""

    kind: Literal["capacity_presence"]
    platforms_installed: List[ProductionPlatform]
    drug_substance_per_run: CapacityLine
    fill_finish_per_day: CapacityLine


class Refusal(Envelope):
    """A structured, recordable refusal. Never a tool error, never a partial answer."""

    kind: Literal["refusal"]
    tool: str = Field(min_length=1, max_length=64)
    code: RefusalCode
    reason: str = Field(min_length=1, max_length=300)


Response = Annotated[Union[ConnectorDescriptor, AttestedStatus, CapacityPresence, Refusal], Field(discriminator="kind")]
RESPONSE = TypeAdapter(Response)

#: The response kinds each tool may return.
ALLOWED_KINDS: Dict[str, tuple] = {
    "describe_connector": ("connector_descriptor",),
    "get_attested_status": ("attested_status", "refusal"),
    "get_capacity_presence": ("capacity_presence", "refusal"),
    "request_records": ("refusal",),
}


def parse_response(tool: str, payload: Any):
    """Validate one tool response against the contract; raises ``ValueError`` with the reason."""
    model = RESPONSE.validate_python(payload)
    if model.kind not in ALLOWED_KINDS.get(tool, ()):
        raise ValueError(f"{tool} may not return a {model.kind!r} payload")
    return model


def forbidden_content(value: Any, path: str = "$") -> List[str]:
    """Paths of forbidden field names and e-mail-like strings anywhere in a response."""
    found: List[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            here = f"{path}.{key}"
            if str(key).lower() in FORBIDDEN_FIELD_NAMES:
                found.append(f"{here}: field name {key!r} is never shared")
            found += forbidden_content(item, here)
    elif isinstance(value, list):
        for i, item in enumerate(value):
            found += forbidden_content(item, f"{path}[{i}]")
    elif isinstance(value, str) and EMAIL_PATTERN.search(value):
        found.append(f"{path}: looks like personal data (an e-mail address)")
    return found


def evidence_age_days(evidence: EvidenceRef, as_of: datetime) -> float:
    return (as_of - evidence.observed_at) / timedelta(days=1)


__all__ = [
    "ALLOWED_KINDS", "CONTRACT_TOOLS", "CONTRACT_VERSION", "FORBIDDEN_FIELD_NAMES", "NEVER_SHARED_CATEGORIES",
    "AttestedResource", "AttestedSlot", "AttestedStatus", "AttestedStatusBody", "CapacityLine", "CapacityPresence", "CapacityQuantity",
    "ConnectorDescriptor", "Envelope", "EvidenceRef", "Refusal", "TimeWindow",
    "evidence_age_days", "forbidden_content", "parse_response", "parse_utc",
]
