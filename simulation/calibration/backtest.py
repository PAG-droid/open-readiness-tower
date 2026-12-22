"""Calibration backtest harness over synthetic 'pilot' summaries (design Part VI section 7.3 item 2).

    python simulation/calibration/backtest.py
    python simulation/calibration/backtest.py --cases simulation/fixtures/calibration/backtest_cases.json \\
        --out artifacts/calibration/backtest.json --records-dir artifacts/calibration/records

For each case in the fixture:

1. **Generate.** Draw observations from the case's *hidden truth* (a synthetic
   distribution the fit never sees) on named random streams, and reduce each
   period's draws at once to a ``CalibrationSummarySet``
   (``simulation/calibration/contract.py``): sample size, mean, standard
   deviation and quantiles. The draws themselves are never kept or written, as
   a partner would never share them. Each set is signed with the synthetic
   site's key and verified against the synthetic key registry before use.
2. **Fit.** Pool the fit-period summaries (exact pooled mean and standard
   deviation; sample-size-weighted quantiles) and fit the parameter's
   *registered* family by a documented simple method:

   - lognormal: quantile matching, ``mu = ln p50``,
     ``sigma = (ln p90 - ln p10) / (2 z0.9)``;
   - beta: method of moments; poisson: ``lambda = mean``;
     geometric: ``p = 1 / (1 + mean)``; uniform: ``mean +/- sqrt(3) sd``;
   - triangular: no method yet (refused, not guessed).
3. **Backtest without refitting.** Sample the fitted distribution exactly as
   the simulator does (``Dist.sample`` on a named stream), compute the same
   statistics, and compare each with every held-out set: a statistic passes
   when it lies within the fixture's relative band. A case passes when every
   checked statistic of every held-out set passes.

A passing case yields a ``CalibrationRecord`` that the register would accept;
a failing case yields none. The report also ranks the cases' parameters with
the one-at-a-time sensitivity analysis, which says which to calibrate first.

Everything here is synthetic. It shows the method, not that any registered
value is right: no real calibration data exists in this repository.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, time, timedelta, timezone
import json
import math
from pathlib import Path
from statistics import NormalDist
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from pydantic import TypeAdapter  # noqa: E402

from open_readiness_schemas.simulation import BaseDist, RandomStreams  # noqa: E402
from services.connector_contract.signatures import verify_signature  # noqa: E402
from simulation.calibration.contract import (  # noqa: E402
    Attestation,
    CalibrationRecord,
    CalibrationSummarySet,
    HeldOutBacktest,
    ParameterMapping,
    Period,
    ProcessDefinition,
    SummaryStatistics,
    distribution_of,
)
from simulation.twin.signing_keys import SyntheticKeyring, synthetic_registry  # noqa: E402

LABEL = "SYNTHETIC / ILLUSTRATIVE / provenance: simulated"
DEFAULT_CASES = ROOT / "simulation/fixtures/calibration/backtest_cases.json"
DEFAULT_ARM = ROOT / "simulation/fixtures/monte_carlo/arm_4_nodes.json"
DIST = TypeAdapter(BaseDist)
QUANTILES = (("p10", 0.10), ("p50", 0.50), ("p90", 0.90))
Z90 = NormalDist().inv_cdf(0.90)
DIGITS = 4
ATTESTATION_LAG_DAYS = 14


def rnd(value: float, digits: int = DIGITS) -> float:
    out = round(float(value), digits)
    return 0.0 if out == 0 else out


# -- summaries -----------------------------------------------------------------------
def _quantile(sorted_values: Sequence[float], q: float) -> float:
    """Linear interpolation between order statistics (Hyndman-Fan type 7)."""
    h = (len(sorted_values) - 1) * q
    lo = math.floor(h)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (h - lo) * (sorted_values[hi] - sorted_values[lo])


def summarise(values: Sequence[float]) -> Dict[str, Any]:
    """Sample size, mean, standard deviation (n - 1) and P10/P50/P90 of a sample."""
    if len(values) < 2:
        raise ValueError("a summary needs at least two values")
    xs = sorted(float(v) for v in values)
    mean = math.fsum(xs) / len(xs)
    sd = math.sqrt(math.fsum((x - mean) ** 2 for x in xs) / (len(xs) - 1))
    return {"n": len(xs), "mean": mean, "sd": sd, "quantiles": {k: _quantile(xs, q) for k, q in QUANTILES}}


def pooled(sets: Sequence[CalibrationSummarySet]) -> Dict[str, Any]:
    """Exact pooled mean and standard deviation; quantiles averaged with sample-size weights (an approximation)."""
    n = sum(s.sample_size for s in sets)
    mean = math.fsum(s.sample_size * s.statistics.mean for s in sets) / n
    ss = math.fsum((s.sample_size - 1) * s.statistics.sd ** 2 + s.sample_size * (s.statistics.mean - mean) ** 2
                   for s in sets)
    keys = sorted(set.intersection(*(set(s.statistics.quantiles) for s in sets)))
    quantiles = {k: math.fsum(s.sample_size * s.statistics.quantiles[k] for s in sets) / n for k in keys}
    return {"n": n, "mean": mean, "sd": math.sqrt(ss / (n - 1)), "quantiles": quantiles}


# -- fitting -------------------------------------------------------------------------
FIT_METHOD = {"lognormal": "quantile_matching", "beta": "method_of_moments", "poisson": "method_of_moments",
              "geometric": "method_of_moments", "uniform": "method_of_moments"}


def fit(family: str, stats: Mapping[str, Any]) -> Dict[str, Any]:
    """Fit ``family`` to pooled summary statistics. Returns the distribution spec (rounded) and the method."""
    q, mean, sd = stats["quantiles"], stats["mean"], stats["sd"]
    if family == "lognormal":
        if not all(k in q and q[k] > 0 for k in ("p10", "p50", "p90")):
            raise ValueError("lognormal quantile matching needs positive p10, p50 and p90")
        spec = {"dist": "lognormal", "mu": rnd(math.log(q["p50"])),
                "sigma": rnd((math.log(q["p90"]) - math.log(q["p10"])) / (2 * Z90))}
    elif family == "beta":
        var = sd ** 2
        if not (0 < mean < 1 and 0 < var < mean * (1 - mean)):
            raise ValueError("beta method of moments needs 0 < mean < 1 and 0 < variance < mean (1 - mean)")
        k = mean * (1 - mean) / var - 1
        spec = {"dist": "beta", "a": rnd(mean * k), "b": rnd((1 - mean) * k)}
    elif family == "poisson":
        spec = {"dist": "poisson", "lambda": rnd(mean)}
    elif family == "geometric":
        spec = {"dist": "geometric", "p": rnd(1 / (1 + mean))}
    elif family == "uniform":
        spec = {"dist": "uniform", "low": rnd(mean - math.sqrt(3) * sd), "high": rnd(mean + math.sqrt(3) * sd)}
    else:
        raise ValueError(f"no documented fit method for the {family!r} family yet")
    DIST.validate_python(spec)
    return {"method": FIT_METHOD[family], "distribution": spec}


# -- hidden truth --------------------------------------------------------------------
def sample_truth(truth: Mapping[str, Any], rng) -> float:
    if "mixture" in truth:
        u, acc = rng.random(), 0.0
        components = truth["mixture"]
        for component in components:
            acc += component["weight"]
            if u < acc:
                return float(DIST.validate_python(component["dist"]).sample(rng))
        return float(DIST.validate_python(components[-1]["dist"]).sample(rng))
    return float(DIST.validate_python(dict(truth)).sample(rng))


def _validate_truth(truth: Mapping[str, Any]) -> None:
    if "mixture" in truth:
        weights = [c["weight"] for c in truth["mixture"]]
        if not weights or any(w <= 0 for w in weights) or abs(sum(weights) - 1) > 1e-9:
            raise ValueError("mixture weights must be positive and sum to 1")
        for component in truth["mixture"]:
            DIST.validate_python(component["dist"])
    else:
        DIST.validate_python(dict(truth))


# -- one case ------------------------------------------------------------------------
def _attested_at(period: Period) -> datetime:
    return datetime.combine(period.end + timedelta(days=ATTESTATION_LAG_DAYS), time(12), tzinfo=timezone.utc)


def summary_set(cfg: Mapping[str, Any], case: Mapping[str, Any], role: str, index: int, period: Period) -> CalibrationSummarySet:
    """Draw one period's observations from the hidden truth, reduce them to a signed summary, drop the draws."""
    set_id = f"{case['case_id']}:{role}:{index}"
    rng = RandomStreams(cfg["base_seed"], 0).stream(f"calibration:truth:{set_id}")
    stats = summarise([sample_truth(case["hidden_truth"], rng) for _ in range(cfg["observations_per_set"])])
    attested_at = _attested_at(period)
    unsigned = CalibrationSummarySet(
        set_id=set_id, site_id=case["site_id"], provenance="synthetic", rests_on_synthetic_nodes=True,
        process=ProcessDefinition.model_validate(cfg["process"]), period=period, sample_size=stats["n"],
        statistics=SummaryStatistics(mean=rnd(stats["mean"]), sd=rnd(stats["sd"]),
                                     quantiles={k: rnd(v) for k, v in stats["quantiles"].items()}),
        maps_to=[ParameterMapping(parameter_id=case["parameter_id"])],
        attestation=Attestation(attested_by=case["site_id"], attested_at=attested_at,
                                method_note="synthetic: drawn from the case's hidden truth by the backtest harness"),
    )
    signature = SyntheticKeyring(cfg["base_seed"], case["site_id"]).sign(unsigned.signed_payload(), attested_at)
    return unsigned.model_copy(update={"attestation": unsigned.attestation.model_copy(update={"signature": signature})})


