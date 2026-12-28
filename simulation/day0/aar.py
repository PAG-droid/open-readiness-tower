"""After-action review of a mock Day-0 exercise (design Part VI 8.4).

1. RECONSTRUCT the exercise record from the evidence record alone
   (``reconstruct``), including an audit of the rows: chain intact, every row
   simulated with a scenario id, every surfaced proposal decided on the record.
2. REVEAL the hidden truth, checked against the SHA-256 stored at the start.
3. SCORE the nine rubric dimensions.
4. DIAGNOSE each dimension below 3 as a model, software, agent, human or data
   gap, attributed from what the record shows (for example, a trap the system
   flagged but the player approved is a human gap; an unflagged trap is a
   software gap). When a team played, a human-decision finding also names the
   accountable role(s) whose player caused it.
5. ACTIONS: each finding becomes a PROPOSED action with a synthetic owner and a
   due date, appended to the evidence record as ``simulated``.
6. RECALIBRATE: model-gap findings name the register entries to calibrate first.

Synthetic throughout; the owners are synthetic role ids, not people.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sys
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from open_readiness_schemas.models import ActionRecord  # noqa: E402
from services.evidence_record.ledger import EvidenceLedger  # noqa: E402
from simulation.day0.injects import ExerciseConfig  # noqa: E402
from simulation.day0.rubric import evidence_flagged, is_false_readiness_trap, score  # noqa: E402

EPOCH = datetime(2030, 1, 1)
RECALIBRATE = {
    "answer_correctness": ["archetype.*.capability.tech_transfer_speed", "graph.*.*.duration"],
    "behaviour_realism": ["behaviour.thresholds.*", "archetype.*.behaviour.*"],
}


def reconstruct(ledger: EvidenceLedger, exercise_id: str) -> dict:
    """The exercise record, rebuilt from the evidence record only."""
    headers = ledger.rows("run", record_id=exercise_id)
    outcomes = ledger.rows("run", record_id=f"{exercise_id}:outcome")
    if not headers or not outcomes:
        raise ValueError(f"exercise {exercise_id!r} is not complete in the evidence record")
    header, outcome = headers[0], outcomes[0]
    sid = header.scenario_id
    try:
        ledger.verify_chain()
        intact = True
    except ValueError:
        intact = False
    rows = [r for r in ledger.rows() if r.scenario_id == sid]
    proposals, decisions, decided = [], {}, set()
    for row in rows:
        if row.kind == "proposal" and "proposal" in row.body:
            proposals.append(row.body["proposal"])
        elif row.kind == "transition" and row.body.get("machine") == "commit_gate":
            decided.add(row.body["proposal_id"])
            if row.body["decision"] in ("approve", "decline"):
                decisions[row.body["proposal_id"]] = row.body["decision"]
    body = outcome.body
    team = {"team": header.body["team"], "decisions_by_role": body["decisions_by_role"]} \
        if "team" in header.body else {}
    return {
        "exercise_id": exercise_id,
        "seed": header.body["seed"],
        "player_id": header.body["player_id"],
        "scenario_id": sid,
        "truth_sha256": header.body["truth_sha256"],
        "operating_states": body["operating_states"],
        "proposals": proposals,
        "decisions": decisions,
        "answers": body["answers"],
        "outcome": body["outcome"],
        "system_view": body["system_view"],
        "true_view": body["true_view"],
        "burst": body["burst"],
        "decision_load": body["decision_load"],
        "decision_delay": body.get("decision_delay"),
        "behaviour": body["behaviour"],
        "audit": {
            "rows": len(rows),
            "chain_intact": intact,
            "all_simulated_with_scenario": all(r.provenance == "simulated" and r.scenario_id for r in rows),
            "proposals_without_decision": sum(1 for p in proposals if p["proposal_id"] not in decided),
        },
        **team,
    }


def diagnose(dimension: str, result: dict, record: dict, truth: dict) -> str:
    decisions = record["decisions"]
    surfaced = [p for p in record["proposals"] if p["proposal_id"] in decisions]
    if dimension == "false_readiness_detection":
        traps = [p for p in surfaced if is_false_readiness_trap(p, truth)]
        # Only an evidence flag counts: a shared-line flag alone does not show the system checked freshness.
        return "software_gap" if any(not evidence_flagged(p) for p in traps) else "human_gap"
    if dimension == "double_count_detection":
        groups: dict = {}
        for p in surfaced:
            if p.get("group"):
                groups.setdefault(p["group"], []).append(p)
        shared = [p for items in groups.values() if len(items) > 1 for p in items]
        return "software_gap" if any("shared_single_line" not in p["flags"] for p in shared) else "human_gap"
    if dimension == "answer_correctness":
        approved_traps = [p for p in surfaced if is_false_readiness_trap(p, truth)
                          and decisions[p["proposal_id"]] == "approve"]
        return "data_gap" if approved_traps else "model_gap"
    return {"human_decision_quality": "human_gap", "overload_handling": "software_gap",
            "behaviour_realism": "model_gap", "evidence_auditability": "software_gap",
            "timeliness": "software_gap", "critical_path_accuracy": "software_gap"}[dimension]


def after_action(ledger: EvidenceLedger, exercise_id: str, truth: dict, cfg: ExerciseConfig) -> dict:
    record = reconstruct(ledger, exercise_id)
    revealed = sha256(json.dumps(truth, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    if revealed != record["truth_sha256"]:
        raise ValueError("revealed truth does not match the hash recorded before play")
    scored = score(record, truth, cfg.rubric, cfg.answer_band)
    findings: List[dict] = []
    for dimension, result in scored["dimensions"].items():
        if result["score"] >= 3:
            continue
        gap = diagnose(dimension, result, record, truth)
        finding = {"dimension": dimension, "score": result["score"], "gap": gap, "owner": cfg.aar_owners[gap],
                   "finding": result["reason"], "recalibrate": RECALIBRATE.get(dimension, []) if gap == "model_gap" else []}
        roles = scored.get("responsible_roles", {}).get(dimension)
        if roles:
            finding["roles"] = roles
            finding["finding"] += f" (responsible role(s): {', '.join(roles)})"
        findings.append(finding)
    actions = []
    with ledger.transaction():
        for n, finding in enumerate(findings, start=1):
            action = ActionRecord(
                action_id=f"{exercise_id}:AAR-{n:02d}", domain="EXERCISE",
                title=f"After-action: {finding['dimension'].replace('_', ' ')} ({finding['gap'].replace('_', ' ')})",
                description=finding["finding"], assigned_human_owner=finding["owner"], executing_partner_id="control",
                created_at=EPOCH, updated_at=EPOCH, verification_deadline=EPOCH + timedelta(days=cfg.aar_due_days))
            ledger.record_proposal(action, "simulated", record["scenario_id"])
            actions.append({"action_id": action.action_id, "state": action.state.value, "owner": finding["owner"],
                            "due_day": cfg.aar_due_days, "title": action.title})
        ledger.append("run", "simulated", {"kind": "day0_aar", "exercise_id": exercise_id, "truth": truth,
                                           "score": scored, "findings": findings},
                      scenario_id=record["scenario_id"], subject=exercise_id, record_id=f"{exercise_id}:aar")
    return {"label": "SYNTHETIC / ILLUSTRATIVE / provenance: simulated", "exercise_id": exercise_id,
            "record": record, "truth": truth, "score": scored, "findings": findings, "actions": actions}


def render_load(load: dict) -> List[str]:
    """Markdown lines for the decision-load section of the review."""
    ceiling = load["envelope"]["max_decisions_per_role_per_day"]
    lines = ["## Decision load", "",
             f"Triage policy `{load['policy']}`; envelope {ceiling} decisions per accountable role per day "
             "(illustrative governance choice). Peak "
             f"{load['peak_decisions_per_role_day']}; {len(load['breaches'])} breach(es).", "",
             "| Role | Required | Decisions | Delayed | Deferred | Batched | Peak per day (day) | Max queue |",
             "|---|---|---|---|---|---|---|---|"]
    for role, r in load["roles"].items():
        lines.append(f"| {role} | {r['required']} | {r['decisions']} | {r['delayed']} | {r['deferred']} | "
                     f"{r['batched']} | {r['peak_decisions_per_day']} (day {r['peak_day']}) | {r['max_queue']} |")
    for b in load["breaches"]:
        lines.append(f"- Breach: `{b['role']}` faced {b['decisions']} decisions on day {b['day']} (ceiling {b['ceiling']}).")
    return lines


def render_roles(score: dict) -> List[str]:
    """Markdown lines for the per-role decision-quality section (team play only)."""
    lines = ["## Decisions by role", "",
             "Each accountable role's player, scored against the revealed truth. A shared-line booking is judged "
             "at the role that decided it.", "",
             "| Role | Player | Decisions | Matched truth | Deferred | False-readiness approvals | Double-booked |",
             "|---|---|---|---|---|---|---|"]
    for role, r in score["by_role"].items():
        lines.append(f"| {role} | {r['player_id']} | {r['decisions']} | {r['matched_truth']} | {r['deferred']} | "
                     f"{', '.join(r['false_readiness_approvals']) or '-'} | {', '.join(r['double_booked']) or '-'} |")
    for dim, roles in score["responsible_roles"].items():
        lines.append(f"- {dim.replace('_', ' ')}: responsible role(s) {', '.join(roles)}.")
    return lines


def escalation_text(delay: dict) -> str:
    """One sentence: how long a deferred item waited for escalation in this run (default, sampled or sweep)."""
    esc = delay.get("escalation_wait")
    if esc is None:
        return (f"A deferred item is taken as escalated and decided {delay['deferred_wait_days']} days after it "
                "arrived (registered, uncalibrated).")
    if esc["mode"] == "sampled":
        prior = esc["prior"]
        return (f"Opt-in sampled escalation wait: each deferred item is decided after a wait drawn from a triangular "
                f"{prior['low']:g}/{prior['mode']:g}/{prior['high']:g}-day prior, rounded up to whole days "
                f"(draw {esc['draw']}; registered, uncalibrated; the default is a fixed {esc['default_days']} days).")
    return (f"Escalation-sweep run: a deferred item is decided {esc['days']} days after it arrived (a registered sweep "
            f"value, uncalibrated; the default is {esc['default_days']} days).")


def render_delay(delay: dict) -> List[str]:
    """Markdown lines for the decision-delay section: days lost on the first GMP lot, per role and per item."""
    lost = delay["days_lost_first_gmp_lot"]
    before, after = delay["undelayed"], delay["delayed"]
    doses = next(k for k in before if k.startswith("illustrative_doses_by_day_"))
    total = "pushed past the horizon" if lost is None else f"{lost:g} day(s)"
    summary = (f"Days lost on the first GMP lot to late or deferred decisions: {total} "
               f"(day {before['days_to_first_gmp_lot']} undelayed, {after['days_to_first_gmp_lot']} with the delays).")
    if before[doses] is not None and after[doses] is not None:
        summary += (f" Illustrative doses by day {doses.rsplit('_', 1)[1]}: {before[doses]:g} undelayed, "
                    f"{after[doses]:g} with the delays.")
    lines = ["## Decision delay", "", summary, "", escalation_text(delay)
             + " Per-role and per-item figures re-run the response with only those delays.", ""]
    lines += ["| Role | Days lost |", "|---|---|"]
    lines += [f"| {role} | {'past horizon' if v is None else f'{v:g}'} |" for role, v in delay["days_lost_by_role"].items()]
    if delay["items"]:
        lines += ["", "| Item | Role | Unblocks | Delay (days) | Effect | Days lost alone |", "|---|---|---|---|---|---|"]
        for r in delay["items"]:
            alone = "past horizon" if r["days_lost_alone"] is None else f"{r['days_lost_alone']:g}"
            lines.append(f"| {r['item']}{' (deferred)' if r['deferred'] else ''} | {r['role']} | {r['activity']} | "
                         f"{r['delay_days']} | {r['effect'].replace('_', ' ')} | {alone} |")
    return lines


def render_markdown(aar: dict) -> str:
    s, rec = aar["score"], aar["record"]
    lines = [f"# After-action review: {aar['exercise_id']}", "",
             "SYNTHETIC / ILLUSTRATIVE / provenance: simulated. Not a forecast; authorizes nothing.", "",
             f"**Result: {'PASS' if s['passed'] else 'FAIL'}** ({s['verdict']}).", "",
             (f"Team `{rec['team']['team_id']}` (default player `{rec['team']['default_player']}`)"
              if rec.get("team") else f"Player `{rec['player_id']}`")
             + f", scenario `{rec['scenario_id']}`, seed {rec['seed']}.", "",
             "## Answer versus outcome", "",
             f"- System answer after gate 1: {rec['answers']['after_gate1']['days_to_first_gmp_lot']} days "
             f"from {rec['answers']['after_gate1']['from_sites']}",
             f"- Simulated outcome: first GMP lot at {rec['outcome']['days_to_first_gmp_lot']} days "
             f"(site {rec['outcome']['site_node']})", "",
             "## Rubric", "", "| Dimension | Score | Reason |", "|---|---|---|"]
    lines += [f"| {d.replace('_', ' ')} | {v['score']} | {v['reason']} |" for d, v in s["dimensions"].items()]
    if s.get("by_role"):
        lines += [""] + render_roles(s)
    lines += [""] + render_load(rec["decision_load"])
    if rec.get("decision_delay"):
        lines += [""] + render_delay(rec["decision_delay"])
    lines += ["", "## Revealed truth", "", f"- Truly offline at Day 0: {aar['truth']['truly_offline_at_day0']}",
              f"- Single-line resources: {aar['truth']['single_lines']}",
              f"- Critical burst items: {aar['truth']['burst_critical']}",
              f"- False-readiness burst items: {aar['truth'].get('false_readiness_items', [])}",
              "", "## Findings and actions", ""]
    if not aar["findings"]:
        lines.append("No dimension below 3.")
    for f, a in zip(aar["findings"], aar["actions"]):
        lines.append(f"- **{f['dimension'].replace('_', ' ')}** ({f['score']}; {f['gap'].replace('_', ' ')}): "
                     f"{f['finding']}. Action `{a['action_id']}` PROPOSED, owner `{a['owner']}`, due day {a['due_day']}."
                     + (f" Recalibrate first: {', '.join(f['recalibrate'])}." if f["recalibrate"] else ""))
    return "\n".join(lines) + "\n"


__all__ = ["after_action", "diagnose", "reconstruct", "render_delay", "render_load", "render_markdown",
           "render_roles"]
