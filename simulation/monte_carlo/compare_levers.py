"""Rank the opt-in levers on one seed and one replicate set (common random numbers).

    python simulation/monte_carlo/compare_levers.py                  # seed 7, n 280 (about 10 minutes)
    python simulation/monte_carlo/compare_levers.py --lever tech_transfer_slower --no-interaction
    python simulation/monte_carlo/compare_levers.py --seeds 7 11 13 17 23   # one run per base seed

Earlier comparisons each measured one opt-in lever on its own. This script puts
them side by side. It first runs the default Monte-Carlo experiment exactly as
``run_mc.py`` does (the three arm fixtures, early stopping on), so the baseline
is the published default: the ``4 + 20 nodes`` arm, first-GMP-lot p50 78.14
days at seed 7. It then reruns that arm over exactly the replicates the default
run used, changing one setting at a time:

- technology-transfer speed: the ``site_transfer_speed`` group of the
  ``pandemic_observed`` assumption set (``docs/literature-priors.md``);
- fill-finish capacity reserved in advance: 0% or 50% of fill-finish nodes,
  lead time counted from binding, and 50% counted from Day 0;
- authorisation pathway: with the authorisation step on, the
  ``regulatory_pathway`` group (compared with the step on under the default
  assumptions; its outcome is days to authorisation, not the first lot);
- site licensure (reported, not ranked): the opt-in site-licensure step, whose
  outcome is the first lot released for supply, not the first GMP lot; its
  approval-time prior rests on weak evidence (one documented case);
- competing programmes: 3 instead of 1 (``fixed_priority``);
- allocation rule at 3 programmes: ``first_ready`` and ``mission_priority``
  (compared with 3 programmes under ``fixed_priority``);
- negotiation gating and network size: the default run's other two arms
  (``4 + 20 nodes, negotiation-gated`` and ``4 nodes``).

Each row is compared with its reference row (the baseline unless stated):
first-GMP-lot p50/p90, the share of programmes with a first GMP lot within 100
days (with one programme, the share of replicates), illustrative doses by day
100, and, with the authorisation step, authorisation p50/p90 and the share
authorised within its window. Paired differences use the repository's
``metrics.paired_difference`` / ``paired_quantity_difference``; the share
change is in percentage points. Rows are ranked by the absolute change in the
share within 100 days. One optional two-way interaction (technology transfer
times 50% reservation) is reported separately.

Nothing here adds a model mechanism: every run is ``run_mc.run_experiment``
with settings that already exist. ``comparison.json`` is a pure function of the
inputs (same seed, same bytes; no timings).

With ``--seeds 7 11 13`` the comparison runs once per base seed instead and
writes ``seeds.json`` and ``seeds.md``: one row per lever and seed with the
share change (pp, with its SE) against the lever's reference row, the
baseline's first-lot p50 and share per seed, each seed's ranking (tied levers
share a competition rank) and the interaction per seed. Everything is synthetic,
illustrative, uncalibrated and simulated. Not a forecast for any real
programme; ranks nothing in the real world and authorizes nothing.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import json
from pathlib import Path
import sys
import time
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from simulation.assumption_sets.overlay import AssumptionSet, load_assumption_set  # noqa: E402
from simulation.monte_carlo import metrics  # noqa: E402
from simulation.monte_carlo.run_mc import ArmConfig, load_arm, run_experiment  # noqa: E402
from simulation.register.check import load_register  # noqa: E402
from simulation.twin.authorisation import MILESTONE as AUTHORISATION  # noqa: E402
from simulation.twin.site_licensure import LICENSURE_MILESTONE, SUPPLY_MILESTONE  # noqa: E402

ARMS_DIR = ROOT / "simulation/fixtures/monte_carlo"
DEFAULT_ARMS = (ARMS_DIR / "arm_4_nodes.json", ARMS_DIR / "arm_4_plus_20_nodes.json",
                ARMS_DIR / "arm_4_plus_20_gated.json")
BASELINE_ARM = "4 + 20 nodes"
BASELINE = "baseline"
DEFAULT_SEED = 7
DEFAULT_N = 280
ASSUMPTION_SET = "pandemic_observed"
NOTICE = ("Synthetic, illustrative and uncalibrated. Each row changes one opt-in setting of the model against a "
          "reference run over the same replicates. It shows how sensitive this model is to its own assumptions; it "
          "is not a forecast, not real capacity, not a ranking of real-world policies, and authorizes nothing.")


@dataclass(frozen=True)
class Lever:
    """One setting changed against a reference row.

    ``arm`` takes another arm of the default run instead of rerunning the baseline arm; ``update`` overrides
    ``ArmConfig`` fields of the baseline arm; ``groups`` applies those patch groups of the assumption set.
    """

    key: str
    lever: str
    setting: str
    reference: str = BASELINE
    arm: Optional[str] = None
    update: Mapping[str, object] = field(default_factory=dict)
    groups: Tuple[str, ...] = ()
    ranked: bool = True


LEVERS: Tuple[Lever, ...] = (
    Lever("tech_transfer_slower", "Technology-transfer speed",
          "site set-up steps about twice as long (pandemic_observed: site_transfer_speed)",
          groups=("site_transfer_speed",)),
    Lever("fill_finish_reserved_0", "Fill-finish capacity reserved in advance",
          "no fill-finish node pre-reserved (lead time from binding)",
          update={"fill_finish_reserved_share": 0.0}),
    Lever("fill_finish_reserved_50", "Fill-finish capacity reserved in advance",
          "half of fill-finish nodes pre-reserved (lead time from binding)",
          update={"fill_finish_reserved_share": 0.5}),
    Lever("fill_finish_reserved_50_day0", "Fill-finish capacity reserved in advance",
          "half of fill-finish nodes pre-reserved (lead time from Day 0)",
          update={"fill_finish_reserved_share": 0.5, "fill_finish_lead_time_clock": "arrival"}),
    Lever("authorisation_step", "Authorisation step (reference row)",
          "authorisation step on, default review assumptions",
          update={"authorisation_step": True}, ranked=False),
    Lever("regulatory_pathway", "Authorisation pathway",
          "review keyed to the pathway (pandemic_observed: regulatory_pathway)",
          reference="authorisation_step", update={"authorisation_step": True}, groups=("regulatory_pathway",)),
    Lever("site_licensure_step", "Site licensure (supply outcome, reported separately)",
          "site-licensure step on (lots go to supply only once the site is approved)",
          update={"site_licensure_step": True}, ranked=False),
    Lever("programmes_3", "Competing programmes",
          "3 programmes instead of 1 (fixed_priority)", update={"programmes": 3}),
    Lever("allocation_first_ready", "Allocation rule at 3 programmes",
          "first_ready instead of fixed_priority", reference="programmes_3",
          update={"programmes": 3, "allocation_policy": "first_ready"}),
    Lever("allocation_mission_priority", "Allocation rule at 3 programmes",
          "mission_priority instead of fixed_priority", reference="programmes_3",
          update={"programmes": 3, "allocation_policy": "mission_priority"}),
    Lever("negotiation_gated", "Negotiation gating",
          "only nodes that joined within the agreement window keep their sites (gated arm)",
          arm="4 + 20 nodes, negotiation-gated"),
    Lever("network_4_nodes", "Network size", "4 nodes instead of 4 + 20", arm="4 nodes"),
)
# Two-way interactions: (key, first lever, second lever); both settings at once against the baseline.
INTERACTIONS: Tuple[Tuple[str, str, str], ...] = (
    ("tech_transfer_slower+fill_finish_reserved_50", "tech_transfer_slower", "fill_finish_reserved_50"),
)


def levers_by_key() -> Dict[str, Lever]:
    return {lv.key: lv for lv in LEVERS}


def select(keys: Optional[Sequence[str]]) -> List[Lever]:
    """The named levers plus every reference row they need, in ``LEVERS`` order (all when ``keys`` is None)."""
    table = levers_by_key()
    if keys is None:
        return list(LEVERS)
    unknown = sorted(set(keys) - set(table))
    if unknown:
        raise ValueError(f"unknown levers {unknown}; choose from {sorted(table)}")
    wanted = set(keys)
    for key in list(wanted):
        ref = table[key].reference
        while ref != BASELINE:
            wanted.add(ref)
            ref = table[ref].reference
    return [lv for lv in LEVERS if lv.key in wanted]


def lever_arm(lever: Lever, arms: Mapping[str, ArmConfig]) -> ArmConfig:
    """The arm a lever runs: another default arm, or the baseline arm with the lever's fields overridden."""
    if lever.arm is not None:
        return arms[lever.arm]
    return ArmConfig.model_validate(dict(arms[BASELINE_ARM].model_dump(), **lever.update))


