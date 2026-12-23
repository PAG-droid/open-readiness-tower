"""Opt-in alternative assumption sets (simulation/assumption_sets/overlay.py; docs/literature-priors.md)."""

import json
from pathlib import Path
import sys

import pytest
from pydantic import TypeAdapter

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from open_readiness_schemas.simulation import Dist, RandomStreams  # noqa: E402
from simulation.assumption_sets.overlay import (  # noqa: E402
    AssumptionSet,
    apply,
    apply_authorisation,
    apply_site_licensure,
    assumption_set_parameters,
    available,
    load_assumption_set,
    main as overlay_main,
)
from simulation.monte_carlo import compare_assumption_sets, run_mc  # noqa: E402
from simulation.register.check import RegisterError, collect_parameters, default_parameters, load_register  # noqa: E402
from simulation.scenarios.generator import load_axes  # noqa: E402
from simulation.twin.attestation import load_config  # noqa: E402
from simulation.twin.authorisation import load_authorisation_config  # noqa: E402
from simulation.twin.des import load_graph, load_twin_config  # noqa: E402
from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters  # noqa: E402
from simulation.twin.site_licensure import load_site_licensure_config  # noqa: E402

ARM = ROOT / "simulation/fixtures/monte_carlo/arm_4_nodes.json"
SET = "pandemic_observed"
DIST = TypeAdapter(Dist)


@pytest.fixture(scope="module")
def aset() -> AssumptionSet:
    return load_assumption_set(SET)


def _all_params(library, graph, authorisation=None, site_licensure=None):
    twin = load_twin_config()
    return collect_parameters(load_axes(), library, graph, twin, load_config(),
                              authorisation=authorisation or load_authorisation_config(),
                              site_licensure=site_licensure or load_site_licensure_config())


def test_the_set_is_available_synthetic_and_points_to_its_sources(aset):
    assert SET in available()
    assert aset.synthetic_only is True and aset.source == "docs/literature-priors.md"
    assert (ROOT / aset.source).is_file()
    assert aset.groups() == ["regulatory_pathway", "second_site_transfer", "site_transfer_speed"]


def test_default_runs_are_byte_identical_without_a_set():
    arm = run_mc.load_arm(ARM)
    plain, _ = run_mc.run_experiment([arm], 7, 28)
    explicit, _ = run_mc.run_experiment([arm], 7, 28, assumption_set=None)
    assert run_mc.report_bytes(plain) == run_mc.report_bytes(explicit)
    assert "assumption_set" not in plain["config"]
    assert plain["notice"] == ("Synthetic, illustrative and uncalibrated. Not a forecast, not real capacity, "
                               "authorizes nothing.")
    assert "assumption_set" not in json.dumps(plain)


def test_the_overlay_changes_exactly_the_patched_parameters(aset):
    library, graph = load_archetypes(), load_graph(load_twin_config().graph)
    before = _all_params(library, graph)
    new_library, new_graph = apply(aset, library, graph)
    after = _all_params(new_library, new_graph, apply_authorisation(aset, load_authorisation_config()),
                        apply_site_licensure(aset, load_site_licensure_config()))
    assert set(before) == set(after)
    changed = {pid for pid in before if before[pid].value_sha256 != after[pid].value_sha256}
    assert changed == set(aset.values())
    for target, value in aset.values().items():
        if target.startswith("archetype."):
            assert DIST.validate_python(after[target].value) == DIST.validate_python(value)
        elif target.startswith(("authorisation.", "site_licensure.")):
            assert after[target].value == value
        else:
            assert after[target].value["duration_days"] == value["duration_days"]
            assert DIST.validate_python(after[target].value["duration"]) == DIST.validate_python(value["duration"])
    # the inputs are not modified
    assert _all_params(library, graph) == before


def test_site_transfer_speed_is_a_pure_doubling_of_the_median(aset):
    defaults = load_archetypes()
    for target, value in aset.values().items():
        if target.endswith("capability.tech_transfer_speed"):
            default = defaults[target.split(".")[1]].capability.tech_transfer_speed
            assert value["dist"] == "lognormal" and value["sigma"] == default.sigma
            assert value["mu"] - default.mu == pytest.approx(0.69)


