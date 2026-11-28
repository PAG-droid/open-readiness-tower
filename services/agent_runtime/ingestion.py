"""Allowlisted, size-bounded parser for a fixed synthetic CMO document template.

No LLM, network tool, general PDF reader, or arbitrary document instruction is run.
The elapsed-time budget is cooperative; this is not a process security sandbox.
"""

from datetime import datetime
from hashlib import sha256
from pathlib import Path
from time import monotonic

from open_readiness_schemas.models import AgentRuntimeManifest, AgentTrigger

from .contracts import CommitmentUpdate


MAX_DOCUMENT_BYTES = 8192
HEADER = "SYNTHETIC CMO COMMITMENT UPDATE"
FIELDS = {"scenario_id", "effective_at", "slot_id", "status", "evidence_expires_at"}


def ingest_contract(root: Path, source_name: str, manifest: AgentRuntimeManifest) -> CommitmentUpdate:
    started = monotonic()
    if (manifest.trigger != AgentTrigger.ON_DOCUMENT_UPDATE
            or manifest.allowed_tools != ["read_synthetic_contract"]
            or manifest.output_schema_name != "CommitmentUpdate"
            or not manifest.accountable_human_owner.strip()
            or not 0 < manifest.execution_timeout_ms <= 5000):
        raise ValueError("unsupported ingestion manifest")
    if source_name not in manifest.permitted_sources:
        raise ValueError("document source is not permitted by manifest")
    root = root.resolve()
    source = (root / source_name).resolve()
    if Path(source_name).is_absolute() or not source.is_relative_to(root):
        raise ValueError("document source must remain inside the synthetic fixture root")
    with source.open("rb") as handle:
        raw = handle.read(MAX_DOCUMENT_BYTES + 1)
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise ValueError("synthetic document exceeds size limit")
    lines = raw.decode("utf-8").strip().splitlines()
    if not lines or lines[0] != HEADER:
        raise ValueError("unsupported synthetic document header")
    values = {}
    for line in lines[1:]:
        name, separator, value = line.partition(":")
        if not separator or name not in FIELDS or name in values:
            raise ValueError("unknown, duplicate, or malformed document field")
        values[name] = value.strip()
    if set(values) != FIELDS:
        raise ValueError("synthetic document is missing required fields")
    # Reject permissive numeric timestamp coercion: the template requires ISO dates.
    for field in ("effective_at", "evidence_expires_at"):
        values[field] = datetime.fromisoformat(values[field])
    digest = sha256(raw).hexdigest()
    event = CommitmentUpdate(
        event_id=f"evt-{digest}", source_name=source_name,
        source_sha256=digest, **values,
    )
    if (monotonic() - started) * 1000 > manifest.execution_timeout_ms:
        raise ValueError("ingestion elapsed-time budget exceeded")
    return event