def combined(first: Lever, second: Lever) -> Lever:
    """Both levers' settings at once (they must not set the same field or use another arm)."""
    if first.arm or second.arm or set(first.update) & set(second.update):
        raise ValueError(f"levers {first.key} and {second.key} cannot be combined")
    return Lever(f"{first.key}+{second.key}", "Interaction", f"{first.setting}; and {second.setting}",
                 update=dict(first.update, **second.update), groups=first.groups + second.groups, ranked=False)


def _fingerprint(arm_report: dict, full: bool) -> List[list]:
    keys = ("replicate", "stratum", "scenario_id", "offline_on_day0") if full else ("replicate", "stratum")
    return [[r[k] for k in keys] for r in arm_report["replicates"]]


def _shares(arm_report: dict, primary: str, window: int) -> List[float]:
    """Per replicate, the share of programmes whose first GMP lot is on or before the window day."""
    out = []
    for row in arm_report["replicates"]:
        progs = row.get("programmes") or [row]
        out.append(sum(1 for p in progs if p["milestones"][primary] is not None
                       and p["milestones"][primary] <= window) / len(progs))
    return out


def _weighted_mean(values: Sequence[float], weights: Sequence[float]) -> float:
    return sum(v * w for v, w in zip(values, weights)) / sum(weights)


