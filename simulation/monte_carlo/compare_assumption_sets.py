"""Compare the default assumptions with an opt-in alternative assumption set, under common random numbers.

    python simulation/monte_carlo/compare_assumption_sets.py --n 280 --base-seed 7

Runs the Monte-Carlo experiment over the same arms (default: the three
fixtures in ``simulation/fixtures/monte_carlo/``) first with the default
fixtures, exactly as ``run_mc.py`` does (early stopping on, so the default
figures are the published ones), then under the assumption set (default
``pandemic_observed``) over exactly the replicates the default run used, then
once per patch group of the set alone. Changing a distribution's parameters
within its family consumes the same random numbers, so every run shares
scenarios, federations and draws; the script checks that the replicates match
and refuses to report otherwise.

Per arm and run it reports the first-GMP-lot p50/p90, the share within the
100-day window, illustrative doses by day 100, and an illustrative
"dossier plus review" figure: the network model's EUA-dossier day plus the
bound site's sampled ``review_time_days``. The network model itself does not
consume review time, so this post-hoc figure is the only place a review-time
assumption shows. Paired differences against the default follow, and the
per-group runs say which patched parameters drive the difference.

``comparison.json`` is a pure function of the inputs (same seed, same bytes).
Everything is synthetic, illustrative, uncalibrated and simulated. An
assumption set informs priors and calibrates nothing; this output is not a
forecast for any real programme and authorizes nothing.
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

from open_readiness_schemas.simulation import RandomStreams  # noqa: E402
from simulation.assumption_sets.overlay import AssumptionSet, apply, load_assumption_set  # noqa: E402
from simulation.monte_carlo import metrics  # noqa: E402
from simulation.monte_carlo.run_mc import ArmConfig, compose_arm, load_arm, run_experiment  # noqa: E402
from simulation.register.check import load_register  # noqa: E402
from simulation.twin.des import load_graph, load_twin_config  # noqa: E402
from simulation.twin.federation import load_archetypes, sample_parameters  # noqa: E402

ARMS_DIR = ROOT / "simulation/fixtures/monte_carlo"
DEFAULT_ARMS = (ARMS_DIR / "arm_4_nodes.json", ARMS_DIR / "arm_4_plus_20_nodes.json",
                ARMS_DIR / "arm_4_plus_20_gated.json")
DEFAULT_SET = "pandemic_observed"
DOSSIER = "days_to_eua_dossier"
NOTICE = ("Synthetic, illustrative and uncalibrated. The default assumptions represent a 100 Days Mission design "
          "aspiration; the alternative set is an opt-in prior informed by published accounts of an earlier pandemic "
          "response. It informs priors and calibrates nothing. Not a forecast, not real capacity, authorizes nothing.")
REVIEW_DEFINITION = ("per replicate, the network model's EUA-dossier day plus the sampled review_time_days of the "
                     "bound drug-substance site's archetype; the network model does not otherwise consume review "
                     "time. Null when no dossier is reached by the horizon. Illustrative only")


def _fingerprint(arm_report: dict) -> List[list]:
    return [[r["replicate"], r["stratum"], r["scenario_id"], r["offline_on_day0"]] for r in arm_report["replicates"]]


def _quantiles(values: Sequence[Optional[float]], weights: Sequence[float]) -> Dict[str, Optional[float]]:
    p50, p90 = metrics.tail_quantiles(values, weights)
    return {"p50": None if math.isinf(p50) else metrics.rnd(p50), "p90": None if math.isinf(p90) else metrics.rnd(p90)}


def dossier_plus_review(arm: ArmConfig, arm_report: dict, library: dict, base_seed: int) -> List[Optional[float]]:
    """Per replicate: EUA-dossier day plus the bound site's review-time draw (same streams as the run)."""
    out: List[Optional[float]] = []
    for row in arm_report["replicates"]:
        dossier, site = row["milestones"].get(DOSSIER), row["site_node"]
        if dossier is None or site is None:
            out.append(None)
            continue
        streams = RandomStreams(base_seed, row["replicate"])
        node = next(n for n in compose_arm(arm, library, streams) if n.id == site)
        out.append(dossier + sample_parameters(node, streams).review_time_days)
    return out