def test_reliance_pathway_shortens_review_for_a_low_maturity_site(aset):
    defaults = load_archetypes()
    patched, _ = apply(aset, defaults, load_graph(load_twin_config().graph))

    def review(library, archetype, replicate):
        streams = RandomStreams(7, replicate)
        (node,) = compose_federation(_spec(archetype), library, streams)
        return sample_parameters(node, streams).review_time_days

    for replicate in range(40):
        # same node, same random numbers: only the distribution differs
        assert review(patched, "thin_data_site", replicate) < review(defaults, "thin_data_site", replicate)
    # defaults give the lower-maturity site the longer review; the reliance pathway reverses that
    assert (defaults["thin_data_site"].capability.regulatory_maturity.review_time_days.mode
            > defaults["established_dcvm_highvolume"].capability.regulatory_maturity.review_time_days.mode)
    assert (patched["thin_data_site"].capability.regulatory_maturity.review_time_days.mode
            < patched["established_dcvm_highvolume"].capability.regulatory_maturity.review_time_days.mode)
    pathway = {p.target.split(".")[1]: p.value_ref for p in aset.patches
               if p.group == "regulatory_pathway" and p.target.startswith("archetype.")}
    for name, ref in pathway.items():  # the pathway follows the default review mode (lower maturity relies)
        mode = defaults[name].capability.regulatory_maturity.review_time_days.mode
        assert ref == ("review_reliance" if mode >= 45 else "review_independent_first"), name
    assert set(pathway) == set(defaults)


def _spec(archetype):
    from open_readiness_schemas.partners import FederationSpec
    return FederationSpec(population={archetype: 1})


def test_register_covers_every_set_parameter_uncalibrated_with_a_source():
    register = load_register().by_id()
    params = default_parameters()
    for name in available():
        aset = load_assumption_set(name)
        ids = assumption_set_parameters(aset)
        assert len(ids) == len(aset.patches)
        for pid, param in ids.items():
            assert pid.startswith(f"assumption_set.{name}.") and pid in params
            entry = register[pid]
            assert entry.kind == "assumption_set" and entry.calibration == "uncalibrated"
            assert entry.value_sha256 == param.value_sha256
            assert "docs/literature-priors.md" in entry.source and "calibrates nothing" in entry.source
        for target in aset.values():  # the default entry keeps its value hash
            assert register[target].value_sha256 == params[target].value_sha256
            assert register[target].calibration == "uncalibrated"


def test_a_run_under_the_set_is_recorded_registered_and_shares_random_numbers(aset):
    arm = run_mc.load_arm(ARM)
    base, _ = run_mc.run_experiment([arm], 7, 28)
    report, _ = run_mc.run_experiment([arm], 7, 28, assumption_set=aset, early_stop=False)
    recorded = report["config"]["assumption_set"]
    assert recorded["name"] == SET and recorded["sha256"] == aset.sha256()
    assert recorded["patched_parameters"] and all(p.startswith(f"assumption_set.{SET}.")
                                                  for p in recorded["patched_parameters"])
    assert "pandemic_observed" in report["notice"] and "calibrates nothing" in report["notice"]
    assert report["register"]["calibration"] == {"uncalibrated": report["register"]["parameters_used"]}
    n = len(base["arms"][0]["replicates"])
    b_rows, o_rows = base["arms"][0]["replicates"], report["arms"][0]["replicates"][:n]
    assert [r["scenario_id"] for r in b_rows] == [r["scenario_id"] for r in o_rows]
    later = [(o["milestones"]["days_to_first_gmp_lot"] or 1e9) >= (b["milestones"]["days_to_first_gmp_lot"] or 1e9)
             for b, o in zip(b_rows, o_rows)]
    assert all(later)  # a slower site never makes the first lot earlier


