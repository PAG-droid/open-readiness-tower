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
days; docs/literature-priors.md section 4). Further rows turn on the opt-in
activation lag for reserved nodes (triangular 7/30/60 days) at 100% and 50%
reserved, first on the binding clock (switch-on only when the first fill is
needed: an upper bound) and then on the Day-0 clock (``arrival``: switch-on
starts at the call-off, in parallel with drug-substance work: the central
reading of the audited case). Last rows sweep the reserved-failure scenario
lever at 100% reserved (P = 0, 0.1, 0.25): a reserved node fails to activate
with probability P and then waits the acquisition lead time like an
unreserved node. No published failure rate was found, so P is an
uncalibrated what-if, not an estimate. Further rows add the opt-in
reserved-backup mitigation at the same P values (1 and 2 backups): when the
bound reserved node fails, that many other reserved nodes are tried first,
each with its own failure draw, before the acquisition lead time. The spare
reservations are counted, not priced (option D, #163): each backup row
reports ``spare_reservations_held`` (= N) and the mean
``spare_reserved_node_days_unused`` from day 0 (reserved capacity is held
from the start of the run) to the first fill (or the horizon), and its
label states that the spare-reservation cost is not
modelled and that failures are assumed independent. Last rows sweep the
correlated-failure common-cause what-if Q = 0, 0.25, 0.5, 1 at P = 0.25
with 2 backups: groups are by illustrative region only, a reserved node
fails if its region's common-cause draw fails (probability Q, one draw per
region) or its own per-node draw fails (P), so a primary and a backup in
the same region share the common cause and backups in another region do
not; their labels state Q and that the spare-reservation cost is not
modelled. Q is uncalibrated, not an estimate. Last rows run the backups
under multi-programme contention (option B, #165): 2, 3 and 5 programmes
at P = 0.25 with 2 backups, each programme holding up to 2 reserved spare
nodes from Day 0 (ranks 2 to N+1 of its eligible reserved order, rank 1
left free for its primary) out of the pool the others can bind, released
at the holder's first fill. Their labels state that the capacity cost to other
programmes is modelled and any monetary cost is not (the correlated
wording when Q is above 0), and each row reports, paired against the same
programme count with no backups, the network total: first-lot days
recovered, first-lot days lost by any programme versus the same programme
count with no backups, and the net (recovered minus lost), per programme
first. Reservation, lead-time, activation-lag and failure draws use their
own named streams, so every run shares scenarios, federations and durations;
the script checks that the replicates match and refuses to report otherwise.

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
import math
from pathlib import Path
import sys
from typing import Dict, List, Optional, Sequence, Tuple, Union

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from simulation.monte_carlo import metrics  # noqa: E402
from simulation.monte_carlo.run_mc import ArmConfig, load_arm, run_experiment  # noqa: E402
from simulation.register.check import load_register  # noqa: E402

ARMS_DIR = ROOT / "simulation/fixtures/monte_carlo"
DEFAULT_ARMS = (ARMS_DIR / "arm_4_nodes.json", ARMS_DIR / "arm_4_plus_20_nodes.json",
                ARMS_DIR / "arm_4_plus_20_gated.json")
BACKUP_ROW_SUFFIX = "(what-if; independent failures; spare-reservation cost not modelled)"


def correlated_row_suffix(common_cause: float) -> str:
    """The suffix for a correlated-failure backup row, stating Q (#166)."""
    return f"(what-if; correlated failures Q={common_cause:g}; spare-reservation cost not modelled)"


CONTENTION_ROW_SUFFIX = "(what-if; independent failures; capacity cost to other programmes modelled, monetary cost not)"


def contention_row_suffix(common_cause: Optional[float] = None) -> str:
    """The suffix for a multi-programme contention row (#165).

    The capacity cost is modelled there (as other programmes' days), so the
    single-programme ``spare-reservation cost not modelled`` would be wrong;
    with Q above 0 the correlated-failure wording replaces the independent
    one, from this same label function.
    """
    if common_cause:
        return (f"(what-if; correlated failures Q={common_cause:g}; "
                "capacity cost to other programmes modelled, monetary cost not)")
    return CONTENTION_ROW_SUFFIX


def row_label(share: float, failure: float, backups: int,
              common_cause: Optional[float] = None, programmes: int = 1) -> str:
    """The one label for a backup row, used by the table, the JSON and section 4 (#163, #165, #166)."""
    if programmes > 1:
        return (f"reserved {share * 100:g}%, failure P={failure:g}, backups {backups}, "
                f"programmes {programmes} {contention_row_suffix(common_cause)}")
    suffix = BACKUP_ROW_SUFFIX if common_cause is None else correlated_row_suffix(common_cause)
    return f"reserved {share * 100:g}%, failure P={failure:g}, backups {backups} {suffix}"


# (label, reserved share, lead-time clock, activation lag, reserved-failure probability,
#  reserved backups, common-cause probability Q or None for independent failures)
Variant = Union[Tuple[str, float, str], Tuple[str, float, str, bool], Tuple[str, float, str, bool, float],
                Tuple[str, float, str, bool, float, int],
                Tuple[str, float, str, bool, float, int, Optional[float]],
                Tuple[str, float, str, bool, float, int, Optional[float], int]]
VARIANTS: Tuple[Tuple[str, float, str, bool, float, int, Optional[float], int], ...] = (
    ("reserved 0%", 0.0, "binding", False, 0.0, 0),
    ("reserved 50%", 0.5, "binding", False, 0.0, 0),
    ("reserved 100%", 1.0, "binding", False, 0.0, 0),
    ("reserved 0%, clock Day 0", 0.0, "arrival", False, 0.0, 0),
    ("reserved 50%, clock Day 0", 0.5, "arrival", False, 0.0, 0),
    ("reserved 100%, activation lag", 1.0, "binding", True, 0.0, 0),
    ("reserved 50%, activation lag", 0.5, "binding", True, 0.0, 0),
    ("reserved 100%, activation lag, clock Day 0", 1.0, "arrival", True, 0.0, 0),
    ("reserved 50%, activation lag, clock Day 0", 0.5, "arrival", True, 0.0, 0),
    ("reserved 100%, failure P=0 (what-if)", 1.0, "binding", False, 0.0, 0),
    ("reserved 100%, failure P=0.1 (what-if)", 1.0, "binding", False, 0.1, 0),
    ("reserved 100%, failure P=0.25 (what-if)", 1.0, "binding", False, 0.25, 0),
    (row_label(1.0, 0.1, 1), 1.0, "binding", False, 0.1, 1),
    (row_label(1.0, 0.1, 2), 1.0, "binding", False, 0.1, 2),
    (row_label(1.0, 0.25, 1), 1.0, "binding", False, 0.25, 1),
    (row_label(1.0, 0.25, 2), 1.0, "binding", False, 0.25, 2),
    (row_label(1.0, 0.25, 2, 0.0), 1.0, "binding", False, 0.25, 2, 0.0),
    (row_label(1.0, 0.25, 2, 0.25), 1.0, "binding", False, 0.25, 2, 0.25),
    (row_label(1.0, 0.25, 2, 0.5), 1.0, "binding", False, 0.25, 2, 0.5),
    (row_label(1.0, 0.25, 2, 1.0), 1.0, "binding", False, 0.25, 2, 1.0),
    (row_label(1.0, 0.25, 2, programmes=2), 1.0, "binding", False, 0.25, 2, None, 2),
    (row_label(1.0, 0.25, 2, programmes=3), 1.0, "binding", False, 0.25, 2, None, 3),
    (row_label(1.0, 0.25, 2, programmes=5), 1.0, "binding", False, 0.25, 2, None, 5),
)
NOTICE = ("Synthetic, illustrative and uncalibrated. The default treats every fill-finish node as pre-reserved and "
          "immediately usable; the variants make unreserved fill-finish capacity wait an acquisition lead time, and "
          "the activation-lag rows make reserved capacity wait a switch-on lag (opt-in priors from grey literature, "
          "docs/literature-priors.md); the failure rows are an uncalibrated what-if lever (no published failure "
          "rate was found), not an estimate; the backup rows try other reserved nodes first, assume independent "
          "failures, count the spare reservations held and their unused node-days, and do not model their "
          "cost; the correlated-failure rows instead group reserved nodes by illustrative region only, "
          "failing a node when its region's common-cause draw (probability Q, one draw per region) or its "
          "own per-node draw (P) fails, an uncalibrated what-if, not an estimate; the multi-programme "
          "contention rows hold each programme's spare reservations out of the pool the others can bind "
          "until the holder's first fill, so the capacity cost to other programmes is modelled in their "
          "days and any monetary cost is not. Not a forecast, not "
          "real capacity, authorizes nothing.")


def _unpack(variant: Variant) -> Tuple[str, float, str, bool, float, int, Optional[float], int]:
    if len(variant) == 3:
        label, share, clock = variant
        return label, share, clock, False, 0.0, 0, None, 1
    if len(variant) == 4:
        label, share, clock, lag = variant
        return label, share, clock, lag, 0.0, 0, None, 1
    if len(variant) == 5:
        label, share, clock, lag, failure = variant
        return label, share, clock, lag, failure, 0, None, 1
    if len(variant) == 6:
        label, share, clock, lag, failure, backups = variant
        return label, share, clock, lag, failure, backups, None, 1
    if len(variant) == 7:
        label, share, clock, lag, failure, backups, common_cause = variant
        return label, share, clock, lag, failure, backups, common_cause, 1
    label, share, clock, lag, failure, backups, common_cause, programmes = variant
    return label, share, clock, lag, failure, backups, common_cause, programmes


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
        if "share_bound_node_failed_activation" in m["fill_finish_reservation"]:
            out["share_bound_node_failed_activation"] = \
                m["fill_finish_reservation"]["share_bound_node_failed_activation"]
        if "spare_reservations_held" in m["fill_finish_reservation"]:
            out["spare_reservations_held"] = m["fill_finish_reservation"]["spare_reservations_held"]
            out["spare_reserved_node_days_unused"] = \
                m["fill_finish_reservation"]["spare_reserved_node_days_unused"]
    if "programmes" in m and "spare_reservations_held_total" in m["programmes"]["aggregate"]:
        # Multi-programme contention (#165): per-programme rows first, then
        # the network totals of held spares and spare-contention wait.
        agg = m["programmes"]["aggregate"]
        out["programmes"] = m["programmes"]["count"]
        out["per_programme"] = [{
            "programme": e["programme"],
            "first_lot_p50": e["milestones"][primary]["p50"],
            "spare_reservations_held_mean": e["spare_reservations_held"]["mean"],
            "spare_reserved_node_days_unused_mean": e["spare_reserved_node_days_unused"]["mean"],
            "spare_contention_wait_days_mean": e["spare_contention_wait_days"]["mean"],
        } for e in m["programmes"]["per_programme"]]
        out["spare_reservations_held_total_mean"] = agg["spare_reservations_held_total"]["mean"]
        out["spare_reserved_node_days_unused_total_mean"] = \
            agg["spare_reserved_node_days_unused_total"]["mean"]
        out["spare_contention_wait_days_total_mean"] = agg["spare_contention_wait_days_total"]["mean"]
    return out


def network_total(base_report: dict, other_report: dict, primary: str) -> dict:
    """Recovered / lost / net first-lot days of a contention row (#165).

    Paired under common random numbers against the same programme count
    with no backups: per replicate and programme, the first-lot difference
    (no-backup minus contention) is recovered days when positive and lost
    days when negative, so "lost" is first-lot days lost by any programme
    versus the same programme count with no backups -- the holder itself
    can be the programme that lost days, not only the others. The network
    total sums programmes, then the weighted mean over replicates. A
    programme that reaches the milestone in only one arm is counted in
    ``reachability_changed`` and given no number, as in
    ``metrics.paired_difference``. Net is recovered minus
    lost, so the trade-off reads as one line.
    """
    weights = [r["weight"] for r in base_report["replicates"]]
    recovered, lost, reach_changed = [], [], 0
    for b, o in zip(base_report["replicates"], other_report["replicates"]):
        rec = los = 0.0
        for bp, op in zip(b["programmes"], o["programmes"]):
            bv, ov = bp["milestones"][primary], op["milestones"][primary]
            if (bv is None) != (ov is None):
                reach_changed += 1
            elif bv is not None:
                diff = bv - ov
                rec += max(0.0, diff)
                los += max(0.0, -diff)
        recovered.append(rec)
        lost.append(los)
    total_w = math.fsum(weights)
    rec_mean = math.fsum(w * v for v, w in zip(recovered, weights)) / total_w
    lost_mean = math.fsum(w * v for v, w in zip(lost, weights)) / total_w
    return {"recovered_days_mean": metrics.rnd(rec_mean), "lost_days_mean": metrics.rnd(lost_mean),
            "net_days_mean": metrics.rnd(rec_mean - lost_mean),
            "reachability_changed": reach_changed,
            "definition": ("paired against the same programme count with no backups, common random "
                           "numbers: per replicate and programme, first-lot days recovered (positive "
                           "no-backup minus contention difference) and first-lot days lost by any "
                           "programme versus the same programme count with no backups (negative "
                           "difference; the holder itself can be the programme that lost days), "
                           "summed over programmes; weighted mean over replicates; net is recovered "
                           "minus lost. The capacity cost to other programmes is modelled in their "
                           "days; any monetary cost is not")}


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
            variants: Sequence[Variant] = VARIANTS) -> dict:
    """Run the default and each reserved-share variant; return the deterministic comparison."""
    register = load_register(register_path) if register_path else None
    base, _ = run_experiment(arms, base_seed, n, sampling=sampling, register=register)
    replicates = base["config"]["replicates_run"]
    reports: Dict[str, dict] = {}
    unpacked = [(row_label(share, failure, backups, common_cause, programmes) if backups else label,
                 share, clock, lag, failure, backups, common_cause, programmes)
                for label, share, clock, lag, failure, backups, common_cause, programmes in
                (_unpack(v) for v in variants)]
    for label, share, clock, lag, failure, backups, common_cause, programmes in unpacked:
        update = dict(fill_finish_reserved_share=share, fill_finish_lead_time_clock=clock,
                      fill_finish_activation_lag=lag, fill_finish_reserved_failure=failure or None,
                      fill_finish_reserved_backups=backups,
                      fill_finish_reserved_common_cause=common_cause or None,
                      programmes=programmes)
        opted = [ArmConfig.model_validate(dict(a.model_dump(), **update)) for a in arms]
        reports[label] = run_experiment(opted, base_seed, replicates, sampling=sampling, early_stop=False,
                                        register=register)[0]
    # Contention baselines (#165): the same programme count with no backups,
    # so recovered/lost/net is paired against holding no spares at all.
    baselines: Dict[str, dict] = {}
    for label, share, clock, lag, failure, backups, common_cause, programmes in unpacked:
        if programmes > 1 and backups:
            update = dict(fill_finish_reserved_share=share, fill_finish_lead_time_clock=clock,
                          fill_finish_activation_lag=lag, fill_finish_reserved_failure=failure or None,
                          fill_finish_reserved_backups=0,
                          fill_finish_reserved_common_cause=common_cause or None,
                          programmes=programmes)
            opted = [ArmConfig.model_validate(dict(a.model_dump(), **update)) for a in arms]
            baselines[label] = run_experiment(opted, base_seed, replicates, sampling=sampling,
                                              early_stop=False, register=register)[0]
    for label, report in list(reports.items()) + list(baselines.items()):
        # common random numbers: the same scenarios in the same order
        for b_arm, o_arm in zip(base["arms"], report["arms"]):
            if _fingerprint(b_arm) != _fingerprint(o_arm):
                raise RuntimeError(f"variant {label} ran different replicates from the default in arm {b_arm['name']}")
    cfg = base["config"]
    primary = cfg["primary_milestone"]
    results: Dict[str, dict] = {}
    for i, arm in enumerate(arms):
        b_report = base["arms"][i]
        entry = {"default": summarise(b_report, primary)}
        for label, *_ in unpacked:
            o_report = reports[label]["arms"][i]
            entry[label] = dict(summarise(o_report, primary), versus_default=paired(b_report, o_report, primary))
            if label in baselines:
                entry[label]["network_total"] = network_total(baselines[label]["arms"][i], o_report, primary)
        results[arm.name] = entry
    first = reports[unpacked[0][0]]["config"]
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
            "variants": [{"label": label, "fill_finish_reserved_share": share, "fill_finish_lead_time_clock": clock,
                          "fill_finish_activation_lag": lag, "fill_finish_reserved_failure": failure,
                          "fill_finish_reserved_backups": backups,
                          "fill_finish_reserved_common_cause": common_cause,
                          "programmes": programmes}
                         for label, share, clock, lag, failure, backups, common_cause, programmes in unpacked],
            "variant_definition": ("each fill-finish node pre-reserved independently with the variant's share; an "
                                   "unreserved bound node is usable only after its sampled acquisition lead time, "
                                   "counted from binding (the fill step being ready) or from Day 0; a reserved "
                                   "bound node is usable at once unless the activation lag is on, in which case it "
                                   "waits its sampled activation lag on the same clock; with a reserved-failure "
                                   "probability P above 0 a reserved node fails to activate with probability P "
                                   "(uncalibrated what-if, no published rate) and waits the acquisition lead time "
                                   "like an unreserved node, unless reserved backups are set, in which case that "
                                   "many other reserved nodes are tried first, each with its own failure draw, "
                                   "before the lead time (failures assumed independent unless a common-cause "
                                   "probability Q is set, in which case reserved nodes are grouped by "
                                   "illustrative region only and a node fails if its region's common-cause "
                                   "draw, probability Q, one draw per region, or its own per-node draw, P, "
                                   "fails, so same-region backups share the common cause and other-region "
                                   "backups do not; the spare reservations "
                                   "are counted as spare_reservations_held and mean "
                                   "spare_reserved_node_days_unused from day 0 (held from the start of the run) "
                                   "to the first fill or the horizon, "
                                   "never priced, and their cost is not modelled on single-programme rows; "
                                   "on multi-programme rows (programmes above 1 with backups) each programme "
                                   "holds up to that many reserved spare nodes from day 0 (ranks 2 to N+1 of "
                                   "its eligible reserved order, rank 1 left free for its primary) out of "
                                   "the pool the others can bind, released at the holder's first fill, "
                                   "per-programme rows carry their held spares, unused node-days and "
                                   "spare-contention wait, and the network total reports first-lot days "
                                   "recovered, first-lot days lost by any programme versus the same "
                                   "programme count with no backups, and net, paired against that same "
                                   "programme count with no backups: the capacity cost to other programmes "
                                   "is modelled in their days, any monetary cost is not); "
                                   "paired differences are other minus default"),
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

    def fmt_signed(v):
        # "First lot vs default" is a signed slip: keep the "+" so slips
        # read as slips (zero stays plain, as in the published table).
        return "beyond horizon" if v is None else f"+{v:g}" if v > 0 else f"{v:g}"

    lines = [f"# Pre-reserved fill-finish capacity ({metrics.LABEL})", "", comparison["notice"], "",
             f"Base seed {cfg['base_seed']}, {cfg['replicates_per_arm']} replicates per arm (the default run's "
             f"converged set; {cfg['sampling']} sampling), common random numbers. Confidence: "
             f"{comparison['confidence']['level']}.", ""]
    head = ["Arm", "Fill-finish capacity", "First GMP lot p50 (d)", "p90 (d)", f"Share within {w} d",
            f"Doses by day {w} p50", f"Doses by day {w} mean", "Bound node reserved", "First lot vs default (mean d)",
            "Spare reservations held", "Spare node-days unused (mean)",
            "Recovered (mean d)", "Lost (mean d)", "Net (mean d)"]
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
                                            "" if label == "default" else fmt_signed(diff),
                                            fmt(r["spare_reservations_held"]) if "spare_reservations_held" in r else "",
                                            fmt(r["spare_reserved_node_days_unused"])
                                            if "spare_reserved_node_days_unused" in r else "",
                                            fmt(r["network_total"]["recovered_days_mean"])
                                            if "network_total" in r else "",
                                            fmt(r["network_total"]["lost_days_mean"])
                                            if "network_total" in r else "",
                                            fmt(r["network_total"]["net_days_mean"])
                                            if "network_total" in r else ""]) + " |")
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
