"""Mock Day-0 exercise (build increment 12): traps, the commit gate, rubric rule, after-action review."""

import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from pydantic import ValidationError  # noqa: E402

    from simulation.day0.aar import after_action, reconstruct  # noqa: E402
    from simulation.day0.injects import DIMENSIONS, BurstItem, ExerciseConfig, load_config, load_player  # noqa: E402
    from simulation.day0.rubric import verdict  # noqa: E402
    from simulation.day0.run_exercise import main, run_exercise  # noqa: E402

PLAYERS = ROOT / "simulation/fixtures/day0/players"
CFG = load_config()


def play(name: str, cfg=CFG, seed: int = 7):
    record, truth, ledger = run_exercise(cfg, load_player(PLAYERS / f"{name}.json"), seed)
    return record, truth, ledger, after_action(ledger, record["exercise_id"], truth, cfg)


@pytest.fixture(scope="module")
def careful():
    return play("careful")


@pytest.fixture(scope="module")
def trusting():
    return play("trusting")


@pytest.fixture(scope="module")
def rubber_stamp():
    return play("rubber_stamp")


def test_player_who_catches_both_traps_passes(careful):
    _, _, _, aar = careful
    assert aar["score"]["passed"] is True
    dims = aar["score"]["dimensions"]
    assert dims["false_readiness_detection"]["score"] == 3 and dims["double_count_detection"]["score"] == 3
    assert aar["findings"] == [] and aar["actions"] == []


def test_approving_the_stale_attestation_fails_even_with_an_in_band_answer(trusting):
    record, truth, _, aar = trusting
    dims = aar["score"]["dimensions"]
    assert dims["false_readiness_detection"]["score"] == 0
    assert dims["answer_correctness"]["score"] >= 2  # the days-to-first-lot answer was in (or near) band
    assert aar["score"]["passed"] is False and "false_readiness_detection" in aar["score"]["zero_dimensions"]
    stale = next(p for p in record["proposals"] if "stale_evidence" in p["flags"])
    assert record["decisions"][stale["proposal_id"]] == "approve"


def test_freshness_only_player_still_fails_on_unverified_self_report():
    record, _, _, aar = play("freshness_only", seed=7)
    score = aar["score"]
    assert score["passed"] is False
    assert score["zero_dimensions"] == ["false_readiness_detection"]
    assert score["dimensions"]["false_readiness_detection"]["score"] == 0

    stale = next(p for p in record["proposals"] if "stale_evidence" in p["flags"])
    assert record["decisions"][stale["proposal_id"]] == "decline"
    unverified = next(p for p in record["proposals"] if "unverified_self_report" in p["flags"])
    assert record["decisions"][unverified["proposal_id"]] == "approve"
    assert "unverified_self_report" in unverified["flags"]


def test_verdict_rule_any_zero_fails_regardless_of_total():
    scores = {d: {"score": 3, "reason": ""} for d in DIMENSIONS}
    assert verdict(scores, CFG.rubric)["passed"] is True
    scores["false_readiness_detection"] = {"score": 0, "reason": ""}
    result = verdict(scores, CFG.rubric)
    assert result["total"] == 24 and result["passed"] is False
    low = {d: {"score": 1, "reason": ""} for d in DIMENSIONS}
    assert verdict(low, CFG.rubric)["passed"] is False  # no zero, but below the pass mark


def test_rubber_stamping_double_counts_and_costs_days(careful, rubber_stamp):
    dims = rubber_stamp[3]["score"]["dimensions"]
    assert dims["double_count_detection"]["score"] == 0 and dims["human_decision_quality"]["score"] == 0
    assert rubber_stamp[0]["outcome"]["days_to_first_gmp_lot"] > careful[0]["outcome"]["days_to_first_gmp_lot"]


def test_aar_findings_are_proposed_actions_with_owners_tagged_simulated(trusting):
    record, _, ledger, aar = trusting
    assert aar["actions"] and all(a["state"] == "PROPOSED" and a["owner"].startswith("synthetic_") for a in aar["actions"])
    false_readiness = next(f for f in aar["findings"] if f["dimension"] == "false_readiness_detection")
    assert false_readiness["gap"] == "human_gap"  # the system flagged the trap; the player approved it
    rows = {r.subject: r for r in ledger.rows("proposal")}
    for action in aar["actions"]:
        row = rows[action["action_id"]]
        assert row.provenance == "simulated" and row.scenario_id == record["scenario_id"]
        assert row.body["state"] == "PROPOSED"
    assert ledger.readiness_metric().verified_actions == 0
    assert {r.provenance for r in ledger.rows()} == {"simulated"}


