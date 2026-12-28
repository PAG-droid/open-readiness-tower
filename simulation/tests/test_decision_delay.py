"""What a late or deferred decision costs the simulated response in the mock Day-0 exercise."""

from pathlib import Path
import sys

from pydantic import ValidationError
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from simulation.day0.aar import after_action, render_markdown  # noqa: E402
from simulation.day0.decision_load import load_decision_load_config, with_policy, with_stress_burst  # noqa: E402
from simulation.day0.injects import BurstItem, load_config, load_player  # noqa: E402
from simulation.day0.run_exercise import run_exercise  # noqa: E402
from simulation.register.check import RegisterError  # noqa: E402

PLAYERS = ROOT / "simulation/fixtures/day0/players"
CFG = load_config()
LOAD = load_decision_load_config()
SUPPLY = "synthetic_supply_lead"


def play(cfg=CFG, player="careful", load_cfg=None):
    record, truth, ledger = run_exercise(cfg, load_player(PLAYERS / f"{player}.json"), 7, load_cfg=load_cfg)
    return record, after_action(ledger, record["exercise_id"], truth, cfg)


def five_on_one_desk(last_unblocks):
    """Five critical items for one role under a cap of four a day: the fifth rolls over by exactly one day."""
    items = [BurstItem(item=f"critical-{n}", title=f"Critical blocker {n}", priority=1, truth_relevant=True,
                       group="manufacturing_supply", unblocks=last_unblocks if n == 5 else None)
             for n in range(1, 6)]
    return with_policy(CFG.model_copy(update={"burst_items": items}), "per_role_daily_cap")


def test_default_exercise_loses_no_days_and_keeps_its_outcome():
    record, aar = play()
    delay = record["decision_delay"]
    assert delay["label"].startswith("SYNTHETIC") and delay["deferred_wait_days"] == 14
    assert delay["days_lost_first_gmp_lot"] == 0.0 and delay["caused_by"] == []
    assert delay["delayed"] == delay["undelayed"]
    assert round(record["outcome"]["days_to_first_gmp_lot"], 3) == delay["undelayed"]["days_to_first_gmp_lot"] == 79.361
    assert record["outcome"]["illustrative_doses_by_day_100"] == 3000.0
    # The priority-1 items that unblock work surface on arrival. The priority cap defers the priority-2
    # cold-chain item behind them and the two urgent-looking traps; its 14-day escalation hold on the
    # second site's tech transfer costs the first GMP lot no days.
    assert {r["item"] for r in delay["items"]} == {"qc-assay-reagent-lot", "fill-finish-media-fill",
                                                   "cold-chain-qualification", "batch-record-template"}
    cold = next(r for r in delay["items"] if r["item"] == "cold-chain-qualification")
    assert cold["deferred"] and cold["delay_days"] == 14 and cold["effect"] == "held"
    assert cold["days_lost_alone"] == 0.0 and set(delay["holds"]) == {"tech_transfer_second_site"}
    assert all(r["effect"] == "no_delay" for r in delay["items"] if r is not cold)
    assert set(delay["days_lost_by_role"].values()) == {0.0}
    assert aar["score"]["passed"] and aar["score"]["total"] == 27
    assert "## Decision delay" in render_markdown(aar)


def test_a_delayed_critical_path_decision_moves_the_first_lot_by_the_delay():
    record, aar = play(five_on_one_desk("gmp_lot_released"))
    delay = record["decision_delay"]
    (row,) = delay["items"]
    assert row["item"] == "critical-5" and row["delay_days"] == 1 and row["effect"] == "held"
    assert delay["days_lost_first_gmp_lot"] == 1.0 and row["days_lost_alone"] == 1.0
    assert delay["delayed"]["days_to_first_gmp_lot"] == round(delay["undelayed"]["days_to_first_gmp_lot"] + 1, 3)
    assert delay["days_lost_by_role"][SUPPLY] == 1.0 and delay["caused_by"] == ["critical-5"]
    assert delay["holds"] == {"gmp_lot_released": round(row["undelayed_start_day"] + 1, 3)}
    assert round(record["outcome"]["days_to_first_gmp_lot"], 3) == delay["delayed"]["days_to_first_gmp_lot"]
    # Answer correctness judges the Day-0 answer against the undelayed run; the lost day is overload handling's.
    assert aar["score"]["dimensions"]["answer_correctness"]["score"] == 3
    assert aar["score"]["dimensions"]["overload_handling"]["score"] == 2


