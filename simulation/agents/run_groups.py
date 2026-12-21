"""Run the nine agent groups against the simulation-mode MCP server.

    python simulation/agents/run_groups.py --seed 7              # in-process MCP session
    python simulation/agents/run_groups.py --seed 7 --stdio      # spawn the server, talk over stdio
    python simulation/agents/run_groups.py --check               # re-qualify against the test set
    python simulation/agents/run_groups.py --write-expected      # record the test set (deliberate)

The test set (``simulation/fixtures/agents/expected/seed-<N>.json``) records
each group's report for fixed seeds. ``--check`` re-runs them and lists every
difference; it is the contract a changed or model-backed group must pass
before use (design section 7.3 item 6). Everything is synthetic; every
proposal waits for a human.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Dict, List, Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

import anyio  # noqa: E402
from mcp import ClientSession  # noqa: E402
from mcp.client.stdio import StdioServerParameters, stdio_client  # noqa: E402
from mcp.shared.memory import create_connected_server_and_client_session  # noqa: E402

from simulation.agents.groups import GroupReport, run_all  # noqa: E402
from simulation.mcp_server.server import SimulationSession, build_server  # noqa: E402

EXPECTED_DIR = ROOT / "simulation/fixtures/agents/expected"
TEST_SEEDS = (7, 11, 23)
SERVER = ROOT / "simulation/mcp_server/server.py"


async def run_in_process(seed: int) -> tuple[List[GroupReport], SimulationSession]:
    session = SimulationSession(seed)
    async with create_connected_server_and_client_session(build_server(session)) as client:
        return await run_all(client), session


async def run_over_stdio(seed: int) -> List[GroupReport]:
    params = StdioServerParameters(command=sys.executable, args=[str(SERVER), "--seed", str(seed)], cwd=str(ROOT))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as client:
            await client.initialize()
            return await run_all(client)


def reports_json(reports: Sequence[GroupReport]) -> List[dict]:
    return [json.loads(r.model_dump_json()) for r in reports]


def check(seeds: Sequence[int] = TEST_SEEDS) -> List[str]:
    """Differences between the current groups and the recorded test set (empty means re-qualified)."""
    problems = []
    for seed in seeds:
        path = EXPECTED_DIR / f"seed-{seed}.json"
        if not path.exists():
            problems.append(f"seed {seed}: no recorded expectation at {path.name}")
            continue
        expected = {r["group"]: r for r in json.loads(path.read_text(encoding="utf-8"))["reports"]}
        current = {r["group"]: r for r in reports_json(anyio.run(run_in_process, seed)[0])}
        for group in sorted(set(expected) | set(current)):
            if expected.get(group) != current.get(group):
                problems.append(f"seed {seed}: {group} changed")
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the nine agent groups against the simulation MCP server")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--stdio", action="store_true", help="spawn the MCP server and connect over stdio")
    parser.add_argument("--check", action="store_true", help="re-qualify against the recorded test set")
    parser.add_argument("--write-expected", action="store_true", help="record the test set for the fixed seeds")
    args = parser.parse_args(argv)
    if args.check:
        problems = check()
        print("SYNTHETIC / ILLUSTRATIVE / provenance: simulated")
        print("  re-qualified: groups match the test set" if not problems else "\n".join(f"  {p}" for p in problems))
        return 1 if problems else 0
    if args.write_expected:
        EXPECTED_DIR.mkdir(parents=True, exist_ok=True)
        for seed in TEST_SEEDS:
            reports = reports_json(anyio.run(run_in_process, seed)[0])
            (EXPECTED_DIR / f"seed-{seed}.json").write_text(
                json.dumps({"seed": seed, "synthetic_only": True, "reports": reports}, indent=1, sort_keys=True) + "\n",
                encoding="utf-8", newline="\n")
        print(f"recorded {len(TEST_SEEDS)} seeds in {EXPECTED_DIR}")
        return 0
    reports = anyio.run(run_over_stdio, args.seed) if args.stdio else anyio.run(run_in_process, args.seed)[0]
    print("SYNTHETIC / ILLUSTRATIVE / provenance: simulated")
    for r in reports:
        print(f"  [{r.group}] tools: {', '.join(r.tools_called)}; {len(r.proposals)} proposal(s)")
        for f in r.findings:
            print(f"      - {f.code}: {f.summary}")
    total = sum(len(r.proposals) for r in reports)
    print(f"  {total} PROPOSED action(s) in the evidence record; none approved. Humans decide.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
