# Local control dashboard (synthetic exercise)

`apps/control-dashboard/server.py` is a first, local cut of the Phase 3
dashboard. It serves the "how many days?" answer for synthetic scenarios,
together with a decision queue where the person at the keyboard approves or
declines what the nine agent groups proposed.

```sh
python apps/control-dashboard/server.py                 # http://127.0.0.1:8765
python apps/control-dashboard/server.py --port 8800 --ledger artifacts/dashboard/evidence.sqlite
```

## What a decision does

- **Approve** records the decision at the commit gate and moves the action from PROPOSED to APPROVED through the action state machine.
- **Decline** records the decision at the commit gate; the action stays as it was.
- **Both are exercise decisions on simulated proposals.** They are appended to the evidence record as `simulated` rows, with the actor `exercise:<identity>`, its roles and a required reason. They never move the readiness metric, and they are not real authorizations.
- **No further steps.** Nothing goes beyond APPROVED. Accepting, executing and verifying belong to a real deployment.
- **Load per role.** Above the queue, a line counts the pending proposals per required role beside the illustrative decision-load envelope (`queue_load` in `/api/scenario/<seed>`). The queue is a standing list, not a day, so this is a reading aid, not an envelope check; see [decision load](decision-load.md).

## Critical-path view

For each scenario the dashboard draws the reference activity graph, solved under that scenario's public state:
usable sites, sites offline for the whole response, and material shocks. It uses expected durations, and Day 0 is the declaration.

- **Critical chain.** The chain to a first GMP lot is outlined in blue, with its arrows drawn heavier.
- **Single points of failure.** An activity that needs a resource whose loss would break the 100-day window carries an orange `SPOF` badge, so colour is never the only cue.
- **Blocked activities** are dashed.
- **Details.** Hovering over an activity, or focusing it with the keyboard, shows its duration, start and finish, resources and SPOFs. The same data is in a table view below the graph.
- **Late baselines.** When the baseline is already past the window, the view says so instead of blaming one resource.

The two accent colours were checked with a colour-vision validator against the page background.

## Supply-chain view

For each scenario the dashboard also shows the synthetic partner sites and the flow from drug substance to release, as the control layer sees them on Day 0 (`/api/supply-chain/<seed>`).

- **Stages.** Drug substance lists the sites with drug-substance capacity on the scenario's platform (or on any candidate platform while the choice is open). Fill-finish lists the sites with fill-finish capacity. A site with both appears in both columns. Release and regulatory are process steps from the reference activity graph (QC release, the regulatory dossier, the EUA dossier), not sites.
- **Each site** shows its archetype, region, platforms and Day-0 status with a filled badge that carries an icon and a word: `✓ AVAILABLE`, `? UNKNOWN`, `✕ UNAVAILABLE`. A site that claims to be available but has no machine-readable evidence is shown as UNKNOWN, as the planner would read it. Beside the badge: the age of its evidence. Below: offline for the whole response (the card is also dashed), offline from Day 0 and back on a given day, degraded connectivity, paper-only records.
- **Material shocks** sit on the flow with a dashed `⚠` badge naming the category and its lead-time multiplier: single-source reagent on drug substance, excipient on the drug substance to fill-finish link, fill-finish capacity on fill-finish, cold chain on the fill-finish to release link. The table says whether the reference graph models each one.
- **Site slots.** A sentence states how many drug-substance sites are usable (not offline for the whole response) against the two site slots of the reference activity graph, and how many of those attest AVAILABLE with valid evidence. While the platform is open, the slots are read as mRNA sites, as in the critical-path view.
- **Details.** Every site card and process step can be focused with the keyboard or hovered for a tooltip; the same data is in two tables below.
- **Nothing hidden leaves the server.** The view uses the public scenario and the attested status only. A test checks that no sampled parameter (or its field name) and nothing from the scenario's hidden truth appears in the payload.

Status colours (`#00806a`, `#7b55c4`, `#ae421f`) passed the colour-vision validator against the page background; shocks use the ink colour with a dashed outline, so they never compete with a status.

## Exercise identities and roles

You act as one of the synthetic identities in `simulation/fixtures/dashboard/roles.json`. The server checks its roles on every request:

| Role | May |
|---|---|
| `approver:<group>` | approve or decline proposals filed by that agent group (each group's lead) |
| `approver:*` | decide any proposal (the exercise director) |
| `auditor` | read the full evidence record (`/api/evidence/rows`) |
| `observer` | read the answer and the queue only |

A decision outside your roles is refused with 403 and is not recorded. This is role-based authorization for an exercise, **not authentication**: whoever is at the keyboard picks the identity. Real accounts would replace the picker; the role checks are the part meant to carry over.

## Safety for a local tool

- **Loopback only.** The server binds to `127.0.0.1` and refuses requests whose Host header is not local, which blocks DNS rebinding.
- **Forgery-resistant writes.** Every write needs a JSON body and the header `X-OpenReadiness: exercise`. A page on another site cannot send that without a CORS preflight, and the server never answers one.
- **Locked-down page.** Responses carry `no-store`, `nosniff` and a restrictive Content-Security-Policy. The page renders all data with `textContent`.
- **No authentication.** There is no user database or login; identities are picked, not proven.

## Not yet

- Real accounts and authentication (roles exist, identities are not proven).
- A full supply-chain graph: the view is a static Day-0 picture by stage, without per-site material routing, quantities, or the network model's state over time.
- Live updates from a running network model.
- Anything with real partner data.
