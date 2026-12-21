"""Model-swap re-qualification: re-run the scenario battery under two behaviour policies and diff conclusions.

    python simulation/behaviour/requalify.py --arm simulation/fixtures/monte_carlo/arm_4_nodes.json \\
        --n 56 --base-seed 7 --a rule --b store:path/to/responses.json

Design Part VI section 7.3 item 6: on any swap of a rented model (or of the
behaviour policy), the standard battery is re-run and the conclusions are
confirmed stable before the new policy is used. Both runs share every random
draw (same base seed, same replicates), so a difference comes from the policy
alone. Conclusions are called stable when, in every arm, the mean
reachable-capacity fraction moves by no more than ``--capacity-tolerance`` and
the p50 and p90 days of each milestone move by no more than
``--days-tolerance``. A policy given as ``store:PATH`` replays recorded
responses only: no network, no credentials. Everything is synthetic.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from simulation.behaviour.llm_policy import LLMBehaviourPolicy, ResponseStore  # noqa: E402
from simulation.behaviour.negotiation import load_behaviour_config, rule_policy  # noqa: E402
from simulation.monte_carlo import metrics  # noqa: E402
from simulation.monte_carlo.run_mc import ArmConfig, load_arm, run_experiment  # noqa: E402


def load_policy(spec: str):
    """``rule`` for the rule-based policy, or ``store:PATH`` for recorded persona responses (replay only)."""
    if spec == "rule":
        return rule_policy(load_behaviour_config())
    if spec.startswith("store:"):
        return LLMBehaviourPolicy(ResponseStore.load(Path(spec[len("store:"):])))
    raise ValueError(f"policy must be 'rule' or 'store:PATH', got {spec!r}")


def _delta(a: Optional[float], b: Optional[float]) -> Optional[float]:
    return None if a is None or b is None else metrics.rnd(b - a)


def requalify(arms: Sequence[ArmConfig], base_seed: int, n: int, policy_a, policy_b, *,
              capacity_tolerance: float = 0.05, days_tolerance: float = 2.0) -> dict:
    common = dict(early_stop=False)
    report_a, _ = run_experiment(arms, base_seed, n, behaviour_policy=policy_a, **common)
    report_b, _ = run_experiment(arms, base_seed, n, behaviour_policy=policy_b, **common)
    rows, stable = [], True
    for arm_a, arm_b in zip(report_a["arms"], report_b["arms"]):
        ma, mb = arm_a["metrics"], arm_b["metrics"]
        ra, rb = ma["reachable_capacity_fraction"], mb["reachable_capacity_fraction"]
        capacity_delta = _delta(ra.get("mean"), rb.get("mean"))
        milestones = {}
        for name in sorted(k for k in ma if k.startswith("days_to_")):
            milestones[name] = {q: _delta(ma[name][q], mb[name][q]) for q in ("p50", "p90")}
            milestones[name]["fraction_within_window"] = _delta(ma[name]["fraction_within_window"],
                                                                mb[name]["fraction_within_window"])
        arm_stable = capacity_delta is not None and abs(capacity_delta) <= capacity_tolerance and all(
            d is not None and abs(d) <= days_tolerance for m in milestones.values() for q, d in m.items()
            if q in ("p50", "p90"))
        stable &= arm_stable
        rows.append({
            "arm": arm_a["name"],
            "reachable_capacity_mean": {"a": ra.get("mean"), "b": rb.get("mean"), "delta": capacity_delta},
            "validator_overrides": {"a": ra["validator_overrides"]["total"], "b": rb["validator_overrides"]["total"]},
            "milestone_deltas": milestones,
            "conclusions_stable": arm_stable,
        })
    return {
        "label": metrics.LABEL,
        "provenance": "simulated",
        "base_seed": base_seed,
        "replicates": report_a["config"]["replicates_run"],
        "policy_a": report_a["config"]["behaviour_policy"],
        "policy_b": report_b["config"]["behaviour_policy"],
        "tolerances": {"reachable_capacity_mean": capacity_tolerance, "days": days_tolerance},
        "arms": rows,
        "conclusions_stable": stable,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Re-run the scenario battery under two behaviour policies")
    parser.add_argument("--arm", type=Path, action="append", required=True)
    parser.add_argument("--n", type=int, default=56)
    parser.add_argument("--base-seed", type=int, required=True)
    parser.add_argument("--a", default="rule", help="'rule' or 'store:PATH'")
    parser.add_argument("--b", required=True, help="'rule' or 'store:PATH'")
    parser.add_argument("--capacity-tolerance", type=float, default=0.05)
    parser.add_argument("--days-tolerance", type=float, default=2.0)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        result = requalify([load_arm(p) for p in args.arm], args.base_seed, args.n, load_policy(args.a),
                           load_policy(args.b), capacity_tolerance=args.capacity_tolerance,
                           days_tolerance=args.days_tolerance)
    except (ValueError, LookupError) as exc:
        parser.error(str(exc))
    if args.out:
        args.out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(metrics.LABEL)
    for row in result["arms"]:
        cap = row["reachable_capacity_mean"]
        print(f"  {row['arm']}: reachable capacity {cap['a']} -> {cap['b']} (delta {cap['delta']}), "
              f"overrides {row['validator_overrides']['a']} -> {row['validator_overrides']['b']}, "
              f"stable: {row['conclusions_stable']}")
    print(f"  conclusions stable across the swap: {result['conclusions_stable']}")
    return 0 if result["conclusions_stable"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
