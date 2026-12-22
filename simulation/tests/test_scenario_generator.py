import json
import subprocess
import sys

import pytest
from pydantic import ValidationError

from open_readiness_schemas.outbreak import (
    OutbreakScenario,
    PathogenProfile,
    PlatformDecision,
    ScenarioAxes,
    ScenarioTruth,
)
from simulation.scenarios.generator import (
    DEFAULT_AXES,
    ROOT,
    generate_batch,
    generate_scenario,
    load_axes,
    synthetic_node_ids,
)

NODES = synthetic_node_ids(12)


@pytest.fixture(scope="module")
def axes():
    return load_axes()


@pytest.fixture(scope="module")
def batch(axes):
    return list(generate_batch(axes, seed=2027, replicates=1000, node_ids=NODES))


def test_same_seed_gives_byte_identical_json(axes):
    a, ta = generate_scenario(axes, 884213, 5, NODES)
    b, tb = generate_scenario(axes, 884213, 5, list(reversed(NODES)))
    assert a.model_dump_json() == b.model_dump_json()
    assert ta.model_dump_json() == tb.model_dump_json()
    c, _ = generate_scenario(axes, 884214, 5, NODES)
    assert c.model_dump_json() != a.model_dump_json()


def test_thousand_draws_cover_every_axis_value(batch):
    seen = {
        "archetype": {s.pathogen.archetype for s, _ in batch},
        "novelty": {s.pathogen.novelty for s, _ in batch},
        "mode": {s.platform.selection_mode for s, _ in batch},
        "fit": {f for _, t in batch for f in t.platform_fit.values()},
        "material": {m.material for s, _ in batch for m in s.material_shocks},
        "maturity": {v for s, _ in batch for v in s.data_maturity_overlay.values()},
        "signal": {s.timing.signal for s, _ in batch},
    }
    assert "novel_no_family" in seen["archetype"] and len(seen["archetype"]) == 7
    assert seen["novelty"] == {"known", "partial", "unknown"}
    assert seen["mode"] == {"forced", "agent_choice"}
    assert seen["fit"] == {"good", "poor", "unknown"}
    assert len(seen["material"]) == 4
    assert len(seen["maturity"]) == 5
    assert len(seen["signal"]) == 3
    assert any(s.network_state.offline_nodes for s, _ in batch)
    assert any(w.to_day is not None for s, _ in batch for w in s.network_state.offline_schedule)
    assert any(w.to_day is None for s, _ in batch for w in s.network_state.offline_schedule)


def test_novel_archetype_always_has_unknown_novelty(batch):
    novel = [s for s, _ in batch if s.pathogen.archetype == "novel_no_family"]
    assert novel and all(s.pathogen.novelty == "unknown" for s in novel)


def test_public_scenario_carries_no_truth(batch):
    for scenario, truth in batch[:50]:
        text = scenario.model_dump_json()
        assert "truth" not in text and "fit" not in text
        assert truth.scenario_id == scenario.scenario_id
    assert not {"platform_fit", "fit_truth"} & set(OutbreakScenario.model_fields)


def test_changing_one_axis_does_not_change_the_others(axes):
    raw = json.loads(DEFAULT_AXES.read_text(encoding="utf-8"))
    raw["network"]["offline_count"] = {"dist": "poisson", "lambda": 4.0}
    raw["material_shocks"]["per_material_probability"] = 0.9
    changed = ScenarioAxes.model_validate(raw)
    for replicate in range(25):
        base, base_truth = generate_scenario(axes, 11, replicate, NODES)
        alt, alt_truth = generate_scenario(changed, 11, replicate, NODES)
        assert alt.pathogen == base.pathogen
        assert alt.platform == base.platform and alt_truth.platform_fit == base_truth.platform_fit
        assert alt.data_maturity_overlay == base.data_maturity_overlay
        assert alt.timing == base.timing


def test_axis_file_order_does_not_change_results(axes):
    raw = json.loads(DEFAULT_AXES.read_text(encoding="utf-8"))
    raw["pathogen_archetypes"] = dict(reversed(list(raw["pathogen_archetypes"].items())))
    reordered = ScenarioAxes.model_validate(raw)
    for replicate in range(10):
        assert generate_scenario(reordered, 3, replicate, NODES)[0].pathogen == \
            generate_scenario(axes, 3, replicate, NODES)[0].pathogen


def test_scenarios_reference_only_supplied_nodes(batch):
    for scenario, _ in batch:
        mentioned = {w.node for w in scenario.network_state.offline_schedule}
        mentioned |= set(scenario.network_state.degraded_connectivity) | set(scenario.data_maturity_overlay)
        assert mentioned <= set(NODES)
        assert not set(scenario.network_state.offline_nodes) & set(scenario.network_state.degraded_connectivity)


def test_no_nodes_means_no_network_effects(axes):
    scenario, _ = generate_scenario(axes, 1, 0, [])
    assert scenario.network_state.offline_schedule == []
    assert scenario.data_maturity_overlay == {}


@pytest.mark.parametrize("mutate", [
    lambda r: r.update(synthetic_only=False),
    lambda r: r["pathogen_archetypes"].update(unlisted_label_like=1),
    lambda r: r.update(novelty={"known": 0, "partial": 0, "unknown": 0}),
    lambda r: r.update(sequence_available_day=3),
    lambda r: r["signal"]["lead_days"].update(enhanced_assessment_14d=14),
    lambda r: r["platform"].update(candidates=["MRNA", "MRNA"]),
    lambda r: r.update(r0_assumption=2.4),
])
def test_invalid_axes_are_rejected(mutate):
    raw = json.loads(DEFAULT_AXES.read_text(encoding="utf-8"))
    mutate(raw)
    with pytest.raises(ValidationError):
        ScenarioAxes.model_validate(raw)


def test_model_invariants():
    with pytest.raises(ValidationError):
        PathogenProfile(archetype="novel_no_family", novelty="known", sequence_available_day=2)
    with pytest.raises(ValidationError):
        PlatformDecision(selection_mode="forced", candidate_platforms=["MRNA"], forced_platform="VIRAL_VECTOR")
    with pytest.raises(ValidationError):
        PlatformDecision(selection_mode="agent_choice", candidate_platforms=["MRNA"], forced_platform="MRNA")
    with pytest.raises(ValidationError):
        ScenarioTruth(scenario_id="x", provenance="live", platform_fit={})


def test_duplicate_node_ids_are_rejected(axes):
    with pytest.raises(ValueError):
        generate_scenario(axes, 1, 0, ["VP-01", "VP-01"])


def test_cli_writes_scenarios_and_keeps_truth_separate(tmp_path):
    truth_file = tmp_path / "truth.json"
    result = subprocess.run(
        [sys.executable, str(ROOT / "simulation/scenarios/generator.py"), "--seed", "7",
         "--replicates", "2", "--nodes", "5", "--truth-out", str(truth_file)],
        cwd=tmp_path, text=True, capture_output=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    scenarios = json.loads(result.stdout)
    assert len(scenarios) == 2 and "fit" not in result.stdout
    truths = json.loads(truth_file.read_text(encoding="utf-8"))
    assert [t["scenario_id"] for t in truths] == [s["scenario_id"] for s in scenarios]
