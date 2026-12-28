# Ten-minute walkthrough

This tour takes a newcomer from a fresh clone to watching the simulated network
answer a Day-0 question. It uses synthetic data only. Nothing in it is a
forecast or real capacity, and nothing it does authorizes anything.

Set up the environment as in the README [Quickstart](../README.md#quickstart),
then run:

```sh
python simulation/tour.py
```

The tour runs every layer once, in about ten seconds, and prints the command to
explore each layer further. CI runs it on every change, so it should not rot.
The sections below explain what each step shows and where it sits in the design.

## 1. A synthetic outbreak scenario

```sh
python simulation/scenarios/generator.py --seed 7 --nodes 6
```

- **What it does.** Samples a pathogen archetype (coarse labels only), a platform decision, nodes offline on Day 0, material shocks and a warning signal, each from its own random stream.
- **The hidden truth.** The scenario's hidden truth (platform fit) is returned separately and is used only when an exercise is scored.

## 2. Operating states

```sh
python -m pytest -q simulation/tests/test_operating_states.py
```

- **What it does.** Derives the network's escalation across the five operating states (`ROUTINE_READINESS`, `ENHANCED_ASSESSMENT`, `STANDBY`, `ACTIVATED_RESPONSE`, `RECOVERY`) from the scenario's warning timing and `simulation/fixtures/operating_policy.json`.
- **Synthetic authorisers.** Every transition carries a synthetic authoriser id from the policy — it is a simulation, not a real human authorisation.

## 3. Virtual partners

```sh
python simulation/twin/federation.py --seed 7 --population regional_mrna_dcvm=2 cmo_fillfinish=1
```

- **What they are.** Synthetic manufacturer nodes built from nine archetypes.
- **What they hold.** Every number is a distribution or an illustrative batch unit, and there is no field for a real capacity figure.

## 4. True state versus attested state

```sh
python simulation/twin/des.py --seed 7
```

- **What it does.** The discrete-event network model runs the response to day 180. A site's true state can differ from what it last attested.
- **False readiness.** Each time a site is attested available while truly offline, the model logs a false-readiness incident.

## 5. Distributions, not single numbers

```sh
python simulation/monte_carlo/run_mc.py --n 280 --base-seed 7 \
  --arm simulation/fixtures/monte_carlo/arm_4_nodes.json \
  --arm simulation/fixtures/monte_carlo/arm_4_plus_20_nodes.json
```

- **What it does.** Runs hundreds of stratified scenarios with common random numbers across arms. It reports the days-to-milestone distributions, bottleneck and single-point-of-failure frequencies, false-readiness exposure and reachable capacity.
- **The register.** Every parameter must be in the simulation register (`simulation/register/register.json`), and every metric carries a confidence flag. It is `low` today, because nothing is calibrated.
- **Sensitivity.** `simulation/monte_carlo/sensitivity.py` ranks which assumptions move the answer.

## 6. Default assumptions versus `pandemic_observed`

```sh
python simulation/monte_carlo/run_mc.py --n 280 --base-seed 7 \
  --arm simulation/fixtures/monte_carlo/arm_4_nodes.json
python simulation/monte_carlo/run_mc.py --n 280 --base-seed 7 \
  --arm simulation/fixtures/monte_carlo/arm_4_nodes.json \
  --assumption-set pandemic_observed
```

- **What it does.** Runs the 4-node arm under the default assumptions and under the opt-in `pandemic_observed` set, with the same small stratified replicate count as the Monte-Carlo step, and prints first-GMP-lot p50 and the share within 100 days for each. Under the alternative set, far fewer replicates reach a first GMP lot within 100 days.
- **Synthetic and uncalibrated.** Both figures are synthetic and uncalibrated. The set informs priors and calibrates nothing. See [literature priors](literature-priors.md).

## 7. The hard rule

**No simulated result may move a readiness metric.**

- **Where it lives.** The append-only evidence record (`services/evidence_record/ledger.py`) enforces the rule in code.
- **How it works.** It refuses VERIFIED to any action whose proposal or evidence is not operational. Operational rows are disabled in this public repository.

## 8. A mock Day-0 exercise

```sh
python simulation/day0/run_exercise.py --seed 7 --player simulation/fixtures/day0/players/careful.json
```

- **What it does.** Plays one scenario with injects: stale attestations (a site and the fill-finish CMO), an unverified self-report, a double-counted fill-finish line, and an overload burst carrying false-readiness traps for the quality and regulatory desks. A scripted player decides at the commit gate.
- **How it is scored.** The after-action review scores nine dimensions against the hidden truth. Any zero fails the exercise, so a correct answer resting on a stale attestation still fails. Try the `trusting.json` player to see this, or `freshness_only.json` to see that declining stale attestations alone still fails when an unverified self-report is approved.

## 9. Nine agent groups over MCP

```sh
python simulation/agents/run_groups.py --seed 7
python simulation/mcp_server/server.py --seed 7      # the tool layer on its own (stdio)
```

- **What they do.** Deterministic agent groups read through the simulation MCP server and file PROPOSED actions. They never approve anything.
- **Connecting a client.** To connect an MCP client such as Claude Code, run `claude mcp add openreadiness-sim -- python simulation/mcp_server/server.py --seed 7`.

## 10. How many days?

```sh
python simulation/query/build.py --print --seed 7
python apps/control-dashboard/server.py              # http://127.0.0.1:8765
```

- **The answer.** How many days to a first GMP lot, from which sites, and what is blocking. The published page `docs/query.html` shows the same answer for three scenarios.
- **The dashboard.** The local dashboard adds a decision queue where you approve or decline the agents' proposals. These are simulated exercise decisions, recorded on the evidence record.

## What this is not

- **Not calibrated.** Nothing is calibrated against real pilot data. The players are scripts, the persona policy has no model-recorded answers yet, and the dashboard has no accounts or roles.
- **No real partners.** Real partner connectors are a separate, access-controlled track and are not part of this repository.
- **Further reading.** [Architecture and implementation status](architecture.md) lists every component and its limits.
