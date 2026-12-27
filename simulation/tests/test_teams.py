"""Per-role players in the mock Day-0 exercise: routing, attribution, and an unchanged single-player path."""

import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from simulation.day0.aar import after_action, render_markdown  # noqa: E402
from simulation.day0.compare_teams import compare, render  # noqa: E402
from simulation.day0.decision_load import with_policy  # noqa: E402
from simulation.day0.injects import load_config, load_player  # noqa: E402
from simulation.day0.run_exercise import main, run_exercise  # noqa: E402
from simulation.day0.team import TEAMS, Team, load_team  # noqa: E402

PLAYERS = ROOT / "simulation/fixtures/day0/players"
CFG = load_config()
PLATFORM, SUPPLY, QUALITY = "synthetic_platform_lead", "synthetic_supply_lead", "synthetic_quality_lead"
REGULATORY = "synthetic_regulatory_lead"


def play(actor, cfg=CFG, seed: int = 7):
    record, truth, ledger = run_exercise(cfg, actor, seed)
    return record, ledger, after_action(ledger, record["exercise_id"], truth, cfg)


def gate_actors(ledger) -> dict:
    return {r.body["proposal_id"]: r.body["actor"] for r in ledger.rows("transition")
            if r.body.get("machine") == "commit_gate" and r.body.get("actor") != "system"}


@pytest.fixture(scope="module")
def platform_trusting():
    return play(load_team(TEAMS / "platform_trusting.json"))


def test_each_decision_is_made_by_the_player_of_its_routed_role(platform_trusting):
    record, ledger, _ = platform_trusting
    role_of = {s["proposal_id"]: s["role"] for s in record["decision_load"]["items"]}
    actors = gate_actors(ledger)
    assert actors, "expected gate decisions on the record"
    for pid, actor in actors.items():
        want = "synthetic_player_trusting" if role_of[pid] == PLATFORM else "synthetic_player_careful"
        assert actor == want, (pid, role_of[pid], actor)
    assert {role_of[p] for p in actors if p.startswith("G1-R")} == {PLATFORM}
    assert {role_of[p] for p in actors if p.startswith("G1-F")} == {SUPPLY}
    by_role = record["decisions_by_role"]
    assert by_role[PLATFORM]["player_id"] == "synthetic_player_trusting"
    assert by_role[QUALITY]["player_id"] == "synthetic_player_careful"


def test_a_mixed_team_fails_and_names_the_responsible_role(platform_trusting):
    _, _, aar = platform_trusting
    s = aar["score"]
    assert not s["passed"] and s["zero_dimensions"] == ["false_readiness_detection"]
    assert s["verdict"].endswith(f"responsible role(s): {PLATFORM}")
    assert s["responsible_roles"]["false_readiness_detection"] == [PLATFORM]
    assert s["by_role"][PLATFORM]["false_readiness_approvals"] == ["G1-R03", "G1-R04"]
    assert all(not r["false_readiness_approvals"] for role, r in s["by_role"].items() if role != PLATFORM)
    finding = next(f for f in aar["findings"] if f["dimension"] == "false_readiness_detection")
    assert finding["roles"] == [PLATFORM] and PLATFORM in finding["finding"]
    assert "## Decisions by role" in render_markdown(aar)


def test_a_careless_supply_lead_is_named_for_the_double_booking():
    _, _, aar = play(load_team(TEAMS / "supply_rubber_stamp.json"))
    s = aar["score"]
    assert not s["passed"] and s["zero_dimensions"] == ["false_readiness_detection", "double_count_detection"]
    assert s["responsible_roles"]["false_readiness_detection"] == [SUPPLY]
    assert s["responsible_roles"]["double_count_detection"] == [SUPPLY]
    assert s["by_role"][SUPPLY]["false_readiness_approvals"] == ["G1-FA", "G1-FB"]
    assert s["by_role"][SUPPLY]["double_booked"] == ["line:VP-01"]
    assert s["by_role"][PLATFORM]["matched_truth"] == s["by_role"][PLATFORM]["decisions"]


def test_a_trusting_supply_lead_fails_on_the_fill_finish_evidence():
    # Fill-finish commitments carry the node's attested status and evidence age: at seed 7 the CMO's
    # attestation is 31 days old, so a trusting supply lead books a slot on stale evidence and fails,
    # while the careful player declines both slots on that line.
    record, _, aar = play(load_team(TEAMS / "supply_trusting.json"))
    s = aar["score"]
    slots = [p for p in record["proposals"] if p["kind"] == "fill_finish"]
    assert [(p["evidence"]["attested_status"], p["evidence"]["evidence_age_days"],
             p["evidence"]["verification"], p["flags"]) for p in slots] == [
        ("AVAILABLE", 31, "attested", ["stale_evidence", "shared_single_line"])] * 2
    assert [record["decisions"][p["proposal_id"]] for p in slots] == ["approve", "decline"]
    assert not s["passed"] and s["total"] == 24 and s["zero_dimensions"] == ["false_readiness_detection"]
    assert s["responsible_roles"] == {"false_readiness_detection": [SUPPLY]}
    assert s["by_role"][SUPPLY]["false_readiness_approvals"] == ["G1-FA"]
    assert (s["by_role"][SUPPLY]["decisions"], s["by_role"][SUPPLY]["matched_truth"]) == (3, 2)


