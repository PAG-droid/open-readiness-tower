"""Weighted, censoring-aware summaries for the Monte-Carlo runner.

Every replicate carries a weight (its stratum's probability divided by the
replicates drawn in that stratum, or 1/N under simple sampling). A milestone not
reached by the horizon is right-censored: it counts in the denominators, and a
quantile falling in the censored mass is reported as ``null`` with the horizon
it lies beyond, never as a number. Everything summarised here is simulated.
"""

from __future__ import annotations

from collections import defaultdict
import math
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

LABEL = "SYNTHETIC / ILLUSTRATIVE / provenance: simulated"
QUANTILES = (("p10", 0.10), ("p50", 0.50), ("p90", 0.90))


def rnd(value: Optional[float], digits: int = 3) -> Optional[float]:
    """Round for a stable report; -0.0 becomes 0.0."""
    if value is None:
        return None
    out = round(float(value), digits)
    return 0.0 if out == 0 else out


def weighted_quantile(pairs: Sequence[Tuple[float, float]], q: float) -> float:
    """Smallest value whose cumulative weight reaches ``q`` of the total. ``inf`` marks censoring."""
    if not pairs:
        raise ValueError("no values")
    total = math.fsum(w for _, w in pairs)
    target = q * total
    running = 0.0
    ordered = sorted(pairs, key=lambda p: p[0])
    for value, weight in ordered:
        running += weight
        if running >= target - 1e-12:
            return value
    return ordered[-1][0]


def duration_summary(values: Sequence[Optional[float]], weights: Sequence[float], horizon: int,
                     window_days: int, bin_days: int = 10) -> dict:
    """Distribution of a days-to-milestone metric; ``None`` means not reached by ``horizon``."""
    pairs = [(math.inf if v is None else float(v), w) for v, w in zip(values, weights)]
    total = math.fsum(weights)
    out: dict = {"label": LABEL, "horizon_day": horizon, "replicates": len(pairs)}
    censored = []
    for name, q in QUANTILES:
        value = weighted_quantile(pairs, q)
        if math.isinf(value):
            out[name] = None
            censored.append(name)
        else:
            out[name] = rnd(value)
    out["censored_quantiles"] = censored
    out["fraction_within_window"] = rnd(math.fsum(w for v, w in pairs if v <= window_days) / total, 4)
    out["fraction_not_reached_by_horizon"] = rnd(math.fsum(w for v, w in pairs if math.isinf(v)) / total, 4)
    bins: Dict[str, float] = {}
    for low in range(0, horizon, bin_days):
        high = min(low + bin_days, horizon)
        share = math.fsum(w for v, w in pairs if low <= v < high or (high == horizon and v == horizon))
        bins[f"{low}-{high}"] = rnd(share / total, 4)
    bins[f">{horizon}"] = out["fraction_not_reached_by_horizon"]
    out["histogram"] = {"bin_days": bin_days, "weighted_share": bins}
    return out


def frequency(sets: Sequence[Iterable[str]], weights: Sequence[float]) -> Dict[str, float]:
    """Weighted share of replicates in which each key appears (at most once per replicate)."""
    total = math.fsum(weights)
    acc: Dict[str, List[float]] = defaultdict(list)
    for keys, w in zip(sets, weights):
        for key in sorted(set(keys)):
            acc[key].append(w)
    rows = {k: rnd(math.fsum(ws) / total, 4) for k, ws in acc.items()}
    return dict(sorted(rows.items(), key=lambda kv: (-kv[1], kv[0])))


def count_summary(counts: Sequence[int], weights: Sequence[float]) -> dict:
    total = math.fsum(weights)
    dist: Dict[int, float] = defaultdict(float)
    for c, w in zip(counts, weights):
        dist[int(c)] += w
    return {
        "label": LABEL,
        "mean": rnd(math.fsum(c * w for c, w in zip(counts, weights)) / total),
        "max": max(counts) if counts else 0,
        "weighted_share": {str(k): rnd(v / total, 4) for k, v in sorted(dist.items())},
    }


def paired_difference(base: Sequence[Optional[float]], other: Sequence[Optional[float]],
                      weights: Sequence[float]) -> dict:
    """Per-replicate difference ``other - base`` under common random numbers.

    Replicates where only one arm reached the milestone are counted separately,
    not given a number.
    """
    if len(base) != len(other):
        raise ValueError("arms must share replicates")
    both = [(o - b, w) for b, o, w in zip(base, other, weights) if b is not None and o is not None]
    reach_changed = sum(1 for b, o in zip(base, other) if (b is None) != (o is None))
    differing = sum(1 for d, _ in both if abs(d) > 1e-9) + reach_changed
    out = {
        "label": LABEL,
        "replicates": len(base),
        "replicates_differing": differing,
        "replicates_reachability_changed": reach_changed,
        "mean_difference_days": None,
        "std_error_days": None,
    }
    if both:
        wsum = math.fsum(w for _, w in both)
        mean = math.fsum(d * w for d, w in both) / wsum
        var = math.fsum(w * (d - mean) ** 2 for d, w in both) / wsum
        out["mean_difference_days"] = rnd(mean)
        out["std_error_days"] = rnd(math.sqrt(var / len(both)))
    return out


