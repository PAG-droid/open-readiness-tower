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

## Critical-path view

For each scenario the dashboard draws the reference activity graph, solved under that scenario's public state:
usable sites, sites offline for the whole response, and material shocks. It uses expected durations, and Day 0 is the declaration.

- **Critical chain.** The chain to a first GMP lot is outlined in blue, with its arrows drawn heavier.
- **Single points of failure.** An activity that needs a resource whose loss would break the 100-day window carries an orange `SPOF` badge, so colour is never the only cue.
- **Blocked activities** are dashed.
- **Details.** Hovering over an activity, or focusing it with the keyboard, shows its duration, start and finish, resources and SPOFs. The same data is in a table view below the graph.
- **Late baselines.** When the baseline is already past the window, the view says so instead of blaming one resource.

The two accent colours were checked with a colour-vision validator against the page background.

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
- A supply-chain view of partner sites and material flows; the graph shown is the activity graph.
- Live updates from a running network model.
- Anything with real partner data.
