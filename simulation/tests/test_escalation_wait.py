"""The escalation wait of a deferred decision in the mock Day-0 exercise: default, opt-in sampled prior, sweep."""

from hashlib import sha256
import json
from pathlib import Path
import sys

from pydantic import ValidationError
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from simulation.day0.aar import after_action, render_markdown  # noqa: E402
from simulation.day0.compare_triage import escalation_sweep, main as compare_main  # noqa: E402
from simulation.day0.decision_delay import sampled_wait  # noqa: E402
from simulation.day0.decision_load import (  # noqa: E402
    EscalationWait,
    load_decision_load_config,
    with_policy,
    with_stress_burst,
)
from simulation.day0.injects import load_config, load_player  # noqa: E402
from simulation.day0.run_exercise import run_exercise  # noqa: E402
from simulation.day0.team import load_team  # noqa: E402
from simulation.register.check import RegisterError, load_register  # noqa: E402

PLAYERS = ROOT / "simulation/fixtures/day0/players"
TEAMS = ROOT / "simulation/fixtures/day0/teams"
CFG = load_config()
STRESS = with_stress_burst(CFG)
LOAD = load_decision_load_config()
CAREFUL = load_player(PLAYERS / "careful.json")
ITEM = "batch-record-revision"  # deferred by the global cap in the stress burst; gates the GMP lot release

# SHA-256 of record JSON + AAR JSON + AAR markdown (seed 7, priority_cap) as produced before the escalation-wait
# option existed: the default fixed 14-day wait must leave every byte unchanged.
GOLDEN = {
    ("standard", "player", "careful"): "a1360181502bea583281cfa1ec40b4b432976d9a39951aa9391bdb82473e6b0f",
    ("standard", "player", "trusting"): "3e3a32beea48e411934799e12c72028ef76d3b0cf646cb012ef3cecf9b134ad7",
    ("standard", "team", "all_careful"): "d5b5c72a4d4ad12375e8f866fb34f2729c550fdfc6eda72eed40b8739260c140",
    ("standard", "team", "platform_trusting"): "594b45decadcc25f2754ebcf0612cbd8b442283392cbdcb41d0b8f9278be6a5f",
    ("standard", "team", "supply_rubber_stamp"): "ac7ff4d782e55e7c5a4e3b0b44ae5fa389d84f0b0e08f8d830732abc16a47012",
    ("standard", "team", "supply_trusting"): "4cda5bb2a636c7012496bb8324849b39e6894df41c6cca2b47e41f319f584730",
    ("stress", "player", "careful"): "41df3d6ceccd35a5f0b5b2f98f9728f7425321ddafe2c6195761d5fcb5e95362",
    ("stress", "player", "trusting"): "067915b0ec3c88d6762f8b63a0950b913d3862e1ee9ef80fea9518f1274a964a",
    ("stress", "team", "all_careful"): "00f609a3b877c77aa5187356c70204297d943772e157df0af853bf0debb2a0b5",
    ("stress", "team", "platform_trusting"): "2703c526309955552badcea1753efef17fe894e3ef5e9b232bfc99d49fd148cc",
    ("stress", "team", "supply_rubber_stamp"): "5cd8c3c46ee2c6ba1cab311de8246b32d09368f52c05c4b7816a61d7d5dfe435",
    ("stress", "team", "supply_trusting"): "b3907bc24c2956e455f79a14b306659710d87a0d65e65967698460bfd044fd0d",
}


def play(cfg, actor=CAREFUL, **kwargs):
    record, truth, ledger = run_exercise(cfg, actor, 7, **kwargs)
    aar = after_action(ledger, record["exercise_id"], truth, cfg)
    ledger.close()
    return record, aar


