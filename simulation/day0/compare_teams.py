"""Compare mixed teams (one scripted player per accountable role) in the mock Day-0 exercise.

    python simulation/day0/compare_teams.py --seed 7

Runs the exercise once per team fixture in ``simulation/fixtures/day0/teams/``
(``simulation/day0/team.py``), plus the single careful player for reference,
and reports for each: which player sat at which role, the verdict, the
dimensions that scored 0, the role(s) the rubric holds responsible for each
human-decision dimension below 3, and per role the decisions that matched the
revealed truth.

Deterministic for a given seed; synthetic, illustrative, uncalibrated. Not a
forecast, not an assessment of any person, authorizes nothing.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import List, Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from simulation.day0.aar import after_action  # noqa: E402
from simulation.day0.injects import ExerciseConfig, load_config, load_player  # noqa: E402
from simulation.day0.run_exercise import run_exercise  # noqa: E402
from simulation.day0.team import TEAMS, load_team  # noqa: E402

LABEL = "SYNTHETIC / ILLUSTRATIVE / provenance: simulated"
REFERENCE = ROOT / "simulation/fixtures/day0/players/careful.json"


def _short(player_id: str) -> str:
    return player_id.removeprefix("synthetic_player_")


def _role(role: str) -> str:
    return role.removeprefix("synthetic_")


def compare(cfg: ExerciseConfig, seed: int, teams: Sequence[Path]) -> dict:
    rows: List[dict] = []
    reference = load_player(REFERENCE)
    for name, actor in [("single player: careful", reference)] + [(p.stem, load_team(p)) for p in teams]:
        record, truth, ledger = run_exercise(cfg, actor, seed)
        aar = after_action(ledger, record["exercise_id"], truth, cfg)
        ledger.close()
        s = aar["score"]
        rows.append({
            "team": name, "exercise_id": record["exercise_id"],
            "overrides": record["team"]["roles"] if record.get("team") else {},
            "passed": s["passed"], "total": s["total"], "maximum": s["maximum"], "verdict": s["verdict"],
            "zero_dimensions": s["zero_dimensions"],
            "responsible_roles": s.get("responsible_roles", {}),
            "by_role": {role: {k: r[k] for k in ("player_id", "decisions", "matched_truth",
                                                 "false_readiness_approvals", "double_booked")}
                        for role, r in s.get("by_role", {}).items()},
            "days_to_first_gmp_lot": record["outcome"]["days_to_first_gmp_lot"],
        })
    return {"label": LABEL, "seed": seed, "teams": rows}


def render(result: dict) -> str:
    lines = ["# Mixed teams in the mock Day-0 exercise", "",
             f"{LABEL}. Seed {result['seed']}. Each team puts one scripted player at each accountable role "
             "(the careful player wherever the team names none). Not a forecast; not an assessment of any person; "
             "authorizes nothing.", "",
             "| Team | Players that differ from the default | Verdict | Zero dimensions | Responsible role(s) | "
             "Decisions matching the truth, per role | First GMP lot, day |",
             "|---|---|---|---|---|---|---|"]
    for r in result["teams"]:
        overrides = ", ".join(f"{_role(k)}: {_short(v)}" for k, v in r["overrides"].items()) or "-"
        responsible = "; ".join(f"{d}: {', '.join(_role(x) for x in roles)}"
                                for d, roles in r["responsible_roles"].items()) or "-"
        per_role = ", ".join(f"{_role(k)} {v['matched_truth']}/{v['decisions']}" for k, v in r["by_role"].items()) \
            or "not attributed (one player at every role)"
        day = r["days_to_first_gmp_lot"]
        lines.append(f"| {r['team']} | {overrides} | {'PASS' if r['passed'] else 'FAIL'} "
                     f"({r['total']:g}/{r['maximum']:g}) | {', '.join(r['zero_dimensions']) or '-'} | {responsible} | "
                     f"{per_role} | {'none by horizon' if day is None else f'{day:.1f}'} |")
    lines += ["", "Responsible roles are named for the human-decision dimensions (false-readiness detection, "
              "double-count detection, human decision quality) when they score below 3. Overload handling, answer "
              "correctness and the other dimensions belong to the system, not to a desk. A role's player is judged "
              "only on the proposals routed to that role."]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare mixed Day-0 teams, one scripted player per role")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--config", type=Path, default=ROOT / "simulation/fixtures/day0/exercise.json")
    parser.add_argument("--teams", type=Path, nargs="*", help="team fixtures (default: every file in the teams dir)")
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts/day0")
    args = parser.parse_args(argv)
    teams = args.teams or sorted(TEAMS.glob("*.json"))
    result = compare(load_config(args.config), args.seed, teams)
    text = render(result)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "team_comparison.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n",
                                                   encoding="utf-8", newline="\n")
    (args.out / "team_comparison.md").write_text(text, encoding="utf-8", newline="\n")
    print(text, end="")
    print(f"wrote {args.out / 'team_comparison'}.json and .md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
