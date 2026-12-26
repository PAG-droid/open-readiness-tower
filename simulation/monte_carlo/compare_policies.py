"""Compare site-allocation policies between competing programmes, under common random numbers.

    python simulation/monte_carlo/compare_policies.py --n 280 --base-seed 7 --programmes 3

Runs the Monte-Carlo experiment once per allocation policy (``fixed_priority``,
``first_ready``, ``mission_priority``, ``fewest_options``; see
``simulation/twin/des.py``) over the same arms (default: the three fixtures in
``simulation/fixtures/monte_carlo/``) with K competing programmes. Every policy
runs the same replicates from the same named random streams, so scenarios,
federations, per-node draws and activity durations are identical across
policies; only who binds a contested node first differs. Early stopping is off,
so every policy runs exactly the same replicate set. The script checks that the
replicates' scenarios match across policies and refuses to report otherwise.

Per policy and arm it reports the share of programmes with a first GMP lot
within the 100-day window, each programme's first-lot p50/p90, total
illustrative doses by day 100, total contention waits, and two fairness
measures: the worst programme's share within the window, and the mean spread
(latest minus earliest) of first-lot days across programmes, an unreached lot
counted at the horizon. Paired differences against ``fixed_priority`` follow.

``comparison.json`` is a pure function of the inputs (same seed, same bytes).

With ``--seeds 7 11 13`` the comparison runs once per base seed instead and
writes ``seeds.json`` and ``seeds.md``: one row per arm, policy and seed with
the share within the window and the worst programme's share, plus each arm's
policy order on every seed and whether it is the same on all of them.
Everything is synthetic, illustrative, uncalibrated and simulated: the
allocation rule is a governance choice, and this output shows trade-offs; it
does not recommend an allocation and authorizes nothing.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
from typing import Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from simulation.monte_carlo import metrics  # noqa: E402
from simulation.monte_carlo.run_mc import (  # noqa: E402
    ArmConfig,
    load_arm,
    run_experiment,
)
from simulation.register.check import load_register  # noqa: E402
from simulation.twin.des import ALLOCATION_POLICIES, MAX_PROGRAMMES, load_allocation_config  # noqa: E402

ARMS_DIR = ROOT / "simulation/fixtures/monte_carlo"
DEFAULT_ARMS = (ARMS_DIR / "arm_4_nodes.json", ARMS_DIR / "arm_4_plus_20_nodes.json",
                ARMS_DIR / "arm_4_plus_20_gated.json")
BASE_POLICY = "fixed_priority"
NOTICE = ("Synthetic, illustrative and uncalibrated. Each allocation policy is a governance choice; this compares "
          "their simulated consequences under a simple contention model. Not a forecast, not real capacity, not a "
          "recommendation for any real allocation, authorizes nothing.")


def policy_arms(arms: Sequence[ArmConfig], programmes: int, policy: str) -> List[ArmConfig]:
    """The arms with ``programmes`` competing programmes under ``policy`` (platforms from the ranked candidates)."""
    return [ArmConfig.model_validate(dict(a.model_dump(), programmes=programmes, programme_platforms=None,
                                          allocation_policy=policy)) for a in arms]


def _fingerprint(arm_report: dict) -> List[list]:
    return [[r["replicate"], r["stratum"], r["scenario_id"], r["offline_on_day0"]] for r in arm_report["replicates"]]


def _spread(row: dict, primary: str, horizon: int) -> float:
    days = [horizon if p["milestones"][primary] is None else p["milestones"][primary] for p in row["programmes"]]
    return max(days) - min(days)


def _share_within(row: dict, primary: str, window: int) -> float:
    progs = row["programmes"]
    return sum(1 for p in progs if p["milestones"][primary] is not None and p["milestones"][primary] <= window) / len(progs)


def _total_doses(row: dict) -> Optional[float]:
    doses = [p["doses_by_day_100"] for p in row["programmes"]]
    return None if any(d is None for d in doses) else math.fsum(doses)


def _weighted_mean(values: Sequence[float], weights: Sequence[float]) -> float:
    return math.fsum(v * w for v, w in zip(values, weights)) / math.fsum(weights)


def summarise_policy_arm(arm_report: dict, primary: str, window: int, horizon: int) -> dict:
    block = arm_report["metrics"]["programmes"]
    agg = block["aggregate"]
    rows = arm_report["replicates"]
    weights = [r["weight"] for r in rows]
    per = [{"programme": p["programme"],
            "first_lot_p50": p["milestones"][primary]["p50"],
            "first_lot_p90": p["milestones"][primary]["p90"],
            "share_within_window": p["milestones"][primary]["fraction_within_window"],
            "contention_wait_days_mean": p["contention_wait_days"]["mean"]} for p in block["per_programme"]]
    doses = agg.get("doses_by_day_100_total")
    return {
        "share_of_programmes_within_window": agg["share_of_programmes_within_window"]["mean"],
        "per_programme": per,
        "latest_first_lot_p50": agg["all_programmes_" + primary]["p50"],
        "latest_first_lot_p90": agg["all_programmes_" + primary]["p90"],
        "total_doses_by_day_100_mean": None if doses is None else doses["mean"],
        "total_doses_by_day_100_p50": None if doses is None else doses["p50"],
        "contention_wait_days_total_mean": agg["contention_wait_days_total"]["mean"],
        "lot_contention_wait_days_total_mean": agg["lot_contention_wait_days_total"]["mean"],
        "fairness": {
            "worst_programme_share_within_window": min(p["share_within_window"] for p in per),
            "best_programme_share_within_window": max(p["share_within_window"] for p in per),
            "first_lot_spread_days_mean": metrics.rnd(
                _weighted_mean([_spread(r, primary, horizon) for r in rows], weights)),
        },
    }


def paired_versus_base(base: dict, other: dict, primary: str, window: int) -> dict:
    """Paired differences (other policy minus fixed_priority) over the same replicates."""
    b_rows, o_rows = base["replicates"], other["replicates"]
    weights = [r["weight"] for r in b_rows]
    share = [_share_within(o, primary, window) - _share_within(b, primary, window) for b, o in zip(b_rows, o_rows)]
    out = {
        "share_within_window_mean_difference": metrics.rnd(_weighted_mean(share, weights), 4),
        "replicates_differing": sum(1 for b, o in zip(b_rows, o_rows)
                                    if [p["milestones"] for p in b["programmes"]]
                                    != [p["milestones"] for p in o["programmes"]]),
    }
    b_doses, o_doses = [_total_doses(r) for r in b_rows], [_total_doses(r) for r in o_rows]
    if None not in b_doses and None not in o_doses:
        out["total_doses_by_day_100_mean_difference"] = metrics.rnd(
            _weighted_mean([o - b for b, o in zip(b_doses, o_doses)], weights))
    return out


def compare(arms: Sequence[ArmConfig], base_seed: int, n: int, programmes: int,
            policies: Sequence[str] = ALLOCATION_POLICIES, register_path: Optional[Path] = None,
            sampling: str = "stratified") -> dict:
    """Run every policy over the same replicates and return the deterministic comparison."""
    if not 2 <= programmes <= MAX_PROGRAMMES:
        raise ValueError(f"comparing allocation policies needs 2 to {MAX_PROGRAMMES} programmes")
    unknown = [p for p in policies if p not in ALLOCATION_POLICIES]
    if unknown or not policies:
        raise ValueError(f"unknown allocation policies {unknown}; choose from {list(ALLOCATION_POLICIES)}")
    if BASE_POLICY not in policies:
        policies = [BASE_POLICY] + list(policies)
    register = load_register(register_path) if register_path else None
    reports = {policy: run_experiment(policy_arms(arms, programmes, policy), base_seed, n, sampling=sampling,
                                      early_stop=False, register=register)[0] for policy in policies}
    base = reports[BASE_POLICY]
    cfg = base["config"]
    primary, window, horizon = cfg["primary_milestone"], cfg["window_days"], cfg["twin"]["until_day"]
    for policy, report in reports.items():  # common random numbers: the same scenarios in the same order
        for b_arm, o_arm in zip(base["arms"], report["arms"]):
            if _fingerprint(b_arm) != _fingerprint(o_arm):
                raise RuntimeError(f"policy {policy} ran different replicates from {BASE_POLICY} in arm {b_arm['name']}")
    results: Dict[str, dict] = {}
    for policy, report in reports.items():
        results[policy] = {}
        for b_arm, arm in zip(base["arms"], report["arms"]):
            entry = summarise_policy_arm(arm, primary, window, horizon)
            if policy != BASE_POLICY:
                entry["versus_" + BASE_POLICY] = paired_versus_base(b_arm, arm, primary, window)
            results[policy][arm["name"]] = entry
    return {
        "label": metrics.LABEL,
        "provenance": "simulated",
        "rests_on_synthetic_nodes": True,
        "notice": NOTICE,
        "config": {
            "base_seed": base_seed, "replicates_per_arm": cfg["replicates_run"], "sampling": cfg["sampling"],
            "early_stop": False, "programmes": programmes, "policies": list(policies),
            "arms": [a["name"] for a in base["arms"]], "primary_milestone": primary, "window_days": window,
            "horizon_day": horizon, "register_sha256": base["register"].get("sha256"),
            "mission_priority_weights": json.loads(load_allocation_config().model_dump_json())[
                "mission_priority_weights"] if "mission_priority" in policies else None,
            "common_random_numbers": True,
            "fairness_definitions": {
                "worst_programme_share_within_window": f"lowest per-programme share with {primary} on or before "
                                                       f"day {window}",
                "first_lot_spread_days_mean": f"weighted mean over replicates of the latest minus the earliest "
                                              f"{primary} across programmes, an unreached lot counted at day "
                                              f"{horizon} (so a lower bound when any is unreached)",
            },
        },
        "confidence": base["confidence"],
        "results": results,
    }


def comparison_bytes(comparison: dict) -> bytes:
    return (json.dumps(comparison, indent=2, sort_keys=True) + "\n").encode("utf-8")


def policy_rank(entry: dict) -> tuple:
    """Sort key for one policy's entry: higher share within the window first, then higher worst share."""
    return (-entry["share_of_programmes_within_window"], -entry["fairness"]["worst_programme_share_within_window"])


