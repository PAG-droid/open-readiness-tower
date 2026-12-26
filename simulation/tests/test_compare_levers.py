"""One comparison of all opt-in levers (simulation/monte_carlo/compare_levers.py; docs/what-moves-the-answer.md).

Runs on a small replicate set (n 14); the full seed-7 comparison is not run in CI.
"""

import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from simulation.monte_carlo import compare_levers as cl  # noqa: E402
from simulation.monte_carlo.run_mc import load_arm, run_experiment  # noqa: E402

SEED, N = 7, 14
IGNORED = {"name", "note"}
# The only ArmConfig fields and assumption-set groups each lever may change against its reference row.
INTENDED = {
    "tech_transfer_slower": (set(), {"site_transfer_speed"}),
    "fill_finish_reserved_0": ({"fill_finish_reserved_share"}, set()),
    "fill_finish_reserved_50": ({"fill_finish_reserved_share"}, set()),
    "fill_finish_reserved_50_day0": ({"fill_finish_reserved_share", "fill_finish_lead_time_clock"}, set()),
    "authorisation_step": ({"authorisation_step"}, set()),
    "regulatory_pathway": (set(), {"regulatory_pathway"}),
    "site_licensure_step": ({"site_licensure_step"}, set()),
    "programmes_3": ({"programmes"}, set()),
    "allocation_first_ready": ({"allocation_policy"}, set()),
    "allocation_mission_priority": ({"allocation_policy"}, set()),
    "negotiation_gated": ({"negotiation_gates_sites"}, set()),
    "network_4_nodes": ({"tranches"}, set()),
}


@pytest.fixture(scope="module")
def arms():
    return [load_arm(p) for p in cl.DEFAULT_ARMS]


@pytest.fixture(scope="module")
def default_run(arms):
    return run_experiment(arms, SEED, N)[0]


@pytest.fixture(scope="module")
def comparison(arms):
    return cl.compare(arms, SEED, N)


def _setting(lever_key, arms_by_name):
    if lever_key == cl.BASELINE:
        return arms_by_name[cl.BASELINE_ARM], set()
    lever = cl.levers_by_key()[lever_key]
    return cl.lever_arm(lever, arms_by_name), set(lever.groups)


def _diff(a, b):
    da, db = a.model_dump(), b.model_dump()
    return {k for k in da if k not in IGNORED and da[k] != db[k]}


def test_every_lever_row_differs_from_its_reference_only_in_its_intended_setting(arms):
    by_name = {a.name: a for a in arms}
    assert set(INTENDED) == {lv.key for lv in cl.LEVERS}
    for lever in cl.LEVERS:
        arm, groups = _setting(lever.key, by_name)
        ref_arm, ref_groups = _setting(lever.reference, by_name)
        fields, intended_groups = INTENDED[lever.key]
        assert _diff(arm, ref_arm) == fields, lever.key
        assert groups ^ ref_groups == intended_groups, lever.key


def test_the_interaction_combines_exactly_its_two_levers(arms):
    by_name = {a.name: a for a in arms}
    table = cl.levers_by_key()
    for key, a, b in cl.INTERACTIONS:
        both = cl.combined(table[a], table[b])
        assert both.key == key
        assert _diff(cl.lever_arm(both, by_name), by_name[cl.BASELINE_ARM]) == INTENDED[a][0] | INTENDED[b][0]
        assert set(both.groups) == INTENDED[a][1] | INTENDED[b][1]


def test_selection_adds_the_reference_rows_and_rejects_unknown_levers():
    assert [lv.key for lv in cl.select(["allocation_first_ready"])] == ["programmes_3", "allocation_first_ready"]
    assert [lv.key for lv in cl.select(["regulatory_pathway"])] == ["authorisation_step", "regulatory_pathway"]
    with pytest.raises(ValueError, match="unknown levers"):
        cl.select(["no_such_lever"])


def test_baseline_row_equals_the_default_run(default_run, comparison):
    default = default_run
    arm = next(a for a in default["arms"] if a["name"] == cl.BASELINE_ARM)
    m, row = arm["metrics"], comparison["rows"][cl.BASELINE]
    assert comparison["config"]["replicates"] == default["config"]["replicates_run"]
    assert row["first_lot_p50"] == m["days_to_first_gmp_lot"]["p50"]
    assert row["first_lot_p90"] == m["days_to_first_gmp_lot"]["p90"]
    assert row["share_within_window"] == m["days_to_first_gmp_lot"]["fraction_within_window"]
    assert row["doses_by_day_100_mean"] == m["doses_by_day_100"]["mean"]