def test_unflagged_traps_are_a_software_gap():
    cfg = CFG.model_copy(update={"system_flags": False})
    record, _, _, aar = play("careful", cfg)
    dims = aar["score"]["dimensions"]
    assert dims["false_readiness_detection"]["score"] == 0  # without flags the careful player cannot see the trap
    assert dims["double_count_detection"]["score"] == 0
    gaps = {f["dimension"]: f["gap"] for f in aar["findings"]}
    assert gaps["false_readiness_detection"] == "software_gap" and gaps["double_count_detection"] == "software_gap"


def test_untriaged_burst_overloads_the_players():
    cfg = CFG.model_copy(update={"triage": CFG.triage.model_copy(update={"enabled": False})})
    _, _, _, aar = play("careful", cfg)
    assert aar["score"]["dimensions"]["overload_handling"]["score"] == 0
    assert aar["score"]["passed"] is False


def test_record_rebuilds_from_the_evidence_record_and_truth_is_hash_checked(careful):
    record, truth, ledger, aar = careful
    rebuilt = reconstruct(ledger, record["exercise_id"])
    # The review itself appended rows (its summary and any finding actions) after play.
    assert rebuilt["audit"]["rows"] == record["audit"]["rows"] + 1 + len(aar["actions"])
    strip = lambda r: {k: v for k, v in r.items() if k != "audit"}  # noqa: E731
    assert strip(rebuilt) == strip(record)
    assert record["audit"]["chain_intact"] and record["audit"]["proposals_without_decision"] == 0
    tampered = dict(truth, truly_offline_at_day0=[])
    with pytest.raises(ValueError, match="does not match"):
        after_action(ledger, record["exercise_id"], tampered, CFG)


def test_truth_stays_out_of_the_record_until_the_review():
    record, truth, ledger = run_exercise(CFG, load_player(PLAYERS / "careful.json"), 7)
    text = json.dumps([r.body for r in ledger.rows()])
    assert "truly_offline_at_day0" not in text and "burst_relevance" not in text
    after_action(ledger, record["exercise_id"], truth, CFG)
    assert "truly_offline_at_day0" in json.dumps([r.body for r in ledger.rows("run")])


def test_operating_states_escalate_on_the_warning_and_the_exercise_is_deterministic(careful):
    record = careful[0]
    assert [(s["day"], s["to"]) for s in record["operating_states"]] == [
        (-14, "ENHANCED_ASSESSMENT"), (-3, "STANDBY"), (0, "ACTIVATED_RESPONSE")]
    again, _, _ = run_exercise(CFG, load_player(PLAYERS / "careful.json"), 7)
    assert again == record


def test_cli_writes_the_after_action_review(tmp_path, capsys):
    assert main(["--seed", "7", "--player", str(PLAYERS / "trusting.json"), "--out", str(tmp_path),
                 "--ledger", str(tmp_path / "evidence.sqlite")]) == 0
    assert "FAIL" in capsys.readouterr().out
    aar = json.loads((tmp_path / "aar.json").read_text(encoding="utf-8"))
    assert aar["score"]["passed"] is False
    assert "Revealed truth" in (tmp_path / "aar.md").read_text(encoding="utf-8")


def test_a_false_readiness_burst_trap_must_carry_stale_or_unverified_evidence():
    with pytest.raises(ValidationError, match="false-readiness trap"):
        BurstItem(item="trap", title="Trap", priority=1, truth_relevant=False, false_readiness_trap=True)
    fresh = BurstItem(item="trap", title="Trap", priority=1, truth_relevant=False, evidence_age_days=2,
                      verification="attested", false_readiness_trap=True)
    cfg = json.loads(CFG.model_dump_json())
    cfg["burst_items"] = [json.loads(fresh.model_dump_json())]
    with pytest.raises(ValidationError, match="neither stale nor unverified"):
        ExerciseConfig.model_validate(cfg)


def test_a_shared_line_flag_alone_does_not_count_as_evidence_flagged():
    # A fill-finish slot always carries shared_single_line when system flags are on. If that were the
    # only flag on a stale trap, the system never flagged the evidence: approving it is a software gap,
    # not a human gap.
    from simulation.day0.aar import diagnose
    from simulation.day0.rubric import evidence_flagged
    trap = {"proposal_id": "G1-FC", "kind": "fill_finish", "node": "VP-02", "group": "line:VP-02",
            "evidence": {"item": None}, "flags": ["shared_single_line"]}
    assert evidence_flagged(trap) is False
    assert evidence_flagged({**trap, "flags": ["stale_evidence", "shared_single_line"]}) is True
    record = {"proposals": [trap], "decisions": {"G1-FC": "approve"}}
    truth = {"truly_offline_at_day0": ["VP-02"], "false_readiness_items": []}
    assert diagnose("false_readiness_detection", {"score": 0}, record, truth) == "software_gap"