def rank_policies(policies: Sequence[str], arm_results: dict[str, dict]) -> tuple[dict[str, int], list[list[str]]]:
    """Competition ranking (1, 2, 2, 2, 5) and tie groups in config policy order."""
    ordered = sorted(policies, key=lambda p: policy_rank(arm_results[p]))
    ranks: dict[str, int] = {}
    groups: list[list[str]] = []
    prev_key = None
    for index, policy in enumerate(ordered, start=1):
        key = policy_rank(arm_results[policy])
        if key == prev_key:
            ranks[policy] = ranks[groups[-1][0]]
            groups[-1].append(policy)
        else:
            ranks[policy] = index
            groups.append([policy])
            prev_key = key
    return ranks, groups


def compare_seeds(arms: Sequence[ArmConfig], seeds: Sequence[int], n: int, programmes: int,
                  policies: Sequence[str] = ALLOCATION_POLICIES, register_path: Optional[Path] = None,
                  sampling: str = "stratified") -> dict:
    """Run :func:`compare` once per base seed and line up the results.

    One row per arm, policy and seed with the share of programmes within the
    window and the worst programme's share. For each arm it also reports the
    tie-aware policy ranking on every seed (competition ranks 1, 2, 2, 2, 5 and
    tie groups) and whether that ranking is the same on all seeds.
    """
    seeds = list(dict.fromkeys(seeds))
    if not seeds:
        raise ValueError("a seed sweep needs at least one base seed")
    comparisons = [compare(arms, seed, n, programmes, policies=policies, register_path=register_path,
                           sampling=sampling) for seed in seeds]
    first = comparisons[0]["config"]
    arm_names, ordered = first["arms"], first["policies"]
    rows, rank_by_seed, rank_stable = [], {}, {}
    for arm in arm_names:
        rank_by_seed[arm] = {}
        ranks_for_arm: Dict[str, Dict[str, int]] = {}
        for seed, comparison in zip(seeds, comparisons):
            arm_results = {p: comparison["results"][p][arm] for p in ordered}
            ranks, groups = rank_policies(ordered, arm_results)
            ranks_for_arm[str(seed)] = ranks
            rank_by_seed[arm][str(seed)] = groups
        first_groups = next(iter(rank_by_seed[arm].values()))
        rank_stable[arm] = all(groups == first_groups for groups in rank_by_seed[arm].values())
        for seed, comparison in zip(seeds, comparisons):
            for policy in ordered:
                entry = comparison["results"][policy][arm]
                rows.append({
                    "arm": arm, "policy": policy, "seed": seed,
                    "share_of_programmes_within_window": entry["share_of_programmes_within_window"],
                    "worst_programme_share_within_window": entry["fairness"]["worst_programme_share_within_window"],
                    "rank": ranks_for_arm[str(seed)][policy],
                })
    return {
        "label": comparisons[0]["label"],
        "provenance": "simulated",
        "rests_on_synthetic_nodes": True,
        "notice": NOTICE,
        "config": {
            "base_seeds": seeds, "replicates_per_arm": first["replicates_per_arm"], "sampling": first["sampling"],
            "early_stop": False, "programmes": first["programmes"], "policies": ordered, "arms": arm_names,
            "primary_milestone": first["primary_milestone"], "window_days": first["window_days"],
            "horizon_day": first["horizon_day"], "register_sha256": first["register_sha256"],
            "common_random_numbers": True,
            "rank_definition": "policies ordered by share of programmes within the window (higher first), then by "
                               "the worst programme's share (higher first); tied policies share a competition rank "
                               "(1, 2, 2, 2, 5) and are grouped together in config policy order",
        },
        "confidence": comparisons[0]["confidence"],
        "rows": rows,
        "rank_by_seed": rank_by_seed,
        "rank_same_on_every_seed": rank_stable,
    }