def test_other_default_arms_are_reported_as_in_the_default_run(default_run, comparison):
    by_name = {a["name"]: a["metrics"] for a in default_run["arms"]}
    for key in ("negotiation_gated", "network_4_nodes"):
        row = comparison["rows"][key]
        assert row["first_lot_p50"] == by_name[row["arm"]]["days_to_first_gmp_lot"]["p50"]


def test_rows_are_ranked_and_the_reference_rows_behave(comparison):
    rows, ranking = comparison["rows"], comparison["ranking"]
    assert set(ranking) == {lv.key for lv in cl.LEVERS if lv.ranked}
    changes = [abs(rows[k]["versus_reference"]["share_within_window_change_pp"]) for k in ranking]
    assert changes == sorted(changes, reverse=True)
    # The authorisation step adds a milestone after the dossier; it does not move the first lot.
    auth = rows["authorisation_step"]["versus_reference"]
    assert auth["first_lot_mean_difference_days"] == 0 and auth["share_within_window_change_pp"] == 0
    assert "authorisation" in rows["regulatory_pathway"] and "authorisation" not in rows[cl.BASELINE]
    assert "authorisation_mean_difference_days" in rows["regulatory_pathway"]["versus_reference"]
    # The site-licensure step gates supply only: the first GMP lot is unchanged, the supply lot is not earlier.
    lic = rows["site_licensure_step"]["versus_reference"]
    assert lic["first_lot_mean_difference_days"] == 0 and lic["share_within_window_change_pp"] == 0
    supply = lic["first_supply_lot_versus_reference_first_lot"]
    assert supply["mean_difference_days"] >= 0 and supply["share_within_window_change_pp"] <= 0
    assert "site_licensure" in rows["site_licensure_step"] and "site_licensure" not in rows[cl.BASELINE]
    # Allocation rules are compared at three programmes, and also against the baseline.
    for key in ("allocation_first_ready", "allocation_mission_priority"):
        assert rows[key]["reference"] == "programmes_3" and "versus_baseline" in rows[key]
        assert rows[key]["programmes"]["count"] == 3
    # Reserving no fill-finish capacity can only delay the first lot.
    assert rows["fill_finish_reserved_0"]["versus_reference"]["first_lot_mean_difference_days"] >= 0
    inter = comparison["interactions"]["tech_transfer_slower+fill_finish_reserved_50"]
    assert {"share_within_window_interaction_pp", "versus_baseline"} <= set(inter)


def test_the_comparison_is_deterministic_and_labelled(arms):
    a = cl.compare(arms, SEED, N, levers=["fill_finish_reserved_50"], interactions=False)
    b = cl.compare(arms, SEED, N, levers=["fill_finish_reserved_50"], interactions=False)
    assert cl.comparison_bytes(a) == cl.comparison_bytes(b)
    text = cl.comparison_bytes(a).decode("utf-8")
    assert "seconds" not in text  # no wall-clock timings in the artefact
    assert a["provenance"] == "simulated" and a["rests_on_synthetic_nodes"] is True
    assert a["confidence"]["level"] == "low"


def test_markdown_lists_every_row(comparison):
    md = cl.render_markdown(comparison)
    for key in comparison["ranking"]:
        assert comparison["rows"][key]["setting"] in md
    assert "Two-way interaction" in md and "days to authorisation" in md and "First supply lot" in md
    assert "uncalibrated" in md


def test_cli_writes_the_artefacts(tmp_path):
    out = tmp_path / "levers"
    assert cl.main(["--n", str(N), "--lever", "network_4_nodes", "--no-interaction", "--out", str(out)]) == 0
    data = json.loads((out / "comparison.json").read_text(encoding="utf-8"))
    assert data["ranking"] == ["network_4_nodes"]
    assert (out / "comparison.md").read_text(encoding="utf-8").startswith("# What moves the 100-day answer")


def test_the_public_doc_reports_the_default_baseline_and_is_linked():
    doc = (ROOT / "docs/what-moves-the-answer.md").read_text(encoding="utf-8")
    assert "78.14" in doc and "compare_levers.py" in doc
    for label in ("synthetic", "illustrative", "uncalibrated"):
        assert label in doc.lower()
    for linking in ("README.md", "docs/README.md", "docs/literature-priors.md"):
        assert "what-moves-the-answer.md" in (ROOT / linking).read_text(encoding="utf-8"), linking