@pytest.mark.parametrize("burst, kind, name", sorted(GOLDEN))
def test_the_default_fixed_wait_leaves_record_and_review_bytes_unchanged(burst, kind, name):
    cfg = with_policy(STRESS if burst == "stress" else CFG, "priority_cap")
    actor = load_player(PLAYERS / f"{name}.json") if kind == "player" else load_team(TEAMS / f"{name}.json")
    for choice in (None, "fixed"):
        record, aar = play(cfg, actor, escalation_wait=choice)
        assert "escalation_wait" not in record["decision_delay"]
        blob = (json.dumps(record, indent=2, sort_keys=True) + json.dumps(aar, indent=2, sort_keys=True)
                + render_markdown(aar)).encode("utf-8")
        assert sha256(blob).hexdigest() == GOLDEN[(burst, kind, name)]


def test_the_sampled_wait_is_deterministic_per_seed_and_draw():
    dist = LOAD.escalation_wait.sampled
    waits = [sampled_wait(dist, 7, k)("P-1") for k in range(50)]
    assert waits == [sampled_wait(dist, 7, k)("P-1") for k in range(50)]
    assert all(7 <= w <= 30 and isinstance(w, int) for w in waits) and len(set(waits)) > 5
    # Each item has its own stream: drawing other items first does not change this item's wait.
    draw = sampled_wait(dist, 7, 3)
    draw("P-other"), draw("P-another")
    assert draw("P-1") == waits[3]
    assert sampled_wait(dist, 8, 3)("P-1") != waits[3] or sampled_wait(dist, 8, 4)("P-1") != waits[4]


def test_a_sampled_run_records_its_draw_and_costs_the_drawn_wait():
    cfg = with_policy(STRESS, "priority_cap")
    record, aar = play(cfg, escalation_wait="sampled", escalation_draw=2)
    again, _ = play(cfg, escalation_wait="sampled", escalation_draw=2)
    assert record == again
    delay = record["decision_delay"]
    row = next(r for r in delay["items"] if r["item"] == ITEM)
    assert delay["deferred_wait_days"] is None
    assert delay["escalation_wait"]["mode"] == "sampled" and delay["escalation_wait"]["draw"] == 2
    assert delay["escalation_wait"]["prior"] == {"dist": "triangular", "low": 7.0, "mode": 14.0, "high": 30.0}
    pid = row["proposal_id"]
    assert row["delay_days"] == sampled_wait(LOAD.escalation_wait.sampled, 7, 2)(pid)
    # The revision gates the first lot on the critical path: each day of wait is a day lost.
    assert delay["days_lost_first_gmp_lot"] == float(row["delay_days"])
    assert "Opt-in sampled escalation wait" in render_markdown(aar)
    # The world does not depend on the draw: only the decision-delay block moves.
    other, _ = play(cfg, escalation_wait="sampled", escalation_draw=5)
    assert other["decision_delay"]["undelayed"] == delay["undelayed"]
    assert {k: v for k, v in other.items() if k not in ("decision_delay", "outcome")} == \
        {k: v for k, v in record.items() if k not in ("decision_delay", "outcome")}


def test_fixed_overrides_must_be_registered_sweep_values():
    cfg = with_policy(STRESS, "priority_cap")
    record, _ = play(cfg, escalation_wait=30)
    assert record["decision_delay"]["escalation_wait"] == {"mode": "sweep", "days": 30, "default_days": 14,
                                                            "register_id": "decision_load.escalation_wait.sweep_days"}
    assert record["decision_delay"]["days_lost_first_gmp_lot"] == 30.0
    with pytest.raises(ValueError, match="not a registered sweep value"):
        play(cfg, escalation_wait=21)
    with pytest.raises(ValueError, match="only to --escalation-wait sampled"):
        play(cfg, escalation_wait="fixed", escalation_draw=1)


