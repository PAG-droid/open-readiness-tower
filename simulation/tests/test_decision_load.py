"""Human decision load in the mock Day-0 exercise (design failure mode 5; Part VIII decision-load envelope)."""

import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from simulation.day0.aar import after_action, render_markdown  # noqa: E402
from simulation.day0.compare_triage import compare, main as compare_main, render  # noqa: E402
from simulation.day0.decision_load import (  # noqa: E402
    load_decision_load_config,
    load_owners,
    with_policy,
    with_stress_burst,
)
from simulation.day0.injects import BurstItem, load_config, load_player  # noqa: E402
from simulation.day0.run_exercise import run_exercise  # noqa: E402
from simulation.register.check import RegisterError  # noqa: E402

PLAYERS = ROOT / "simulation/fixtures/day0/players"
CFG = load_config()
LOAD = load_decision_load_config()
SUPPLY, PLATFORM, QUALITY, DIRECTOR, REGULATORY = (
    "synthetic_supply_lead", "synthetic_platform_lead", "synthetic_quality_lead",
    "synthetic_exercise_director", "synthetic_regulatory_lead")


def play(cfg=CFG, player: str = "careful", seed: int = 7, load_cfg=None):
    record, truth, ledger = run_exercise(cfg, load_player(PLAYERS / f"{player}.json"), seed, load_cfg=load_cfg)
    return record, truth, ledger, after_action(ledger, record["exercise_id"], truth, cfg)


def day_load(record, role, day):
    return next((r for r in record["decision_load"]["per_role_day"] if r["role"] == role and r["day"] == day), None)


@pytest.fixture(scope="module")
def default_run():
    return play()


def test_owners_come_from_the_dashboard_role_book_with_the_director_as_fallback():
    owners = load_owners()
    assert owners["manufacturing_supply"] == SUPPLY and owners["vaccine_platform_readiness"] == PLATFORM
    assert owners["*"] == DIRECTOR


def test_default_load_is_measured_per_role_and_day_and_stays_within_the_envelope(default_run):
    record, _, ledger, aar = default_run
    load = record["decision_load"]
    assert load["label"].startswith("SYNTHETIC") and load["policy"] == "priority_cap"
    assert load["envelope"] == {"max_decisions_per_role_per_day": 4}
    assert day_load(record, PLATFORM, 0)["decisions"] == 4  # four site reservations at gate 1
    assert day_load(record, SUPPLY, 0)["decisions"] == 3  # two slots on the healthy line, one on the stale CMO
    # The priority cap surfaces the five priority-1 items: three relevant blockers and the quality and
    # regulatory false-readiness traps. The priority-2 cold-chain item and the noise are deferred.
    assert day_load(record, SUPPLY, 30)["decisions"] == 1 and day_load(record, QUALITY, 30)["decisions"] == 3
    assert day_load(record, REGULATORY, 30)["decisions"] == 1
    assert day_load(record, DIRECTOR, 30)["decisions"] == 0  # every ungrouped item is deferred by the cap
    assert load["breaches"] == [] and load["peak_decisions_per_role_day"] == 4
    assert load["totals"] == {"required": 19, "decisions": 12, "delayed": 0, "deferred": 7, "batched": 0}
    assert sum(r["queue_end_of_day"] for r in load["per_role_day"] if r["day"] == 30) == 7
    # The careful player still scores 3 on overload handling and passes 27/27.
    assert aar["score"]["dimensions"]["overload_handling"]["score"] == 3 and aar["score"]["passed"]
    owners = {r.body["proposal"]["proposal_id"]: r.body["decision_owner"] for r in ledger.rows("proposal")
              if "decision_owner" in r.body}
    assert owners["G1-R01"] == PLATFORM and owners["G1-FA"] == SUPPLY
    assert owners["G2-03"] == QUALITY and owners["G2-04"] == REGULATORY and owners["G2-05"] == QUALITY
    assert "## Decision load" in render_markdown(aar)


def test_same_seed_gives_identical_bytes(default_run):
    again = play()
    dump = lambda r: json.dumps(r[0], sort_keys=True).encode()  # noqa: E731
    assert dump(again) == dump(default_run)
    assert json.dumps(again[3], sort_keys=True) == json.dumps(default_run[3], sort_keys=True)


def test_untriaged_standard_burst_breaches_the_envelope():
    cfg = CFG.model_copy(update={"triage": CFG.triage.model_copy(update={"enabled": False})})
    record, _, _, aar = play(cfg)
    assert record["decision_load"]["policy"] == "none"
    assert record["decision_load"]["breaches"] == [{"role": SUPPLY, "day": 30, "decisions": 5, "ceiling": 4}]
    overload = aar["score"]["dimensions"]["overload_handling"]
    assert overload["score"] == 0 and SUPPLY in overload["reason"]


