"""Ten-minute tour: run every layer of the simulation once and say what each one shows.

    python simulation/tour.py

The tour exercises the scenario generator, the virtual-partner federation, the
discrete-event network model, the Monte-Carlo runner and its register, the
opt-in ``pandemic_observed`` assumption set beside the defaults, the
evidence record's hard rule, the mock Day-0 exercise, the nine agent groups
over MCP, and the "how many days?" answer. Each step prints the command a
newcomer can run for more, and the tour exits non-zero if any step fails, so CI
keeps it working. See docs/walkthrough.md. Everything is synthetic and
simulated; nothing is a forecast or authorizes anything.
"""

from __future__ import annotations

from pathlib import Path
import sys
import time
import traceback
from typing import Callable, List, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

LABEL = "SYNTHETIC / ILLUSTRATIVE / provenance: simulated"


def step_scenario() -> str:
    from simulation.scenarios.generator import generate_scenario, load_axes, synthetic_node_ids
    scenario, _truth = generate_scenario(load_axes(), 7, 0, synthetic_node_ids(6))
    return f"{scenario.label}; the hidden truth (platform fit) is kept apart for scoring"


def step_operating_states() -> str:
    from simulation.scenarios.generator import generate_scenario, load_axes, synthetic_node_ids
    from simulation.twin.operating_states import load_policy, plan_from_scenario
    scenario, _truth = generate_scenario(load_axes(), 7, 0, synthetic_node_ids(6))
    transitions = plan_from_scenario(scenario, load_policy())
    summary = "; ".join(f"{t.day:g}: {t.from_state.value} -> {t.to_state.value}" for t in transitions)
    return f"{summary} (authorisers are synthetic ids, not human authorisations)"


def step_federation() -> str:
    from open_readiness_schemas.partners import FederationSpec
    from open_readiness_schemas.simulation import RandomStreams
    from simulation.twin.federation import compose_federation, load_archetypes
    nodes = compose_federation(FederationSpec(population={"regional_mrna_dcvm": 2, "paper_records_site": 1,
                                                          "cmo_fillfinish": 1}), load_archetypes(), RandomStreams(7, 0))
    return "; ".join(f"{n.id} {n.label}" for n in nodes)


def step_network_model() -> str:
    from simulation.twin import des
    from open_readiness_schemas.partners import FederationSpec
    from open_readiness_schemas.simulation import RandomStreams
    from simulation.scenarios.generator import generate_scenario, load_axes
    from simulation.twin.attestation import load_config
    from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters
    streams = RandomStreams(7, 0)
    nodes = compose_federation(FederationSpec(population={"regional_mrna_dcvm": 2, "established_dcvm_highvolume": 1,
                                                          "paper_records_site": 1}), load_archetypes(), streams)
    draws = {n.id: sample_parameters(n, streams) for n in nodes}
    scenario, _ = generate_scenario(load_axes(), 7, 0, [n.id for n in nodes])
    twin = des.load_twin_config()
    timeline = des.simulate_response(scenario, nodes, draws, des.load_graph(twin.graph), twin, load_config(), streams,
                                     observe_planner=False)
    lot = timeline.milestones.get("days_to_first_gmp_lot")
    return (f"first GMP lot at day {lot:.1f}" if lot is not None else "no first lot by day 180") + \
        f" at {timeline.site_node}; {len(timeline.gap_incidents)} false-readiness incident(s) (attested available, truly offline)"


def step_monte_carlo() -> str:
    from simulation.monte_carlo.run_mc import load_arm, run_experiment
    report, _ = run_experiment([load_arm(ROOT / "simulation/fixtures/monte_carlo/arm_4_nodes.json")], 7, 28,
                               early_stop=False)
    m = report["arms"][0]["metrics"]
    lot, reach = m["days_to_first_gmp_lot"], m["reachable_capacity_fraction"]
    return (f"{report['config']['replicates_run']} stratified runs: first lot p50 {lot['p50']} d, p90 {lot['p90']} d, "
            f"{lot['fraction_within_window']:.0%} within 100 d; reachable capacity {reach['mean']:.0%}; "
            f"confidence {report['confidence']['level']} (every parameter is registered and uncalibrated)")


def step_assumption_set() -> str:
    from simulation.assumption_sets.overlay import load_assumption_set
    from simulation.monte_carlo.run_mc import load_arm, run_experiment
    arm = load_arm(ROOT / "simulation/fixtures/monte_carlo/arm_4_nodes.json")
    lines = []
    for label, aset in (("default", None),
                        ("pandemic_observed", load_assumption_set("pandemic_observed"))):
        report, _ = run_experiment([arm], 7, 28, early_stop=False, assumption_set=aset)
        lot = report["arms"][0]["metrics"]["days_to_first_gmp_lot"]
        lines.append(f"{label}: {report['config']['replicates_run']} stratified runs: "
                     f"first GMP lot p50 {lot['p50']} d, "
                     f"{lot['fraction_within_window']:.0%} within 100 d "
                     f"(synthetic and uncalibrated)")
    return "\n".join(lines)