def fraction_summary(values: Sequence[Optional[float]], weights: Sequence[float], bins: int = 10) -> dict:
    """Weighted mean, quantiles and histogram of a per-replicate fraction in [0, 1].

    ``None`` (the fraction is undefined in that replicate) is left out and counted.
    """
    pairs = [(float(v), w) for v, w in zip(values, weights) if v is not None]
    out: dict = {"label": LABEL, "replicates": len(values),
                 "replicates_undefined": sum(1 for v in values if v is None)}
    if not pairs:
        out.update({"mean": None, "p10": None, "p50": None, "p90": None, "histogram": None})
        return out
    total = math.fsum(w for _, w in pairs)
    out["mean"] = rnd(math.fsum(v * w for v, w in pairs) / total, 4)
    for name, q in QUANTILES:
        out[name] = rnd(weighted_quantile(pairs, q), 4)
    shares: Dict[str, float] = {}
    for i in range(bins):
        low, high = i / bins, (i + 1) / bins
        share = math.fsum(w for v, w in pairs if low <= v < high or (i == bins - 1 and v == 1.0))
        shares[f"{low:.1f}-{high:.1f}"] = rnd(share / total, 4)
    out["histogram"] = {"bin_width": 1 / bins, "weighted_share": shares}
    return out


def quantity_summary(values: Sequence[float], weights: Sequence[float]) -> dict:
    """Weighted mean, quantiles and zero share of a non-negative per-replicate quantity (no censoring)."""
    pairs = [(float(v), w) for v, w in zip(values, weights)]
    if not pairs:
        raise ValueError("no values")
    total = math.fsum(w for _, w in pairs)
    out: dict = {"label": LABEL, "replicates": len(pairs),
                 "mean": rnd(math.fsum(v * w for v, w in pairs) / total)}
    for name, q in QUANTILES:
        out[name] = rnd(weighted_quantile(pairs, q))
    out["share_zero"] = rnd(math.fsum(w for v, w in pairs if v == 0) / total, 4)
    out["max"] = rnd(max(v for v, _ in pairs))
    return out


def paired_quantity_difference(base: Sequence[float], other: Sequence[float], weights: Sequence[float]) -> dict:
    """Weighted mean per-replicate difference ``other - base`` of a quantity under common random numbers."""
    if len(base) != len(other):
        raise ValueError("arms must share replicates")
    diffs = [(o - b, w) for b, o, w in zip(base, other, weights)]
    out = {"label": LABEL, "replicates": len(base),
           "replicates_differing": sum(1 for d, _ in diffs if abs(d) > 1e-9),
           "mean_difference": None, "std_error": None}
    if diffs:
        wsum = math.fsum(w for _, w in diffs)
        mean = math.fsum(d * w for d, w in diffs) / wsum
        var = math.fsum(w * (d - mean) ** 2 for d, w in diffs) / wsum
        out["mean_difference"] = rnd(mean)
        out["std_error"] = rnd(math.sqrt(var / len(diffs)))
    return out


def not_modelled(reason: str) -> dict:
    return {"label": LABEL, "status": "not_modelled", "reason": reason}


def tail_quantiles(values: Sequence[Optional[float]], weights: Sequence[float]) -> Tuple[float, float]:
    """(p50, p90) with ``inf`` for censored, for the convergence check."""
    pairs = [(math.inf if v is None else float(v), w) for v, w in zip(values, weights)]
    return weighted_quantile(pairs, 0.5), weighted_quantile(pairs, 0.9)


def stable(a: Tuple[float, float], b: Tuple[float, float], tolerance: float) -> bool:
    for x, y in zip(a, b):
        if math.isinf(x) or math.isinf(y):
            if not (math.isinf(x) and math.isinf(y)):
                return False
        elif abs(x - y) > tolerance:
            return False
    return True


__all__ = [
    "LABEL",
    "count_summary",
    "duration_summary",
    "fraction_summary",
    "frequency",
    "not_modelled",
    "paired_difference",
    "paired_quantity_difference",
    "quantity_summary",
    "rnd",
    "stable",
    "tail_quantiles",
    "weighted_quantile",
]