def simulate(spec: Mapping[str, Any], draws: int, base_seed: int, case_id: str) -> Dict[str, Any]:
    """Sample the fitted distribution as the simulator does, on a named stream."""
    model = DIST.validate_python(dict(spec))
    rng = RandomStreams(base_seed, 0).stream(f"calibration:simulate:{case_id}")
    return summarise([float(model.sample(rng)) for _ in range(draws)])


def _stat(stats: Mapping[str, Any], name: str) -> float:
    return stats["quantiles"][name] if name in stats["quantiles"] else stats[name]


def _set_stats(s: CalibrationSummarySet) -> Dict[str, Any]:
    return {"n": s.sample_size, "mean": s.statistics.mean, "sd": s.statistics.sd, "quantiles": s.statistics.quantiles}


def run_case(cfg: Mapping[str, Any], case: Mapping[str, Any], registered_value: Any) -> Dict[str, Any]:
    _validate_truth(case["hidden_truth"])
    registered = distribution_of(registered_value)
    if registered is None:
        raise ValueError(f"{case['parameter_id']} is not a distribution-valued parameter")
    fit_sets = [summary_set(cfg, case, "fit", i, Period.model_validate(p)) for i, p in enumerate(cfg["fit_periods"])]
    held_sets = [summary_set(cfg, case, "held_out", i, Period.model_validate(p))
                 for i, p in enumerate(cfg["held_out_periods"])]
    registry = synthetic_registry(cfg["base_seed"], [case["site_id"]])
    verify_at = datetime.combine(date.fromisoformat(cfg["calibrated_on"]), time(0), tzinfo=timezone.utc)
    for s in fit_sets + held_sets:
        reasons = verify_signature(s.signed_payload(), s.attestation.signature, registry, signer=s.site_id,
                                   made_at=s.attestation.attested_at, at=verify_at)
        if reasons:
            raise ValueError(f"{s.set_id}: signature does not verify: {'; '.join(reasons)}")

    pooled_stats = pooled(fit_sets)
    fitted = fit(registered["dist"], pooled_stats)
    sim = simulate(fitted["distribution"], cfg["simulator_draws"], cfg["base_seed"], case["case_id"])
    band, names = cfg["band"]["relative"], cfg["band"]["statistics"]
    checks = []
    for s in held_sets:
        observed_stats = _set_stats(s)
        for name in names:
            observed, simulated = _stat(observed_stats, name), _stat(sim, name)
            error = abs(simulated - observed) / abs(observed) if observed else math.inf
            checks.append({"set_id": s.set_id, "statistic": name, "observed": rnd(observed),
                           "simulated": rnd(simulated), "relative_error": rnd(error),
                           "within_band": error <= band})
    verdict = "pass" if all(c["within_band"] for c in checks) else "fail"

    record = None
    if verdict == "pass":
        after = (dict(fitted["distribution"]) if "dist" in registered_value
                 else dict(registered_value, duration=fitted["distribution"]))
        record = CalibrationRecord(
            parameter_id=case["parameter_id"], provenance="synthetic", summary_sets=[s.ref() for s in fit_sets],
            method=fitted["method"], calibrated_on=date.fromisoformat(cfg["calibrated_on"]),
            fitted_distribution=fitted["distribution"], value_before=registered_value, value_after=after,
            backtest=HeldOutBacktest(held_out_sets=[s.ref() for s in held_sets], band_relative=band,
                                     statistics_checked=list(names), passed=True),
        )
    return {
        "case_id": case["case_id"],
        "description": case["description"],
        "parameter_id": case["parameter_id"],
        "site_id": case["site_id"],
        "registered_value": registered_value,
        "hidden_truth": {"spec": case["hidden_truth"],
                         "note": "synthetic; never seen by the fit, shown here so the result can be checked"},
        "summary_sets": {"fit": [json.loads(s.model_dump_json()) for s in fit_sets],
                         "held_out": [json.loads(s.model_dump_json()) for s in held_sets],
                         "signatures_verified": True},
        "fit": {"method": fitted["method"], "family": registered["dist"],
                "pooled_statistics": {"n": pooled_stats["n"], "mean": rnd(pooled_stats["mean"]),
                                      "sd": rnd(pooled_stats["sd"]),
                                      "quantiles": {k: rnd(v) for k, v in pooled_stats["quantiles"].items()}},
                "fitted_distribution": fitted["distribution"]},
        "simulated_statistics": {"draws": sim["n"], "mean": rnd(sim["mean"]), "sd": rnd(sim["sd"]),
                                 "quantiles": {k: rnd(v) for k, v in sim["quantiles"].items()}},
        "held_out_checks": checks,
        "verdict": verdict,
        "expected": case["expected"],
        "as_designed": verdict == case["expected"],
        "calibration_record": json.loads(record.model_dump_json()) if record else None,
        "calibration_record_note": ("the register would accept this record once the fixture holds value_after"
                                    if record else "no record: the fitted value failed the held-out check, so the "
                                    "parameter stays uncalibrated; revisit the distribution family"),
    }


