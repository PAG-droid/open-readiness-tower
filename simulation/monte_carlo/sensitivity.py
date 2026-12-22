"""One-at-a-time sensitivity of days-to-milestone to each registered distribution.

    python simulation/monte_carlo/sensitivity.py --arm simulation/fixtures/monte_carlo/arm_4_nodes.json \\
        --n 56 --base-seed 7

For every distribution-valued parameter the run uses (scenario axes, partner
archetypes, activity durations), the parameter is pinned at its 10th and then
its 90th percentile and the Monte-Carlo is re-run on the same replicates. A
pinned distribution still consumes its draws, so every other draw keeps its
common random number. A parameter the model does not read therefore shows a
swing of exactly zero.

Rows are ranked by the swing in weighted p50 days-to-first-GMP-lot (tornado
order). Each row carries its register calibration status and a confidence
flag: ``drives_low_confidence`` when a parameter not calibrated against pilot
summaries moves the p50 by at least ``--influence-days``. An output resting on
such a parameter is low-confidence by construction (design Part VI sections 6.4
and 7.3 item 3); it stops being ``low`` only when every influential parameter
is ``calibrated_against_pilot`` (``docs/calibration-contract.md``). The drivers,
in tornado order, are the order in which to calibrate.
Scalar probabilities, weight tables and structural settings are registered but
not varied here. Everything is synthetic and simulated.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
from pathlib import Path
import sys
from typing import Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import TypeAdapter  # noqa: E402

from open_readiness_schemas.outbreak import ScenarioAxes  # noqa: E402
from open_readiness_schemas.partners import PartnerArchetype  # noqa: E402
from open_readiness_schemas.simulation import Dist, RandomStreams  # noqa: E402
from services.constraint_solver.critical_path import ActivityGraph  # noqa: E402
from simulation.monte_carlo import metrics  # noqa: E402
from simulation.monte_carlo.run_mc import PRIMARY_MILESTONE, ArmConfig, load_arm, run_experiment  # noqa: E402
from simulation.register.check import (  # noqa: E402
    Register,
    collect_parameters,
    load_register,
    require_registered,
)
from simulation.scenarios.generator import load_axes  # noqa: E402
from simulation.twin.attestation import load_config  # noqa: E402
from simulation.twin.des import load_graph, load_twin_config  # noqa: E402
from simulation.twin.federation import load_archetypes  # noqa: E402

DIST = TypeAdapter(Dist)
QUANTILE_SAMPLES = 4000
LOW_Q, HIGH_Q = 0.10, 0.90


def quantiles(dist: dict, pid: str) -> Tuple[float, float]:
    """Empirical P10 and P90 from a fixed stream, so they never depend on the base seed."""
    model = DIST.validate_python(dist)
    rng = RandomStreams(0, 0).stream(f"sensitivity:{pid}")
    draws = sorted(float(model.sample(rng)) for _ in range(QUANTILE_SAMPLES))
    return draws[int(LOW_Q * (QUANTILE_SAMPLES - 1))], draws[int(HIGH_Q * (QUANTILE_SAMPLES - 1))]


def _pin(dist: dict, value: float) -> dict:
    return {"dist": "pinned", "value": value, "of": dist}


def _set(tree: dict, path: Sequence[str], value: object) -> dict:
    out = copy.deepcopy(tree)
    node = out
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return out


def pinned_inputs(pid: str, value: float, axes: ScenarioAxes, archetypes: Dict[str, PartnerArchetype],
                  graph: ActivityGraph) -> Tuple[ScenarioAxes, Dict[str, PartnerArchetype], ActivityGraph]:
    """Copies of the inputs with one parameter pinned."""
    parts = pid.split(".")
    if parts[0] == "axes":
        tree = axes.model_dump(mode="json", by_alias=True)
        node = tree
        for key in parts[1:]:
            node = node[key]
        axes = ScenarioAxes.model_validate(_set(tree, parts[1:], _pin(node, value)))
    elif parts[0] == "archetype":
        name, path = parts[1], parts[2:]
        tree = archetypes[name].model_dump(mode="json", by_alias=True)
        node = tree
        for key in path:
            node = node[key]
        archetypes = dict(archetypes)
        archetypes[name] = PartnerArchetype.model_validate(_set(tree, path, _pin(node, value)))
    elif parts[0] == "graph" and parts[-1] == "duration":
        activity_id = parts[2]
        tree = graph.model_dump(mode="json", by_alias=True)
        for activity in tree["activities"]:
            if activity["activity_id"] == activity_id:
                activity["duration"] = _pin(activity["duration"], value)
        graph = ActivityGraph.model_validate(tree)
    else:
        raise ValueError(f"cannot pin {pid}")
    return axes, archetypes, graph


def confidence_flag(swing: Optional[float], calibration: str, influence_days: float) -> str:
    """Row flag. Only ``calibrated_against_pilot`` (a register entry with a validated calibration record)
    clears ``drives_low_confidence``; an expert review is not a calibration against data."""
    if swing == 0:
        return "no_measurable_effect"
    if swing is None or swing >= influence_days:
        return "influential" if calibration == "calibrated_against_pilot" else "drives_low_confidence"
    return "minor"


def output_confidence(rows: Sequence[dict], milestone: str, influence_days: float) -> dict:
    """``low`` while any influential parameter is not calibrated against pilot summaries. The drivers,
    in tornado order, are the calibration priority: calibrate the first one first."""
    drivers = [r["parameter"] for r in rows if r["confidence_flag"] == "drives_low_confidence"]
    calibrated = [r["parameter"] for r in rows if r["confidence_flag"] == "influential"]
    if drivers:
        return {"level": "low",
                "reason": f"{milestone} moves by at least {influence_days} d under {len(drivers)} uncalibrated "
                          "parameter(s)",
                "drivers": drivers}
    if calibrated:
        return {"level": "influential_parameters_calibrated",
                "reason": f"every parameter moving {milestone} by at least {influence_days} d is calibrated "
                          "against pilot summaries; the validation protocol (design VI 7.3) still applies",
                "drivers": []}
    return {"level": "not_assessed",
            "reason": "no uncalibrated parameter moved the p50 beyond the influence threshold",
            "drivers": []}


def _summary(report: dict, milestone: str) -> dict:
    d = report["arms"][0]["metrics"][milestone]
    return {"p50": d["p50"], "p90": d["p90"], "fraction_within_window": d["fraction_within_window"]}


def _swing(base: Optional[float], low: Optional[float], high: Optional[float]) -> Optional[float]:
    """Spread of p50 across base, low and high; ``None`` if a censored quantile is involved."""
    values = [base, low, high]
    if any(v is None for v in values):
        return None
    return metrics.rnd(max(values) - min(values))


def run_sensitivity(arm: ArmConfig, base_seed: int, n: int, *, only: Sequence[str] = (),
                    influence_days: float = 2.0, register: Optional[Register] = None,
                    milestone: Optional[str] = None) -> dict:
    axes, twin, att = load_axes(), load_twin_config(), load_config()
    graph = load_graph(twin.graph)
    library = load_archetypes()
    used = sorted({a for t in arm.tranches for a, c in t.items() if c > 0})
    params = collect_parameters(axes, {a: library[a] for a in used}, graph, twin, att)
    register = register or load_register()
    require_registered(register, params)
    entries = register.by_id()
    varied = [p for p in params.values() if p.distribution is not None and (not only or p.id in only)]
    unknown = sorted(set(only) - {p.id for p in params.values() if p.distribution is not None})
    if unknown:
        raise ValueError(f"not a registered distribution used by this arm: {unknown}")

    common = dict(sampling="stratified", early_stop=False, axes=axes, twin=twin, att=att)
    baseline, _ = run_experiment([arm], base_seed, n, archetypes=library, graph=graph, register=register, **common)
    milestone = milestone or baseline["config"]["primary_milestone"]
    if milestone not in graph.milestones:
        raise ValueError(f"unknown milestone {milestone!r}; choose from {sorted(graph.milestones)}")
    base = _summary(baseline, milestone)

    rows: List[dict] = []
    for param in varied:
        low_value, high_value = quantiles(param.distribution, param.id)
        results = {}
        for tag, value in (("low", low_value), ("high", high_value)):
            a, lib, g = pinned_inputs(param.id, value, axes, library, graph)
            report, _ = run_experiment([arm], base_seed, n, archetypes=lib, graph=g, check_register=False,
                                       **dict(common, axes=a))
            results[tag] = _summary(report, milestone)
        swing = _swing(base["p50"], results["low"]["p50"], results["high"]["p50"])
        calibration = entries[param.id].calibration
        flag = confidence_flag(swing, calibration, influence_days)
        rows.append({
            "parameter": param.id,
            "calibration": calibration,
            "pinned_low": metrics.rnd(low_value, 4),
            "pinned_high": metrics.rnd(high_value, 4),
            "low": results["low"],
            "high": results["high"],
            "p50_swing_days": swing,
            "confidence_flag": flag,
        })
    rows.sort(key=lambda r: (-(math.inf if r["p50_swing_days"] is None else r["p50_swing_days"]), r["parameter"]))
    not_varied = sorted(p.id for p in params.values() if p.distribution is None)
    return {
        "label": metrics.LABEL,
        "provenance": "simulated",
        "rests_on_synthetic_nodes": True,
        "method": "one-at-a-time: each distribution pinned at its P10 and P90 with common random numbers",
        "arm": arm.name,
        "base_seed": base_seed,
        "replicates": baseline["config"]["replicates_run"],
        "milestone": milestone,
        "influence_days": influence_days,
        "register_sha256": register.sha256(),
        "baseline": base,
        "output_confidence": output_confidence(rows, milestone, influence_days),
        "tornado": rows,
        "not_varied": {"reason": "registered but not a distribution (weights, probabilities, structure)",
                       "parameters": not_varied},
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="One-at-a-time sensitivity over registered distributions")
    parser.add_argument("--arm", type=Path, required=True)
    parser.add_argument("--n", type=int, default=56, help="replicates per run (rounded up to whole batches)")
    parser.add_argument("--base-seed", type=int, required=True)
    parser.add_argument("--only", nargs="+", default=(), metavar="PARAMETER_ID")
    parser.add_argument("--influence-days", type=float, default=2.0)
    parser.add_argument("--milestone", help=f"milestone to rank on (default {PRIMARY_MILESTONE})")
    parser.add_argument("--register", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts/monte-carlo/sensitivity.json")
    args = parser.parse_args(argv)
    try:
        result = run_sensitivity(load_arm(args.arm), args.base_seed, args.n, only=args.only,
                                 influence_days=args.influence_days, milestone=args.milestone,
                                 register=load_register(args.register) if args.register else None)
    except ValueError as exc:
        parser.error(str(exc))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(metrics.LABEL)
    print(f"  {result['milestone']} baseline p50 {result['baseline']['p50']} d, {result['replicates']} replicates; "
          f"output confidence: {result['output_confidence']['level']}")
    for row in result["tornado"][:15]:
        print(f"  {row['p50_swing_days']!s:>7} d  {row['confidence_flag']:<22} {row['parameter']}")
    rest = len(result["tornado"]) - 15
    if rest > 0:
        print(f"  ... {rest} more in {args.out}")
    print("Illustrative only: not a forecast, not real capacity, no authorization.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