def test_the_escalation_options_are_registered():
    entries = load_register().by_id()
    for pid in ("sampled", "sweep_days", "sweep_draws"):
        entry = entries[f"decision_load.escalation_wait.{pid}"]
        assert entry.kind == "escalation_wait_option" and entry.calibration == "uncalibrated"
        assert "docs/literature-priors.md" in entry.source
    wider = LOAD.escalation_wait.sampled.model_copy(update={"high": 90.0})
    changed = LOAD.model_copy(update={"escalation_wait": LOAD.escalation_wait.model_copy(update={"sampled": wider})})
    with pytest.raises(RegisterError, match="decision_load.escalation_wait.sampled"):
        run_exercise(CFG, CAREFUL, 7, load_cfg=changed)


def test_escalation_options_are_validated():
    base = LOAD.escalation_wait.model_dump(mode="json")
    with pytest.raises(ValidationError, match="strictly increasing"):
        EscalationWait.model_validate({**base, "sweep_days": [14, 7]})
    with pytest.raises(ValidationError, match="0-180"):
        EscalationWait.model_validate({**base, "sampled": {"dist": "triangular", "low": 7, "mode": 14, "high": 400}})


def test_the_sweep_is_monotone_in_the_wait_and_matches_the_default():
    result = escalation_sweep(STRESS, 7)
    rows = {r["policy"]: r for r in result["policies"]}
    assert result["sweep_days"] == [7, 14, 30, 90] and result["default_wait_days"] == 14
    cap = rows["priority_cap"]
    lost = [float("inf") if f["days_lost_first_gmp_lot"] is None else f["days_lost_first_gmp_lot"]
            for f in cap["fixed"]]
    assert lost == sorted(lost) and lost[:3] == [7.0, 14.0, 30.0] and lost[3] == float("inf")
    assert all(f["caused_by"] == [ITEM] for f in cap["fixed"])
    # The 14-day sweep row is the default run.
    default, _ = play(with_policy(STRESS, "priority_cap"))
    fourteen = cap["fixed"][1]
    assert fourteen["days_to_first_gmp_lot"] == default["decision_delay"]["delayed"]["days_to_first_gmp_lot"]
    assert fourteen["days_lost_first_gmp_lot"] == default["decision_delay"]["days_lost_first_gmp_lot"]
    # Sampled draws lie between the prior's bounds and match their deferred waits one for one.
    sampled = cap["sampled"]
    assert sampled["draws"] == LOAD.escalation_wait.sweep_draws == len(sampled["per_draw"])
    assert all(d["days_lost_first_gmp_lot"] == float(d["deferred_waits"][ITEM]) for d in sampled["per_draw"])
    assert 7 <= sampled["days_lost_first_gmp_lot"]["min"] <= sampled["days_lost_first_gmp_lot"]["max"] <= 30
    # The per-role cap defers nothing: its one day lost does not depend on the escalation wait.
    per_role = rows["per_role_daily_cap"]
    assert per_role["deferred"] == 0
    assert {f["days_lost_first_gmp_lot"] for f in per_role["fixed"]} == {1.0}
    assert per_role["sampled"]["days_lost_first_gmp_lot"]["min"] == per_role["sampled"]["days_lost_first_gmp_lot"]["max"] == 1.0
    assert escalation_sweep(STRESS, 7) == result


def test_compare_triage_writes_the_sweep_and_a_sampled_comparison(tmp_path):
    assert compare_main(["--seed", "7", "--stress-burst", "--escalation-sweep", "--out", str(tmp_path)]) == 0
    text = (tmp_path / "escalation_sweep_stress.md").read_text(encoding="utf-8")
    assert "| priority_cap | 4 / 0 | 90 d | past horizon |" in text
    assert compare_main(["--seed", "7", "--stress-burst", "--escalation-wait", "sampled", "--out", str(tmp_path)]) == 0
    result = json.loads((tmp_path / "triage_comparison_stress_escalation_sampled.json").read_text(encoding="utf-8"))
    assert result["escalation_wait"]["mode"] == "sampled" and result["deferred_wait_days"] is None
    assert not (tmp_path / "triage_comparison_stress.json").exists()
