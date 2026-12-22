"""Local control dashboard: the "how many days?" answer plus a human decision queue (roadmap Phase 3, first cut).

    python apps/control-dashboard/server.py                    # http://127.0.0.1:8765
    python apps/control-dashboard/server.py --port 8800 --ledger artifacts/dashboard/evidence.sqlite

At start-up the server builds three synthetic scenarios, runs the nine agent
groups against each through the simulation MCP server, and serves:

- the answer (days to a first GMP lot, from which sites, what is blocking);
- the decision queue: every PROPOSED action, with **Approve** and **Decline**;
- the evidence record: counts, chain integrity, and the readiness metric;
- two read-only views per scenario: the critical path of the reference activity
  graph (``/api/graph/<seed>``) and the supply chain of synthetic partner sites
  from drug substance to release (``/api/supply-chain/<seed>``), built from the
  public scenario and Day-0 attested status only.

A decision is an *exercise* decision under an exercise identity picked from
``simulation/fixtures/dashboard/roles.json``. Roles gate what each identity may
do, and the server enforces them on every request:

- ``approver:<group>`` may approve or decline proposals filed by that agent
  group; ``approver:*`` (the exercise director) may decide any proposal;
- ``auditor`` may read the full evidence record (``/api/evidence/rows``);
- ``observer`` may only read the answer and the queue.

This is role-based authorization for an exercise, not authentication: whoever
is at the keyboard picks the identity. Approve moves the action PROPOSED ->
APPROVED through the action state machine; decline records the decision at the
commit gate. Both are appended to the evidence record as ``simulated`` rows,
with the identity and its roles, so they never move the readiness metric, and
they are not real authorizations. Nothing goes beyond APPROVED here.

Safety for a local tool: the server binds to 127.0.0.1 only, rejects requests
whose Host header is not local (DNS rebinding), and requires a custom
``X-OpenReadiness`` header and a JSON body on every write, which a page on
another site cannot send without a preflight this server never grants. The
standard library's single-threaded HTTP server is used deliberately: one
request at a time against one SQLite evidence record.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import sys
from typing import Dict, Literal, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

import anyio  # noqa: E402
from mcp.shared.memory import create_connected_server_and_client_session  # noqa: E402
from pydantic import BaseModel, ConfigDict, Field, ValidationError  # noqa: E402

from open_readiness_fsm.engine import ActionStateMachine  # noqa: E402
from open_readiness_schemas.models import ActionRecord, ActionState  # noqa: E402
from services.constraint_solver.critical_path import DEFAULT_WINDOW_DAYS, ResourceState, solve, spof_sweep  # noqa: E402
from services.evidence_record.ledger import EvidenceLedger  # noqa: E402
from simulation.agents.groups import run_all  # noqa: E402
from simulation.day0.decision_load import load_decision_load_config  # noqa: E402
from simulation.mcp_server.server import SimulationSession, build_server  # noqa: E402
from simulation.query.build import view  # noqa: E402
from simulation.twin.attestation import attested_status, attests, node_evidence, node_status  # noqa: E402

PAGE = Path(__file__).with_name("dashboard.html")
ROLES = ROOT / "simulation/fixtures/dashboard/roles.json"
HOST = "127.0.0.1"
DEFAULT_SEEDS = (7, 11, 23)
LOCAL_HOSTS = {"127.0.0.1", "localhost"}
EPOCH = datetime(2030, 1, 1)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    action_id: str = Field(min_length=1, max_length=120)
    decision: Literal["approve", "decline"]
    decided_by: str = Field(pattern=r"^synthetic_[a-z0-9_]{2,40}$")
    reason: str = Field(min_length=3, max_length=500)


class User(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^synthetic_[a-z0-9_]{2,40}$")
    display: str = Field(min_length=1, max_length=80)
    roles: list[str] = Field(min_length=1)

    def may_decide(self, group: str) -> bool:
        return "approver:*" in self.roles or f"approver:{group}" in self.roles

    def has(self, role: str) -> bool:
        return role in self.roles


class RoleBook(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    synthetic_only: Literal[True] = True
    note: str = Field(min_length=1)
    users: list[User] = Field(min_length=1)

    def get(self, user_id: str) -> User:
        for user in self.users:
            if user.id == user_id:
                return user
        raise DecisionError(403, f"unknown exercise identity {user_id!r}")


def load_roles(path: Path = ROLES) -> RoleBook:
    return RoleBook.model_validate_json(Path(path).read_text(encoding="utf-8"))


class DecisionError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


# Where each material-shock category sits on the drug substance -> fill-finish -> release flow.
SHOCK_PLACEMENT = {
    "single_source_reagent": "drug_substance",
    "excipient": "drug_substance->fill_finish",
    "fill_finish_capacity": "fill_finish",
    "cold_chain": "fill_finish->release",
}


def gone_for_response(scenario) -> set:
    """Nodes offline from Day 0 with no return within the run."""
    return {w.node for w in scenario.network_state.offline_schedule if w.from_day == 0 and w.to_day is None}


def graph_platform(scenario) -> str:
    """The platform the reference activity graph's site slots stand for (mRNA when the platform is open)."""
    forced = scenario.platform.forced_platform
    return forced.value if forced is not None else "MRNA"


