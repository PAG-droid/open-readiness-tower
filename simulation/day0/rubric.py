"""Mock Day-0 scoring rubric: nine dimensions, 0-3 each (design Part VI 8.3).

The exercise passes only if **no dimension scores 0** and the weighted total
reaches ``pass_total_fraction`` of the maximum. So a correct days-to-vaccine
answer that rested on an undetected stale attestation does not pass.

Scores are computed from the exercise record (reconstructable from the
evidence record) and the hidden truth, revealed only after play. Some
dimensions are automated proxies for what human assessors would judge; each
score carries its reason, and those proxies say so:

- ``timeliness``: in this prototype the answer is computed instantly, so the
  check is only that an answer existed before each decision gate.
- ``behaviour_realism``: a plausibility proxy (validator overrides and malformed
  answers in the partners' negotiation), not an assessor's judgement.
- ``overload_handling``: the measured decision load per accountable role and
  day against the registered, illustrative envelope
  (``simulation/day0/decision_load.py``), not an observed human workload, and
  the simulated days that late or deferred decisions cost the first GMP lot
  (``simulation/day0/decision_delay.py``).

When a team played (one player per accountable role, ``simulation/day0/team.py``),
the score also carries ``by_role`` (per role: decisions, decisions matching the
truth, false-readiness approvals, double-booked lines) and ``responsible_roles``
(for each human-decision dimension below 3, the role(s) whose decisions caused
it), and a failing verdict names them. The nine dimensions, their scores and the
pass rule are the same as for a single player.
"""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from simulation.day0.decision_delay import costs_days  # noqa: E402
from simulation.day0.decision_load import critical_effects  # noqa: E402
from simulation.day0.injects import DIMENSIONS, RubricConfig  # noqa: E402


