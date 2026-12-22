"""Calibration data contract, register calibration workflow and the synthetic backtest harness."""

import copy
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from services.connector_contract.signatures import verify_signature  # noqa: E402
from simulation.calibration import backtest  # noqa: E402
from simulation.calibration.contract import CalibrationRecord, CalibrationSummarySet  # noqa: E402
from simulation.monte_carlo.sensitivity import confidence_flag, output_confidence  # noqa: E402
from simulation.register.check import (  # noqa: E402
    DEFAULT_REGISTER,
    Register,
    RegisterEntry,
    RegisterError,
    calibrate,
    default_parameters,
    load_register,
    load_register_reverting,
    main as check_main,
    updated_register,
    write_register,
)
from simulation.twin.signing_keys import synthetic_registry  # noqa: E402

PASS_PID = "archetype.regional_mrna_dcvm.capability.tech_transfer_speed"
FAIL_PID = "archetype.established_dcvm_highvolume.capability.tech_transfer_speed"


@pytest.fixture(scope="module")
def report():
    return backtest.run_backtest(backtest.load_cases(), sensitivity_n=0)


@pytest.fixture(scope="module")
def cases(report):
    return {c["case_id"]: c for c in report["cases"]}


@pytest.fixture(scope="module")
def record(cases):
    return CalibrationRecord.model_validate(cases["pass_lognormal_regional"]["calibration_record"])


@pytest.fixture(scope="module")
def summary(cases):
    return cases["pass_lognormal_regional"]["summary_sets"]["fit"][0]


# -- the contract -------------------------------------------------------------------
def test_summary_set_round_trips_and_is_signed_by_its_site(summary):
    s = CalibrationSummarySet.model_validate(summary)
    assert s.provenance == "synthetic" and s.rests_on_synthetic_nodes
    assert s.maps_to[0].parameter_id == PASS_PID
    registry = synthetic_registry(backtest.load_cases()["base_seed"], [s.site_id])
    ok = verify_signature(s.signed_payload(), s.attestation.signature, registry, signer=s.site_id,
                          made_at=s.attestation.attested_at, at=s.attestation.attested_at)
    assert ok == []
    tampered = s.model_copy(update={"sample_size": s.sample_size + 1})
    assert verify_signature(tampered.signed_payload(), s.attestation.signature, registry, signer=s.site_id,
                            made_at=s.attestation.attested_at, at=s.attestation.attested_at)


@pytest.mark.parametrize("mutate, message", [
    (lambda d: d.update(observations=[1.0, 1.1, 0.9]), "observations"),            # raw records: no such field
    (lambda d: d["statistics"].update(min=0.5), "min"),                            # extremes identify records
    (lambda d: d.update(sample_size=4), "sample_size"),                            # small-cell suppression
    (lambda d: d["statistics"]["quantiles"].update(p10=9.0), "non-decreasing"),
    (lambda d: d["statistics"]["quantiles"].update(p99=9.0), "unknown quantile"),
    (lambda d: d.update(rests_on_synthetic_nodes=False), "rests_on_synthetic_nodes"),
    (lambda d: d["attestation"].update(attested_by="another_site"), "own site"),
    (lambda d: d["attestation"].update(attested_at="2024-06-01T00:00:00Z"), "before its period ends"),
    (lambda d: d["maps_to"][0].update(parameter_id="not_a_namespace.x"), "parameter_id"),
])
def test_summary_set_rejects_records_and_inconsistencies(summary, mutate, message):
    data = copy.deepcopy(summary)
    mutate(data)
    with pytest.raises(ValueError, match=message):
        CalibrationSummarySet.model_validate(data)


def test_record_needs_a_passing_disjoint_backtest_and_the_fitted_value(record):
    data = json.loads(record.model_dump_json())
    failing = copy.deepcopy(data)
    failing["backtest"]["passed"] = False
    with pytest.raises(ValueError, match="passing held-out backtest"):
        CalibrationRecord.model_validate(failing)
    overlap = copy.deepcopy(data)
    overlap["backtest"]["held_out_sets"].append(overlap["summary_sets"][0])
    with pytest.raises(ValueError, match="held-out sets"):
        CalibrationRecord.model_validate(overlap)
    mismatch = copy.deepcopy(data)
    mismatch["value_after"] = mismatch["value_before"]
    with pytest.raises(ValueError, match="value_after"):
        CalibrationRecord.model_validate(mismatch)
    pinned = copy.deepcopy(data)
    pinned["fitted_distribution"] = {"dist": "pinned", "value": 1, "of": data["fitted_distribution"]}
    with pytest.raises(ValueError):
        CalibrationRecord.model_validate(pinned)


# -- the register workflow ------------------------------------------------------------
def _calibrated(record):
    """The default register and parameters, with the fixture holding the fitted value and the entry calibrated."""
    params = dict(default_parameters())
    params[PASS_PID] = params[PASS_PID].model_copy(update={"value": record.value_after})
    register = updated_register(load_register(), params, "n")
    return params, calibrate(register, params, record)