def usable_ds_sites(session: SimulationSession) -> list:
    """Drug-substance sites on the graph's platform that are not offline for the whole response."""
    platform, gone = graph_platform(session.scenario), gone_for_response(session.scenario)
    return sorted(n.id for n in session.nodes if n.capacity.drug_substance_capacity_per_run is not None
                  and platform in {p.value for p in n.capacity.platforms_installed} and n.id not in gone)


def day0_attestation(session: SimulationSession, node) -> tuple:
    """(status, evidence) a node attests on Day 0, through the attestation adapter.

    Drug-substance nodes go through ``attested_status``; a fill-finish-only node
    has no bioreactor there, so the same schedule-and-evidence rule is applied
    directly. Only the status and the evidence timestamp leave this function.
    """
    draw = session._draws[node.id]
    resources, _ = attested_status(node, draw, session.scenario, 0, session.att)
    if resources:
        return resources[0].status, resources[0].evidence
    return node_status(session.scenario, node.id, 0), node_evidence(node, draw, session.scenario, 0, session.att)


def queue_load(queue: Sequence[dict], ceiling: int) -> dict:
    """Pending decisions per required role, beside the Day-0 decision-load envelope (docs/decision-load.md).

    The queue is a standing list, not a day, so this is a reading aid, not an envelope check.
    """
    pending: Dict[str, int] = {}
    for q in queue:
        if q["state"] == "PROPOSED":
            pending[q["required_role"]] = pending.get(q["required_role"], 0) + 1
    return {"label": "SYNTHETIC / ILLUSTRATIVE: pending proposals per role; envelope is an illustrative governance choice",
            "envelope_per_role_per_day": ceiling,
            "pending_by_role": [{"role": r, "pending": n, "above_envelope": n > ceiling} for r, n in sorted(pending.items())]}


