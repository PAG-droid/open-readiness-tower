import json
from pathlib import Path
from random import Random
import re
import sys

import pytest
from pydantic import TypeAdapter

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from open_readiness_schemas.partners import PartnerArchetype  # noqa: E402
from open_readiness_schemas.simulation import Dist, FractionDist  # noqa: E402
from simulation.monte_carlo import run_mc  # noqa: E402
from simulation.monte_carlo.sensitivity import pinned_inputs, quantiles, run_sensitivity  # noqa: E402
from simulation.register.check import (  # noqa: E402
    DEFAULT_REGISTER,
    Register,
    RegisterEntry,
    RegisterError,
    check,
    default_parameters,
    load_register,
    main as check_main,
    require_registered,
    updated_register,
)
from simulation.scenarios.generator import load_axes  # noqa: E402
from simulation.twin.des import load_graph, load_twin_config  # noqa: E402
from simulation.twin.federation import load_archetypes  # noqa: E402

ARM = ROOT / "simulation/fixtures/monte_carlo/arm_4_nodes.json"


def _without(register: Register, pid: str) -> Register:
    return Register(note=register.note, entries=[e for e in register.entries if e.id != pid])


def test_committed_register_covers_the_default_fixtures():
    result = check(load_register(), default_parameters())
    assert result.ok, result.message()
    assert result.unused == []
    assert check_main([]) == 0


def test_every_entry_is_uncalibrated_and_sourced():
    register = load_register()
    assert len(register.entries) > 200
    assert {e.calibration for e in register.entries} == {"uncalibrated"}
    assert all(e.source.strip() for e in register.entries)
    ids = [e.id for e in register.entries]
    assert "axes.network.offline_count" in ids
    assert "archetype.regional_mrna_dcvm.capability.tech_transfer_speed" in ids
    assert "graph.reference_100d_sampled.ctm_manufacture.duration" in ids
    assert "attestation.reference_batch_liters" in ids