def test_constructed_burst_breach_is_flagged_and_a_per_role_cap_brings_it_within_the_envelope():
    stress = with_stress_burst(CFG)
    record, _, _, aar = play(stress)  # the default global priority cap
    assert record["decision_load"]["breaches"] == [{"role": SUPPLY, "day": 30, "decisions": 5, "ceiling": 4}]
    assert aar["score"]["dimensions"]["overload_handling"]["score"] == 1

    record, truth, ledger, aar = play(with_policy(stress, "per_role_daily_cap"))
    load = record["decision_load"]
    assert load["breaches"] == [] and load["peak_decisions_per_role_day"] == 4
    assert day_load(record, SUPPLY, 30)["decisions"] == 4 and day_load(record, SUPPLY, 31)["decisions"] == 2
    assert load["totals"]["deferred"] == 0 and load["totals"]["delayed"] == 2
    # The critical items still surface on the burst day; only lower-priority items roll over.
    item_of = {p["proposal_id"]: p["evidence"].get("item") for p in record["proposals"]}
    on_day = {item_of[s["proposal_id"]]: s["surfaced_day"] for s in load["items"] if s["kind"] == "burst"}
    assert truth["burst_critical"] and all(on_day[c] == 30 for c in truth["burst_critical"])
    # Within the envelope, and with a healthy fill-finish CMO online the rolled-over shift-pattern
    # decision no longer costs a day on the first lot, so overload handling scores 3.
    overload = aar["score"]["dimensions"]["overload_handling"]
    assert overload["score"] == 3 and aar["score"]["passed"]
    late = [r.body for r in ledger.rows("transition") if r.body.get("surfaced_day") == 31]
    assert len(late) == 2 and all(r["machine"] == "commit_gate" for r in late)


def test_more_critical_items_than_the_cap_are_reported_as_delayed():
    items = [BurstItem(item=f"critical-{n}", title=f"Critical blocker {n}", priority=1, truth_relevant=True,
                       group="manufacturing_supply") for n in range(1, 6)]
    cfg = with_policy(CFG.model_copy(update={"burst_items": items}), "per_role_daily_cap")
    record, _, _, aar = play(cfg)
    assert record["decision_load"]["breaches"] == []
    overload = aar["score"]["dimensions"]["overload_handling"]
    assert overload["score"] == 2 and "critical-5" in overload["reason"]  # the trade-off is reported, not hidden


def test_batching_low_priority_items_counts_one_decision_and_applies_it_to_every_member():
    record, _, ledger, aar = play(with_policy(CFG, "batch_low_priority"))
    load = record["decision_load"]
    assert load["totals"]["batched"] == 6 and load["totals"]["deferred"] == 0
    assert day_load(record, DIRECTOR, 30) == {"role": DIRECTOR, "day": 30, "arrived": 3, "items_surfaced": 3,
                                              "decisions": 1, "queue_end_of_day": 0}
    batched = [r.body for r in ledger.rows("transition") if r.body.get("batch")]
    assert len(batched) == 6 and {r["decision"] for r in batched} == {"decline"}  # careful declines low priority
    assert aar["score"]["dimensions"]["overload_handling"]["score"] == 3


def test_decision_load_parameters_are_registered():
    changed = LOAD.model_copy(update={"envelope": LOAD.envelope.model_copy(update={"max_decisions_per_role_per_day": 9})})
    with pytest.raises(RegisterError, match="decision_load.envelope"):
        run_exercise(CFG, load_player(PLAYERS / "careful.json"), 7, load_cfg=changed)


def test_policy_comparison_is_deterministic_and_labelled(tmp_path, capsys):
    stress = with_stress_burst(CFG)
    first = compare(stress, 7, players=("careful",))
    assert render(first, "stress") == render(compare(stress, 7, players=("careful",)), "stress")
    rows = {r["policy"]: r for r in first["policies"]}
    assert set(rows) == {"none", "priority_cap", "per_role_daily_cap", "batch_low_priority"}
    assert rows["priority_cap"]["breaches"] == 1 and rows["per_role_daily_cap"]["breaches"] == 0
    assert rows["per_role_daily_cap"]["critical_missed"] == [] and rows["per_role_daily_cap"]["critical_delayed"] == []
    assert rows["priority_cap"]["relevant_deferred"]  # the global cap's cost: relevant items never decided
    assert compare_main(["--seed", "7", "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "SYNTHETIC / ILLUSTRATIVE" in out and "per_role_daily_cap" in out
    saved = json.loads((tmp_path / "triage_comparison.json").read_text(encoding="utf-8"))
    assert saved["label"].startswith("SYNTHETIC") and len(saved["policies"]) == 4