class Dashboard:
    """State behind the dashboard: one evidence record, one simulated session per scenario."""

    def __init__(self, seeds: Sequence[int] = DEFAULT_SEEDS, ledger: Optional[EvidenceLedger] = None,
                 replicates: int = 30, roles: Optional[RoleBook] = None):
        self.ledger = ledger or EvidenceLedger()
        self.roles = roles or load_roles()
        self.envelope = load_decision_load_config().envelope.max_decisions_per_role_per_day
        self.sessions: Dict[int, SimulationSession] = {}
        self.views: Dict[int, dict] = {}
        for seed in seeds:
            session = SimulationSession(seed, ledger=self.ledger)
            reports = anyio.run(self._run_groups, session)
            self.sessions[seed] = session
            self.views[seed] = view(seed, reports, session, replicates)
        self.scenario_of = {s.scenario.scenario_id: seed for seed, s in self.sessions.items()}

    @staticmethod
    async def _run_groups(session):
        async with create_connected_server_and_client_session(build_server(session)) as client:
            return await run_all(client)

    # -- reads --------------------------------------------------------------------
    def state_of(self, action_id: str) -> str:
        state = "PROPOSED"
        for row in self.ledger.rows("transition", subject=action_id):
            if row.body.get("machine") == "commit_gate" and row.body.get("decision") == "decline":
                state = "DECLINED"
            elif row.body.get("to_state"):
                state = row.body["to_state"]
        return state

    def scenario(self, seed: int) -> dict:
        if seed not in self.views:
            raise DecisionError(404, f"unknown scenario seed {seed}")
        data = dict(self.views[seed])
        data["decision_queue"] = [dict(q, state=self.state_of(q["action_id"]),
                                       required_role=f"approver:{q['group']}") for q in data["decision_queue"]]
        data["queue_load"] = queue_load(data["decision_queue"], self.envelope)
        return data

    def graph(self, seed: int) -> dict:
        """The reference activity graph solved under this scenario's public state, with a layered layout."""
        if seed not in self.sessions:
            raise DecisionError(404, f"unknown scenario seed {seed}")
        session = self.sessions[seed]
        scenario, graph = session.scenario, session.graph
        usable = len(usable_ds_sites(session))
        resources = graph.resources()
        slots = sorted(r for r in resources if r.startswith("mrna_site"))
        multipliers = {r: shock.lead_time_multiplier for shock in scenario.material_shocks for r in resources
                       if r.startswith(shock.material)}
        state = ResourceState(unavailable=slots[usable:], multipliers=multipliers)
        result = solve(graph, state)
        milestone = "days_to_first_gmp_lot"
        offset = scenario.pathogen.sequence_available_day
        # The graph starts when the sequence arrives; judge the window on the declaration clock.
        spofs = sorted({x.resource for x in spof_sweep(graph, state, milestone=milestone,
                                                       window_days=DEFAULT_WINDOW_DAYS - offset)})
        depth: Dict[str, int] = {}
        by_id = graph.by_id()
        for aid in graph.topological_order():
            depth[aid] = 1 + max((depth[d] for d in by_id[aid].depends_on), default=-1)
        activities = []
        for aid in graph.topological_order():
            act, res = by_id[aid], result.activities[aid]
            needs = sorted({r for req in act.requires for r in req.any_of})
            activities.append({
                "id": aid, "layer": depth[aid], "depends_on": sorted(set(act.depends_on)), "resources": needs,
                "feasible": res.feasible, "blocked_by": res.blocked_by,
                "duration_days": res.effective_duration_days,
                "start_day": None if res.start_day is None else res.start_day + offset,
                "finish_day": None if res.finish_day is None else res.finish_day + offset,
                "spof_resources": [r for r in needs if r in spofs],
            })
        lot = result.milestones[milestone]
        return {
            "provenance": "simulated", "scenario_id": scenario.scenario_id, "graph_id": graph.graph_id,
            "note": "Reference activity graph with expected durations, solved under the scenario's public state "
                    "(usable sites, sites offline for the whole response, material shocks). Day 0 is the declaration; "
                    "the sequence arrives on day %d." % offset,
            "state": {"usable_sites": usable, "unavailable": state.unavailable, "multipliers": multipliers},
            "activities": activities,
            "critical_chain": list(lot.critical_chain) if lot.feasible else [],
            "milestones": {k: (None if not v.feasible else round(v.days + offset, 1)) for k, v in result.milestones.items()},
            "milestone_activities": dict(graph.milestones),
            "spofs": spofs,
            "baseline_beyond_window": (not lot.feasible) or lot.days + offset > DEFAULT_WINDOW_DAYS,
            "window_days": DEFAULT_WINDOW_DAYS,
        }

    def supply_chain(self, seed: int) -> dict:
        """Synthetic partner sites by stage (drug substance -> fill-finish -> release), as the control layer sees them.

        Only public scenario state and Day-0 attested status leave here: never the
        sampled parameters behind a node, and never the scenario's hidden truth.
        """
        if seed not in self.sessions:
            raise DecisionError(404, f"unknown scenario seed {seed}")
        session = self.sessions[seed]
        scenario, cfg = session.scenario, session.att
        decision = scenario.platform
        platforms = [decision.forced_platform.value] if decision.selection_mode == "forced" and decision.forced_platform \
            else [p.value for p in decision.candidate_platforms]
        gone = gone_for_response(scenario)
        degraded = set(scenario.network_state.degraded_connectivity)
        stages = {"drug_substance": [], "fill_finish": []}
        sites, elsewhere = [], []
        for node in sorted(session.nodes, key=lambda n: n.id):
            installed = [p.value for p in node.capacity.platforms_installed]
            in_stages = []
            if node.capacity.drug_substance_capacity_per_run is not None and set(installed) & set(platforms):
                in_stages.append("drug_substance")
            if node.capacity.fill_finish_capacity_per_day is not None:
                in_stages.append("fill_finish")
            if not in_stages:
                elsewhere.append({"id": node.id, "label": node.label, "archetype": node.archetype,
                                  "reason": "no drug-substance capacity on the scenario's platforms and no fill-finish capacity"})
                continue
            attested, evidence = day0_attestation(session, node)
            age = None if evidence is None else round((cfg.epoch - evidence.observed_at).total_seconds() / 86400, 1)
            windows = [{"from_day": w.from_day, "to_day": w.to_day}
                       for w in scenario.network_state.offline_schedule if w.node == node.id]
            returns = next((w.to_day for w in scenario.network_state.offline_schedule
                            if w.node == node.id and w.from_day == 0 and w.to_day is not None), None)
            maturity = scenario.data_maturity_overlay.get(node.id, node.data_maturity.state)
            machine_readable = attests(node, scenario)
            # The planner never reads a claim without evidence as available.
            status = "UNKNOWN" if attested == "AVAILABLE" and evidence is None else attested
            for stage in in_stages:
                stages[stage].append(node.id)
            sites.append({
                "id": node.id, "label": node.label, "archetype": node.archetype, "region": node.region,
                "platforms": installed, "stages": in_stages,
                "status": status, "attested_status": attested,
                "evidence_age_days": age,
                "evidence_expired": age is not None and age > cfg.evidence_validity_days,
                "offline_whole_response": node.id in gone, "returns_on_day": returns, "offline_windows": windows,
                "degraded_connectivity": node.id in degraded,
                "data_maturity": maturity, "machine_readable": node.data_maturity.machine_readable,
                "paper_only_or_not_machine_readable": not machine_readable,
            })
        resources = session.graph.resources()
        shocks = [{"category": s.material, "multiplier": round(s.lead_time_multiplier, 2),
                   "where": SHOCK_PLACEMENT[s.material],
                   "in_reference_graph": any(r.startswith(s.material) for r in resources)}
                  for s in scenario.material_shocks]
        by_id = session.graph.by_id()
        steps = [{"id": aid, "label": label, "expected_days": by_id[aid].duration_days,
                  "resources": sorted({r for req in by_id[aid].requires for r in req.any_of})}
                 for aid, label in (("analytical_release", "QC release"),
                                    ("regulatory_dossier_assembly", "Regulatory dossier"),
                                    ("eua_dossier_ready", "EUA dossier ready"))]
        slots = sorted(r for r in resources if r.startswith("mrna_site"))
        usable = usable_ds_sites(session)
        platform = graph_platform(scenario)
        ready = [s["id"] for s in sites if s["id"] in usable and s["status"] == "AVAILABLE"
                 and not s["evidence_expired"]]
        statement = (f"{len(usable)} drug-substance site(s) on {platform} are not offline for the whole response, "
                     f"against the {len(slots)} site slots of the reference activity graph; "
                     f"{len(ready)} of them attest AVAILABLE with machine-readable evidence on Day 0.")
        if decision.selection_mode != "forced":
            statement += " The platform is open, so the graph's site slots are read as mRNA sites."
        return {
            "provenance": "simulated", "rests_on_synthetic_nodes": True, "scenario_id": scenario.scenario_id,
            "day": 0, "platforms": platforms, "platform_selection": decision.selection_mode,
            "note": "Synthetic partner sites and the flow from drug substance to release, as the control layer sees "
                    "them on Day 0: attested status and evidence age, the scenario's public network state and "
                    "material shocks. Uncalibrated and illustrative; not real capacity.",
            "stages": [
                {"id": "drug_substance", "label": "Drug substance", "kind": "sites", "site_ids": stages["drug_substance"]},
                {"id": "fill_finish", "label": "Fill-finish", "kind": "sites", "site_ids": stages["fill_finish"]},
                {"id": "release", "label": "Release and regulatory", "kind": "process", "steps": steps},
            ],
            "sites": sites, "not_in_flow": elsewhere, "shocks": shocks,
            "evidence_validity_days": cfg.evidence_validity_days,
            "site_slots": {"platform": platform, "graph_slots": slots, "usable_sites": usable,
                           "usable_count": len(usable), "slot_count": len(slots),
                           "attested_available": ready, "statement": statement},
        }

    def users(self) -> list:
        return [u.model_dump() for u in self.roles.users]

    def evidence_rows(self, user_id: str) -> list:
        if not self.roles.get(user_id).has("auditor"):
            raise DecisionError(403, f"{user_id} lacks the auditor role")
        return [{"seq": r.seq, "kind": r.kind, "provenance": r.provenance, "scenario_id": r.scenario_id,
                 "subject": r.subject, "body": r.body, "row_sha256": r.row_sha256} for r in self.ledger.rows()]

    def evidence(self) -> dict:
        rows = self.ledger.rows()
        counts: Dict[str, int] = {}
        for r in rows:
            counts[f"{r.kind}:{r.provenance}"] = counts.get(f"{r.kind}:{r.provenance}", 0) + 1
        try:
            self.ledger.verify_chain()
            intact = True
        except ValueError:
            intact = False
        decisions = [r.body | {"seq": r.seq} for r in rows
                     if r.kind == "transition" and r.body.get("machine") == "commit_gate"]
        return {"provenance": "simulated", "rows": len(rows), "counts": dict(sorted(counts.items())),
                "chain_intact": intact, "readiness_metric": self.ledger.readiness_metric().verified_actions,
                "decisions": decisions[-20:]}

    # -- the one write ----------------------------------------------------------------
    def decide(self, decision: Decision) -> dict:
        proposals = self.ledger.rows("proposal", subject=decision.action_id)
        if not proposals:
            raise DecisionError(404, f"unknown action {decision.action_id}")
        if self.state_of(decision.action_id) != "PROPOSED":
            raise DecisionError(409, f"{decision.action_id} has already been decided")
        proposal = proposals[-1]
        user = self.roles.get(decision.decided_by)
        group = json.loads(proposal.body.get("description") or "{}").get("proposed_by", "")
        if not user.may_decide(group):
            raise DecisionError(403, f"{user.id} may not decide {group} proposals (needs approver:{group})")
        actor = f"exercise:{decision.decided_by}"
        note = "exercise decision on a simulated proposal; not a real authorization"
        with self.ledger.transaction():
            self.ledger.append("transition", "simulated",
                               {"machine": "commit_gate", "proposal_id": decision.action_id,
                                "decision": decision.decision, "actor": actor, "actor_roles": list(user.roles),
                                "reason": decision.reason, "note": note},
                               scenario_id=proposal.scenario_id, subject=decision.action_id)
            if decision.decision == "approve":
                action = ActionRecord.model_validate(proposal.body)
                fsm = ActionStateMachine(action, clock=lambda: EPOCH + timedelta(seconds=proposal.seq),
                                         on_transition=self.ledger.transition_recorder("simulated", proposal.scenario_id))
                fsm.transition_to(ActionState.APPROVED, actor, decision.reason)
        return {"action_id": decision.action_id, "state": self.state_of(decision.action_id), "note": note}


