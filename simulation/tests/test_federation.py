import json
import re
import subprocess
import sys
from typing import get_args

import pytest
from pydantic import ValidationError

from open_readiness_schemas.partners import (
    ArchetypeName,
    FederationSpec,
    PartnerArchetype,
    VirtualPartner,
)
from open_readiness_schemas.simulation import RandomStreams
from simulation.twin.federation import (
    ARCHETYPES_DIR,
    ROOT,
    compose_federation,
    load_archetypes,
    sample_parameters,
)


@pytest.fixture(scope="module")
def library():
    return load_archetypes()


def _raw(name="regional_mrna_dcvm"):
    return json.loads((ARCHETYPES_DIR / f"{name}.json").read_text(encoding="utf-8"))


def test_library_has_exactly_the_nine_archetypes(library):
    assert len(library) == 9
    assert set(library) == set(get_args(ArchetypeName))
    assert "regional_protein_site" in library


@pytest.mark.parametrize("name", get_args(ArchetypeName))
def test_each_archetype_instantiates_and_samples_under_100_seeds(library, name):
    spec = FederationSpec(population={name: 1})
    for seed in range(100):
        streams = RandomStreams(seed)
        (node,) = compose_federation(spec, library, streams)
        draw = sample_parameters(node, streams)
        assert node.provenance == "synthetic" and draw.provenance == "simulated"
        assert 0 <= draw.completeness_fraction <= 1
        assert all(0 <= v <= 1 for v in draw.platform_fit.values())
        assert draw.attestation_latency_days >= 0 and draw.changeover_days > 0
        assert set(draw.platform_fit) == set(node.capacity.platforms_installed)


def test_composing_a_population_yields_tagged_synthetic_nodes(library):
    nodes = compose_federation(
        FederationSpec(population={"regional_mrna_dcvm": 20, "cmo_fillfinish": 5}), library, RandomStreams(1)
    )
    assert len(nodes) == 25
    assert all(n.provenance == "synthetic" and n.calibration.source == "uncalibrated" for n in nodes)
    assert len({n.id for n in nodes}) == 25
    assert sum(n.archetype == "cmo_fillfinish" for n in nodes) == 5
    assert all(n.label.startswith("Illustrative ") for n in nodes)
    assert {n.region for n in nodes} <= {"illustrative_region_A", "illustrative_region_B", "illustrative_region_C"}


def test_composing_federation_with_regional_protein_site(library):
    nodes = compose_federation(
        FederationSpec(population={"regional_protein_site": 2, "regional_mrna_dcvm": 1}),
        library,
        RandomStreams(7),
    )
    assert len(nodes) == 3
    protein_nodes = [n for n in nodes if n.archetype == "regional_protein_site"]
    assert len(protein_nodes) == 2
    for node in protein_nodes:
        assert node.provenance == "synthetic"
        assert node.calibration.source == "uncalibrated"
        assert [p.value for p in node.capacity.platforms_installed] == ["RECOMBINANT_PROTEIN"]
        assert node.data_maturity.state == "separate_systems"
        assert node.data_maturity.machine_readable == "partial"
        draw = sample_parameters(node, RandomStreams(7))
        assert draw.provenance == "simulated"
        assert set(draw.platform_fit) == set(node.capacity.platforms_installed)


def test_composition_is_reproducible_and_draws_depend_only_on_node_id(library):
    spec = FederationSpec(population={"thin_data_site": 3, "reluctant_sharer": 2})
    a = compose_federation(spec, library, RandomStreams(9))
    b = compose_federation(spec, library, RandomStreams(9))
    assert [n.model_dump_json() for n in a] == [n.model_dump_json() for n in b]

    streams = RandomStreams(9)
    first = sample_parameters(a[0], streams)
    for node in a[1:]:
        sample_parameters(node, streams)
    assert sample_parameters(a[0], RandomStreams(9)) == first


@pytest.mark.parametrize("value", [2000, {"value": 2000, "unit": "liters"}, {"value": 0, "unit": "illustrative_batch"}])
def test_point_estimate_or_real_unit_capacity_is_rejected(value):
    raw = _raw()
    raw["capacity"]["drug_substance_capacity_per_run"] = value
    with pytest.raises(ValidationError):
        PartnerArchetype.model_validate(raw)


@pytest.mark.parametrize("path,value", [
    (("capacity", "changeover_days"), 7),
    (("capability", "platform_fit", "MRNA"), {"dist": "uniform", "low": 0, "high": 1}),
    (("data_maturity", "completeness_fraction"), 0.8),
    (("behaviour", "trust_in_host"), {"dist": "triangular", "low": 0, "mode": 0.5, "high": 1}),
    (("calibration", "source"), "calibrated_against_pilot"),
    (("behaviour", "sharing_ladder_rung"), 5),
])
def test_numeric_fields_require_distributions_and_public_data_stays_uncalibrated(path, value):
    raw = _raw()
    target = raw
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(ValidationError):
        PartnerArchetype.model_validate(raw)


def test_capability_must_match_installed_platforms():
    raw = _raw()
    raw["capability"]["platform_fit"]["VIRAL_VECTOR"] = {"dist": "beta", "a": 2, "b": 2}
    with pytest.raises(ValidationError):
        PartnerArchetype.model_validate(raw)


def test_free_text_has_nowhere_to_go():
    raw = _raw()
    for field, value in [("label", "Any real site name"), ("name", "x"), ("country", "x")]:
        bad = dict(raw, **{field: value})
        with pytest.raises(ValidationError):
            PartnerArchetype.model_validate(bad)
    node = dict(raw, id="VP-01", region="illustrative_region_A")
    VirtualPartner.model_validate(node)
    for field, value in [("region", "a real country"), ("id", "SITE-X"), ("provenance", "live")]:
        with pytest.raises(ValidationError):
            VirtualPartner.model_validate(dict(node, **{field: value}))


def _strings(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)
    elif isinstance(value, str):
        yield value


def test_archetype_files_contain_only_schema_vocabulary():
    """Every string in an archetype file is a schema key or an enumerated value.

    This allowlist is what keeps real organisation names out, without a denylist.
    """
    vocabulary = set(re.findall(r'"([^"]+)"', json.dumps(PartnerArchetype.model_json_schema())))
    for path in ARCHETYPES_DIR.glob("*.json"):
        for s in _strings(json.loads(path.read_text(encoding="utf-8"))):
            assert s in vocabulary, f"{path.name}: unexpected string {s!r}"


def test_federation_spec_bounds(library):
    with pytest.raises(ValidationError):
        FederationSpec(population={"regional_mrna_dcvm": 0})
    with pytest.raises(ValidationError):
        FederationSpec(population={"regional_mrna_dcvm": 1001})
    with pytest.raises(ValidationError):
        FederationSpec(population={"real_site": 1})


def test_archetype_file_name_must_match_field(tmp_path):
    (tmp_path / "cmo_fillfinish.json").write_text(json.dumps(_raw("thin_data_site")), encoding="utf-8")
    with pytest.raises(ValueError):
        load_archetypes(tmp_path)


def test_cli_prints_a_labelled_synthetic_federation():
    result = subprocess.run(
        [sys.executable, str(ROOT / "simulation/twin/federation.py"), "--seed", "3", "--draws",
         "--population", "regional_mrna_dcvm=2", "cmo_fillfinish=1"],
        text=True, capture_output=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["provenance"] == "synthetic" and len(out["nodes"]) == 3 and len(out["draws"]) == 3
    assert all(n["label"].startswith("Illustrative ") for n in out["nodes"])