def render_seeds_markdown(sweep: dict) -> str:
    cfg = sweep["config"]
    w = cfg["window_days"]
    lines = [f"# Allocation policies compared across base seeds ({sweep['label']})", "",
             sweep["notice"], "",
             f"Base seeds {', '.join(str(s) for s in cfg['base_seeds'])}, {cfg['replicates_per_arm']} replicates per "
             f"arm ({cfg['sampling']} sampling, no early stop), {cfg['programmes']} competing programmes, common random "
             f"numbers across policies. Confidence: {sweep['confidence']['level']}.", "",
             f"Rank: {cfg['rank_definition']}.", ""]
    head = ["Arm", "Policy", "Seed", f"Share within {w} d", f"Worst programme share within {w} d", "Rank"]
    lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]

    def fmt(v):
        return "beyond horizon" if v is None else f"{v:g}"

    for row in sweep["rows"]:
        cells = [row["arm"], row["policy"], str(row["seed"]), fmt(row["share_of_programmes_within_window"]),
                 fmt(row["worst_programme_share_within_window"]), str(row["rank"])]
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "Policy order per arm:", ""]
    for arm in cfg["arms"]:
        orders = "; ".join(
            f"seed {seed}: " + " > ".join(" = ".join(group) for group in sweep["rank_by_seed"][arm][str(seed)])
            for seed in cfg["base_seeds"]
        )
        same = "same on every seed" if sweep["rank_same_on_every_seed"][arm] else "differs between seeds"
        lines.append(f"- {arm}: {orders} ({same}).")
    lines += ["", "Illustrative only: not a forecast, not real capacity, not a recommendation, no authorization.", ""]
    return "\n".join(lines)