def summarise(arm_report: dict, primary: str, window: int) -> dict:
    m = arm_report["metrics"]
    weights = [r["weight"] for r in arm_report["replicates"]]
    doses = m["doses_by_day_100"]
    out = {"first_lot_p50": m[primary]["p50"], "first_lot_p90": m[primary]["p90"],
           "share_within_window": metrics.rnd(_weighted_mean(_shares(arm_report, primary, window), weights), 4),
           "doses_by_day_100_mean": doses.get("mean"), "doses_by_day_100_p50": doses.get("p50")}
    if "programmes" in m:
        agg = m["programmes"]["aggregate"]
        total = agg.get("doses_by_day_100_total")
        out["programmes"] = {
            "count": m["programmes"]["count"],
            "programme_1_share_within_window": m[primary]["fraction_within_window"],
            "latest_first_lot_p50": agg["all_programmes_" + primary]["p50"],
            "total_doses_by_day_100_mean": None if total is None else total["mean"],
        }
    if "site_licensure" in m:
        lic = m["site_licensure"]
        supply = lic.get("supply_doses_by_day_100")
        out["site_licensure"] = {"licensure_p50": lic[LICENSURE_MILESTONE]["p50"],
                                 "first_supply_lot_p50": lic[SUPPLY_MILESTONE]["p50"],
                                 "first_supply_lot_p90": lic[SUPPLY_MILESTONE]["p90"],
                                 "share_first_supply_lot_within_window": lic["share_first_supply_lot_within_window"],
                                 "supply_doses_by_day_100_mean": None if supply is None else supply["mean"]}
    if "authorisation" in m:
        auth = m["authorisation"]
        out["authorisation"] = {"p50": auth[AUTHORISATION]["p50"], "p90": auth[AUTHORISATION]["p90"],
                                "share_within_window": auth["share_authorised_within_window"],
                                "window_days": auth["window_days"]}
    return out


def paired(ref: dict, other: dict, primary: str, window: int) -> dict:
    """Paired differences ``other - ref`` over the same replicates (share in percentage points)."""
    weights = [r["weight"] for r in ref["replicates"]]
    first = metrics.paired_difference([r["milestones"][primary] for r in ref["replicates"]],
                                      [r["milestones"][primary] for r in other["replicates"]], weights)
    share = metrics.paired_quantity_difference([100 * s for s in _shares(ref, primary, window)],
                                               [100 * s for s in _shares(other, primary, window)], weights)
    out = {"share_within_window_change_pp": share["mean_difference"],
           "share_within_window_change_std_error_pp": share["std_error"],
           "first_lot_mean_difference_days": first["mean_difference_days"],
           "first_lot_std_error_days": first["std_error_days"],
           "first_lot_reachability_changed": first["replicates_reachability_changed"],
           "replicates_differing": first["replicates_differing"]}
    b_doses = [r["doses_by_day_100"] for r in ref["replicates"]]
    o_doses = [r["doses_by_day_100"] for r in other["replicates"]]
    if None not in b_doses and None not in o_doses:
        doses = metrics.paired_quantity_difference(b_doses, o_doses, weights)
        out["doses_by_day_100_mean_difference"] = doses["mean_difference"]
        out["doses_by_day_100_std_error"] = doses["std_error"]
    if SUPPLY_MILESTONE in other["replicates"][0]["milestones"]:
        # The supply outcome against the reference's first GMP lot: what the site approval adds before supply.
        refs = [r["milestones"][primary] for r in ref["replicates"]]
        sup = [r["milestones"][SUPPLY_MILESTONE] for r in other["replicates"]]
        days = metrics.paired_difference(refs, sup, weights)
        within = [[100.0 if d is not None and d <= window else 0.0 for d in ds] for ds in (refs, sup)]
        share = metrics.paired_quantity_difference(within[0], within[1], weights)
        block = {"mean_difference_days": days["mean_difference_days"], "std_error_days": days["std_error_days"],
                 "reachability_changed": days["replicates_reachability_changed"],
                 "share_within_window_change_pp": share["mean_difference"],
                 "share_within_window_change_std_error_pp": share["std_error"]}
        o_supply = [r.get("supply_doses_by_day_100") for r in other["replicates"]]
        if None not in b_doses and None not in o_supply:
            doses = metrics.paired_quantity_difference(b_doses, o_supply, weights)
            block["supply_doses_versus_reference_doses_mean_difference"] = doses["mean_difference"]
            block["supply_doses_versus_reference_doses_std_error"] = doses["std_error"]
        out["first_supply_lot_versus_reference_first_lot"] = block
    if AUTHORISATION in ref["replicates"][0]["milestones"] and AUTHORISATION in other["replicates"][0]["milestones"]:
        auth = metrics.paired_difference([r["milestones"][AUTHORISATION] for r in ref["replicates"]],
                                         [r["milestones"][AUTHORISATION] for r in other["replicates"]], weights)
        out["authorisation_mean_difference_days"] = auth["mean_difference_days"]
        out["authorisation_std_error_days"] = auth["std_error_days"]
        out["authorisation_reachability_changed"] = auth["replicates_reachability_changed"]
    return out


