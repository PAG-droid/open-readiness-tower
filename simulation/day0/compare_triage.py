"""Compare burst-triage policies against the human decision-load envelope in the mock Day-0 exercise.

    python simulation/day0/compare_triage.py --seed 7
    python simulation/day0/compare_triage.py --seed 7 --stress-burst

Runs the exercise once per triage policy (plus "none", no triage) and per
scripted player (careful, trusting, rubber_stamp), and reports for each policy
the decision load (decisions put to the accountable roles, peak decisions per
role per day, envelope breaches, delayed and deferred items), what the late
or deferred decisions cost the simulated response (days lost on the first GMP
lot, the first-lot day and illustrative doses by day 100 with and without the
delays, and the items that caused it; ``simulation/day0/decision_delay.py``)
and, per player, the rubric's overload-handling and human-decision-quality
scores and the verdict. The load measure is player-independent; the scores are
not, and neither is the response, because each player's gate-1 decisions shape
the simulated world. The table's time columns are for the first player listed
(careful by default); every player's figures are in the JSON.

Deterministic for a given seed; synthetic, illustrative, uncalibrated. Not a
forecast, not a measured human workload, authorizes nothing.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Dict, List, Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from simulation.day0.aar import after_action  # noqa: E402
from simulation.day0.decision_load import (  # noqa: E402
    POLICIES,
    critical_effects,
    with_policy,
    with_stress_burst,
)
from simulation.day0.injects import ExerciseConfig, load_config, load_player  # noqa: E402
from simulation.day0.run_exercise import run_exercise  # noqa: E402

LABEL = "SYNTHETIC / ILLUSTRATIVE / provenance: simulated"
PLAYERS = ("careful", "trusting", "rubber_stamp")
PLAYER_DIR = ROOT / "simulation/fixtures/day0/players"
DOSE_DAY = 100  # the 100-day reference window (critical_path.DEFAULT_WINDOW_DAYS), as on the outcome row


def _day(value) -> str:
    return "none by horizon" if value is None else f"{value:.1f}"


def _n(value) -> str:
    return "-" if value is None else f"{value:g}"


def variants(cfg: ExerciseConfig) -> Dict[str, ExerciseConfig]:
    untriaged = cfg.model_copy(update={"triage": cfg.triage.model_copy(update={"enabled": False})})
    return {"none": untriaged, **{p: with_policy(cfg, p) for p in POLICIES}}


def compare(cfg: ExerciseConfig, seed: int, players: Sequence[str] = PLAYERS) -> dict:
    rows: List[dict] = []
    for policy, variant in variants(cfg).items():
        load, effects, per_player, delays = None, None, {}, {}
        for name in players:
            record, truth, ledger = run_exercise(variant, load_player(PLAYER_DIR / f"{name}.json"), seed)
            aar = after_action(ledger, record["exercise_id"], truth, variant)
            ledger.close()
            load = record["decision_load"]
            effects = critical_effects(load, record["proposals"], truth)
            dims = aar["score"]["dimensions"]
            delays[name] = delay = record["decision_delay"]
            per_player[name] = {"overload_handling": dims["overload_handling"]["score"],
                                "human_decision_quality": dims["human_decision_quality"]["score"],
                                "passed": aar["score"]["passed"],
                                "days_lost_first_gmp_lot": delay["days_lost_first_gmp_lot"],
                                "days_to_first_gmp_lot": delay["delayed"]["days_to_first_gmp_lot"]}
        ref = delays[players[0]]
        rows.append({
            "policy": policy,
            "decisions": load["totals"]["decisions"], "items": load["totals"]["required"],
            "peak_decisions_per_role_day": load["peak_decisions_per_role_day"],
            "breaches": len(load["breaches"]),
            "breach_detail": load["breaches"],
            "delayed": load["totals"]["delayed"], "deferred": load["totals"]["deferred"],
            "batched": load["totals"]["batched"],
            "critical_missed": effects["missed"], "critical_delayed": effects["delayed"],
            "critical_batched": effects["batched"],
            "relevant_deferred": effects["relevant_deferred"], "relevant_delayed": effects["relevant_delayed"],
            "time_cost": {"player": players[0], "undelayed": ref["undelayed"], "delayed": ref["delayed"],
                          "days_lost_first_gmp_lot": ref["days_lost_first_gmp_lot"],
                          "days_lost_by_role": ref["days_lost_by_role"], "caused_by": ref["caused_by"]},
            "players": per_player,
        })
    return {"label": LABEL, "seed": seed, "envelope": load["envelope"], "burst_items": len(cfg.burst_items),
            "deferred_wait_days": ref["deferred_wait_days"], "policies": rows}


def render(result: dict, title: str) -> str:
    ceiling = result["envelope"]["max_decisions_per_role_per_day"]
    players = list(result["policies"][0]["players"])
    lines = [f"# Triage policies against the decision-load envelope: {title}", "",
             f"{LABEL}. Seed {result['seed']}; {result['burst_items']} burst items; envelope {ceiling} decisions per "
             "accountable role per day (an illustrative governance choice, not a measured human limit). "
             "Not a forecast; authorizes nothing.", "",
             "| Policy | Decisions (items) | Peak per role-day | Breaches | Delayed | Deferred | Batched | Critical missed / delayed / batched | Relevant deferred / delayed | "
             f"Days lost ({players[0]}) | First GMP lot, day | Doses by day {DOSE_DAY} | Caused by | "
             + " | ".join(f"{p}: overload, quality, verdict" for p in players) + " |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|" + "---|" * len(players)]
    doses = f"illustrative_doses_by_day_{DOSE_DAY}"
    for r in result["policies"]:
        crit = f"{len(r['critical_missed'])} / {len(r['critical_delayed'])} / {len(r['critical_batched'])}"
        cells = [f"{v['overload_handling']}, {v['human_decision_quality']}, {'PASS' if v['passed'] else 'FAIL'}"
                 for v in r["players"].values()]
        tc = r["time_cost"]
        lost, before, after = tc["days_lost_first_gmp_lot"], tc["undelayed"], tc["delayed"]
        lines.append(f"| {r['policy']} | {r['decisions']} ({r['items']}) | {r['peak_decisions_per_role_day']} | "
                     f"{r['breaches']} | {r['delayed']} | {r['deferred']} | {r['batched']} | {crit} | "
                     f"{len(r['relevant_deferred'])} / {len(r['relevant_delayed'])} | "
                     f"{'past horizon' if lost is None else f'{lost:g}'} | "
                     f"{_day(after['days_to_first_gmp_lot'])} (undelayed {_day(before['days_to_first_gmp_lot'])}) | "
                     f"{_n(after[doses])} (undelayed {_n(before[doses])}) | {', '.join(tc['caused_by']) or '-'} | "
                     + " | ".join(cells) + " |")
    lines += ["", "Decisions count a batch once; items count every proposal including gate 1. Deferred items are "
              "never put to a human in the exercise; for the time cost they are taken as escalated and decided "
              f"{result['deferred_wait_days']} days after arrival (registered, uncalibrated). Days lost are on the "
              "simulated first GMP lot, against the same run without decision delay. Scores are the rubric's 0-3 "
              "overload-handling and human-decision-quality dimensions."]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare Day-0 triage policies against the decision-load envelope")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--config", type=Path, default=ROOT / "simulation/fixtures/day0/exercise.json")
    parser.add_argument("--stress-burst", action="store_true",
                        help="replace the burst with simulation/fixtures/day0/stress_burst.json")
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts/day0")
    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    title = "standard burst"
    if args.stress_burst:
        cfg, title = with_stress_burst(cfg), "constructed stress burst"
    result = compare(cfg, args.seed)
    text = render(result, title)
    stem = "triage_comparison" + ("_stress" if args.stress_burst else "")
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"{stem}.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8",
                                           newline="\n")
    (args.out / f"{stem}.md").write_text(text, encoding="utf-8", newline="\n")
    print(text, end="")
    print(f"wrote {args.out / stem}.json and .md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
