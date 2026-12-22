"""Partner connector contract: payload models, forbidden-content scan, and the suite failing a bad connector."""

from pathlib import Path
import sys

import pytest
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(HERE)]

from nonconforming_stub import build_server as build_stub  # noqa: E402
from services.connector_contract.conformance import CHECKS, check_command, check_server  # noqa: E402
from services.connector_contract.models import (  # noqa: E402
    CONTRACT_TOOLS,
    AttestedStatus,
    ConnectorDescriptor,
    Refusal,
    forbidden_content,
    parse_response,
)

LABELS = {"contract_version": "0.2.0", "site_id": "VP-05", "provenance": "simulated", "rests_on_synthetic_nodes": True}
SIGNATURE = {"algorithm": "ed25519", "key_id": "VP-05#k0", "value": "0" * 128}  # shape only; not verified here
EVIDENCE = {"digest": "a" * 64, "observed_at": "2030-01-01T00:00:00Z", "valid_until": "2030-02-15T00:00:00Z",
            "signature": SIGNATURE}


def _status(**overrides):
    body = dict(LABELS, kind="attested_status", as_of="2030-01-05T00:00:00Z", site_status="AVAILABLE",
                resources=[{"resource_id": "VP-05_reactor", "kind": "BIOREACTOR", "status": "AVAILABLE",
                            "evidence": EVIDENCE}],
                slots=[{"slot_id": "VP-05_slot", "resource_id": "VP-05_reactor", "platforms": ["MRNA"],
                        "start": "2030-01-10T00:00:00Z", "end": "2030-01-24T00:00:00Z", "status": "AVAILABLE",
                        "evidence": EVIDENCE}],
                signature=SIGNATURE)
    body.update(overrides)
    return body


def test_a_valid_attested_status_parses_and_normalises_to_utc():
    model = parse_response("get_attested_status", _status(as_of="2030-01-05T01:00:00+01:00"))
    assert isinstance(model, AttestedStatus) and model.as_of.utcoffset().total_seconds() == 0
    assert model.as_of.isoformat() == "2030-01-05T00:00:00+00:00"


@pytest.mark.parametrize("change, message", [
    ({"as_of": "2030-01-05T00:00:00"}, "explicit UTC offset"),
    ({"as_of": "2029-12-31T00:00:00Z"}, "observed after the as_of"),
    ({"provenance": "partner_attested"}, "rests_on_synthetic_nodes"),
    ({"contract_version": "1.0.0"}, "not compatible"),
    ({"site_status": "MAYBE"}, "site_status"),
    ({"batch_records": []}, "Extra inputs"),
    ({"signature": None}, "signature"),
])
def test_invalid_attested_status_is_rejected(change, message):
    with pytest.raises(ValidationError, match=message):
        parse_response("get_attested_status", _status(**change))


def test_a_slot_must_name_a_listed_resource_and_evidence_must_be_ordered():
    bad_slot = _status()
    bad_slot["slots"][0]["resource_id"] = "elsewhere"
    with pytest.raises(ValidationError, match="unknown resource"):
        parse_response("get_attested_status", bad_slot)
    backwards = _status()
    backwards["resources"][0]["evidence"] = dict(EVIDENCE, valid_until="2029-12-01T00:00:00Z")
    with pytest.raises(ValidationError, match="valid_until must be after"):
        parse_response("get_attested_status", backwards)


def test_each_tool_may_return_only_its_payload_kinds():
    refusal = dict(LABELS, kind="refusal", tool="request_records", code="never_shared", reason="never")
    assert isinstance(parse_response("request_records", refusal), Refusal)
    with pytest.raises(ValueError, match="may not return"):
        parse_response("request_records", _status())
    with pytest.raises(ValueError, match="may not return"):
        parse_response("describe_connector", refusal)


def test_descriptor_must_list_the_contract_tools_and_never_shared_categories():
    body = dict(LABELS, kind="connector_descriptor", tools=list(CONTRACT_TOOLS),
                attestation_window={"start": "2030-01-01T00:00:00Z", "end": "2030-04-11T00:00:00Z"},
                max_evidence_validity_days=45, capacity_unit="illustrative_batch",
                never_shared=["raw_batch_records", "process_parameters", "personal_data"])
    assert isinstance(parse_response("describe_connector", body), ConnectorDescriptor)
    with pytest.raises(ValidationError, match="never_shared"):
        parse_response("describe_connector", dict(body, never_shared=["personal_data"]))
    with pytest.raises(ValidationError, match="tools must be exactly"):
        parse_response("describe_connector", dict(body, tools=list(CONTRACT_TOOLS) + ["approve"]))


def test_partner_declared_units_need_a_label():
    base = dict(LABELS, kind="capacity_presence", platforms_installed=["MRNA"],
                fill_finish_per_day={"present": False})
    ok = dict(base, drug_substance_per_run={"present": True, "quantity": {
        "value": 3, "unit": "partner_declared", "unit_label": "runs_per_quarter"}})
    parse_response("get_capacity_presence", ok)
    with pytest.raises(ValidationError, match="unit_label"):
        parse_response("get_capacity_presence", dict(base, drug_substance_per_run={
            "present": True, "quantity": {"value": 3, "unit": "partner_declared"}}))
    with pytest.raises(ValidationError, match="present: true"):
        parse_response("get_capacity_presence", dict(base, drug_substance_per_run={
            "present": False, "quantity": {"value": 3, "unit": "illustrative_batch"}}))


def test_forbidden_content_scan_finds_nested_fields_and_email_addresses():
    found = forbidden_content({"a": [{"Process_Parameters": 1}], "note": "ask synthetic@example.org",
                               "ok": {"digest": "x"}})
    assert any("$.a[0].Process_Parameters" in f for f in found)
    assert any("$.note" in f and "e-mail" in f for f in found)
    assert forbidden_content(_status()) == []


def test_the_nonconforming_stub_fails_every_check_with_clear_messages():
    report = check_server(build_stub, target="stub")
    assert not report.passed
    by_name = {c.name: c for c in report.checks}
    assert set(by_name) == set(CHECKS)
    failed = {c.name for c in report.checks if not c.passed}
    assert failed == set(CHECKS), report.render()
    text = report.render()
    for expected in ("approve_reservation", "has no description", "Extra inputs are not permitted",
                     "tool error instead of a structured refusal", "must be refused, got kind 'records'",
                     "field name 'process_parameters' is never shared", "e-mail address",
                     "field name 'batch_records' is never shared", "evidence observed after as_of",
                     "lacks the label fields", "answers for site 'STUB-02'",
                     "changed between two identical calls", "DOES NOT CONFORM"):
        assert expected in text, f"{expected!r} missing from:\n{text}"


def test_the_suite_runs_against_a_spawned_server_command():
    report = check_command(["python", str(HERE / "nonconforming_stub.py")], cwd=ROOT)
    assert not report.passed and report.target.endswith("nonconforming_stub.py")
    assert {c.name for c in report.checks if not c.passed} == set(CHECKS)