def interaction(base: dict, first: dict, second: dict, both: dict, primary: str, window: int) -> dict:
    """Per replicate, (both - base) - (first - base) - (second - base), as a mean with its standard error."""
    weights = [r["weight"] for r in base["replicates"]]
    s0, s1, s2, s12 = (_shares(r, primary, window) for r in (base, first, second, both))
    contrast = [100 * (d - b - c + a) for a, b, c, d in zip(s0, s1, s2, s12)]
    share = metrics.paired_quantity_difference([0.0] * len(contrast), contrast, weights)
    out = {"share_within_window_interaction_pp": share["mean_difference"],
           "share_within_window_interaction_std_error_pp": share["std_error"]}
    doses = [[r["doses_by_day_100"] for r in rep["replicates"]] for rep in (base, first, second, both)]
    if not any(d is None for ds in doses for d in ds):
        contrast = [d - b - c + a for a, b, c, d in zip(*doses)]
        dose = metrics.paired_quantity_difference([0.0] * len(contrast), contrast, weights)
        out["doses_by_day_100_interaction"] = dose["mean_difference"]
        out["doses_by_day_100_interaction_std_error"] = dose["std_error"]
    return out


def compare(arms: Sequence[ArmConfig], base_seed: int = DEFAULT_SEED, n: int = DEFAULT_N,
            levers: Optional[Sequence[str]] = None, interactions: bool = True,
            register_path: Optional[Path] = None, sampling: str = "stratified",
            assumption_set: Optional[AssumptionSet] = None) -> dict:
    """Run the default experiment, then each lever over its replicates; return the deterministic comparison."""
    register = load_register(register_path) if register_path else None
    aset = assumption_set or load_assumption_set(ASSUMPTION_SET)
    by_name = {a.name: a for a in arms}
    if BASELINE_ARM not in by_name:
        raise ValueError(f"the default arms must include {BASELINE_ARM!r}")
    chosen = select(levers)
    for lv in chosen:
        if lv.arm is not None and lv.arm not in by_name:
            raise ValueError(f"lever {lv.key} needs the arm {lv.arm!r} in the default run")
    base, _ = run_experiment(arms, base_seed, n, sampling=sampling, register=register)
    cfg = base["config"]
    replicates, primary, window = cfg["replicates_run"], cfg["primary_milestone"], cfg["window_days"]
    base_reports = {a["name"]: a for a in base["arms"]}
    reports: Dict[str, dict] = {BASELINE: base_reports[BASELINE_ARM]}

    def run(lever: Lever) -> dict:
        if lever.arm is not None:  # another arm of the default run: same replicates, already run
            return base_reports[lever.arm]
        subset = aset.subset(list(lever.groups)) if lever.groups else None
        report = run_experiment([lever_arm(lever, by_name)], base_seed, replicates, sampling=sampling,
                                early_stop=False, register=register, assumption_set=subset)[0]
        return report["arms"][0]

    pairs = [(key, levers_by_key()[a], levers_by_key()[b]) for key, a, b in INTERACTIONS
             if interactions and a in {lv.key for lv in chosen} and b in {lv.key for lv in chosen}]
    for lever in chosen + [combined(a, b) for _, a, b in pairs]:
        reports[lever.key] = run(lever)
        same_arm = lever.arm is None
        if _fingerprint(reports[BASELINE], same_arm) != _fingerprint(reports[lever.key], same_arm):
            raise RuntimeError(f"lever {lever.key} ran different replicates from the baseline")

    rows: Dict[str, dict] = {BASELINE: dict(summarise(reports[BASELINE], primary, window), lever="Baseline",
                                            setting=f"default settings, arm {BASELINE_ARM!r}", reference=None,
                                            ranked=False)}
    for lv in chosen:
        row = dict(summarise(reports[lv.key], primary, window), lever=lv.lever, setting=lv.setting,
                   reference=lv.reference, ranked=lv.ranked,
                   arm_settings=dict(lv.update), assumption_groups=list(lv.groups), arm=lv.arm or BASELINE_ARM)
        row["versus_reference"] = paired(reports[lv.reference], reports[lv.key], primary, window)
        if lv.reference != BASELINE:
            row["versus_baseline"] = paired(reports[BASELINE], reports[lv.key], primary, window)
        rows[lv.key] = row
    ranking = sorted((lv.key for lv in chosen if lv.ranked),
                     key=lambda k: (-abs(rows[k]["versus_reference"]["share_within_window_change_pp"] or 0), k))
    inter: Dict[str, dict] = {}
    for key, a, b in pairs:
        both = combined(a, b)
        inter[key] = dict(summarise(reports[both.key], primary, window), levers=[a.key, b.key], setting=both.setting,
                          versus_baseline=paired(reports[BASELINE], reports[both.key], primary, window),
                          **interaction(reports[BASELINE], reports[a.key], reports[b.key], reports[both.key],
                                        primary, window))
    out = {
        "label": metrics.LABEL,
        "provenance": "simulated",
        "rests_on_synthetic_nodes": True,
        "notice": NOTICE,
        "config": {
            "base_seed": base_seed, "replicates": replicates, "sampling": cfg["sampling"],
            "default_early_stop": True, "default_converged": cfg["converged"],
            "default_arms": [a.name for a in arms], "baseline_arm": BASELINE_ARM,
            "primary_milestone": primary, "window_days": window, "horizon_day": cfg["twin"]["until_day"],
            "register_sha256": base["register"].get("sha256"), "assumption_set": aset.name,
            "assumption_set_sha256": aset.sha256(), "common_random_numbers": True,
            "share_definition": (f"per replicate, the share of programmes whose {primary} is on or before day "
                                 f"{window} (with one programme, 1 or 0); weighted mean over replicates"),
            "difference_definition": ("paired over the same replicates, lever row minus its reference row; share "
                                      "change in percentage points; first-lot and authorisation days over "
                                      "replicates where both reached the milestone (programme 1)"),
            "ranking_definition": "ranked rows sorted by the absolute share change versus their reference row",
        },
        "confidence": base["confidence"],
        "rows": rows,
        "ranking": ranking,
        "interactions": inter,
    }
    return out


