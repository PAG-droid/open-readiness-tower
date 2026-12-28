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

# SHA-256 of record JSON + AAR JSON + AAR markdown (seed 7, priority_cap) with the per-desk
# false-readiness traps in place (#108, #110; stale and double-count fill-finish traps on separate CMOs):
# the default fixed 14-day wait must leave every byte unchanged.
GOLDEN = {
    ("standard", "player", "careful"): "8af5d0d160101376850db10169aa1c569bdc8108a5f8033fc9db47c81d5e89ac",
    ("standard", "player", "trusting"): "22291011f45d6183c28f5c2a23ef6e9bfaa1804a83a120c950c648a1e1d20589",
    ("standard", "team", "all_careful"): "cf6a6aaee0ed7917834182e9fe9c33cf67363f7cf89c2b9090d9b84d509374ad",
    ("standard", "team", "platform_trusting"): "ddb732fe091e98d055fc2a367a1987d4278a4ad107cdb4182e3bce76838f1414",
    ("standard", "team", "supply_rubber_stamp"): "ff9cebeca48fb7469ff45d0218dc826f2990ccc68a7d41e868a19bf10aee10b1",
    ("standard", "team", "supply_trusting"): "49bee83929f0e8afa9b56ede377024962993c5a6ab292d94f63feeee00b9773a",
    ("stress", "player", "careful"): "6b9d78b727c29996ea78b7868205a91378f740fdb522d664d467ee1456e6dcb2",
    ("stress", "player", "trusting"): "715ae2209cab5438219f2d1232bd0396b9f2201df3c452938ec895405ac53917",
    ("stress", "team", "all_careful"): "98ca4fb6fd9f8db6fd13adfe73272eb4d7139e94c812dfc912be4d2967ee082b",
    ("stress", "team", "platform_trusting"): "e55540aec1c7b994efdce5bc4a95b244b24379d914de261e08ceb717c02555da",
    ("stress", "team", "supply_rubber_stamp"): "9c8f84246d239dd5dbfaeffafc8e28d6f0dd58eca139f994a87a4a31c19b469e",
    ("stress", "team", "supply_trusting"): "938a154517751148f6ec09ed3b49e5532d806b66825fc967847cb487d40292ac",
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
    assert lost == sorted(lost) and lost == [7.0, 14.0, 30.0, 90.0]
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
    # The per-role cap defers nothing and its rolled-over items cost no days, so it does not depend
    # on the escalation wait.
    per_role = rows["per_role_daily_cap"]
    assert per_role["deferred"] == 0
    assert {f["days_lost_first_gmp_lot"] for f in per_role["fixed"]} == {0.0}
    assert per_role["sampled"]["days_lost_first_gmp_lot"]["min"] == per_role["sampled"]["days_lost_first_gmp_lot"]["max"] == 0.0
    assert escalation_sweep(STRESS, 7) == result


def test_compare_triage_writes_the_sweep_and_a_sampled_comparison(tmp_path):
    assert compare_main(["--seed", "7", "--stress-burst", "--escalation-sweep", "--out", str(tmp_path)]) == 0
    text = (tmp_path / "escalation_sweep_stress.md").read_text(encoding="utf-8")
    assert "| priority_cap | 4 / 0 | 90 d | 90 | 169.4 | 0 | no | batch-record-revision |" in text
    assert compare_main(["--seed", "7", "--stress-burst", "--escalation-wait", "sampled", "--out", str(tmp_path)]) == 0
    result = json.loads((tmp_path / "triage_comparison_stress_escalation_sampled.json").read_text(encoding="utf-8"))
    assert result["escalation_wait"]["mode"] == "sampled" and result["deferred_wait_days"] is None
    assert not (tmp_path / "triage_comparison_stress.json").exists()