# -- priority ------------------------------------------------------------------------
def calibration_priority(sensitivity: Mapping[str, Any], cases: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Order of calibration from the tornado, and what the output confidence would be once the passing
    cases' parameters are calibrated (status only: swings are those of the registered values)."""
    from simulation.monte_carlo.sensitivity import confidence_flag, output_confidence

    verdict = {c["parameter_id"]: c["verdict"] for c in cases}
    rows = [{"rank": i + 1, "parameter": r["parameter"], "p50_swing_days": r["p50_swing_days"],
             "confidence_flag": r["confidence_flag"], "backtest_verdict": verdict.get(r["parameter"])}
            for i, r in enumerate(sensitivity["tornado"])]
    after = []
    for r in sensitivity["tornado"]:
        calibration = "calibrated_against_pilot" if verdict.get(r["parameter"]) == "pass" else r["calibration"]
        after.append(dict(r, calibration=calibration,
                          confidence_flag=confidence_flag(r["p50_swing_days"], calibration,
                                                          sensitivity["influence_days"])))
    return {
        "method": sensitivity["method"],
        "arm": sensitivity["arm"],
        "base_seed": sensitivity["base_seed"],
        "replicates": sensitivity["replicates"],
        "milestone": sensitivity["milestone"],
        "influence_days": sensitivity["influence_days"],
        "rows": rows,
        "calibrate_first": sensitivity["output_confidence"]["drivers"],
        "output_confidence_now": sensitivity["output_confidence"],
        "output_confidence_if_passing_cases_calibrated": output_confidence(after, sensitivity["milestone"],
                                                                            sensitivity["influence_days"]),
        "note": ("Calibrate in tornado order: the parameter that moves the milestone most first. Output confidence "
                 "stays low until every influential parameter is calibrated against pilot summaries. The 'if "
                 "calibrated' line changes calibration status only; rerun the sensitivity once fixtures hold the "
                 "fitted values."),
    }


# -- the run -------------------------------------------------------------------------
def load_cases(path: Path = DEFAULT_CASES) -> Dict[str, Any]:
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    if cfg.get("synthetic_only") is not True:
        raise ValueError("backtest cases must declare synthetic_only: true")
    return cfg


def run_backtest(cfg: Mapping[str, Any], *, sensitivity_n: Optional[int] = 28, sensitivity_seed: int = 7,
                 arm: Path = DEFAULT_ARM) -> Dict[str, Any]:
    from simulation.register.check import default_parameters

    params = default_parameters()
    cases = []
    for case in cfg["cases"]:
        if case["parameter_id"] not in params:
            raise ValueError(f"{case['parameter_id']} is not a registered parameter of the default fixtures")
        cases.append(run_case(cfg, case, params[case["parameter_id"]].value))
    priority = None
    if sensitivity_n:
        from simulation.monte_carlo.run_mc import load_arm
        from simulation.monte_carlo.sensitivity import run_sensitivity

        sensitivity = run_sensitivity(load_arm(arm), sensitivity_seed, sensitivity_n,
                                      only=[c["parameter_id"] for c in cfg["cases"]])
        priority = calibration_priority(sensitivity, cases)
    return {
        "label": LABEL,
        "provenance": "simulated",
        "synthetic_only": True,
        "rests_on_synthetic_nodes": True,
        "note": ("Backtest of the calibration method on synthetic 'pilot' summaries generated from invented hidden "
                 "truths. It shows how a fit is made and checked; it does not calibrate the model. No real "
                 "calibration data exists in this repository, and the default register stays uncalibrated."),
        "method": {
            "summaries": "each period reduced at once to n, mean, sd (n-1) and P10/P50/P90 (type 7); draws discarded",
            "pooling": "exact pooled mean and sd; quantiles averaged with sample-size weights",
            "fit": {"lognormal": "quantile matching: mu = ln p50, sigma = (ln p90 - ln p10) / (2 z0.9)",
                    "beta": "method of moments", "poisson": "lambda = mean", "geometric": "p = 1 / (1 + mean)",
                    "uniform": "mean +/- sqrt(3) sd", "triangular": "not supported yet"},
            "backtest": "fitted distribution sampled as the simulator does; compared with each held-out set "
                        "without refitting",
        },
        "band": cfg["band"],
        "observations_per_set": cfg["observations_per_set"],
        "simulator_draws": cfg["simulator_draws"],
        "cases": cases,
        "all_as_designed": all(c["as_designed"] for c in cases),
        "calibration_priority": priority,
    }


def render_text(report: Mapping[str, Any]) -> str:
    lines = [report["label"], f"Calibration backtest: band +/-{report['band']['relative']:.0%} on "
             f"{', '.join(report['band']['statistics'])}; {report['observations_per_set']} synthetic observations "
             "per summary set"]
    for case in report["cases"]:
        failed = [c for c in case["held_out_checks"] if not c["within_band"]]
        lines.append(f"  {case['verdict'].upper():<4} {case['case_id']} ({case['parameter_id']}): fitted "
                     f"{json.dumps(case['fit']['fitted_distribution'], sort_keys=True)} by {case['fit']['method']}; "
                     f"{len(case['held_out_checks']) - len(failed)}/{len(case['held_out_checks'])} held-out checks "
                     f"in band; expected {case['expected']}" + ("" if case["as_designed"] else "  <-- NOT AS DESIGNED"))
        for c in failed:
            lines.append(f"         {c['set_id']} {c['statistic']}: observed {c['observed']}, simulated "
                         f"{c['simulated']} ({c['relative_error']:.0%} off)")
    priority = report["calibration_priority"]
    if priority:
        lines.append(f"  Calibrate first (sensitivity on {priority['milestone']}, {priority['replicates']} replicates):")
        for row in priority["rows"]:
            lines.append(f"    {row['rank']}. {row['parameter']}: p50 swing {row['p50_swing_days']} d, "
                         f"{row['confidence_flag']}, backtest {row['backtest_verdict']}")
        after = priority["output_confidence_if_passing_cases_calibrated"]
        lines.append(f"  Output confidence now: {priority['output_confidence_now']['level']}; with the passing "
                     f"case(s) calibrated: {after['level']}" + (f" (still driven by {', '.join(after['drivers'])})"
                                                                if after["drivers"] else ""))
    lines.append("Synthetic method demonstration only: no real calibration data, no calibrated parameter.")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backtest the calibration method on synthetic pilot summaries")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts/calibration/backtest.json")
    parser.add_argument("--records-dir", type=Path,
                        help="also write each passing case's calibration record (input to check.py --calibrate)")
    parser.add_argument("--sensitivity-n", type=int, default=28,
                        help="replicates for the calibration-priority sensitivity run; 0 skips it")
    parser.add_argument("--sensitivity-seed", type=int, default=7)
    parser.add_argument("--arm", type=Path, default=DEFAULT_ARM)
    args = parser.parse_args(argv)
    try:
        report = run_backtest(load_cases(args.cases), sensitivity_n=args.sensitivity_n,
                              sensitivity_seed=args.sensitivity_seed, arm=args.arm)
    except ValueError as exc:
        parser.error(str(exc))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes((json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    if args.records_dir:
        args.records_dir.mkdir(parents=True, exist_ok=True)
        for case in report["cases"]:
            if case["calibration_record"]:
                path = args.records_dir / f"{case['case_id']}.json"
                path.write_bytes((json.dumps(case["calibration_record"], indent=2, sort_keys=True) + "\n")
                                 .encode("utf-8"))
    print(render_text(report))
    print(f"report: {args.out}")
    return 0 if report["all_as_designed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