def test_a_changed_set_value_is_refused_until_registered(aset):
    patches = [p.model_copy(update={"value": {"dist": "lognormal", "mu": 0.5, "sigma": 0.3}})
               if p.target == "archetype.regional_mrna_dcvm.capability.tech_transfer_speed" else p
               for p in aset.patches]
    edited = aset.model_copy(update={"patches": patches})
    with pytest.raises(RegisterError, match="assumption_set.pandemic_observed.archetype.regional_mrna_dcvm"):
        run_mc.run_experiment([run_mc.load_arm(ARM)], 7, 28, assumption_set=edited)


@pytest.mark.parametrize("target", [
    "archetype.unknown_site.capability.tech_transfer_speed",
    "archetype.thin_data_site.capability.no_such_field",
    "graph.another_graph.ctm_manufacture.duration",
    "graph.reference_100d_sampled.no_such_activity.duration",
])
def test_patches_on_missing_targets_are_errors(aset, target):
    value = ({"duration_days": 1, "duration": {"dist": "triangular", "low": 1, "mode": 1, "high": 2}}
             if target.startswith("graph.") else {"dist": "lognormal", "mu": 0, "sigma": 0.1})
    bad = AssumptionSet.model_validate(dict(json.loads(aset.model_dump_json()),
                                            patches=[{"target": target, "group": "g", "value": value, "note": "x"}],
                                            definitions={}))
    with pytest.raises(ValueError):
        apply(bad, load_archetypes(), load_graph(load_twin_config().graph))


def test_set_files_are_validated(tmp_path, aset):
    with pytest.raises(ValueError, match="exactly one of value and value_ref"):
        AssumptionSet.model_validate(dict(json.loads(aset.model_dump_json()),
                                          patches=[{"target": "archetype.thin_data_site.capability.tech_transfer_speed",
                                                    "group": "g", "note": "x"}]))
    path = tmp_path / "other_name.json"
    path.write_text(aset.model_dump_json(), encoding="utf-8")
    with pytest.raises(ValueError, match="name must match"):
        load_assumption_set(path)
    with pytest.raises(ValueError, match="no assumption set"):
        load_assumption_set("not_a_set")


def test_cli_flag_runs_the_set_and_rejects_unknown_names(tmp_path, capsys):
    out = tmp_path / "out"
    assert run_mc.main(["--n", "28", "--base-seed", "7", "--arm", str(ARM), "--assumption-set", SET,
                        "--out", str(out)]) == 0
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["config"]["assumption_set"]["name"] == SET
    assert "assumption set pandemic_observed" in capsys.readouterr().out
    with pytest.raises(SystemExit) as exc:
        run_mc.main(["--n", "28", "--base-seed", "7", "--arm", str(ARM), "--assumption-set", "nope",
                     "--out", str(tmp_path / "x")])
    assert exc.value.code != 0
    assert overlay_main(["--show", SET]) == 0


def test_comparison_attributes_the_difference_to_the_patch_groups(aset):
    comparison = compare_assumption_sets.compare([run_mc.load_arm(ARM)], 7, 28, aset)
    again = compare_assumption_sets.compare([run_mc.load_arm(ARM)], 7, 28, aset)
    assert compare_assumption_sets.comparison_bytes(comparison) == compare_assumption_sets.comparison_bytes(again)
    (arm,) = comparison["config"]["arms"]
    drivers = comparison["drivers"][arm]
    assert set(drivers) == set(aset.groups())
    # off the first-lot path: neither moves the first lot or the doses
    for group in ("second_site_transfer", "regulatory_pathway"):
        assert drivers[group]["first_lot_mean_difference_days"] == 0.0
        assert drivers[group]["doses_by_day_100_mean_difference"] == 0.0
    assert drivers["second_site_transfer"]["dossier_plus_review_mean_difference_days"] == 0.0
    assert drivers["regulatory_pathway"]["dossier_plus_review_mean_difference_days"] < 0
    assert drivers["site_transfer_speed"]["first_lot_mean_difference_days"] > 0
    full = comparison["results"][arm][SET]["versus_default"]
    assert full["first_lot_mean_difference_days"] == drivers["site_transfer_speed"]["first_lot_mean_difference_days"]
    assert comparison["label"] == "SYNTHETIC / ILLUSTRATIVE / provenance: simulated"
    assert "calibrates nothing" in compare_assumption_sets.render_markdown(comparison)