def test_an_entry_cannot_be_calibrated_without_a_valid_record(record):
    entry = load_register().by_id()[PASS_PID]
    with pytest.raises(ValueError, match="needs a calibration_record"):
        RegisterEntry.model_validate(dict(entry.model_dump(), calibration="calibrated_against_pilot",
                                          calibration_reference="pilot"))
    with pytest.raises(ValueError, match="not the registered value"):  # the record is for another value
        RegisterEntry.model_validate(dict(entry.model_dump(), calibration="calibrated_against_pilot",
                                          calibration_record=json.loads(record.model_dump_json())))
    with pytest.raises(ValueError, match="only to a calibrated_against_pilot"):
        RegisterEntry.model_validate(dict(entry.model_dump(), calibration_record=json.loads(record.model_dump_json())))
    other = load_register().by_id()[FAIL_PID]
    with pytest.raises(ValueError, match="is for"):
        RegisterEntry.model_validate(dict(other.model_dump(), calibration="calibrated_against_pilot",
                                          value_sha256=load_register().by_id()[PASS_PID].value_sha256,
                                          calibration_record=json.loads(record.model_dump_json())))
    # calibrate() refuses while the fixture still holds the old value
    with pytest.raises(RegisterError, match="value_after is not the fixture's current value"):
        calibrate(load_register(), default_parameters(), record)


def test_calibration_with_a_record_then_reset_by_a_changed_value(record):
    params, register = _calibrated(record)
    entry = register.by_id()[PASS_PID]
    assert entry.calibration == "calibrated_against_pilot" and entry.calibration_record == record
    assert updated_register(register, params, "n").by_id()[PASS_PID].calibration == "calibrated_against_pilot"
    changed = dict(params)
    changed[PASS_PID] = params[PASS_PID].model_copy(update={"value": {"dist": "lognormal", "mu": 0.2, "sigma": 0.3}})
    fresh = updated_register(register, changed, "n").by_id()[PASS_PID]
    assert fresh.calibration == "uncalibrated" and fresh.calibration_record is None


def test_a_removed_or_edited_record_reverts_to_uncalibrated(record, tmp_path):
    _, register = _calibrated(record)
    path = tmp_path / "register.json"
    write_register(register, path)
    assert load_register(path).by_id()[PASS_PID].calibration == "calibrated_against_pilot"
    for edit in (lambda e: e.pop("calibration_record"),
                 lambda e: e["calibration_record"]["backtest"].update(passed=False),
                 lambda e: e["calibration_record"].update(value_after={"dist": "lognormal", "mu": 9, "sigma": 1})):
        data = json.loads(path.read_text(encoding="utf-8"))
        edit(next(e for e in data["entries"] if e["id"] == PASS_PID))
        broken = tmp_path / "broken.json"
        broken.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(ValueError):
            load_register(broken)
        repaired, reverted = load_register_reverting(broken)
        assert reverted == [PASS_PID]
        assert repaired.by_id()[PASS_PID].calibration == "uncalibrated"


def test_cli_refuses_a_record_for_a_value_the_fixtures_do_not_hold(record, tmp_path, capsys):
    path = tmp_path / "register.json"
    path.write_bytes(DEFAULT_REGISTER.read_bytes())
    rec = tmp_path / "record.json"
    rec.write_text(record.model_dump_json(), encoding="utf-8")
    assert check_main(["--register", str(path), "--calibrate", str(rec)]) == 1
    assert "calibration refused" in capsys.readouterr().err
    assert path.read_bytes() == DEFAULT_REGISTER.read_bytes()


def test_uncalibrated_entries_serialise_as_before(tmp_path):
    path = tmp_path / "register.json"
    write_register(updated_register(load_register(), default_parameters(), "n"), path)
    assert path.read_bytes() == DEFAULT_REGISTER.read_bytes()
    assert b"calibration_record" not in DEFAULT_REGISTER.read_bytes()
    assert {e.calibration for e in load_register().entries} == {"uncalibrated"}


# -- confidence ----------------------------------------------------------------------
def test_only_a_pilot_calibration_clears_low_confidence():
    assert confidence_flag(5.0, "uncalibrated", 2.0) == "drives_low_confidence"
    assert confidence_flag(5.0, "expert_reviewed", 2.0) == "drives_low_confidence"
    assert confidence_flag(5.0, "calibrated_against_pilot", 2.0) == "influential"
    assert confidence_flag(1.0, "uncalibrated", 2.0) == "minor"
    assert confidence_flag(0.0, "uncalibrated", 2.0) == "no_measurable_effect"
    rows = [{"parameter": "a", "confidence_flag": "influential"},
            {"parameter": "b", "confidence_flag": "drives_low_confidence"}]
    assert output_confidence(rows, "m", 2.0)["level"] == "low"
    assert output_confidence(rows, "m", 2.0)["drivers"] == ["b"]
    rows[1]["confidence_flag"] = "influential"
    assert output_confidence(rows, "m", 2.0)["level"] == "influential_parameters_calibrated"
    assert output_confidence([{"parameter": "a", "confidence_flag": "minor"}], "m", 2.0)["level"] == "not_assessed"