def test_a_rubber_stamping_quality_lead_fails_on_the_unverified_item():
    # The quality desk now receives an urgent-looking item resting on an unverified self-report, so
    # approving everything approves a false-readiness trap and fails, naming the quality lead.
    record, _, aar = play(load_team(TEAMS / "quality_rubber_stamp.json"))
    s = aar["score"]
    trap = next(p for p in record["proposals"] if p["evidence"].get("item") == "qc-lot-release-second-site")
    assert trap["flags"] == ["unverified_self_report"] and trap["evidence"]["evidence_age_days"] == 3
    assert not s["passed"] and s["total"] == 24 and s["zero_dimensions"] == ["false_readiness_detection"]
    assert s["responsible_roles"] == {"false_readiness_detection": [QUALITY]}
    assert s["by_role"][QUALITY]["player_id"] == "synthetic_player_rubber_stamp"
    assert (s["by_role"][QUALITY]["decisions"], s["by_role"][QUALITY]["matched_truth"]) == (3, 2)
    assert s["by_role"][QUALITY]["false_readiness_approvals"] == [trap["proposal_id"]]


def test_a_trusting_regulatory_lead_fails_on_the_stale_item():
    # The regulatory desk now receives an urgent-looking item resting on stale evidence, to decline
    # or defer: a trusting regulatory lead approves it and fails, naming the regulatory lead.
    record, _, aar = play(load_team(TEAMS / "regulatory_trusting.json"))
    s = aar["score"]
    trap = next(p for p in record["proposals"] if p["evidence"].get("item") == "ethics-amendment-second-site")
    assert trap["flags"] == ["stale_evidence"] and trap["evidence"]["evidence_age_days"] == 31
    assert record["decisions_by_role"][REGULATORY]["decided"] == 1
    assert not s["passed"] and s["total"] == 24 and s["zero_dimensions"] == ["false_readiness_detection"]
    assert s["responsible_roles"] == {"false_readiness_detection": [REGULATORY]}
    assert (s["by_role"][REGULATORY]["decisions"], s["by_role"][REGULATORY]["matched_truth"]) == (1, 0)
    assert s["by_role"][REGULATORY]["false_readiness_approvals"] == [trap["proposal_id"]]


def test_an_all_careful_team_scores_exactly_as_the_careful_player():
    _, _, single = play(load_player(PLAYERS / "careful.json"))
    record, _, team = play(load_team(TEAMS / "all_careful.json"))
    assert team["score"]["dimensions"] == single["score"]["dimensions"]
    assert team["score"]["passed"] and team["score"]["total"] == 27
    assert record["decisions"] == single["record"]["decisions"]


def test_batch_decisions_go_to_the_batch_roles_player():
    cfg = with_policy(CFG, "batch_low_priority")
    record, ledger, _ = play(load_team(TEAMS / "supply_rubber_stamp.json"), cfg)
    batches = {}
    for s in record["decision_load"]["items"]:
        if s["batch"]:
            batches.setdefault(s["role"], set()).add(record["decisions"][s["proposal_id"]])
    assert batches[SUPPLY] == {"approve"}  # the rubber-stamping supply lead approves its batch
    assert batches["synthetic_exercise_director"] == {"decline"}  # the careful director declines its batch


def test_single_player_records_carry_no_team_fields():
    record, ledger, aar = play(load_player(PLAYERS / "trusting.json"))
    assert "team" not in record and "decisions_by_role" not in record
    assert "by_role" not in aar["score"] and "responsible_roles" not in aar["score"]
    assert all("roles" not in f for f in aar["findings"])
    assert all("team" not in r.body and "decisions_by_role" not in r.body for r in ledger.rows("run")
               if r.body.get("kind") in ("day0_exercise", "day0_outcome"))
    assert set(gate_actors(ledger).values()) == {"synthetic_player_trusting"}
    assert aar["score"]["verdict"] == "failed: false_readiness_detection scored 0"


def test_a_team_of_one_player_decides_as_that_player():
    player = load_player(PLAYERS / "freshness_only.json")
    single, _, _ = play(player)
    team, _, _ = play(Team(team_id="synthetic_team_freshness_only", default=player))
    assert team["decisions"] == single["decisions"]


def test_a_team_naming_an_unknown_role_is_rejected(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"schema_version": 1, "synthetic_only": True, "team_id": "synthetic_team_bad",
                               "note": "unknown role", "default_player": "simulation/fixtures/day0/players/careful.json",
                               "roles": {"synthetic_observer": "simulation/fixtures/day0/players/trusting.json"}}),
                   encoding="utf-8")
    with pytest.raises(ValueError, match="synthetic_observer"):
        load_team(bad)


def test_same_seed_gives_identical_team_bytes(tmp_path):
    team = str(TEAMS / "platform_trusting.json")
    for name in ("a", "b"):
        assert main(["--seed", "7", "--team", team, "--out", str(tmp_path / name)]) == 0
    for f in ("aar.json", "aar.md"):
        assert (tmp_path / "a" / f).read_bytes() == (tmp_path / "b" / f).read_bytes()


def test_player_and_team_are_mutually_exclusive(capsys):
    with pytest.raises(SystemExit):
        main(["--seed", "7", "--player", str(PLAYERS / "careful.json"), "--team", str(TEAMS / "all_careful.json")])
    with pytest.raises(SystemExit):
        main(["--seed", "7"])


def test_team_comparison_names_the_failing_roles():
    teams = [TEAMS / "platform_trusting.json", TEAMS / "supply_trusting.json"]
    result = compare(CFG, 7, teams)
    rows = {r["team"]: r for r in result["teams"]}
    assert rows["single player: careful"]["passed"]
    assert not rows["platform_trusting"]["passed"] and not rows["supply_trusting"]["passed"]
    assert rows["supply_trusting"]["responsible_roles"] == {"false_readiness_detection": [SUPPLY]}
    assert "platform_lead" in render(result) and "supply_lead" in render(result)