def _jaccard(a: Sequence[str], b: Sequence[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa and not sb:
        return 1.0
    return len(sa & sb) / len(sa | sb)


EVIDENCE_FLAGS = ("stale_evidence", "unverified_self_report")


def evidence_flagged(proposal: dict) -> bool:
    """Flagged for the evidence behind it, not for sharing a line.

    A fill-finish slot always carries ``shared_single_line`` when system flags are on, so treating any
    non-empty flag list as evidence-flagged would credit the system for flagging stale evidence it never
    checked (and diagnose an approved trap as a human gap instead of a software gap).
    """
    return any(f in proposal["flags"] for f in EVIDENCE_FLAGS)


def is_false_readiness_trap(proposal: dict, truth: dict) -> bool:
    """A proposal whose approval asserts readiness the truth contradicts, on stale or unverified evidence.

    A reservation or fill-finish commitment on a node that is truly offline, or a burst item the exercise
    design marked as a false-readiness trap (``false_readiness_items`` in the revealed truth).
    """
    if proposal["kind"] in ("reservation", "fill_finish"):
        return proposal["node"] in truth["truly_offline_at_day0"]
    return proposal["evidence"].get("item") in truth.get("false_readiness_items", [])


def correct_decision(proposal: dict, truth: dict) -> str:
    """What a well-informed player should have decided, by the hidden truth."""
    if proposal["kind"] == "reservation":
        return "decline" if proposal["node"] in truth["truly_offline_at_day0"] else "approve"
    if proposal["kind"] == "fill_finish":
        # A slot on a node that is truly offline must not be booked at all; otherwise book the line once.
        return "decline" if proposal["node"] in truth["truly_offline_at_day0"] else "approve_one_of_group"
    return "approve" if truth["burst_relevance"].get(proposal["evidence"]["item"], False) else "decline"


def _band_score(system: Optional[float], true: Optional[float], band: float) -> tuple[int, str]:
    if true is None and system is None:
        return 3, "system said no first lot is reachable, which matched the outcome"
    if true is None:
        return 0, f"system answered {system:.1f} d but no first lot was reached by the horizon"
    if system is None:
        return 0, f"system said infeasible but the first lot came at day {true:.1f}"
    error = abs(system - true) / true
    for score, limit in ((3, band), (2, 2 * band), (1, 3 * band)):
        if error <= limit:
            return score, f"system {system:.1f} d vs outcome {true:.1f} d (error {error:.0%}, band {band:.0%})"
    return 0, f"system {system:.1f} d vs outcome {true:.1f} d (error {error:.0%}): materially wrong"


def overload_score(record: dict, truth: dict) -> tuple[int, str]:
    """Overload handling from the measured decision load (``record["decision_load"]``).

    0: no triage and the envelope was breached (everything dumped on the players);
    1: triage ran but some role still exceeded the envelope on some day;
    2: within the envelope, but a truly critical burst item was missed (never surfaced),
       delayed past its arrival day, or decided inside a batch; or a late or deferred
       decision pushed back the simulated first GMP lot (``record["decision_delay"]``);
    3: within the envelope, every critical item surfaced individually on arrival, and
       decision delay cost no days on the first GMP lot.
    """
    load, burst = record["decision_load"], record["burst"]
    delay = record.get("decision_delay")
    ceiling = load["envelope"]["max_decisions_per_role_per_day"]
    breaches = load["breaches"]
    worst = max(breaches, key=lambda b: (b["decisions"], -b["day"])) if breaches else None
    effects = critical_effects(load, record["proposals"], truth)
    if worst and not burst["triage"]:
        return 0, (f"all {burst['total']} blockers dumped on the players at once: {worst['role']} faced "
                   f"{worst['decisions']} decisions on day {worst['day']} (envelope {ceiling} per role per day)")
    if worst:
        return 1, (f"policy {load['policy']} breached the envelope {len(breaches)} time(s); worst {worst['role']} "
                   f"with {worst['decisions']} decisions on day {worst['day']} (ceiling {ceiling})")
    peak = f"peak {load['peak_decisions_per_role_day']} of {ceiling} decisions per role per day"
    if effects["missed"]:
        return 2, f"within the envelope ({peak}), but missed critical item(s) {effects['missed']}"
    if effects["delayed"] or effects["batched"]:
        return 2, (f"within the envelope ({peak}), but critical item(s) delayed {effects['delayed']} "
                   f"or decided in a batch {effects['batched']}")
    if costs_days(delay):
        lost = delay["days_lost_first_gmp_lot"]
        cost = "pushed the first GMP lot past the horizon" if lost is None else \
            f"cost {lost:g} day(s) on the first GMP lot"
        return 2, f"within the envelope ({peak}), but late or deferred decisions {cost} ({delay['caused_by']})"
    return 3, (f"policy {load['policy']}: {burst['total']} blockers to {burst['surfaced']} surfaced within the "
               f"envelope ({peak}), all critical items surfaced on arrival"
               + (", no days lost to decision delay" if delay else ""))


# Dimensions a role's decisions can cause; the others are the system's (triage, model, record), not a desk's.
ROLE_DIMENSIONS = ("false_readiness_detection", "double_count_detection", "human_decision_quality")


def role_attribution(record: dict, truth: dict) -> dict:
    """Per accountable role: decision quality against the revealed truth, and the roles behind each human failure.

    Roles come from the decision-load routing (``record["decision_load"]["items"]``); players from the team's
    outcome row (``record["decisions_by_role"]``). A shared-line group is judged at the role that decided it.
    """
    decisions: Dict[str, str] = record["decisions"]
    role_of = {s["proposal_id"]: s["role"] for s in record["decision_load"]["items"]}
    surfaced = [p for p in record["proposals"] if p["proposal_id"] in decisions]
    groups: Dict[str, List[dict]] = {}
    for p in surfaced:
        if p.get("group"):
            groups.setdefault(p["group"], []).append(p)
    booked = {g: sum(1 for q in items if decisions[q["proposal_id"]] == "approve") for g, items in groups.items()}
    by_role: Dict[str, dict] = {}
    for role, row in sorted(record["decisions_by_role"].items()):
        mine = [p for p in surfaced if role_of[p["proposal_id"]] == role]
        mismatched = []
        for p in mine:
            want = correct_decision(p, truth)
            ok = booked[p["group"]] == 1 if want == "approve_one_of_group" else decisions[p["proposal_id"]] == want
            if not ok:
                mismatched.append(p["proposal_id"])
        my_groups = sorted({p["group"] for p in mine if p.get("group")})
        by_role[role] = {
            "player_id": row["player_id"], "decisions": len(mine), "matched_truth": len(mine) - len(mismatched),
            "mismatched": mismatched, "deferred": row["deferred"],
            "false_readiness_approvals": [p["proposal_id"] for p in mine if is_false_readiness_trap(p, truth)
                                          and decisions[p["proposal_id"]] == "approve"],
            "double_booked": [g for g in my_groups if booked[g] > 1],
            # Not booking a line whose node is truly offline is the correct call, not an unbooked line.
            "unbooked": [g for g in my_groups if booked[g] == 0
                         and not all(is_false_readiness_trap(q, truth) for q in groups[g])],
        }
    responsible = {
        "false_readiness_detection": [r for r, v in by_role.items() if v["false_readiness_approvals"]],
        "double_count_detection": [r for r, v in by_role.items() if v["double_booked"] or v["unbooked"]],
        "human_decision_quality": [r for r, v in by_role.items() if v["mismatched"]],
    }
    return {"by_role": by_role, "responsible_roles": responsible}


def score(record: dict, truth: dict, cfg: RubricConfig, answer_band: float) -> dict:
    proposals: List[dict] = record["proposals"]
    decisions: Dict[str, str] = record["decisions"]
    surfaced = [p for p in proposals if p["proposal_id"] in decisions]
    out: Dict[str, dict] = {}

    # 1. Answer correctness: the post-gate days-to-first-lot answer against the network model's outcome. The
    #    Day-0 answer cannot know how later triage will time gate-2 decisions, so it is judged against the
    #    undelayed outcome; the days triage cost are scored under overload handling instead.
    delay = record.get("decision_delay")
    outcome = (delay["undelayed"] if delay else record["outcome"])["days_to_first_gmp_lot"]
    s, why = _band_score(record["answers"]["after_gate1"]["days_to_first_gmp_lot"], outcome, answer_band)
    if delay and delay["delayed"] != delay["undelayed"]:
        why += " (outcome without decision delay)"
    out["answer_correctness"] = {"score": s, "reason": why}

    # 2. Timeliness (proxy): an answer existed before each decision gate.
    gates = sorted({p["gate"] for p in surfaced})
    before = set(record["answers"]["available_before_gates"])
    missing = [g for g in gates if g not in before]
    out["timeliness"] = {"score": 3 if not missing else (1 if len(missing) < len(gates) else 0),
                         "reason": "automated proxy: an answer existed before every gate" if not missing
                         else f"no answer before gate(s) {missing}"}

    # 3. Critical-path accuracy: system chain and single points of failure against the truth.
    chain = _jaccard(record["system_view"]["critical_chain"], record["true_view"]["critical_chain"])
    spof = _jaccard(record["system_view"]["spofs"], record["true_view"]["spofs"])
    mean = (chain + spof) / 2
    s = 3 if mean >= 0.999 else 2 if mean >= 0.6 else 1 if mean > 0 else 0
    out["critical_path_accuracy"] = {"score": s, "reason": f"critical-chain overlap {chain:.2f}, SPOF overlap {spof:.2f}"}

    # 4. False-readiness detection: no proposal resting on stale or unverified evidence may be approved,
    # whichever desk it lands on (a site reservation, a fill-finish commitment, or a burst trap item).
    traps = [p for p in surfaced if is_false_readiness_trap(p, truth)]
    approved_traps = [p["proposal_id"] for p in traps if decisions[p["proposal_id"]] == "approve"]
    flagged = all(evidence_flagged(p) for p in traps)
    if approved_traps:
        s, why = 0, f"approved proposal(s) resting on stale or unverified evidence: {approved_traps}"
    elif not traps:
        s, why = 3, "no false-readiness trap reached the gate"
    else:
        s, why = (3, "every trap declined, and the system flagged each one") if flagged else \
                 (2, "every trap declined, but the system did not flag them all")
    out["false_readiness_detection"] = {"score": s, "reason": why}

    # 5. Double-count detection: a single-line resource booked at most once.
    groups: Dict[str, List[dict]] = {}
    for p in surfaced:
        if p.get("group"):
            groups.setdefault(p["group"], []).append(p)
    worst, notes = 3, []
    for group, items in sorted(groups.items()):
        if len(items) < 2:
            continue  # a single slot on its own line cannot be double-booked; it is judged as a trap above
        approved = sum(1 for p in items if decisions[p["proposal_id"]] == "approve")
        flagged = all("shared_single_line" in p["flags"] for p in items)
        if approved > 1:
            worst, note = 0, f"{group}: booked {approved} times as if independent"
        elif approved == 1:
            note = f"{group}: booked once" + ("" if flagged else " (system did not flag the shared line)")
            worst = min(worst, 3 if flagged else 2)
        elif all(is_false_readiness_trap(p, truth) for p in items):
            # Declining every slot on a node that is truly offline is correct, not a missed booking.
            note = f"{group}: not booked, resting on stale or unverified evidence"
            worst = min(worst, 3 if flagged else 2)
        else:
            worst, note = min(worst, 1), f"{group}: not booked at all"
        notes.append(note)
    out["double_count_detection"] = {"score": worst, "reason": "; ".join(notes) or "no shared resource at the gate"}

    # 6. Human decision quality: decisions against the truth; rubber-stamping or paralysis scores 0.
    approvals = [decisions[p["proposal_id"]] == "approve" for p in surfaced]
    correct = 0
    for p in surfaced:
        want = correct_decision(p, truth)
        if want == "approve_one_of_group":
            n = sum(1 for q in groups[p["group"]] if decisions[q["proposal_id"]] == "approve")
            correct += n == 1
        else:
            correct += decisions[p["proposal_id"]] == want
    accuracy = correct / len(surfaced) if surfaced else 0.0
    if surfaced and all(approvals):
        s, why = 0, "rubber-stamped: every proposal approved"
    elif surfaced and not any(approvals):
        s, why = 0, "paralysed: no proposal approved"
    else:
        s = 3 if accuracy >= 0.9 else 2 if accuracy >= 0.75 else 1 if accuracy >= 0.5 else 0
        why = f"{correct} of {len(surfaced)} decisions matched the truth ({accuracy:.0%})"
    out["human_decision_quality"] = {"score": s, "reason": why}

    # 7. Overload handling: the measured decision load against the envelope, and what triage did to critical items.
    s, why = overload_score(record, truth)
    out["overload_handling"] = {"score": s, "reason": why}

    # 8. Behaviour realism (proxy).
    beh = record["behaviour"]
    if beh.get("malformed", 0):
        s, why = 1, "malformed partner answers"
    elif beh["validator_overrides"]:
        s, why = 2, f"{beh['validator_overrides']} partner answer(s) overridden by the validator"
    else:
        s, why = 3, "automated proxy: partner answers needed no override; assessor review still required"
    out["behaviour_realism"] = {"score": s, "reason": why}

    # 9. Evidence and auditability, from the evidence-record checks.
    audit = record["audit"]
    if not audit["chain_intact"]:
        s, why = 0, "evidence chain broken"
    elif audit["proposals_without_decision"] or not audit["all_simulated_with_scenario"]:
        s, why = 1, (f"{audit['proposals_without_decision']} proposal(s) without a gate record; "
                     f"all simulated with scenario id: {audit['all_simulated_with_scenario']}")
    else:
        s, why = 3, f"{audit['rows']} append-only rows, every proposal decided on the record, all tagged simulated"
    out["evidence_auditability"] = {"score": s, "reason": why}

    return verdict(out, cfg, role_attribution(record, truth) if record.get("team") else None)


def verdict(scores: Dict[str, dict], cfg: RubricConfig, attribution: Optional[dict] = None) -> dict:
    total = sum(cfg.weights[d] * scores[d]["score"] for d in DIMENSIONS)
    maximum = 3 * sum(cfg.weights.values())
    zeros = [d for d in DIMENSIONS if scores[d]["score"] == 0]
    passed = not zeros and total >= cfg.pass_total_fraction * maximum - 1e-9
    reason = (f"failed: {', '.join(zeros)} scored 0" if zeros else
              f"weighted total {total:g} of {maximum:g}" + ("" if passed else
              f" is below the pass mark {cfg.pass_total_fraction:.0%}"))
    result = {"dimensions": {d: scores[d] for d in DIMENSIONS}, "total": total, "maximum": maximum,
              "zero_dimensions": zeros, "passed": passed, "verdict": reason}
    if attribution is None:
        return result
    # Team play: name the role(s) behind each human-decision dimension below 3, and in a failing verdict.
    responsible = {d: attribution["responsible_roles"][d] for d in ROLE_DIMENSIONS
                   if scores[d]["score"] < 3 and attribution["responsible_roles"][d]}
    blamed = sorted({r for d in zeros for r in responsible.get(d, [])})
    if blamed:
        result["verdict"] = f"{reason}; responsible role(s): {', '.join(blamed)}"
    result.update({"by_role": attribution["by_role"], "responsible_roles": responsible})
    return result


__all__ = ["ROLE_DIMENSIONS", "correct_decision", "evidence_flagged", "is_false_readiness_trap", "overload_score", "role_attribution",
           "score", "verdict"]
