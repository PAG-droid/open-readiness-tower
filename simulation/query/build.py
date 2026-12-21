"""The "how many days?" query surface over the simulated network (implementation plan step 4).

    python simulation/query/build.py --print --seed 7              # answer one scenario in the terminal
    python simulation/query/build.py --out docs/query.html         # build the standalone page
    python simulation/query/build.py --check docs/query.html       # fail if the published page is stale

For each scenario the query answers the design's defining question: how many
days to a first GMP lot, from which sites, and what is blocking. It assembles:

- the public scenario and the operating-state plan its warning implies;
- a distribution of days to a first GMP lot and to an EUA dossier for *this*
  scenario: the network model re-run on the same federation and scenario with
  fresh activity-duration draws per replicate;
- the sites the runs used, and the blockers left at the horizon;
- the nine agent groups' findings (via the simulation MCP server) and their
  PROPOSED actions, shown as a decision queue that waits for an accountable
  human. The page has no approve button: approvals are not part of the public
  build.

The page is deterministic for its inputs (no timestamps), so CI can check that
the published copy matches the generator. Everything is synthetic, uncalibrated
and labelled simulated; it is not a forecast and authorizes nothing.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
from typing import Dict, List, Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

import anyio  # noqa: E402

from open_readiness_schemas.simulation import RandomStreams  # noqa: E402
from simulation.agents.run_groups import run_in_process  # noqa: E402
from simulation.monte_carlo import metrics  # noqa: E402
from simulation.twin.des import load_graph, load_twin_config, simulate_response  # noqa: E402
from simulation.twin.operating_states import plan_from_scenario  # noqa: E402

TEMPLATE = Path(__file__).with_name("query.html")
DEFAULT_SEEDS = (7, 11, 23)
WINDOW = 100


def answer(seed: int, replicates: int = 50) -> dict:
    """Everything the page shows for one scenario."""
    reports, session = anyio.run(run_in_process, seed)
    return view(seed, reports, session, replicates)


def view(seed: int, reports, session, replicates: int = 50) -> dict:
    """The answer for one scenario, from agent-group reports already filed in ``session``'s evidence record."""
    scenario, nodes, att = session.scenario, session.nodes, session.att
    twin = load_twin_config()
    graph = load_graph(twin.graph)
    lots, euas, sites, blockers = [], [], Counter(), Counter()
    for r in range(replicates):
        timeline = simulate_response(scenario, nodes, session._draws, graph, twin, att,
                                     RandomStreams(seed, 1000 + r), observe_planner=False)
        lots.append(timeline.milestones.get("days_to_first_gmp_lot"))
        euas.append(timeline.milestones.get("days_to_eua_dossier"))
        sites[timeline.site_node or "none"] += 1
        for b in timeline.blockers:
            blockers[b.split(":")[0]] += 1
    weights = [1.0 / replicates] * replicates
    rows = {row.subject: row for row in session.ledger.rows("proposal") if row.scenario_id == scenario.scenario_id}
    queue = []
    for report in reports:
        for action_id in report.proposals:
            body = rows[action_id].body
            detail = json.loads(body["description"])
            queue.append({"action_id": action_id, "group": report.group, "title": body["title"],
                          "rationale": detail["rationale"], "evidence_refs": detail["evidence_refs"],
                          "executing_partner_id": body["executing_partner_id"], "state": body["state"]})
    s = json.loads(scenario.model_dump_json())
    return {
        "seed": seed,
        "scenario_id": scenario.scenario_id,
        "label": scenario.label,
        "pathogen": s["pathogen"],
        "platform": s["platform"],
        "offline_on_day0": [w for w in s["network_state"]["offline_schedule"] if w["from_day"] == 0],
        "degraded_connectivity": s["network_state"]["degraded_connectivity"],
        "material_shocks": s["material_shocks"],
        "signal": s["timing"]["signal"],
        "operating_states": [{"day": t.day, "to": t.to_state.value} for t in plan_from_scenario(scenario)],
        "replicates": replicates,
        "first_gmp_lot": metrics.duration_summary(lots, weights, twin.until_day, WINDOW),
        "eua_dossier": metrics.duration_summary(euas, weights, twin.until_day, WINDOW),
        "sites_used": dict(sorted(sites.items(), key=lambda kv: (-kv[1], kv[0]))),
        "blockers": dict(sorted(blockers.items(), key=lambda kv: (-kv[1], kv[0]))),
        "groups": [{"group": r.group, "findings": [f.model_dump() for f in r.findings],
                    "proposals": len(r.proposals)} for r in reports],
        "decision_queue": queue,
        "nodes": [{"id": n.id, "label": n.label, "archetype": n.archetype} for n in nodes],
    }


def build(seeds: Sequence[int] = DEFAULT_SEEDS, replicates: int = 50) -> dict:
    return {"label": metrics.LABEL, "provenance": "simulated", "window_days": WINDOW,
            "notice": "Synthetic, illustrative and uncalibrated. Not a forecast, not real capacity, authorizes nothing.",
            "scenarios": [answer(seed, replicates) for seed in seeds]}


def render(data: dict) -> str:
    # JSON inside an inert script element must still escape characters that could close it.
    payload = json.dumps(data, separators=(",", ":"), sort_keys=True, ensure_ascii=True)
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return TEMPLATE.read_text(encoding="utf-8").replace("__QUERY_JSON__", payload)


def text_answer(view: dict) -> str:
    lot = view["first_gmp_lot"]
    lines = [metrics.LABEL, f"  {view['label']} ({view['scenario_id']})",
             f"  How many days to a first GMP lot? p10 {lot['p10']}  p50 {lot['p50']}  p90 {lot['p90']}"
             f"  (share within {WINDOW} d: {lot['fraction_within_window']}; {view['replicates']} runs)",
             f"  From which sites? {', '.join(f'{k} ({v})' for k, v in view['sites_used'].items())}",
             "  What is blocking? " + (", ".join(f"{k} ({v})" for k, v in view["blockers"].items()) or "nothing at the horizon"),
             f"  Decision queue: {len(view['decision_queue'])} PROPOSED action(s) awaiting an accountable human"]
    lines += [f"    - [{q['group']}] {q['title']}" for q in view["decision_queue"]]
    lines.append("Illustrative only: not a forecast, not real capacity, no authorization.")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The 'how many days?' query over the simulated network")
    parser.add_argument("--seeds", type=int, nargs="+", default=list(DEFAULT_SEEDS))
    parser.add_argument("--seed", type=int, help="with --print: the scenario to answer")
    parser.add_argument("--replicates", type=int, default=50)
    parser.add_argument("--print", action="store_true", help="print one scenario's answer")
    parser.add_argument("--out", type=Path, help="write the standalone page")
    parser.add_argument("--check", type=Path, help="fail if this published page differs from a fresh build")
    args = parser.parse_args(argv)
    if args.print:
        print(text_answer(answer(args.seed if args.seed is not None else args.seeds[0], args.replicates)))
        return 0
    page = render(build(args.seeds, args.replicates))
    if args.check:
        if not args.check.exists() or args.check.read_text(encoding="utf-8") != page:
            parser.exit(1, f"{args.check} is stale. Rebuild with: python simulation/query/build.py --out {args.check}\n")
        print(f"{args.check} matches the generator")
        return 0
    out = args.out or ROOT / "artifacts/query/index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8", newline="\n")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
