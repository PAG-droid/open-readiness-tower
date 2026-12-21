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
- **Both are exercise decisions on simulated proposals.** They are appended to the evidence record as `simulated` rows, with the actor `exercise:<name>` and a required reason. They never move the readiness metric, and they are not real authorizations.
- **No further steps.** Nothing goes beyond APPROVED. Accepting, executing and verifying belong to a real deployment.

## Safety for a local tool

- **Loopback only.** The server binds to `127.0.0.1` and refuses requests whose Host header is not local, which blocks DNS rebinding.
- **Forgery-resistant writes.** Every write needs a JSON body and the header `X-OpenReadiness: exercise`. A page on another site cannot send that without a CORS preflight, and the server never answers one.
- **Locked-down page.** Responses carry `no-store`, `nosniff` and a restrictive Content-Security-Policy. The page renders all data with `textContent`.
- **No authentication.** There is no user database. The name you type labels exercise decisions, and that is all it does.

## Not yet

- Accounts, roles and access control (the design's RBAC).
- A supply-chain graph view.
- Live updates from a running network model.
- Anything with real partner data.