def test_runner_exits_non_zero_naming_a_deleted_entry(tmp_path, capsys):
    pid = "archetype.regional_mrna_dcvm.capability.tech_transfer_speed"
    path = tmp_path / "register.json"
    path.write_text(_without(load_register(), pid).model_dump_json(), encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        run_mc.main(["--n", "28", "--base-seed", "1", "--arm", str(ARM), "--register", str(path),
                     "--out", str(tmp_path / "out")])
    assert exc.value.code != 0
    assert pid in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_a_changed_value_is_stale_until_reregistered():
    params = default_parameters()
    pid = "axes.network.offline_count"
    changed = dict(params)
    changed[pid] = params[pid].model_copy(update={"value": {"dist": "poisson", "lambda": 2.5}})
    with pytest.raises(RegisterError, match="changed since registered: axes.network.offline_count"):
        require_registered(load_register(), changed)


def test_rewrite_resets_calibration_of_a_changed_value():
    params = default_parameters()
    pid = "axes.network.offline_count"
    base = load_register()
    entries = [e.model_copy(update={"calibration": "expert_reviewed", "calibration_reference": "review 1"})
               if e.id == pid else e for e in base.entries]
    calibrated = Register(note=base.note, entries=entries)
    same = updated_register(calibrated, params, "n")
    assert same.by_id()[pid].calibration == "expert_reviewed"
    changed = dict(params)
    changed[pid] = params[pid].model_copy(update={"value": {"dist": "poisson", "lambda": 2.5}})
    fresh = updated_register(calibrated, changed, "n").by_id()[pid]
    assert fresh.calibration == "uncalibrated" and fresh.calibration_reference is None
    # calibrated_against_pilot (which needs a calibration record) is covered in test_calibration.py


def test_calibrated_entries_need_a_reference():
    with pytest.raises(ValueError, match="calibration_reference"):
        RegisterEntry(id="axes.x", kind="scenario_axis", source="s", calibration="expert_reviewed",
                      value_sha256="0" * 64)


def test_pinned_values_are_refused_in_a_registered_run():
    axes = load_axes()
    pinned_axes, _, _ = pinned_inputs("axes.network.offline_count", 2.0, axes, load_archetypes(),
                                      load_graph(load_twin_config().graph))
    with pytest.raises(RegisterError, match="pinned value"):
        run_mc.run_experiment([run_mc.load_arm(ARM)], 1, 28, axes=pinned_axes)
    with pytest.raises(RegisterError, match="pinned"):
        params = default_parameters()
        pid = "axes.network.offline_count"
        params[pid] = params[pid].model_copy(update={"value": {"dist": "pinned", "value": 1, "of": params[pid].value}})
        updated_register(load_register(), params, "n")


def test_pinned_distribution_consumes_the_same_draws():
    dist = TypeAdapter(Dist)
    for spec in ({"dist": "beta", "a": 2, "b": 5}, {"dist": "lognormal", "mu": 0, "sigma": 0.4},
                 {"dist": "poisson", "lambda": 3}, {"dist": "triangular", "low": 1, "mode": 2, "high": 5}):
        original, pinned = dist.validate_python(spec), dist.validate_python({"dist": "pinned", "value": 7, "of": spec})
        a, b = Random(5), Random(5)
        original.sample(a)
        assert pinned.sample(b) == 7
        assert a.random() == b.random()


def test_pinned_fractions_stay_in_the_unit_interval():
    fraction = TypeAdapter(FractionDist)
    assert fraction.validate_python({"dist": "pinned", "value": 0.4, "of": {"dist": "beta", "a": 2, "b": 2}}).value == 0.4
    with pytest.raises(ValueError):
        fraction.validate_python({"dist": "pinned", "value": 1.4, "of": {"dist": "beta", "a": 2, "b": 2}})
    with pytest.raises(ValueError):
        fraction.validate_python({"dist": "pinned", "value": 0.4, "of": {"dist": "uniform", "low": 0, "high": 1}})
    with pytest.raises(ValueError):
        fraction.validate_python({"dist": "uniform", "low": 0, "high": 1})


def test_quantiles_do_not_depend_on_the_base_seed():
    low, high = quantiles({"dist": "triangular", "low": 0, "mode": 5, "high": 10}, "x")
    assert (low, high) == quantiles({"dist": "triangular", "low": 0, "mode": 5, "high": 10}, "x")
    assert 0 < low < 5 < high < 10


def test_runner_report_carries_register_and_confidence():
    report, _ = run_mc.run_experiment([run_mc.load_arm(ARM)], 1, 28)
    assert report["register"]["sha256"] == load_register().sha256()
    assert report["register"]["calibration"] == {"uncalibrated": report["register"]["parameters_used"]}
    for section in report["arms"][0]["metrics"].values():
        assert section["confidence"]["level"] == "low"
    assert "confidence: low" in run_mc.render_html(report)


@pytest.fixture(scope="module")
def tornado():
    return run_sensitivity(run_mc.load_arm(ARM), base_seed=7, n=28, only=[
        "archetype.regional_mrna_dcvm.capability.tech_transfer_speed",
        "archetype.regional_mrna_dcvm.capability.deviation_rate",
        "graph.reference_100d_sampled.regulatory_dossier_assembly.duration",
    ])


def test_tornado_ranks_parameters_and_flags_confidence(tornado):
    rows = tornado["tornado"]
    assert [r["parameter"] for r in rows][0] == "archetype.regional_mrna_dcvm.capability.tech_transfer_speed"
    swings = [r["p50_swing_days"] for r in rows]
    assert swings == sorted(swings, reverse=True)
    assert rows[0]["confidence_flag"] == "drives_low_confidence" and rows[0]["calibration"] == "uncalibrated"
    assert all(r["confidence_flag"] for r in rows)
    assert tornado["output_confidence"]["level"] == "low"
    assert tornado["label"] == "SYNTHETIC / ILLUSTRATIVE / provenance: simulated"


def test_unread_parameters_show_exactly_zero_swing(tornado):
    by_id = {r["parameter"]: r for r in tornado["tornado"]}
    for pid in ("archetype.regional_mrna_dcvm.capability.deviation_rate",
                "graph.reference_100d_sampled.regulatory_dossier_assembly.duration"):  # not on the first-lot path
        assert by_id[pid]["p50_swing_days"] == 0.0
        assert by_id[pid]["confidence_flag"] == "no_measurable_effect"


def test_sensitivity_on_another_milestone():
    result = run_sensitivity(run_mc.load_arm(ARM), base_seed=7, n=28, milestone="days_to_eua_dossier",
                             only=["graph.reference_100d_sampled.regulatory_dossier_assembly.duration"])
    assert result["milestone"] == "days_to_eua_dossier"
    with pytest.raises(ValueError):
        run_sensitivity(run_mc.load_arm(ARM), base_seed=7, n=28, only=["axes.novelty"])


def test_archetype_fixtures_still_validate_with_fraction_types():
    for path in (ROOT / "simulation/fixtures/archetypes").glob("*.json"):
        PartnerArchetype.model_validate_json(path.read_text(encoding="utf-8"))
    assert json.loads(DEFAULT_REGISTER.read_text(encoding="utf-8"))["synthetic_only"] is True


def test_every_register_source_citation_points_to_an_existing_file():
    pattern = re.compile(r"\b(?:docs|simulation|services)/[A-Za-z0-9_./-]+")
    missing = [
        (entry.id, match.rstrip(".,;:)]"))
        for entry in load_register().entries
        for match in pattern.findall(entry.source)
        if not (ROOT / match.rstrip(".,;:)]")).exists()
    ]
    assert not missing, f"Register source citations point to missing files: {missing}"