def comparison_bytes(comparison: dict) -> bytes:
    return (json.dumps(comparison, indent=2, sort_keys=True) + "\n").encode("utf-8")


def rank_levers(keys: Sequence[str], rows: Mapping[str, dict]) -> Tuple[Dict[str, int], List[List[str]]]:
    """Competition ranking (1, 2, 2, 2, 5) by absolute share change versus the reference, and the tie groups.

    Tied levers keep the order of ``compare()``'s ranking (lever key) within their group.
    """
    def size(key: str) -> float:
        return abs(rows[key]["versus_reference"]["share_within_window_change_pp"] or 0)

    ranks: Dict[str, int] = {}
    groups: List[List[str]] = []
    for index, key in enumerate(sorted(keys, key=lambda k: (-size(k), k)), start=1):
        if groups and size(key) == size(groups[-1][0]):
            ranks[key] = ranks[groups[-1][0]]
            groups[-1].append(key)
        else:
            ranks[key] = index
            groups.append([key])
    return ranks, groups


def compare_seeds(arms: Sequence[ArmConfig], seeds: Sequence[int], n: int = DEFAULT_N,
                  levers: Optional[Sequence[str]] = None, interactions: bool = True,
                  register_path: Optional[Path] = None, sampling: str = "stratified",
                  assumption_set: Optional[AssumptionSet] = None) -> dict:
    """Run :func:`compare` once per base seed and line up the results.

    One row per lever and seed with the share change against the lever's reference row (and its SE), the
    baseline's first-lot p50 and share per seed, each seed's tie-aware ranking of the ranked levers and whether
    it is the same on every seed, and each interaction per seed.
    """
    seeds = list(dict.fromkeys(seeds))
    if not seeds:
        raise ValueError("a seed sweep needs at least one base seed")
    comparisons = [compare(arms, seed, n, levers=levers, interactions=interactions, register_path=register_path,
                           sampling=sampling, assumption_set=assumption_set) for seed in seeds]
    first = comparisons[0]
    keys = [k for k in first["rows"] if k != BASELINE]
    ranked = [k for k in keys if first["rows"][k]["ranked"]]
    baseline, rows, rank_by_seed, inter = [], [], {}, {}
    for seed, comparison in zip(seeds, comparisons):
        b = comparison["rows"][BASELINE]
        baseline.append({"seed": seed, "replicates": comparison["config"]["replicates"],
                         "first_lot_p50": b["first_lot_p50"], "share_within_window": b["share_within_window"]})
        ranks, groups = rank_levers(ranked, comparison["rows"])
        rank_by_seed[str(seed)] = groups
        for key in keys:
            r = comparison["rows"][key]
            v = r["versus_reference"]
            rows.append({"lever": key, "seed": seed, "reference": r["reference"], "ranked": r["ranked"],
                         "share_within_window": r["share_within_window"],
                         "share_within_window_change_pp": v["share_within_window_change_pp"],
                         "share_within_window_change_std_error_pp": v["share_within_window_change_std_error_pp"],
                         "rank": ranks.get(key)})
        for key, r in comparison["interactions"].items():
            inter.setdefault(key, {"levers": r["levers"], "by_seed": {}})["by_seed"][str(seed)] = {
                "share_within_window_interaction_pp": r["share_within_window_interaction_pp"],
                "share_within_window_interaction_std_error_pp": r["share_within_window_interaction_std_error_pp"]}
    first_groups = rank_by_seed[str(seeds[0])]
    cfg = first["config"]
    return {
        "label": first["label"],
        "provenance": "simulated",
        "rests_on_synthetic_nodes": True,
        "notice": NOTICE,
        "config": {
            "base_seeds": seeds, "replicates_by_seed": {str(b["seed"]): b["replicates"] for b in baseline},
            "sampling": cfg["sampling"], "default_early_stop": True, "default_arms": cfg["default_arms"],
            "baseline_arm": BASELINE_ARM, "levers": keys, "primary_milestone": cfg["primary_milestone"],
            "window_days": cfg["window_days"], "horizon_day": cfg["horizon_day"],
            "register_sha256": cfg["register_sha256"], "assumption_set": cfg["assumption_set"],
            "assumption_set_sha256": cfg["assumption_set_sha256"], "common_random_numbers": True,
            "difference_definition": cfg["difference_definition"],
            "rank_definition": ("ranked rows sorted by the absolute share change versus their reference row; tied "
                                "levers share a competition rank (1, 2, 2, 2, 5) and are grouped by lever key"),
        },
        "confidence_by_seed": {str(s): c["confidence"] for s, c in zip(seeds, comparisons)},
        "baseline": baseline,
        "rows": rows,
        "rank_by_seed": rank_by_seed,
        "rank_same_on_every_seed": all(groups == first_groups for groups in rank_by_seed.values()),
        "interactions": inter,
    }