def test_seed_sweep_has_one_row_per_lever_and_seed_and_leaves_the_default_output_unchanged(arms, tmp_path):
    levers = ["network_4_nodes", "negotiation_gated"]
    flags = ["--n", str(N), "--lever", levers[0], "--lever", levers[1], "--no-interaction"]
    default_out, sweep_out = tmp_path / "default", tmp_path / "sweep"
    assert cl.main(flags + ["--out", str(default_out)]) == 0
    assert (default_out / "comparison.json").read_bytes() == cl.comparison_bytes(
        cl.compare(arms, SEED, N, levers=levers, interactions=False))
    assert not (default_out / "seeds.json").exists() and not (default_out / "seeds.md").exists()
    assert cl.main(flags + ["--seeds", "7", "11", "--out", str(sweep_out)]) == 0
    assert not (sweep_out / "comparison.json").exists()
    sweep = json.loads((sweep_out / "seeds.json").read_text(encoding="utf-8"))
    assert sweep["config"]["base_seeds"] == [7, 11] and sweep["provenance"] == "simulated"
    assert [b["seed"] for b in sweep["baseline"]] == [7, 11]
    rows = sweep["rows"]
    assert len(rows) == 2 * len(levers) and {(r["lever"], r["seed"]) for r in rows} == {
        (k, s) for k in levers for s in (7, 11)}
    for seed in (7, 11):
        single = cl.compare(arms, seed, N, levers=levers, interactions=False)
        b = single["rows"][cl.BASELINE]
        assert next(x for x in sweep["baseline"] if x["seed"] == seed)["first_lot_p50"] == b["first_lot_p50"]
        for r in (r for r in rows if r["seed"] == seed):
            v = single["rows"][r["lever"]]["versus_reference"]
            assert r["share_within_window_change_pp"] == v["share_within_window_change_pp"]
            assert r["share_within_window_change_std_error_pp"] == v["share_within_window_change_std_error_pp"]
        assert [k for g in sweep["rank_by_seed"][str(seed)] for k in g] == single["ranking"]
    table = (sweep_out / "seeds.md").read_text(encoding="utf-8")
    assert "Seed 7" in table and "Seed 11" in table and "seed 11:" in table and "uncalibrated" in table
    with pytest.raises(ValueError):
        cl.compare_seeds(arms, [], N)


def test_seed_sweep_ties_share_a_competition_rank_and_reports_the_interaction(monkeypatch):
    def fake(seed, changes):
        rows = {cl.BASELINE: {"first_lot_p50": 78.0, "share_within_window": 0.86, "ranked": False}}
        for key, pp in changes.items():
            rows[key] = {"ranked": key != "authorisation_step", "reference": cl.BASELINE, "share_within_window": 0.5,
                         "versus_reference": {"share_within_window_change_pp": pp,
                                              "share_within_window_change_std_error_pp": 1.0}}
        return {"label": "SIMULATED", "confidence": {"level": "low"}, "rows": rows,
                "config": {"replicates": 14, "sampling": "stratified", "default_arms": [], "primary_milestone": "m",
                           "window_days": 100, "horizon_day": 365, "register_sha256": None, "assumption_set": "a",
                           "assumption_set_sha256": "x", "difference_definition": "d"},
                "interactions": {"a+b": {"levers": ["a", "b"], "share_within_window_interaction_pp": float(seed),
                                         "share_within_window_interaction_std_error_pp": 0.5}}}

    by_seed = {1: fake(1, {"a": -5.0, "b": 5.0, "c": -1.0, "authorisation_step": 0.0}),
               2: fake(2, {"a": -5.0, "b": -4.0, "c": -1.0, "authorisation_step": 0.0})}
    monkeypatch.setattr(cl, "compare", lambda arms, seed, *a, **kw: by_seed[seed])
    sweep = cl.compare_seeds([], [1, 2])
    ranks = {(r["lever"], r["seed"]): r["rank"] for r in sweep["rows"]}
    assert (ranks[("a", 1)], ranks[("b", 1)], ranks[("c", 1)]) == (1, 1, 3)
    assert (ranks[("a", 2)], ranks[("b", 2)], ranks[("c", 2)]) == (1, 2, 3)
    assert ranks[("authorisation_step", 1)] is None
    assert sweep["rank_by_seed"] == {"1": [["a", "b"], ["c"]], "2": [["a"], ["b"], ["c"]]}
    assert sweep["rank_same_on_every_seed"] is False
    assert sweep["interactions"]["a+b"]["by_seed"]["2"]["share_within_window_interaction_pp"] == 2.0
    md = cl.render_seeds_markdown(sweep)
    assert "seed 1: a = b > c" in md and "differs between seeds" in md and "Two-way interaction per seed" in md
