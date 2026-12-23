"""Compare shares of pre-reserved fill-finish capacity, under common random numbers.

    python simulation/monte_carlo/compare_fill_finish_reservation.py --n 280 --base-seed 7

Runs the Monte-Carlo experiment over the same arms (default: the three
fixtures in ``simulation/fixtures/monte_carlo/``) first with the defaults,
exactly as ``run_mc.py`` does (early stopping on, so the default figures are the
published ones and every fill-finish node is treated as pre-reserved), then over
exactly the replicates the default run used with an opt-in reserved share of
0, 0.5 and 1 (lead time counted from binding, the default clock), and with 0
and 0.5 counting the lead time from Day 0 (``arrival``), a bracket for a
response that starts acquiring fill-finish capacity at once. Unreserved nodes
wait an acquisition lead time drawn from the registered prior
``simulation/fixtures/fill_finish_reservation.json`` (triangular 30/60/150
days; docs/literature-priors.md section 4). Reservation and lead-time draws use
their own named streams, so every run shares scenarios, federations and
durations; the script checks that the replicates match and refuses to report
otherwise.

Per arm and variant it reports the first-GMP-lot p50/p90, the share within the
100-day window, illustrative doses by day 100, the weighted share of
replicates whose bound fill-finish node was pre-reserved, and the paired mean
difference in first GMP lot against the default.

``comparison.json`` is a pure function of the inputs (same seed, same bytes).
Everything is synthetic, illustrative, uncalibrated and simulated. Not a
forecast for any real programme; authorizes nothing.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from simulation.monte_carlo import metrics  # noqa: E402
from simulation.monte_carlo.run_mc import ArmConfig, load_arm, run_experiment  # noqa: E402
from simulation.register.check import load_register  # noqa: E402

ARMS_DIR = ROOT / "simulation/fixtures/monte_carlo"
DEFAULT_ARMS = (ARMS_DIR / "arm_4_nodes.json", ARMS_DIR / "arm_4_plus_20_nodes.json",
                ARMS_DIR / "arm_4_plus_20_gated.json")
# (label, reserved share, lead-time clock)
VARIANTS: Tuple[Tuple[str, float, str], ...] = (
    ("reserved 0%", 0.0, "binding"),
    ("reserved 50%", 0.5, "binding"),
    ("reserved 100%", 1.0, "binding"),
    ("reserved 0%, clock Day 0", 0.0, "arrival"),
    ("reserved 50%, clock Day 0", 0.5, "arrival"),
)
NOTICE = ("Synthetic, illustrative and uncalibrated. The default treats every fill-finish node as pre-reserved; the "
          "variants make unreserved fill-finish capacity wait an acquisition lead time (an opt-in prior from grey "
          "literature, docs/literature-priors.md). Not a forecast, not real capacity, authorizes nothing.")


def _fingerprint(arm_report: dict) -> List[list]:
    return [[r["replicate"], r["stratum"], r["scenario_id"], r["offline_on_day0"]] for r in arm_report["replicates"]]


def summarise(arm_report: dict, primary: str) -> dict:
    m = arm_report["metrics"]
    doses = m["doses_by_day_100"]
    out = {"first_lot_p50": m[primary]["p50"], "first_lot_p90": m[primary]["p90"],
           "share_within_window": m[primary]["fraction_within_window"],
           "doses_by_day_100_p50": doses.get("p50"), "doses_by_day_100_mean": doses.get("mean")}
    if "fill_finish_reservation" in m:
        out["share_bound_node_reserved"] = m["fill_finish_reservation"]["share_bound_node_reserved"]
        out["reserved_nodes_mean"] = m["fill_finish_reservation"]["reserved_nodes"]["mean"]
    return out


def paired(base_report: dict, other_report: dict, primary: str) -> dict:
    weights = [r["weight"] for r in base_report["replicates"]]
    first = metrics.paired_difference([r["milestones"][primary] for r in base_report["replicates"]],
                                      [r["milestones"][primary] for r in other_report["replicates"]], weights)
    doses = metrics.paired_quantity_difference([r["doses_by_day_100"] for r in base_report["replicates"]],
                                               [r["doses_by_day_100"] for r in other_report["replicates"]], weights)
    return {"first_lot_mean_difference_days": first["mean_difference_days"],
            "first_lot_std_error_days": first["std_error_days"],
            "first_lot_reachability_changed": first["replicates_reachability_changed"],
            "doses_by_day_100_mean_difference": doses["mean_difference"]}


def compare(arms: Sequence[ArmConfig], base_seed: int, n: int, register_path: Optional[Path] = None,
            sampling: str = "stratified",
            variants: Sequence[Tuple[str, float, str]] = VARIANTS) -> dict:
    """Run the default and each reserved-share variant; return the deterministic comparison."""
    register = load_register(register_path) if register_path else None
    base, _ = run_experiment(arms, base_seed, n, sampling=sampling, register=register)
    replicates = base["config"]["replicates_run"]
    reports: Dict[str, dict] = {}
    for label, share, clock in variants:
        opted = [ArmConfig.model_validate(dict(a.model_dump(), fill_finish_reserved_share=share,
                                               fill_finish_lead_time_clock=clock)) for a in arms]
        reports[label] = run_experiment(opted, base_seed, replicates, sampling=sampling, early_stop=False,
                                        register=register)[0]
    for label, report in reports.items():  # common random numbers: the same scenarios in the same order
        for b_arm, o_arm in zip(base["arms"], report["arms"]):
            if _fingerprint(b_arm) != _fingerprint(o_arm):
                raise RuntimeError(f"variant {label} ran different replicates from the default in arm {b_arm['name']}")
    cfg = base["config"]
    primary = cfg["primary_milestone"]
    results: Dict[str, dict] = {}
    for i, arm in enumerate(arms):
        b_report = base["arms"][i]
        entry = {"default": summarise(b_report, primary)}
        for label, _, _ in variants:
            o_report = reports[label]["arms"][i]
            entry[label] = dict(summarise(o_report, primary), versus_default=paired(b_report, o_report, primary))
        results[arm.name] = entry
    first = reports[variants[0][0]]["config"]
    return {
        "label": metrics.LABEL,
        "provenance": "simulated",
        "rests_on_synthetic_nodes": True,
        "notice": NOTICE,
        "config": {
            "base_seed": base_seed, "replicates_per_arm": replicates, "sampling": cfg["sampling"],
            "default_early_stop": True, "default_converged": cfg["converged"],
            "arms": [a.name for a in arms], "primary_milestone": primary, "window_days": cfg["window_days"],
            "horizon_day": cfg["twin"]["until_day"], "register_sha256": base["register"].get("sha256"),
            "common_random_numbers": True,
            "fill_finish_reservation": first["fill_finish_reservation"],
            "variants": [{"label": label, "fill_finish_reserved_share": share, "fill_finish_lead_time_clock": clock}
                         for label, share, clock in variants],
            "variant_definition": ("each fill-finish node pre-reserved independently with the variant's share; an "
                                   "unreserved bound node is usable only after its sampled acquisition lead time, "
                                   "counted from binding (the fill step being ready) or from Day 0; paired "
                                   "differences are other minus default"),
        },
        "confidence": base["confidence"],
        "results": results,
    }


def comparison_bytes(comparison: dict) -> bytes:
    return (json.dumps(comparison, indent=2, sort_keys=True) + "\n").encode("utf-8")


def render_markdown(comparison: dict) -> str:
    cfg = comparison["config"]
    w = cfg["window_days"]

    def fmt(v):
        return "beyond horizon" if v is None else f"{v:g}"

    lines = [f"# Pre-reserved fill-finish capacity ({metrics.LABEL})", "", comparison["notice"], "",
             f"Base seed {cfg['base_seed']}, {cfg['replicates_per_arm']} replicates per arm (the default run's "
             f"converged set; {cfg['sampling']} sampling), common random numbers. Confidence: "
             f"{comparison['confidence']['level']}.", ""]
    head = ["Arm", "Fill-finish capacity", "First GMP lot p50 (d)", "p90 (d)", f"Share within {w} d",
            f"Doses by day {w} p50", f"Doses by day {w} mean", "Bound node reserved", "First lot vs default (mean d)"]
    lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    labels = ["default"] + [v["label"] for v in cfg["variants"]]
    for arm in cfg["arms"]:
        for label in labels:
            r = comparison["results"][arm][label]
            diff = r.get("versus_default", {}).get("first_lot_mean_difference_days")
            shown = "default (all pre-reserved)" if label == "default" else label
            lines.append("| " + " | ".join([arm, shown, fmt(r["first_lot_p50"]), fmt(r["first_lot_p90"]),
                                            fmt(r["share_within_window"]), fmt(r["doses_by_day_100_p50"]),
                                            fmt(r["doses_by_day_100_mean"]),
                                            "" if label == "default" else fmt(r["share_bound_node_reserved"]),
                                            "" if label == "default" else fmt(diff)]) + " |")
    lines += ["", "Illustrative only: not a forecast, not real capacity, calibrates nothing, no authorization.", ""]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare shares of pre-reserved fill-finish capacity "
                                                 "(synthetic, illustrative)")
    parser.add_argument("--n", type=int, required=True, help="maximum replicates per arm for the default run")
    parser.add_argument("--base-seed", type=int, required=True)
    parser.add_argument("--arm", type=Path, action="append", help="arm config JSON; repeat (default: the three "
                                                                   "fixtures in simulation/fixtures/monte_carlo)")
    parser.add_argument("--sampling", choices=["stratified", "simple"], default="stratified")
    parser.add_argument("--register", type=Path, help="simulation register (default simulation/register/register.json)")
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts/fill-finish-reservation")
    args = parser.parse_args(argv)
    try:
        arms = [load_arm(p) for p in (args.arm or DEFAULT_ARMS)]
        comparison = compare(arms, args.base_seed, args.n, register_path=args.register, sampling=args.sampling)
    except (ValueError, LookupError) as exc:
        parser.error(str(exc))
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "comparison.json").write_bytes(comparison_bytes(comparison))
    table = render_markdown(comparison)
    (args.out / "comparison.md").write_text(table, encoding="utf-8", newline="\n")
    print(table)
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
