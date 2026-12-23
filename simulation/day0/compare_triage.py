"""Compare burst-triage policies against the human decision-load envelope in the mock Day-0 exercise.

    python simulation/day0/compare_triage.py --seed 7
    python simulation/day0/compare_triage.py --seed 7 --stress-burst
    python simulation/day0/compare_triage.py --seed 7 --stress-burst --escalation-wait sampled
    python simulation/day0/compare_triage.py --seed 7 --stress-burst --escalation-sweep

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

``--escalation-wait sampled`` (or one of the registered sweep days) runs the
comparison with that escalation wait for deferred items instead of the
registered 14 days. ``--escalation-sweep`` instead runs a sensitivity sweep of
the escalation wait for the policies that defer or delay work
(``priority_cap`` and ``per_role_daily_cap``) and the careful player: each
registered fixed wait (``decision_load.escalation_wait.sweep_days``), then the
sampled prior over the registered number of draws
(``decision_load.escalation_wait.sweep_draws``; draw ``k`` uses replicate ``k``
of the escalation-wait stream, while the world stays the one of ``--seed``).
It writes ``escalation_sweep*.{json,md}``.

Deterministic for a given seed; synthetic, illustrative, uncalibrated. Not a
forecast, not a measured human workload, authorizes nothing.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import median
import sys
from typing import Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from simulation.day0.aar import after_action, escalation_text  # noqa: E402
from simulation.day0.decision_load import (  # noqa: E402
    POLICIES,
    DecisionLoadConfig,
    critical_effects,
    load_decision_load_config,
    with_policy,
    with_stress_burst,
)
from simulation.day0.injects import ExerciseConfig, load_config, load_player  # noqa: E402
from simulation.day0.run_exercise import EscalationWaitChoice, escalation_choice, run_exercise  # noqa: E402

LABEL = "SYNTHETIC / ILLUSTRATIVE / provenance: simulated"
PLAYERS = ("careful", "trusting", "rubber_stamp")
PLAYER_DIR = ROOT / "simulation/fixtures/day0/players"
SWEEP_POLICIES = ("priority_cap", "per_role_daily_cap")  # the policies that defer or delay burst items
DOSE_DAY = 100  # the 100-day reference window (critical_path.DEFAULT_WINDOW_DAYS), as on the outcome row


def _day(value) -> str:
    return "none by horizon" if value is None else f"{value:.1f}"


def _n(value) -> str:
    return "-" if value is None else f"{value:g}"


def variants(cfg: ExerciseConfig) -> Dict[str, ExerciseConfig]:
    untriaged = cfg.model_copy(update={"triage": cfg.triage.model_copy(update={"enabled": False})})
    return {"none": untriaged, **{p: with_policy(cfg, p) for p in POLICIES}}


def compare(cfg: ExerciseConfig, seed: int, players: Sequence[str] = PLAYERS,
            escalation_wait: EscalationWaitChoice = None) -> dict:
    rows: List[dict] = []
    for policy, variant in variants(cfg).items():
        load, effects, per_player, delays = None, None, {}, {}
        for name in players:
            record, truth, ledger = run_exercise(variant, load_player(PLAYER_DIR / f"{name}.json"), seed,
                                                 escalation_wait=escalation_wait)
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
    result = {"label": LABEL, "seed": seed, "envelope": load["envelope"], "burst_items": len(cfg.burst_items),
              "deferred_wait_days": ref["deferred_wait_days"], "policies": rows}
    if "escalation_wait" in ref:  # only for an opt-in escalation wait, so default output is unchanged
        result["escalation_wait"] = ref["escalation_wait"]
    return result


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
    if "escalation_wait" in result:
        wait = "for the time cost they are escalated. " + escalation_text({"escalation_wait": result["escalation_wait"]})
    else:
        wait = ("for the time cost they are taken as escalated and decided "
                f"{result['deferred_wait_days']} days after arrival (registered, uncalibrated).")
    lines += ["", "Decisions count a batch once; items count every proposal including gate 1. Deferred items are "
              f"never put to a human in the exercise; {wait} Days lost are on the "
              "simulated first GMP lot, against the same run without decision delay. Scores are the rubric's 0-3 "
              "overload-handling and human-decision-quality dimensions."]
    return "\n".join(lines) + "\n"


def _outcome(record: dict) -> dict:
    delay = record["decision_delay"]
    return {"days_lost_first_gmp_lot": delay["days_lost_first_gmp_lot"],
            "days_to_first_gmp_lot": delay["delayed"]["days_to_first_gmp_lot"],
            f"illustrative_doses_by_day_{DOSE_DAY}": delay["delayed"][f"illustrative_doses_by_day_{DOSE_DAY}"],
            "caused_by": delay["caused_by"],
            "deferred_waits": {r["item"]: r["delay_days"] for r in delay["items"] if r["deferred"]}}


def _by_window(day: Optional[float]) -> bool:
    return day is not None and day <= DOSE_DAY


def _summary(values: Sequence[Optional[float]]) -> dict:
    """Mean, median, min and max over the draws that reached a value; ``none`` counts the draws that did not."""
    reached = [v for v in values if v is not None]
    stats = {"mean": round(sum(reached) / len(reached), 3), "median": round(median(reached), 3),
             "min": min(reached), "max": max(reached)} if reached else {}
    return {**stats, "none": len(values) - len(reached)}


def escalation_sweep(cfg: ExerciseConfig, seed: int, load_cfg: Optional[DecisionLoadConfig] = None,
                     policies: Sequence[str] = SWEEP_POLICIES, player: str = "careful") -> dict:
    """Days lost, first GMP lot and doses by day 100 per policy at each registered fixed escalation wait, and
    over the registered number of draws of the sampled prior (world fixed at ``seed``; draw k = replicate k)."""
    load_cfg = load_cfg or load_decision_load_config()
    options = load_cfg.escalation_wait
    actor = load_player(PLAYER_DIR / f"{player}.json")
    doses = f"illustrative_doses_by_day_{DOSE_DAY}"

    def play(variant: ExerciseConfig, wait: EscalationWaitChoice, draw: int = 0) -> dict:
        record, _truth, ledger = run_exercise(variant, actor, seed, load_cfg=load_cfg, escalation_wait=wait,
                                              escalation_draw=draw)
        ledger.close()
        return record

    rows: List[dict] = []
    for policy in policies:
        variant = with_policy(cfg, policy)
        fixed = []
        for days in options.sweep_days:
            record = play(variant, days)
            fixed.append({"wait_days": days, **_outcome(record)})
        draws = [_outcome(play(variant, "sampled", k)) for k in range(options.sweep_draws)]
        undelayed = record["decision_delay"]["undelayed"]
        rows.append({
            "policy": policy, "deferred": record["decision_load"]["totals"]["deferred"],
            "delayed": record["decision_load"]["totals"]["delayed"],
            "undelayed": {"days_to_first_gmp_lot": undelayed["days_to_first_gmp_lot"], doses: undelayed[doses]},
            "fixed": fixed,
            "sampled": {"draws": options.sweep_draws,
                        "days_lost_first_gmp_lot": _summary([d["days_lost_first_gmp_lot"] for d in draws]),
                        "days_to_first_gmp_lot": _summary([d["days_to_first_gmp_lot"] for d in draws]),
                        doses: _summary([d[doses] for d in draws]),
                        "first_lot_by_day_100": sum(1 for d in draws if _by_window(d["days_to_first_gmp_lot"])),
                        "per_draw": draws},
        })
    return {"label": LABEL, "seed": seed, "player": player, "burst_items": len(cfg.burst_items),
            "default_wait_days": load_cfg.decision_delay.deferred_wait_days,
            "sweep_days": list(options.sweep_days),
            "sampled_prior": json.loads(options.sampled.model_dump_json()),
            "register_ids": ["decision_load.escalation_wait.sampled", "decision_load.escalation_wait.sweep_days",
                             "decision_load.escalation_wait.sweep_draws"],
            "policies": rows}


def _range(stats: dict, fmt: str = "g") -> str:
    """Mean (median, min-max) over the draws, or the one value every draw gave."""
    if "mean" not in stats:
        return "none by horizon"
    if stats["min"] == stats["max"]:
        text = f"{stats['min']:{fmt}} in every draw"
    else:
        text = (f"{stats['mean']:{fmt}} (median {stats['median']:{fmt}}, "
                f"{stats['min']:{fmt}}-{stats['max']:{fmt}})")
    return text + (f"; {stats['none']} past horizon" if stats["none"] else "")


def render_sweep(result: dict, title: str) -> str:
    prior = result["sampled_prior"]
    doses = f"illustrative_doses_by_day_{DOSE_DAY}"
    lines = [f"# Escalation-wait sensitivity: {title}", "",
             f"{LABEL}. Seed {result['seed']}; {result['burst_items']} burst items; {result['player']} player. "
             "A deferred, never-decided item is decided after the escalation wait; the default is "
             f"{result['default_wait_days']} days. Waits are registered, uncalibrated sensitivity values; the sampled "
             f"prior is triangular {prior['low']:g}/{prior['mode']:g}/{prior['high']:g} days (docs/literature-priors.md "
             "section 2), rounded up to whole days. Not a forecast; authorizes nothing.", "",
             "| Policy | Deferred / delayed items | Escalation wait | Days lost | First GMP lot, day | "
             f"Doses by day {DOSE_DAY} | First lot by day {DOSE_DAY} | Caused by |",
             "|---|---|---|---|---|---|---|---|"]
    for r in result["policies"]:
        head = f"| {r['policy']} | {r['deferred']} / {r['delayed']} | "
        for f in r["fixed"]:
            lost = f["days_lost_first_gmp_lot"]
            lines.append(head + f"{f['wait_days']} d | {'past horizon' if lost is None else f'{lost:g}'} | "
                         f"{_day(f['days_to_first_gmp_lot'])} | {_n(f[doses])} | "
                         f"{'yes' if _by_window(f['days_to_first_gmp_lot']) else 'no'} | "
                         f"{', '.join(f['caused_by']) or '-'} |")
        smp = r["sampled"]
        lines.append(head + f"sampled, {smp['draws']} draws | {_range(smp['days_lost_first_gmp_lot'])} | "
                     f"{_range(smp['days_to_first_gmp_lot'], '.1f')} | {_range(smp[doses])} | "
                     f"{smp['first_lot_by_day_100']} of {smp['draws']} draws | "
                     f"{', '.join(sorted({i for d in smp['per_draw'] for i in d['caused_by']})) or '-'} |")
    lines += ["", "Sampled rows give the mean (median, min-max) over the draws. Days lost are on the simulated first "
              "GMP lot against the same run without decision delay; a policy that defers nothing on the critical path "
              "does not depend on the escalation wait."]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare Day-0 triage policies against the decision-load envelope")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--config", type=Path, default=ROOT / "simulation/fixtures/day0/exercise.json")
    parser.add_argument("--stress-burst", action="store_true",
                        help="replace the burst with simulation/fixtures/day0/stress_burst.json")
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts/day0")
    sweep = parser.add_mutually_exclusive_group()
    sweep.add_argument("--escalation-wait", type=escalation_choice, default=None, metavar="fixed|sampled|DAYS",
                       help="escalation wait of a deferred item (default: the registered fixed 14 days)")
    sweep.add_argument("--escalation-sweep", action="store_true",
                       help="sweep the escalation wait (registered fixed waits and sampled draws) instead")
    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    title = "standard burst"
    if args.stress_burst:
        cfg, title = with_stress_burst(cfg), "constructed stress burst"
    suffix = "_stress" if args.stress_burst else ""
    if args.escalation_sweep:
        result, stem = escalation_sweep(cfg, args.seed), "escalation_sweep" + suffix
        text = render_sweep(result, title)
    else:
        result = compare(cfg, args.seed, escalation_wait=args.escalation_wait)
        text = render(result, title)
        stem = "triage_comparison" + suffix
        if args.escalation_wait not in (None, "fixed"):
            stem += f"_escalation_{args.escalation_wait}"
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"{stem}.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8",
                                           newline="\n")
    (args.out / f"{stem}.md").write_text(text, encoding="utf-8", newline="\n")
    print(text, end="")
    print(f"wrote {args.out / stem}.json and .md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