def summarise(arm: ArmConfig, arm_report: dict, library: dict, base_seed: int, primary: str) -> dict:
    m = arm_report["metrics"]
    weights = [r["weight"] for r in arm_report["replicates"]]
    doses = m["doses_by_day_100"]
    review = dossier_plus_review(arm, arm_report, library, base_seed)
    return {
        "first_lot_p50": m[primary]["p50"], "first_lot_p90": m[primary]["p90"],
        "share_within_window": m[primary]["fraction_within_window"],
        "doses_by_day_100_p50": doses.get("p50"), "doses_by_day_100_mean": doses.get("mean"),
        "dossier_plus_review": _quantiles(review, weights),
        "_review": review,  # dropped before output
    }


def paired(base: dict, other: dict, base_report: dict, other_report: dict, primary: str) -> dict:
    weights = [r["weight"] for r in base_report["replicates"]]
    first = metrics.paired_difference([r["milestones"][primary] for r in base_report["replicates"]],
                                      [r["milestones"][primary] for r in other_report["replicates"]], weights)
    doses = metrics.paired_quantity_difference([r["doses_by_day_100"] for r in base_report["replicates"]],
                                               [r["doses_by_day_100"] for r in other_report["replicates"]], weights)
    review = metrics.paired_difference(base["_review"], other["_review"], weights)
    return {"first_lot_mean_difference_days": first["mean_difference_days"],
            "first_lot_std_error_days": first["std_error_days"],
            "first_lot_reachability_changed": first["replicates_reachability_changed"],
            "doses_by_day_100_mean_difference": doses["mean_difference"],
            "dossier_plus_review_mean_difference_days": review["mean_difference_days"]}


def compare(arms: Sequence[ArmConfig], base_seed: int, n: int, aset: AssumptionSet,
            register_path: Optional[Path] = None, sampling: str = "stratified") -> dict:
    """Run the default, the full set and each patch group alone; return the deterministic comparison."""
    register = load_register(register_path) if register_path else None
    default_lib = load_archetypes()
    graph = load_graph(load_twin_config().graph)
    base, _ = run_experiment(arms, base_seed, n, sampling=sampling, register=register)
    replicates = base["config"]["replicates_run"]
    variants = {"all": aset}
    variants.update({f"only:{g}": aset.subset([g]) for g in aset.groups()})
    reports = {name: run_experiment(arms, base_seed, replicates, sampling=sampling, early_stop=False,
                                    register=register, assumption_set=v)[0] for name, v in variants.items()}
    for name, report in reports.items():  # common random numbers: the same scenarios in the same order
        for b_arm, o_arm in zip(base["arms"], report["arms"]):
            if _fingerprint(b_arm) != _fingerprint(o_arm):
                raise RuntimeError(f"variant {name} ran different replicates from the default in arm {b_arm['name']}")
    cfg = base["config"]
    primary = cfg["primary_milestone"]
    results: Dict[str, dict] = {}
    drivers: Dict[str, dict] = {}
    for i, arm in enumerate(arms):
        b_report = base["arms"][i]
        b = summarise(arm, b_report, default_lib, base_seed, primary)
        entry = {"default": b}
        for name, variant in variants.items():
            library, _ = apply(variant, default_lib, graph)
            o_report = reports[name]["arms"][i]
            o = summarise(arm, o_report, library, base_seed, primary)
            o["versus_default"] = paired(b, o, b_report, o_report, primary)
            if name == "all":
                entry[aset.name] = o
            else:
                drivers.setdefault(arm.name, {})[name.split(":", 1)[1]] = dict(
                    o["versus_default"], patched_parameters=reports[name]["config"]["assumption_set"][
                        "patched_parameters"])
        for value in list(entry.values()):
            value.pop("_review", None)
        results[arm.name] = entry
    return {
        "label": metrics.LABEL,
        "provenance": "simulated",
        "rests_on_synthetic_nodes": True,
        "notice": NOTICE,
        "config": {
            "base_seed": base_seed, "replicates_per_arm": replicates, "sampling": cfg["sampling"],
            "default_early_stop": True, "default_converged": cfg["converged"],
            "assumption_set": reports["all"]["config"]["assumption_set"],
            "assumption_set_converged": reports["all"]["config"]["converged"],
            "arms": [a.name for a in arms], "primary_milestone": primary, "window_days": cfg["window_days"],
            "horizon_day": cfg["twin"]["until_day"], "register_sha256": base["register"].get("sha256"),
            "common_random_numbers": True, "dossier_plus_review_definition": REVIEW_DEFINITION,
            "drivers_definition": ("each patch group of the set applied alone over the same replicates; paired "
                                   "differences against the default (other minus default)"),
        },
        "confidence": base["confidence"],
        "results": results,
        "drivers": drivers,
    }


