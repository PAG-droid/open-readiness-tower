# Simulation-mode MCP server

`simulation/mcp_server/server.py` is the tool layer that agent groups call
(implementation plan step 3). In simulation mode it answers over a synthetic
federation. In production the control layer would assemble that view from
many partner-side connectors, each answering for its own site under the
[partner connector contract](connector-contract.md), behind a federation gate
and outside this public repository.

Every response is labelled `provenance: simulated` and
`rests_on_synthetic_nodes: true`. Nothing it returns is real capacity, and no
tool can approve, accept, execute or verify an action.

## Run it

```sh
python simulation/mcp_server/server.py --seed 7                          # stdio
python simulation/mcp_server/server.py --seed 7 --ledger artifacts/evidence.sqlite
```

To use it from an MCP client such as Claude Code:

```sh
claude mcp add openreadiness-sim -- python simulation/mcp_server/server.py --seed 7
```

## Tools

| Tool | Returns |
|---|---|
| `scenario_brief` | The public scenario: pathogen archetype, platform decision, network state, material shocks, timing. Never the hidden scenario truth. |
| `list_nodes` | Synthetic nodes: id, label, archetype, region, platforms, capacity presence, data maturity. Never a node's sampled parameters. |
| `get_attested_status` | One node's attested resources and offers on a simulated day, with evidence timestamps. |
| `assess_readiness` | The strict planner's allocations and unresolved needs for the attested view of a day (0–99). |
| `critical_path` | Milestone days and critical chains of the reference graph (expected durations) under a caller-described resource state. |
| `single_points_of_failure` | Resources whose loss makes a milestone infeasible or pushes it beyond the 100-day window. |
| `propose_action` | Appends a PROPOSED action, attributed to one of the nine agent groups, to the evidence record. It waits for an accountable human. |
| `evidence_record_summary` | Row counts by kind and provenance, chain integrity, pending proposals, and the live readiness metric (always 0 here). |

## Guarantees and limits

- **What is hidden.** The server keeps each node's sampled parameters and the scenario's hidden truth internal. A test serialises every tool response and checks that neither appears.
- **What tools can do.** Tools read and propose only. The action lifecycle beyond `PROPOSED` belongs to accountable humans, and simulated rows never move the readiness metric.
- **One world per server.** One server process holds one simulated world (seed, federation, scenario). There is no multi-scenario session management yet.
- **Agent groups.** The nine agent groups that call these tools live in `simulation/agents/`; run them with
  `python simulation/agents/run_groups.py --seed 7` (add `--stdio` to spawn this server and talk over stdio).