def step_hard_rule() -> str:
    from open_readiness_schemas.models import ActionRecord
    from services.evidence_record.ledger import EvidenceLedger, VerificationRefused
    from open_readiness_fsm.engine import ActionStateMachine
    from open_readiness_schemas.models import ActionState
    ledger = EvidenceLedger()
    action = ActionRecord(action_id="TOUR-1", domain="CMC", title="t", description="d",
                          assigned_human_owner="synthetic_officer", executing_partner_id="VP-01")
    ledger.record_proposal(action, "simulated", "SCN-tour")
    ledger.record_evidence("e" * 64, "simulated", "simulated lot release", "SCN-tour")
    fsm = ActionStateMachine(action, verification_guard=ledger.verification_guard)
    for state in (ActionState.APPROVED, ActionState.ACCEPTED, ActionState.EXECUTING, ActionState.COMPLETED):
        fsm.transition_to(state, "synthetic_officer", "tour")
    try:
        fsm.transition_to(ActionState.VERIFIED, "synthetic_auditor", "tour", evidence_hash="e" * 64)
        refused = False
    except VerificationRefused:
        refused = True
    assert refused and ledger.readiness_metric().verified_actions == 0
    return "a simulated action with simulated evidence was refused VERIFIED; the readiness metric stays at 0"


def step_day0() -> str:
    from simulation.day0.aar import after_action
    from simulation.day0.injects import load_config, load_player
    from simulation.day0.run_exercise import run_exercise
    cfg, out = load_config(), []
    for name in ("careful", "trusting"):
        record, truth, ledger = run_exercise(cfg, load_player(ROOT / f"simulation/fixtures/day0/players/{name}.json"), 7)
        verdict = after_action(ledger, record["exercise_id"], truth, cfg)["score"]
        out.append(f"{name} player {'PASS' if verdict['passed'] else 'FAIL'} ({verdict['verdict']})")
    return "; ".join(out)


def step_agents() -> str:
    import anyio
    from simulation.agents.run_groups import run_in_process
    reports, session = anyio.run(run_in_process, 7)
    proposals = sum(len(r.proposals) for r in reports)
    return (f"{len(reports)} agent groups read through the simulation MCP server and filed {proposals} PROPOSED "
            f"action(s); verified actions: {session.ledger.readiness_metric().verified_actions}")


def step_query() -> str:
    from simulation.query.build import answer
    view = answer(7, replicates=20)
    lot = view["first_gmp_lot"]
    return (f"how many days? p50 {lot['p50']} (p10 {lot['p10']} to p90 {lot['p90']}); from {', '.join(view['sites_used'])}; "
            f"blocking: {', '.join(view['blockers']) or 'nothing'}; {len(view['decision_queue'])} proposals await a human")


STEPS: List[Tuple[str, str, Callable[[], str]]] = [
    ("Scenario generator", "python simulation/scenarios/generator.py --seed 7 --nodes 6", step_scenario),
    ("Operating states", "python -m pytest -q simulation/tests/test_operating_states.py", step_operating_states),
    ("Virtual partners", "python simulation/twin/federation.py --seed 7 --population regional_mrna_dcvm=2 cmo_fillfinish=1", step_federation),
    ("Network model (true vs attested)", "python simulation/twin/des.py --seed 7", step_network_model),
    ("Monte-Carlo over scenarios", "python simulation/monte_carlo/run_mc.py --n 280 --base-seed 7 --arm simulation/fixtures/monte_carlo/arm_4_nodes.json", step_monte_carlo),
    ("Default versus pandemic_observed", "python simulation/monte_carlo/run_mc.py --n 280 --base-seed 7 --arm simulation/fixtures/monte_carlo/arm_4_nodes.json --assumption-set pandemic_observed", step_assumption_set),
    ("Evidence record and the hard rule", "python -m pytest services/evidence_record", step_hard_rule),
    ("Mock Day-0 exercise", "python simulation/day0/run_exercise.py --seed 7 --player simulation/fixtures/day0/players/careful.json", step_day0),
    ("Nine agent groups over MCP", "python simulation/agents/run_groups.py --seed 7", step_agents),
    ("How many days?", "python simulation/query/build.py --print --seed 7", step_query),
]


def main(argv: Sequence[str] | None = None) -> int:
    print(LABEL)
    print("OpenReadiness ten-minute tour. Every value below is synthetic and uncalibrated.\n")
    failures = 0
    for n, (title, command, step) in enumerate(STEPS, start=1):
        started = time.perf_counter()
        try:
            result = step()
            status = "ok"
        except Exception:  # report and continue, so one broken layer does not hide the rest
            result, status = traceback.format_exc(limit=3), "FAILED"
            failures += 1
        print(f"{n}. {title} [{status}, {time.perf_counter() - started:.1f} s]")
        for line in result.splitlines() or [result]:
            print(f"   {line}")
        print(f"   more: {command}\n")
    print("Next: open the dashboard with  python apps/control-dashboard/server.py  (http://127.0.0.1:8765)")
    print("      or the published page docs/query.html, and read docs/walkthrough.md.")
    print("Illustrative only: not a forecast, not real capacity, no authorization.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