def test_priority_follows_the_tornado(cases):
    sensitivity = {"method": "m", "arm": "arm", "base_seed": 7, "replicates": 28, "milestone": "days_to_first_gmp_lot",
                   "influence_days": 2.0,
                   "tornado": [{"parameter": PASS_PID, "p50_swing_days": 20.0, "calibration": "uncalibrated",
                                "confidence_flag": "drives_low_confidence"},
                               {"parameter": FAIL_PID, "p50_swing_days": 15.0, "calibration": "uncalibrated",
                                "confidence_flag": "drives_low_confidence"}],
                   "output_confidence": {"level": "low", "drivers": [PASS_PID, FAIL_PID]}}
    priority = backtest.calibration_priority(sensitivity, list(cases.values()))
    assert priority["calibrate_first"][0] == PASS_PID
    assert [r["backtest_verdict"] for r in priority["rows"]] == ["pass", "fail"]
    after = priority["output_confidence_if_passing_cases_calibrated"]
    assert after["level"] == "low" and after["drivers"] == [FAIL_PID]


# -- the backtest --------------------------------------------------------------------
def test_passing_and_failing_cases_behave_as_designed(report, cases):
    assert report["all_as_designed"] and report["synthetic_only"] and report["label"].startswith("SYNTHETIC")
    good, bad = cases["pass_lognormal_regional"], cases["fail_misspecified_family_established"]
    assert good["verdict"] == "pass" and all(c["within_band"] for c in good["held_out_checks"])
    assert good["fit"]["method"] == "quantile_matching"
    fitted = good["fit"]["fitted_distribution"]
    assert abs(fitted["mu"] - 0.15) < 0.05 and abs(fitted["sigma"] - 0.25) < 0.05  # recovers the hidden truth
    assert bad["verdict"] == "fail" and bad["calibration_record"] is None
    failed = {c["statistic"] for c in bad["held_out_checks"] if not c["within_band"]}
    assert {"p10", "p90"} <= failed  # the median fits; the tails a lognormal cannot represent do not
    for case in (good, bad):
        for s in case["summary_sets"]["fit"] + case["summary_sets"]["held_out"]:
            CalibrationSummarySet.model_validate(s)


def test_backtest_is_deterministic_and_never_writes_draws(report):
    again = backtest.run_backtest(backtest.load_cases(), sensitivity_n=0)
    assert json.dumps(again, sort_keys=True) == json.dumps(report, sort_keys=True)
    for case in report["cases"]:
        for s in case["summary_sets"]["fit"]:
            assert set(s) >= {"sample_size", "statistics"} and "observations" not in s


def test_fit_methods_and_refusals():
    stats = {"mean": 0.3, "sd": 0.1, "quantiles": {"p10": 0.2, "p50": 0.3, "p90": 0.45}}
    assert backtest.fit("beta", stats)["method"] == "method_of_moments"
    assert backtest.fit("poisson", {**stats, "mean": 2.0})["distribution"] == {"dist": "poisson", "lambda": 2.0}
    assert backtest.fit("geometric", {**stats, "mean": 1.0})["distribution"] == {"dist": "geometric", "p": 0.5}
    uniform = backtest.fit("uniform", stats)["distribution"]
    assert uniform["low"] < 0.3 < uniform["high"]
    with pytest.raises(ValueError, match="triangular"):
        backtest.fit("triangular", stats)
    with pytest.raises(ValueError, match="beta"):
        backtest.fit("beta", {**stats, "mean": 1.5})


def test_cli_writes_a_labelled_report_and_records(tmp_path, capsys):
    out, records = tmp_path / "backtest.json", tmp_path / "records"
    assert backtest.main(["--out", str(out), "--records-dir", str(records), "--sensitivity-n", "28"]) == 0
    text = capsys.readouterr().out
    assert "SYNTHETIC" in text and "PASS pass_lognormal_regional" in text and "FAIL fail_misspecified" in text
    assert "Calibrate first" in text
    report = json.loads(out.read_text(encoding="utf-8"))
    priority = report["calibration_priority"]
    assert priority["calibrate_first"][0] == PASS_PID  # the larger swing is calibrated first
    assert priority["output_confidence_if_passing_cases_calibrated"]["level"] == "low"
    assert [p.name for p in records.iterdir()] == ["pass_lognormal_regional.json"]
    first = out.read_bytes()
    assert backtest.main(["--out", str(out), "--sensitivity-n", "28"]) == 0
    assert out.read_bytes() == first
