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
    assert not s["passed"] and s["zero_dimensions"] == ["double_count_detection"]
    assert s["responsible_roles"]["double_count_detection"] == [SUPPLY]
    assert s["by_role"][SUPPLY]["double_booked"] == ["line:VP-01"]
    assert s["by_role"][PLATFORM]["matched_truth"] == s["by_role"][PLATFORM]["decisions"]


def test_trust_only_fails_where_the_flags_land():
    # The supply desk never sees a stale or unverified reservation, so a trusting supply lead still passes.
    _, _, aar = play(load_team(TEAMS / "supply_trusting.json"))
    assert aar["score"]["passed"] and aar["score"]["total"] == 27
    assert aar["score"]["responsible_roles"] == {}


def test_a_rubber_stamping_quality_lead_still_passes_at_seed_7():
    # Both items on the quality desk are priority 1-2, truth-relevant burst items, so approving
    # everything matches the truth: at seed 7 that desk gets no decision that can go wrong.
    _, _, aar = play(load_team(TEAMS / "quality_rubber_stamp.json"))
    s = aar["score"]
    assert s["passed"] and s["total"] == 27
    assert s["responsible_roles"] == {}
    assert s["by_role"][QUALITY]["player_id"] == "synthetic_player_rubber_stamp"
    assert s["by_role"][QUALITY]["decisions"] == s["by_role"][QUALITY]["matched_truth"] == 2


def test_a_trusting_regulatory_lead_gets_no_decision_at_seed_7():
    # No proposal is routed to the regulatory desk at seed 7, so a trusting regulatory lead
    # passes without deciding anything; the exercise cannot catch that desk as configured.
    record, _, aar = play(load_team(TEAMS / "regulatory_trusting.json"))
    s = aar["score"]
    assert s["passed"] and s["total"] == 27
    assert s["responsible_roles"] == {}
    assert REGULATORY not in record["decisions_by_role"]
    assert REGULATORY not in s["by_role"]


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
    assert rows["single player: careful"]["passed"] and rows["supply_trusting"]["passed"]
    assert not rows["platform_trusting"]["passed"]
    assert "platform_lead" in render(result)