def make_handler(board: Dashboard, port: int):
    class Handler(BaseHTTPRequestHandler):
        server_version = "OpenReadinessDashboard/0.1"

        def log_message(self, fmt, *args):  # keep test and terminal output quiet
            pass

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; "
                             "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, payload) -> None:
            self._send(status, json.dumps(payload, sort_keys=True).encode("utf-8"), "application/json")

        def _local(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            return host in LOCAL_HOSTS

        def do_GET(self):
            if not self._local():
                return self._json(403, {"error": "local requests only"})
            try:
                if self.path == "/":
                    return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
                if self.path == "/api/scenarios":
                    return self._json(200, [{"seed": s, "label": v["label"], "scenario_id": v["scenario_id"]}
                                            for s, v in board.views.items()])
                match = re.fullmatch(r"/api/scenario/(\d{1,6})", self.path)
                if match:
                    return self._json(200, board.scenario(int(match.group(1))))
                if self.path == "/api/evidence":
                    return self._json(200, board.evidence())
                match = re.fullmatch(r"/api/graph/(\d{1,6})", self.path)
                if match:
                    return self._json(200, board.graph(int(match.group(1))))
                match = re.fullmatch(r"/api/supply-chain/(\d{1,6})", self.path)
                if match:
                    return self._json(200, board.supply_chain(int(match.group(1))))
                if self.path == "/api/users":
                    return self._json(200, board.users())
                if self.path == "/api/evidence/rows":
                    return self._json(200, board.evidence_rows(self.headers.get("X-OpenReadiness-User") or ""))
                return self._json(404, {"error": "not found"})
            except DecisionError as exc:
                return self._json(exc.status, {"error": str(exc)})

        def do_POST(self):
            # Read the body before any early rejection. Closing a socket with unread data
            # makes Windows send a TCP reset, so the client would see a connection abort
            # instead of the 403/404 below.
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if not 0 < length <= 4096:
                self.close_connection = True
                return self._json(413, {"error": "body must be 1-4096 bytes"})
            raw = self.rfile.read(length)
            if not self._local():
                return self._json(403, {"error": "local requests only"})
            if self.path != "/api/decision":
                return self._json(404, {"error": "not found"})
            if self.headers.get("X-OpenReadiness") != "exercise" or \
                    not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._json(403, {"error": "missing X-OpenReadiness header or JSON body"})
            try:
                decision = Decision.model_validate_json(raw)
                return self._json(200, board.decide(decision))
            except ValidationError as exc:
                return self._json(400, {"error": exc.errors(include_url=False, include_context=False)})
            except DecisionError as exc:
                return self._json(exc.status, {"error": str(exc)})

    return Handler


def serve(board: Dashboard, port: int = 8765) -> HTTPServer:
    return HTTPServer((HOST, port), make_handler(board, port))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Local OpenReadiness control dashboard (synthetic)")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--seeds", type=int, nargs="+", default=list(DEFAULT_SEEDS))
    parser.add_argument("--ledger", type=Path, help="evidence record (SQLite); default in-memory")
    args = parser.parse_args(argv)
    if args.ledger:
        args.ledger.parent.mkdir(parents=True, exist_ok=True)
    board = Dashboard(args.seeds, EvidenceLedger(args.ledger) if args.ledger else None)
    httpd = serve(board, args.port)
    print(f"OpenReadiness dashboard (synthetic, simulated): http://{HOST}:{httpd.server_port}/  (Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        board.ledger.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