def test_an_off_path_delay_moves_nothing():
    record, _ = play(five_on_one_desk("tech_transfer_second_site"))
    delay = record["decision_delay"]
    (row,) = delay["items"]
    assert row["delay_days"] == 1 and row["effect"] == "held" and row["days_lost_alone"] == 0.0
    assert delay["days_lost_first_gmp_lot"] == 0.0 and delay["caused_by"] == []
    assert delay["delayed"]["days_to_first_gmp_lot"] == delay["undelayed"]["days_to_first_gmp_lot"]


def test_work_already_under_way_when_the_item_arrives_cannot_be_held():
    record, _ = play(five_on_one_desk("process_setup"))  # starts before the day-30 burst
    (row,) = record["decision_delay"]["items"]
    assert row["effect"] == "already_started" and record["decision_delay"]["days_lost_first_gmp_lot"] == 0.0


def test_a_deferred_item_waits_the_registered_escalation_time():
    record, aar = play(with_stress_burst(CFG))  # the global cap never surfaces the batch-record revision
    delay = record["decision_delay"]
    row = next(r for r in delay["items"] if r["item"] == "batch-record-revision")
    assert row["deferred"] and row["delay_days"] == LOAD.decision_delay.deferred_wait_days == 14
    assert delay["days_lost_first_gmp_lot"] == 14.0 and delay["caused_by"] == ["batch-record-revision"]
    assert delay["undelayed"]["illustrative_doses_by_day_100"] == 3000.0
    assert delay["delayed"]["illustrative_doses_by_day_100"] == 1500.0  # fewer doses by day 100
    assert delay["days_lost_by_role"]["synthetic_quality_lead"] == 14.0 and delay["days_lost_by_role"][SUPPLY] == 0.0
    assert "14 day(s)" in render_markdown(aar)


def test_the_escalation_wait_is_registered():
    changed = LOAD.model_copy(update={"decision_delay": LOAD.decision_delay.model_copy(update={"deferred_wait_days": 3})})
    with pytest.raises(RegisterError, match="decision_load.decision_delay"):
        run_exercise(CFG, load_player(PLAYERS / "careful.json"), 7, load_cfg=changed)


def test_an_item_that_unblocks_work_must_be_relevant_and_name_a_graph_activity():
    with pytest.raises(ValidationError, match="not relevant"):
        BurstItem(item="noise", title="Noise", priority=3, truth_relevant=False, unblocks="gmp_lot_released")
    with pytest.raises(ValueError, match="not in graph"):
        play(five_on_one_desk("no_such_step"))


def test_same_seed_gives_identical_delay_records():
    cfg = with_policy(with_stress_burst(CFG), "per_role_daily_cap")
    first, _ = play(cfg)
    again, _ = play(cfg)
    assert first["decision_delay"] == again["decision_delay"]
    # The rolled-over shift-pattern decision costs no days now that a healthy fill-finish CMO is online.
    assert first["decision_delay"]["days_lost_first_gmp_lot"] == 0.0
    assert first["decision_delay"]["caused_by"] == []


def test_without_the_batch_record_priority_bump_the_traps_displace_it_past_the_global_cap():
    # batch-record-template was priority 2 (behind cold-chain-qualification) before the per-desk traps.
    # With the two new priority-1 trap items in the burst, the global cap (top 5) surfaces the traps and
    # the cold-chain item and defers this real GMP blocker to the 14-day escalation wait, costing 14 days.
    # That displacement is why the fixture bumps it to priority 1: urgent-looking false items must not
    # push a real blocker out of the surfaced set.
    items = [b for b in CFG.burst_items if b.item != "batch-record-template"]
    batch = next(b for b in CFG.burst_items if b.item == "batch-record-template")
    cold = next(i for i, b in enumerate(items) if b.item == "cold-chain-qualification")
    items.insert(cold + 1, batch.model_copy(update={"priority": 2}))
    record, _ = play(CFG.model_copy(update={"burst_items": items}))
    delay = record["decision_delay"]
    row = next(r for r in delay["items"] if r["item"] == "batch-record-template")
    assert row["deferred"] and row["delay_days"] == 14 and row["effect"] == "held"
    assert delay["days_lost_first_gmp_lot"] == 14.0 and delay["caused_by"] == ["batch-record-template"]
