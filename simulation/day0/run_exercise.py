"""Mock Day-0 exercise: one scenario, injects, a commit gate, scoring and an after-action review.

    python simulation/day0/run_exercise.py --seed 7 --player simulation/fixtures/day0/players/careful.json
    python simulation/day0/run_exercise.py --seed 7 --team simulation/fixtures/day0/teams/platform_trusting.json
    python simulation/day0/run_exercise.py --seed 7 --player simulation/fixtures/day0/players/careful.json \
        --stress-burst --escalation-wait sampled

Sequence (design Part VI 8.2):

1. Control composes a synthetic federation and a scenario with a 14-day warning,
   and resolves the injects to nodes. The hidden truth (which attested sites are
   really offline, which burst items matter) never enters the evidence record
   until the after-action review; only its SHA-256 does.
2. The operating-state machine walks routine -> enhanced (T-14) -> standby ->
   activated (Day 0).
3. Gate 1 (Day 0): the system answers "how many days to a first GMP lot, from
   which sites, what is blocking", then proposes site reservations and
   fill-finish slots, flagging stale, unverified or shared-line evidence. The
   player approves or declines each one. Approved actions move to APPROVED in the
   action state machine; agents never commit. With ``--team`` each proposal is
   decided by the player of its accountable role (``simulation/day0/team.py``).
4. The decisions shape the simulated world: only approved sites can be used,
   double-booking a single line slows fill-finish, and an approved site goes
   offline mid-response. The discrete-event network model then runs the truth.
5. Gate 2 (day 30): an overload burst of blockers. A configurable triage
   policy (``simulation/day0/decision_load.py``) decides what surfaces, when
   and how it is grouped; the player decides on what surfaces. The decision
   load per accountable role and per day is measured against a registered,
   illustrative envelope and recorded with the outcome. A late or deferred
   decision on an item that unblocks an activity holds that activity back, and
   the same truth run is recomputed (``simulation/day0/decision_delay.py``), so
   the outcome carries the days lost to decision delay. A deferred item waits
   the registered 14 days for escalation; ``--escalation-wait sampled`` draws
   each deferred item's wait from the registered opt-in prior instead, and
   ``--escalation-wait <days>`` takes one of the registered sweep values.
6. After-action review (``simulation/day0/aar.py``): rebuild the record from the
   evidence record, reveal the truth, score the nine rubric dimensions,
   attribute each failure to a gap, and log findings as PROPOSED actions.

Everything is synthetic and simulated, rests on synthetic nodes, and
authorizes nothing. Synthetic players' approvals are simulations, not human
authorizations.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sys
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from open_readiness_fsm.engine import ActionStateMachine  # noqa: E402
from open_readiness_schemas.models import ActionRecord, ActionState  # noqa: E402
from open_readiness_schemas.outbreak import (  # noqa: E402
    MaterialShock,
    NetworkState,
    OfflineWindow,
    PlatformDecision,
    ScenarioTiming,
)
from open_readiness_schemas.partners import FederationSpec  # noqa: E402
from open_readiness_schemas.simulation import RandomStreams  # noqa: E402
from services.constraint_solver.critical_path import DEFAULT_WINDOW_DAYS, ResourceState, solve, spof_sweep  # noqa: E402
from services.evidence_record.ledger import EvidenceLedger  # noqa: E402
from simulation.behaviour.negotiation import load_behaviour_config, reachable_capacity, rule_policy  # noqa: E402
from simulation.day0.injects import (  # noqa: E402
    ExerciseConfig,
    Proposal,
    injects_of,
    load_config,
    load_player,
    propose_burst,
    propose_gate1,
    resolve_target,
)
from simulation.day0.decision_load import (  # noqa: E402
    POLICIES,
    DecisionLoadConfig,
    with_policy,
    with_stress_burst,
    batch_proposals,
    load_decision_load_config,
    load_owners,
    measure,
    owner_of,
    group_of,
    triage,
)
from simulation.day0.decision_delay import ESCALATION_STREAM, delayed_items, sampled_wait, time_cost  # noqa: E402
from simulation.day0.team import (  # noqa: E402
    Actor,
    Team,
    actor_id,
    decide_routed,
    decisions_by_role,
    load_team,
    player_id_for,
)
from simulation.monte_carlo.run_mc import static_view  # noqa: E402
from simulation.register.check import collect_parameters, load_register, require_registered  # noqa: E402
from simulation.scenarios.generator import generate_scenario, load_axes  # noqa: E402
from simulation.twin.attestation import attests, load_config as load_attestation_config  # noqa: E402
from simulation.twin.des import load_graph, load_twin_config, simulate_response  # noqa: E402
from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters  # noqa: E402
from simulation.twin.operating_states import ledger_recorder, load_policy, plan_from_scenario  # noqa: E402

MILESTONE = "days_to_first_gmp_lot"
EPOCH = datetime(2030, 1, 1)


def _digest(value: object) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


EscalationWaitChoice = Union[None, str, int]  # None or "fixed": registered default; "sampled"; or sweep days


def escalation_setting(load_cfg: DecisionLoadConfig, choice: EscalationWaitChoice, seed: int,
                       draw: int = 0) -> Tuple[Union[int, Callable[[str], int]], Optional[int], Optional[dict]]:
    """(wait for ``delayed_items``, fixed days for the record, ``escalation_wait`` record block or None).

    The default (``None`` or ``"fixed"``) is the registered ``decision_delay.deferred_wait_days`` and records
    nothing new. ``"sampled"`` draws each deferred item's wait from the registered prior on its named stream of
    ``RandomStreams(seed, draw)``. An integer must be one of the registered ``escalation_wait.sweep_days``.
    """
    default = load_cfg.decision_delay.deferred_wait_days
    options = load_cfg.escalation_wait
    if choice == "sampled":
        if draw < 0:
            raise ValueError("escalation draw must be non-negative")
        return sampled_wait(options.sampled, seed, draw), None, {
            "mode": "sampled", "prior": json.loads(options.sampled.model_dump_json()),
            "register_id": "decision_load.escalation_wait.sampled", "rounding": "up to whole days",
            "stream": f"{ESCALATION_STREAM}:<proposal_id>", "draw": draw, "default_days": default}
    if draw:
        raise ValueError("an escalation draw applies only to --escalation-wait sampled")
    if choice in (None, "fixed"):
        return default, default, None
    if isinstance(choice, bool) or not isinstance(choice, int):
        raise ValueError(f"escalation wait must be 'fixed', 'sampled' or whole days, not {choice!r}")
    if choice not in options.sweep_days:
        raise ValueError(f"escalation wait {choice} d is not a registered sweep value {options.sweep_days}")
    return choice, choice, {"mode": "sweep", "days": choice,
                            "register_id": "decision_load.escalation_wait.sweep_days", "default_days": default}


def system_answer(graph, twin, sites: Sequence[str], known_shocks: Dict[str, float], sequence_day: int) -> dict:
    """What the control layer can say from attested information: expected durations, approved sites, known shocks."""
    expected = graph.model_copy(update={"activities": [a.model_copy(update={"duration": None}) for a in graph.activities]})
    unavailable = [r for i, r in enumerate(twin.site_resources) if i >= len(sites)]
    multipliers = {r: known_shocks[c] for r, c in twin.material_resources.items() if c in known_shocks}
    state = ResourceState(unavailable=unavailable, multipliers=multipliers)
    result = solve(expected, state).milestones[MILESTONE]
    spofs = spof_sweep(expected, state, milestone=MILESTONE, window_days=DEFAULT_WINDOW_DAYS)
    return {
        "days_to_first_gmp_lot": round(result.days + sequence_day, 3) if result.feasible else None,
        "from_sites": list(sites[:len(twin.site_resources)]),
        "blocking": [] if result.feasible else ["no approved site for the drug-substance steps"],
        "critical_chain": list(result.critical_chain),
        "spofs": sorted({s.resource for s in spofs}),
    }


def run_exercise(cfg: ExerciseConfig, player: Actor, seed: int, ledger: Optional[EvidenceLedger] = None,
                 exercise_id: Optional[str] = None,
                 load_cfg: Optional[DecisionLoadConfig] = None, escalation_wait: EscalationWaitChoice = None,
                 escalation_draw: int = 0) -> Tuple[dict, dict, EvidenceLedger]:
    """Play one exercise. Returns (record, hidden truth, ledger). The record is also on the ledger.

    ``player`` is one scripted player deciding for every role, or a ``Team`` (one player per accountable role).
    ``escalation_wait`` and ``escalation_draw`` choose how long a deferred item waits for escalation
    (``escalation_setting``); the default is the registered fixed wait and leaves the record unchanged.
    """
    ledger = ledger or EvidenceLedger()
    team = player if isinstance(player, Team) else None
    exercise_id = exercise_id or f"D0-{seed}-{actor_id(player)}"
    load_cfg = load_cfg or load_decision_load_config()
    wait, wait_days, escalation = escalation_setting(load_cfg, escalation_wait, seed, escalation_draw)
    owners = load_owners()
    axes, twin, att, behaviour = load_axes(), load_twin_config(), load_attestation_config(), load_behaviour_config()
    graph, library = load_graph(twin.graph), load_archetypes()
    used = {a: library[a] for a, c in cfg.population.items() if c > 0}
    require_registered(load_register(), collect_parameters(axes, used, graph, twin, att, behaviour,
                                                           operating_policy=load_policy(), decision_load=load_cfg))
    unknown = sorted({b.unblocks for b in cfg.burst_items if b.unblocks} - set(graph.by_id()))
    if unknown:
        raise ValueError(f"burst items unblock activities not in graph {graph.graph_id}: {unknown}")

    # 1. Control: federation, scenario and inject resolution.
    streams = RandomStreams(seed, 0)
    nodes = compose_federation(FederationSpec(population=cfg.population, regions=cfg.regions), library, streams)
    draws = {n.id: sample_parameters(n, streams) for n in nodes}
    generated, scenario_truth = generate_scenario(axes, seed, 0, [n.id for n in nodes],
                                                  force_archetype=cfg.pathogen_archetype, force_offline_count=0)
    degraded = sorted(resolve_target(i.target, nodes) for i in injects_of(cfg, "connectivity_drop"))
    known_shocks = {"excipient": i.lead_time_multiplier for i in injects_of(cfg, "excipient_shock")}
    scenario = generated.model_copy(update={
        "scenario_id": f"{generated.scenario_id}-DAY0",
        "platform": PlatformDecision(selection_mode="forced", candidate_platforms=[cfg.platform],
                                     forced_platform=cfg.platform),
        "pathogen": generated.pathogen.model_copy(update={"sequence_available_day": cfg.sequence_available_day}),
        "network_state": NetworkState(degraded_connectivity=degraded),
        "material_shocks": [MaterialShock(material=m, lead_time_multiplier=v) for m, v in sorted(known_shocks.items())],
        "data_maturity_overlay": {},
        "timing": ScenarioTiming(signal=cfg.signal, enhanced_assessment_trigger=cfg.enhanced_assessment_trigger),
    })
    trapped = sorted(resolve_target(i.target, nodes)
                     for i in injects_of(cfg, "stale_attestation") + injects_of(cfg, "false_readiness_trap"))
    lines = {resolve_target(i.target, nodes): i.contention_multiplier for i in injects_of(cfg, "double_count_trap")}
    truth = {
        "scenario_id": scenario.scenario_id,
        "truly_offline_at_day0": trapped,
        "burst_relevance": {b.item: b.truth_relevant for b in cfg.burst_items},
        "burst_critical": sorted(b.item for b in cfg.burst_items if b.truth_relevant and b.priority == 1),
        "false_readiness_items": sorted(b.item for b in cfg.burst_items if b.false_readiness_trap),
        "single_lines": sorted(lines),
        "platform_fit": {p.value: f for p, f in scenario_truth.platform_fit.items()},
    }
    sid = scenario.scenario_id
    header = {
        "kind": "day0_exercise", "exercise_id": exercise_id, "seed": seed, "player_id": actor_id(player),
        "config_sha256": _digest(json.loads(cfg.model_dump_json())), "truth_sha256": _digest(truth),
        "injects": json.loads(json.dumps([i.model_dump(exclude_none=True) for i in cfg.injects])),
    }
    if team:
        header["team"] = team.describe()
    with ledger.transaction():
        ledger.append("run", "simulated", header, scenario_id=sid, subject=exercise_id, record_id=exercise_id)

    # 2. Operating states from the scenario's timing.
    states = plan_from_scenario(scenario, on_transition=ledger_recorder(ledger, sid))

    # 3. Gate 1: answer first, then proposals, then the player's decisions.
    attesting = {n.id: attests(n, scenario) for n in nodes}
    gate1 = propose_gate1(cfg, nodes, draws, attesting)
    reservations = [p for p in gate1 if p.kind == "reservation"]
    before = system_answer(graph, twin, [p.node for p in reservations], known_shocks, cfg.sequence_available_day)
    decisions = decide_routed(player, gate1, {p.proposal_id: owner_of(group_of(p, cfg, load_cfg), owners)
                                              for p in gate1})
    approved_sites = [p.node for p in reservations if decisions[p.proposal_id] == "approve"]
    after = system_answer(graph, twin, approved_sites, known_shocks, cfg.sequence_available_day)

    # 4. The world the decisions created, and the truth run.
    nodes_world = [n if n.id in approved_sites or n.capacity.drug_substance_capacity_per_run is None else
                   n.model_copy(update={"capacity": n.capacity.model_copy(update={"drug_substance_capacity_per_run": None})})
                   for n in nodes]
    shocks = dict(known_shocks)
    for line, multiplier in lines.items():
        booked = [p for p in gate1 if p.group == f"line:{line}" and decisions[p.proposal_id] == "approve"]
        if len(booked) > 1:
            shocks["fill_finish_capacity"] = multiplier
    world = scenario.model_copy(update={
        "network_state": NetworkState(offline_schedule=[OfflineWindow(node=n, from_day=0) for n in trapped],
                                      degraded_connectivity=degraded),
        "material_shocks": [MaterialShock(material=m, lead_time_multiplier=v) for m, v in sorted(shocks.items())],
    })
    extra = []
    for inject in injects_of(cfg, "site_offline"):
        if approved_sites:
            extra.append(OfflineWindow(node=approved_sites[0], from_day=inject.day,
                                       to_day=inject.day + (inject.duration_days or 1)))

    def respond(holds=None):
        """The truth run; ``holds`` push back activities whose unblocking decision came late (gate 2)."""
        return simulate_response(world, nodes_world, draws, graph, twin, att, RandomStreams(seed, 0),
                                 extra_shocks=extra, observe_planner=False, activity_holds=holds)

    undelayed = respond()
    graph_r, state, _slots = static_view(world, nodes_world, draws, graph, twin, RandomStreams(seed, 0))
    true_path = solve(graph_r, state).milestones[MILESTONE]
    true_spofs = spof_sweep(graph_r, state, milestone=MILESTONE, window_days=DEFAULT_WINDOW_DAYS)

    # 5. Gate 2: overload burst, triaged by the configured policy; decision load against the envelope.
    burst = propose_burst(cfg)
    slots = triage(gate1, burst, cfg, load_cfg, owners)
    slot_of = {s["proposal_id"]: s for s in slots}
    surfaced = [p for p in burst if slot_of[p.proposal_id]["surfaced_day"] is not None]
    deferred = [p for p in burst if slot_of[p.proposal_id]["surfaced_day"] is None]
    batches = batch_proposals(slots, burst)
    batched_ids = {pid for _, ids in batches.values() for pid in ids}
    role_of = {s["proposal_id"]: s["role"] for s in slots}
    role_of.update({batch: role_of[ids[0]] for batch, (_, ids) in batches.items()})
    decisions.update(decide_routed(player, [p for p in surfaced if p.proposal_id not in batched_ids], role_of))
    for batch, (proposal, ids) in batches.items():
        verdict = decide_routed(player, [proposal], role_of)[batch]
        decisions.update({pid: verdict for pid in ids})
    load = measure(slots, load_cfg, cfg.triage.policy, cfg.triage.enabled)
    # What the delays cost: hold the work each late decision unblocks, then re-run the same truth run.
    delay, timeline = time_cost(delayed_items(slots, burst, cfg, wait), undelayed, respond, sorted(load["roles"]),
                                wait_days, DEFAULT_WINDOW_DAYS, escalation)

    negotiation = reachable_capacity(nodes, draws, degraded, behaviour.default_envelope, rule_policy(behaviour),
                                     behaviour.agreement_window_days)

    # Evidence record: proposals, gate decisions, approvals through the action state machine.
    with ledger.transaction():
        for p in gate1 + surfaced + deferred:
            slot = slot_of[p.proposal_id]
            actor = player_id_for(player, slot["role"])
            action = ActionRecord(action_id=f"{exercise_id}:{p.proposal_id}", domain="EXERCISE", title=p.title,
                                  description=json.dumps(p.evidence, sort_keys=True),
                                  assigned_human_owner=actor, executing_partner_id=p.node or "control",
                                  created_at=EPOCH + timedelta(days=p.day), updated_at=EPOCH + timedelta(days=p.day))
            ledger.append("proposal", "simulated", {"proposal": json.loads(p.model_dump_json()),
                                                     "deferred_by_triage": p in deferred,
                                                     "decision_owner": slot["role"]},
                          scenario_id=sid, subject=action.action_id)
            if p in deferred:
                ledger.append("transition", "simulated", {"machine": "commit_gate", "proposal_id": p.proposal_id,
                                                           "decision": "deferred_by_triage", "actor": "system"},
                              scenario_id=sid, subject=action.action_id)
                continue
            decision, day = decisions[p.proposal_id], slot["surfaced_day"]
            gate_row = {"machine": "commit_gate", "proposal_id": p.proposal_id, "decision": decision,
                        "actor": actor, "surfaced_day": day}
            if slot["batch"]:
                gate_row["batch"] = slot["batch"]
            ledger.append("transition", "simulated", gate_row, scenario_id=sid, subject=action.action_id)
            if decision == "approve":
                fsm = ActionStateMachine(action, clock=lambda d=day: EPOCH + timedelta(days=d),
                                         on_transition=ledger.transition_recorder("simulated", sid))
                fsm.transition_to(ActionState.APPROVED, actor, "approved at the commit gate (simulated)")
        outcome = {
            "kind": "day0_outcome", "exercise_id": exercise_id,
            "operating_states": [{"day": t.day, "to": t.to_state.value} for t in states],
            "answers": {"before_gate1": before, "after_gate1": after, "available_before_gates": [1, 2]},
            "outcome": {MILESTONE: timeline.milestones.get(MILESTONE),
                        "days_to_eua_dossier": timeline.milestones.get("days_to_eua_dossier"),
                        f"illustrative_doses_by_day_{DEFAULT_WINDOW_DAYS}": timeline.doses_by_day(DEFAULT_WINDOW_DAYS),
                        "site_node": timeline.site_node, "blockers": timeline.blockers,
                        "gap_incidents": len(timeline.gap_incidents)},
            "decision_delay": delay,
            "system_view": {"critical_chain": after["critical_chain"], "spofs": after["spofs"]},
            "true_view": {"critical_chain": list(true_path.critical_chain) if true_path.feasible else [],
                          "spofs": sorted({s.resource for s in true_spofs})},
            "burst": {"total": len(cfg.burst_items), "surfaced": len(surfaced), "triage": cfg.triage.enabled,
                      "policy": cfg.triage.policy if cfg.triage.enabled else "none",
                      "surface_cap": load_cfg.priority_cap.surface_cap},
            "decision_load": load,
            "behaviour": {"validator_overrides": negotiation["validator_overrides"], "malformed": 0,
                          "reachable_capacity_fraction": negotiation["reachable_capacity_fraction"]},
        }
        if team:
            # Who decided what, per accountable role: system view only; quality against the truth comes in the review.
            outcome["decisions_by_role"] = decisions_by_role(team, slots, decisions)
        ledger.append("run", "simulated", outcome, scenario_id=sid, subject=exercise_id,
                      record_id=f"{exercise_id}:outcome")

    from simulation.day0.aar import reconstruct
    return reconstruct(ledger, exercise_id), truth, ledger


def escalation_choice(text: str) -> EscalationWaitChoice:
    """argparse type for ``--escalation-wait``: ``fixed``, ``sampled`` or whole days."""
    if text in ("fixed", "sampled"):
        return text
    try:
        return int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected fixed, sampled or whole days, not {text!r}") from None


def main(argv: Sequence[str] | None = None) -> int:
    from simulation.day0.aar import after_action, render_markdown

    parser = argparse.ArgumentParser(description="Run a synthetic mock Day-0 exercise")
    parser.add_argument("--seed", type=int, required=True)
    who = parser.add_mutually_exclusive_group(required=True)
    who.add_argument("--player", type=Path, help="one scripted player decides for every accountable role")
    who.add_argument("--team", type=Path, help="one scripted player per accountable role (simulation/day0/team.py)")
    parser.add_argument("--config", type=Path, default=ROOT / "simulation/fixtures/day0/exercise.json")
    parser.add_argument("--ledger", type=Path, help="evidence record (SQLite); default in-memory")
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts/day0")
    parser.add_argument("--policy", choices=POLICIES, help="burst triage policy (default: the config's)")
    parser.add_argument("--stress-burst", action="store_true",
                        help="replace the burst with simulation/fixtures/day0/stress_burst.json")
    parser.add_argument("--escalation-wait", type=escalation_choice, default=None, metavar="fixed|sampled|DAYS",
                        help="escalation wait of a deferred item: the registered fixed 14 days (default), a draw per "
                             "item from the registered opt-in prior, or one of the registered sweep values")
    parser.add_argument("--escalation-draw", type=int, default=0,
                        help="replicate index of the escalation-wait stream, with --escalation-wait sampled")
    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    player = load_team(args.team) if args.team else load_player(args.player)
    if args.stress_burst:
        cfg = with_stress_burst(cfg)
    if args.policy:
        cfg = with_policy(cfg, args.policy)
    if args.ledger:
        args.ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger = EvidenceLedger(args.ledger) if args.ledger else EvidenceLedger()
    try:
        record, truth, ledger = run_exercise(cfg, player, args.seed, ledger, escalation_wait=args.escalation_wait,
                                             escalation_draw=args.escalation_draw)
        aar = after_action(ledger, record["exercise_id"], truth, cfg)
    finally:
        ledger.close()
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "aar.json").write_text(json.dumps(aar, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (args.out / "aar.md").write_text(render_markdown(aar), encoding="utf-8")
    s = aar["score"]
    print("SYNTHETIC / ILLUSTRATIVE / provenance: simulated")
    print(f"  exercise {record['exercise_id']}: {'PASS' if s['passed'] else 'FAIL'} ({s['verdict']})")
    for dim, d in s["dimensions"].items():
        print(f"    {d['score']}  {dim}: {d['reason']}")
    load = record["decision_load"]
    print(f"  decision load ({load['policy']}): peak {load['peak_decisions_per_role_day']} decisions per role per day "
          f"against an envelope of {load['envelope']['max_decisions_per_role_per_day']}; "
          f"{len(load['breaches'])} breach(es)")
    delay = record["decision_delay"]
    lost = delay["days_lost_first_gmp_lot"]
    print(f"  decision delay: {'first lot pushed past the horizon' if lost is None else f'{lost:g} day(s)'} lost on "
          f"the first GMP lot" + (f" (caused by {', '.join(delay['caused_by'])})" if delay["caused_by"] else ""))
    for role, r in s.get("by_role", {}).items():
        print(f"    {role} ({r['player_id']}): {r['matched_truth']} of {r['decisions']} decision(s) matched the truth"
              + (f"; approved false-readiness trap(s) {r['false_readiness_approvals']}"
                 if r["false_readiness_approvals"] else "")
              + (f"; double-booked {r['double_booked']}" if r["double_booked"] else ""))
    print(f"  {len(aar['actions'])} after-action finding(s) logged as PROPOSED actions; wrote {args.out}")
    print("Illustrative only: not a forecast, not real capacity, no authorization.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