def render_seeds_markdown(sweep: dict) -> str:
    cfg = sweep["config"]
    w, seeds = cfg["window_days"], cfg["base_seeds"]
    lines = [f"# What moves the {w}-day answer, across base seeds ({sweep['label']})", "", sweep["notice"], "",
             f"Base seeds {', '.join(str(s) for s in seeds)}; each seed uses its own default run's replicates ("
             + ", ".join(f"{cfg['replicates_by_seed'][str(s)]} for seed {s}" for s in seeds)
             + f"; {cfg['sampling']} sampling), common random numbers within each seed. Baseline: the "
             f"{cfg['baseline_arm']!r} arm with default settings.", "",
             f"Rank: {cfg['rank_definition']}.", "",
             "## Baseline per seed", ""]
    head = ["Seed", "Replicates", "First GMP lot p50 (d)", f"Share within {w} d"]
    lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for b in sweep["baseline"]:
        lines.append("| " + " | ".join([str(b["seed"]), str(b["replicates"]), _fmt(b["first_lot_p50"]),
                                        _fmt(b["share_within_window"])]) + " |")
    lines += ["", "## Share change per lever and seed", "",
              "Share change in percentage points against the lever's reference row (mean, with its standard error); "
              "rank in brackets (\"-\" for rows reported, not ranked).", ""]
    head = ["Lever", "Compared with"] + [f"Seed {s}" for s in seeds]
    lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    by_key = {(r["lever"], r["seed"]): r for r in sweep["rows"]}
    for key in cfg["levers"]:
        cells = [key, by_key[(key, seeds[0])]["reference"]]
        for s in seeds:
            r = by_key[(key, s)]
            rank = "-" if r["rank"] is None else str(r["rank"])
            cells.append(f"{_pm(r['share_within_window_change_pp'], r['share_within_window_change_std_error_pp'])}"
                         f" [{rank}]")
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "Ranking per seed:", ""]
    for s in seeds:
        lines.append(f"- seed {s}: " + " > ".join(" = ".join(g) for g in sweep["rank_by_seed"][str(s)]))
    same = "is the same on every seed" if sweep["rank_same_on_every_seed"] else "differs between seeds"
    lines += ["", f"The ranking {same}."]
    if sweep["interactions"]:
        lines += ["", "## Two-way interaction per seed", "",
                  "The joint change minus the sum of the two single changes, per replicate (pp; mean, with its "
                  "standard error).", ""]
        head = ["Settings"] + [f"Seed {s}" for s in seeds]
        lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        for key, r in sweep["interactions"].items():
            cells = [" + ".join(r["levers"])]
            for s in seeds:
                v = r["by_seed"][str(s)]
                cells.append(_pm(v["share_within_window_interaction_pp"],
                                 v["share_within_window_interaction_std_error_pp"]))
            lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "One setting at a time; interactions other than the one shown are not measured. "
              "Illustrative only: not a forecast, not real capacity, calibrates nothing, no authorization.", ""]
    return "\n".join(lines)