def render_markdown(comparison: dict) -> str:
    cfg = comparison["config"]
    w = cfg["window_days"]
    lines = [f"# Allocation policies compared ({metrics.LABEL})", "",
             comparison["notice"], "",
             f"Base seed {cfg['base_seed']}, {cfg['replicates_per_arm']} replicates per arm ({cfg['sampling']} "
             f"sampling, no early stop), {cfg['programmes']} competing programmes, common random numbers across "
             f"policies. Confidence: {comparison['confidence']['level']}.", ""]
    count = cfg["programmes"]
    head = (["Arm", "Policy", f"Share within {w} d"]
            + [f"P{i} p50/p90" for i in range(1, count + 1)]
            + [f"Total doses by day {w} (mean)", "Contention wait total (mean d)",
               f"Worst programme share within {w} d", "First-lot spread (mean d)"])
    lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]

    def fmt(v):
        return "beyond horizon" if v is None else f"{v:g}"

    for arm in cfg["arms"]:
        for policy in cfg["policies"]:
            r = comparison["results"][policy][arm]
            cells = [arm, policy, fmt(r["share_of_programmes_within_window"])]
            cells += [f"{fmt(p['first_lot_p50'])} / {fmt(p['first_lot_p90'])}" for p in r["per_programme"]]
            cells += [fmt(r["total_doses_by_day_100_mean"]), fmt(r["contention_wait_days_total_mean"]),
                      fmt(r["fairness"]["worst_programme_share_within_window"]),
                      fmt(r["fairness"]["first_lot_spread_days_mean"])]
            lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "Illustrative only: not a forecast, not real capacity, not a recommendation, no authorization.", ""]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare allocation policies between competing programmes "
                                                 "(synthetic, illustrative)")
    parser.add_argument("--n", type=int, required=True, help="replicates per arm (rounded up to a whole batch)")
    parser.add_argument("--base-seed", type=int, help="base seed for one comparison (required unless --seeds is given)")
    parser.add_argument("--seeds", type=int, nargs="+",
                        help="base seeds to compare one by one; writes seeds.json and seeds.md with one row per "
                             "seed and whether each policy's rank is the same on every seed (default: off)")
    parser.add_argument("--programmes", type=int, default=3, help=f"competing programmes (2 to {MAX_PROGRAMMES})")
    parser.add_argument("--arm", type=Path, action="append", help="arm config JSON; repeat (default: the three "
                                                                   "fixtures in simulation/fixtures/monte_carlo)")
    parser.add_argument("--policy", action="append", choices=ALLOCATION_POLICIES,
                        help="policy to compare; repeat (default: all; fixed_priority is always the base)")
    parser.add_argument("--sampling", choices=["stratified", "simple"], default="stratified")
    parser.add_argument("--no-early-stop", action="store_true",
                        help="accepted for symmetry with run_mc.py; early stopping is always off here")
    parser.add_argument("--register", type=Path, help="simulation register (default simulation/register/register.json)")
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts/policy-comparison")
    args = parser.parse_args(argv)
    if args.base_seed is None and not args.seeds:
        parser.error("the following arguments are required: --base-seed (or --seeds)")
    try:
        arms = [load_arm(p) for p in (args.arm or DEFAULT_ARMS)]
        policies = args.policy or ALLOCATION_POLICIES
        comparison = None if args.seeds else compare(arms, args.base_seed, args.n, args.programmes,
                                                     policies=policies, register_path=args.register,
                                                     sampling=args.sampling)
        sweep = compare_seeds(arms, args.seeds, args.n, args.programmes, policies=policies,
                              register_path=args.register, sampling=args.sampling) if args.seeds else None
    except (ValueError, LookupError) as exc:
        parser.error(str(exc))
    args.out.mkdir(parents=True, exist_ok=True)
    if sweep is not None:
        (args.out / "seeds.json").write_bytes((json.dumps(sweep, indent=2, sort_keys=True) + "\n").encode("utf-8"))
        seeds_table = render_seeds_markdown(sweep)
        (args.out / "seeds.md").write_text(seeds_table, encoding="utf-8", newline="\n")
        print(seeds_table)
    else:
        (args.out / "comparison.json").write_bytes(comparison_bytes(comparison))
        table = render_markdown(comparison)
        (args.out / "comparison.md").write_text(table, encoding="utf-8", newline="\n")
        print(table)
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