def comparison_bytes(comparison: dict) -> bytes:
    return (json.dumps(comparison, indent=2, sort_keys=True) + "\n").encode("utf-8")


def render_markdown(comparison: dict) -> str:
    cfg = comparison["config"]
    w, name = cfg["window_days"], cfg["assumption_set"]["name"]

    def fmt(v):
        return "beyond horizon" if v is None else f"{v:g}"

    lines = [f"# Default versus {name} assumptions ({metrics.LABEL})", "", comparison["notice"], "",
             f"Base seed {cfg['base_seed']}, {cfg['replicates_per_arm']} replicates per arm (the default run's "
             f"converged set; {cfg['sampling']} sampling), common random numbers. Confidence: "
             f"{comparison['confidence']['level']}.", ""]
    head = ["Arm", "Assumptions", "First GMP lot p50 (d)", "p90 (d)", f"Share within {w} d",
            f"Doses by day {w} p50", f"Doses by day {w} mean", "Dossier + review p50 (d)",
            "First lot vs default (mean d)"]
    lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for arm in cfg["arms"]:
        for label in ("default", name):
            r = comparison["results"][arm][label]
            diff = r.get("versus_default", {}).get("first_lot_mean_difference_days")
            lines.append("| " + " | ".join([arm, label, fmt(r["first_lot_p50"]), fmt(r["first_lot_p90"]),
                                            fmt(r["share_within_window"]), fmt(r["doses_by_day_100_p50"]),
                                            fmt(r["doses_by_day_100_mean"]), fmt(r["dossier_plus_review"]["p50"]),
                                            "" if label == "default" else fmt(diff)]) + " |")
    lines += ["", "Drivers: each patch group alone, paired against the default (mean differences).", ""]
    head = ["Arm", "Patch group", "First lot (d)", "Reachability changed", f"Doses by day {w}",
            "Dossier + review (d)"]
    lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for arm in cfg["arms"]:
        for group, d in sorted(comparison["drivers"][arm].items()):
            lines.append("| " + " | ".join([arm, group, fmt(d["first_lot_mean_difference_days"]),
                                            str(d["first_lot_reachability_changed"]),
                                            fmt(d["doses_by_day_100_mean_difference"]),
                                            fmt(d["dossier_plus_review_mean_difference_days"])]) + " |")
    lines += ["", "Illustrative only: not a forecast, not real capacity, calibrates nothing, no authorization.", ""]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare default assumptions with an opt-in assumption set "
                                                 "(synthetic, illustrative)")
    parser.add_argument("--n", type=int, required=True, help="maximum replicates per arm for the default run")
    parser.add_argument("--base-seed", type=int, required=True)
    parser.add_argument("--set", default=DEFAULT_SET, help=f"assumption set (default {DEFAULT_SET})")
    parser.add_argument("--arm", type=Path, action="append", help="arm config JSON; repeat (default: the three "
                                                                   "fixtures in simulation/fixtures/monte_carlo)")
    parser.add_argument("--sampling", choices=["stratified", "simple"], default="stratified")
    parser.add_argument("--register", type=Path, help="simulation register (default simulation/register/register.json)")
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts/assumption-set-comparison")
    args = parser.parse_args(argv)
    try:
        arms = [load_arm(p) for p in (args.arm or DEFAULT_ARMS)]
        comparison = compare(arms, args.base_seed, args.n, load_assumption_set(args.set),
                             register_path=args.register, sampling=args.sampling)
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
