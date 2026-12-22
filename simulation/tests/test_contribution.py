from copy import deepcopy
from hashlib import sha256
import json

import pytest
from pydantic import ValidationError

from simulation.readiness_benchmark.contribution import Change, Proposal, evaluate, expand, main
from simulation.readiness_benchmark.run_benchmark import FIXTURES


@pytest.fixture
def proposal():
    path = FIXTURES / "06_successful_recovery.json"
    return {"schema_version": 1, "synthetic_only": True, "base_case": path.stem,
            "base_sha256": sha256(path.read_bytes()).hexdigest(), "checkpoint_day": 45,
            "title": "Restore the declared backup storage", "explanation": "Storage availability should restore the second allocation.",
            "expected_allocated": 2, "changes": [{"collection": "resources", "record_id": "cold_backup", "field": "status", "value": "AVAILABLE"}]}


def test_valid_proposal_expands_and_evaluates_without_mutating_base(proposal):
    path = FIXTURES / "06_successful_recovery.json"
    original = path.read_bytes()
    plan, result = evaluate(Proposal.model_validate(proposal))
    assert result["expectation_matches"] and result["observed_allocated"] == 2
    assert result["result"]["human_authorization"] is False
    assert path.read_bytes() == original
    assert next(r for r in plan.resources if r.resource_id == "cold_backup").status == "AVAILABLE"


@pytest.mark.parametrize("change", [
    {"base_case": "../README"}, {"expected_allocated": True}, {"checkpoint_day": 45.5},
    {"synthetic_only": False}, {"title": "  "}, {"explanation": "  "}, {"undeclared": "bad"},
])
def test_invalid_proposal_contract(proposal, change):
    with pytest.raises(ValidationError):
        Proposal.model_validate(proposal | change)


@pytest.mark.parametrize("field,value", [
    ("__class__", "anything"), ("capacity_liters", True), ("capacity_liters", -1),
    ("capacity_liters", float("nan")), ("capacity_liters", 10**400),
    ("status", "VERIFIED"), ("evidence_missing", False), ("evidence_valid_until", "not-a-date"),
])
def test_invalid_edit_values(field, value):
    with pytest.raises(ValidationError):
        Change(collection="resources", record_id="reactor_a", field=field, value=value)


@pytest.mark.parametrize("change", [{"base_sha256": "0" * 64}, {"checkpoint_day": 99}, {"base_case": "99_unknown"}, {"expected_allocated": 3}])
def test_stale_or_unknown_base_rejected(proposal, change):
    with pytest.raises(ValueError):
        expand(Proposal.model_validate(proposal | change))


def test_unknown_target_and_inverted_temperatures_rejected(proposal):
    proposal["changes"][0]["record_id"] = "unlisted"
    with pytest.raises(ValueError, match="target"):
        expand(Proposal.model_validate(proposal))
    proposal["changes"] = [{"collection": "resources", "record_id": "cold_backup", "field": "temperature_min_c", "value": 25}]
    with pytest.raises(ValidationError):
        expand(Proposal.model_validate(proposal))


def test_duplicate_edits_rejected(proposal):
    proposal["changes"].append(deepcopy(proposal["changes"][0]))
    with pytest.raises(ValueError, match="duplicate"):
        Proposal.model_validate(proposal)


def test_remove_evidence_and_unresolve_identity(proposal):
    proposal["checkpoint_day"] = 50
    proposal["expected_allocated"] = 1
    proposal["changes"] = [{"collection": "offers", "record_id": "slot_backup", "field": "resource_id", "value": None}]
    _, result = evaluate(Proposal.model_validate(proposal))
    assert result["expectation_matches"]
    assert result["result"]["unresolved"] == [{"candidate_id": "program_beta", "state": "UNKNOWN"}]
    proposal["changes"] = [{"collection": "offers", "record_id": "slot_backup", "field": "evidence_missing", "value": True}]
    assert evaluate(Proposal.model_validate(proposal))[1]["expectation_matches"]


def test_validity_edit_and_missing_record_rejected(proposal):
    proposal["checkpoint_day"] = 50
    proposal["expected_allocated"] = 1
    proposal["changes"] = [{"collection": "offers", "record_id": "slot_backup", "field": "evidence_valid_until", "value": "2027-01-01T00:00:00Z"}]
    assert evaluate(Proposal.model_validate(proposal))[1]["expectation_matches"]
    proposal["changes"].insert(0, {"collection": "offers", "record_id": "slot_backup", "field": "evidence_missing", "value": True})
    with pytest.raises(ValueError, match="missing evidence"):
        expand(Proposal.model_validate(proposal))


def test_cli_reports_mismatch_and_writes_validated_artifacts(proposal, tmp_path):
    proposal["expected_allocated"] = 1
    path = tmp_path / "proposal.json"
    path.write_text(json.dumps(proposal))
    assert main([str(path), "--output", str(tmp_path / "out")]) == 1
    result = json.loads(next((tmp_path / "out").glob("*/result.json")).read_text())
    assert result["observed_allocated"] == 2 and result["expectation_matches"] is False
    fixture = json.loads(next((tmp_path / "out").glob("*/fixture.json")).read_text())
    assert fixture["checkpoints"][0]["expected_allocated"] == 1


def test_cli_rejects_oversized_input(tmp_path):
    path = tmp_path / "large.json"
    path.write_text("x" * 32769)
    with pytest.raises(SystemExit) as exc:
        main([str(path), "--output", str(tmp_path / "out")])
    assert exc.value.code == 2 and not (tmp_path / "out").exists()


def test_contributed_cold_storage_temperature_excursion():
    path = FIXTURES.parent / "contributed" / "cold_storage_temperature_excursion.json"
    proposal = Proposal.model_validate_json(path.read_text(encoding="utf-8"))
    _, result = evaluate(proposal)
    assert result["expectation_matches"] is True
    assert result["observed_allocated"] == 1
    assert result["result"]["allocations"] == {"program_alpha": "slot_alpha"}
    beta_backup = next(
        a for a in result["result"]["assessments"]
        if a["candidate_id"] == "program_beta" and a["slot_id"] == "slot_backup"
    )
    assert "COLD_TEMPERATURE_MISMATCH" in {r["code"] for r in beta_backup["reasons"]}


def test_contributed_incomplete_equipment_identity():
    path = FIXTURES.parent / "contributed" / "incomplete_equipment_identity.json"
    proposal = Proposal.model_validate_json(path.read_text(encoding="utf-8"))
    _, result = evaluate(proposal)
    assert result["expectation_matches"] is True
    assert result["observed_allocated"] == 1
    assert result["result"]["allocations"] == {"program_alpha": "slot_alpha"}
    assert result["result"]["unresolved"] == [{"candidate_id": "program_beta", "state": "UNKNOWN"}]
    beta_backup = next(
        a for a in result["result"]["assessments"]
        if a["candidate_id"] == "program_beta" and a["slot_id"] == "slot_backup"
    )
    assert "MISSING_RESOURCE" in {r["code"] for r in beta_backup["reasons"]}