def _fmt(v, signed: bool = False) -> str:
    if v is None:
        return "beyond horizon"
    return f"{v:+g}" if signed else f"{v:g}"


def _pm(mean, se) -> str:
    return "n/a" if mean is None else f"{mean:+g} (SE {se:g})"


def render_markdown(comparison: dict) -> str:
    cfg, rows = comparison["config"], comparison["rows"]
    w = cfg["window_days"]
    ref_label = {BASELINE: "baseline", **{k: rows[k]["setting"] for k in rows if k != BASELINE}}
    lines = [f"# What moves the {w}-day answer ({metrics.LABEL})", "", comparison["notice"], "",
             f"Base seed {cfg['base_seed']}, {cfg['replicates']} replicates (the default run's converged set; "
             f"{cfg['sampling']} sampling), common random numbers. Baseline: the {cfg['baseline_arm']!r} arm with "
             f"default settings. Confidence: {comparison['confidence']['level']}.", "",
             "## Ranked by change in the share within the window", "",
             "Share: share of programmes with a first GMP lot by day "
             f"{w}. Changes are paired against the row named in \"Compared with\" (mean, with its standard error).", ""]
    head = ["Rank", "Lever", "Setting", "Compared with", "First GMP lot p50 / p90 (d)", f"Share within {w} d",
            "Share change (pp)", "First lot change (mean d)", f"Doses by day {w} (mean)", "Doses change (mean)"]
    lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    b = rows[BASELINE]
    lines.append("| " + " | ".join(["-", "Baseline", b["setting"], "-",
                                    f"{_fmt(b['first_lot_p50'])} / {_fmt(b['first_lot_p90'])}",
                                    _fmt(b["share_within_window"]), "-", "-", _fmt(b["doses_by_day_100_mean"]),
                                    "-"]) + " |")
    for i, key in enumerate(comparison["ranking"], 1):
        r, v = rows[key], rows[key]["versus_reference"]
        lines.append("| " + " | ".join([
            str(i), r["lever"], r["setting"], ref_label[r["reference"]],
            f"{_fmt(r['first_lot_p50'])} / {_fmt(r['first_lot_p90'])}", _fmt(r["share_within_window"]),
            _pm(v["share_within_window_change_pp"], v["share_within_window_change_std_error_pp"]),
            _pm(v["first_lot_mean_difference_days"], v["first_lot_std_error_days"]),
            _fmt(r["doses_by_day_100_mean"]),
            _pm(v.get("doses_by_day_100_mean_difference"), v.get("doses_by_day_100_std_error"))]) + " |")
    multi = [k for k in comparison["ranking"] + [k for k in rows if not rows[k]["ranked"]]
             if "programmes" in rows[k]]
    if multi:
        lines += ["", "Several programmes: the first-lot columns above describe programme 1; the share counts every "
                  "programme.", ""]
        head = ["Row", f"Programme 1 share within {w} d", "Latest programme's first lot p50 (d)",
                f"Total doses by day {w} (mean)", "Share change versus baseline (pp)"]
        lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        for key in multi:
            r, p = rows[key], rows[key]["programmes"]
            vb = r.get("versus_baseline", r["versus_reference"])
            lines.append("| " + " | ".join([r["setting"], _fmt(p["programme_1_share_within_window"]),
                                            _fmt(p["latest_first_lot_p50"]), _fmt(p["total_doses_by_day_100_mean"]),
                                            _pm(vb["share_within_window_change_pp"],
                                                vb["share_within_window_change_std_error_pp"])]) + " |")
    auth = [k for k in rows if "authorisation" in rows[k]]
    if auth:
        aw = rows[auth[0]]["authorisation"]["window_days"]
        lines += ["", "## Authorisation (outcome: days to authorisation, not the first lot)", ""]
        head = ["Row", "Authorisation p50 / p90 (d)", f"Share authorised within {aw} d", "Compared with",
                "Authorisation change (mean d)"]
        lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        for key in auth:
            r, v = rows[key], rows[key]["versus_reference"]
            lines.append("| " + " | ".join([
                r["setting"], f"{_fmt(r['authorisation']['p50'])} / {_fmt(r['authorisation']['p90'])}",
                _fmt(r["authorisation"]["share_within_window"]), ref_label[r["reference"]],
                _pm(v.get("authorisation_mean_difference_days"), v.get("authorisation_std_error_days"))]) + " |")
    lic = [k for k in rows if "site_licensure" in rows[k]]
    if lic:
        lines += ["", "## First supply lot (opt-in site-licensure step; reported, not ranked)", "",
                  "Outcome: the first lot released for supply, which waits for the site's approval. The first GMP "
                  "lot does not change. Changes compare the supply outcome with the reference row's first GMP lot. "
                  "The approval-time prior rests on weak evidence (one documented case; docs/literature-priors.md).",
                  ""]
        head = ["Row", "Site licensure p50 (d)", "First supply lot p50 / p90 (d)", f"Share supplied within {w} d",
                "Change versus reference first lot (mean d)", "Share change (pp)", f"Supply doses by day {w} (mean)"]
        lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        for key in lic:
            r, s = rows[key], rows[key]["site_licensure"]
            v = r["versus_reference"].get("first_supply_lot_versus_reference_first_lot", {})
            lines.append("| " + " | ".join([
                r["setting"], _fmt(s["licensure_p50"]),
                f"{_fmt(s['first_supply_lot_p50'])} / {_fmt(s['first_supply_lot_p90'])}",
                _fmt(s["share_first_supply_lot_within_window"]),
                _pm(v.get("mean_difference_days"), v.get("std_error_days")),
                _pm(v.get("share_within_window_change_pp"), v.get("share_within_window_change_std_error_pp")),
                _fmt(s["supply_doses_by_day_100_mean"])]) + " |")
    if comparison["interactions"]:
        lines += ["", "## Two-way interaction", "",
                  "Both settings at once against the baseline. Interaction: the joint change minus the sum of the two "
                  "single changes, per replicate (mean, with its standard error). Zero means the effects simply add.", ""]
        head = ["Settings", "First GMP lot p50 / p90 (d)", f"Share within {w} d", "Share change (pp)",
                "Share interaction (pp)", "Doses interaction (mean)"]
        lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        for key, r in comparison["interactions"].items():
            v = r["versus_baseline"]
            lines.append("| " + " | ".join([
                " + ".join(r["levers"]), f"{_fmt(r['first_lot_p50'])} / {_fmt(r['first_lot_p90'])}",
                _fmt(r["share_within_window"]),
                _pm(v["share_within_window_change_pp"], v["share_within_window_change_std_error_pp"]),
                _pm(r["share_within_window_interaction_pp"], r["share_within_window_interaction_std_error_pp"]),
                _pm(r.get("doses_by_day_100_interaction"), r.get("doses_by_day_100_interaction_std_error"))]) + " |")
    lines += ["", "One setting at a time, one seed; interactions other than the one shown are not measured. "
              "Illustrative only: not a forecast, not real capacity, calibrates nothing, no authorization.", ""]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rank the opt-in levers on one seed and replicate set "
                                                 "(synthetic, illustrative)")
    parser.add_argument("--n", type=int, default=DEFAULT_N,
                        help=f"maximum replicates per arm for the default run (default {DEFAULT_N})")
    parser.add_argument("--base-seed", type=int, default=DEFAULT_SEED, help=f"default {DEFAULT_SEED}")
    parser.add_argument("--seeds", type=int, nargs="+",
                        help="base seeds to compare one by one instead of --base-seed; writes seeds.json and seeds.md "
                             "with one row per lever and seed and each seed's ranking (default: off)")
    parser.add_argument("--lever", action="append", choices=[lv.key for lv in LEVERS],
                        help="lever to run; repeat (default: all; reference rows are added as needed)")
    parser.add_argument("--no-interaction", action="store_true", help="skip the two-way interaction run")
    parser.add_argument("--sampling", choices=["stratified", "simple"], default="stratified")
    parser.add_argument("--register", type=Path, help="simulation register (default simulation/register/register.json)")
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts/levers")
    args = parser.parse_args(argv)
    started = time.perf_counter()
    try:
        arms = [load_arm(p) for p in DEFAULT_ARMS]
        if args.seeds:
            sweep = compare_seeds(arms, args.seeds, args.n, levers=args.lever, interactions=not args.no_interaction,
                                  register_path=args.register, sampling=args.sampling)
        else:
            comparison = compare(arms, args.base_seed, args.n, levers=args.lever,
                                 interactions=not args.no_interaction, register_path=args.register,
                                 sampling=args.sampling)
    except (ValueError, LookupError) as exc:
        parser.error(str(exc))
    args.out.mkdir(parents=True, exist_ok=True)
    if args.seeds:
        (args.out / "seeds.json").write_bytes(comparison_bytes(sweep))
        table = render_seeds_markdown(sweep)
        (args.out / "seeds.md").write_text(table, encoding="utf-8", newline="\n")
        print(table)
        print(f"wrote {args.out} in {time.perf_counter() - started:.0f} s (wall clock, not recorded)")
        return 0
    (args.out / "comparison.json").write_bytes(comparison_bytes(comparison))
    table = render_markdown(comparison)
    (args.out / "comparison.md").write_text(table, encoding="utf-8", newline="\n")
    print(table)
    print(f"wrote {args.out} in {time.perf_counter() - started:.0f} s (wall clock, not recorded)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
