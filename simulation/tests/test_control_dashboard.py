"""Local control dashboard: decisions over HTTP, simulated-only record, local-only and forgery-resistant writes."""

import importlib.util
import json
from pathlib import Path
import sys
import threading
import urllib.error
import urllib.request

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

_spec = importlib.util.spec_from_file_location("control_dashboard_server", ROOT / "apps/control-dashboard/server.py")
dashboard = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = dashboard  # so pydantic can resolve the module's postponed annotations
_spec.loader.exec_module(dashboard)


@pytest.fixture(scope="module")
def base():
    """Build the dashboard and serve it on one thread (SQLite connections stay on their thread)."""
    ready, holder = threading.Event(), {}

    def run():
        board = dashboard.Dashboard(seeds=(7,), replicates=6)
        httpd = dashboard.serve(board, 0)
        holder["httpd"] = httpd
        ready.set()
        httpd.serve_forever()
        httpd.server_close()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert ready.wait(120)
    yield f"http://127.0.0.1:{holder['httpd'].server_port}"
    holder["httpd"].shutdown()


def request(url, method="GET", body=None, headers=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read()) if r.headers.get("Content-Type", "").startswith("application/json") else r.read()
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


WRITE = {"Content-Type": "application/json", "X-OpenReadiness": "exercise"}


def queue(base):
    return request(f"{base}/api/scenario/7")[1]["decision_queue"]


def test_page_and_read_api(base):
    status, page = request(f"{base}/")
    assert status == 200 and b"Decision queue" in page and b"SYNTHETIC EXERCISE" in page
    status, scenarios = request(f"{base}/api/scenarios")
    assert status == 200 and [s["seed"] for s in scenarios] == [7]
    items = queue(base)
    assert items and {q["state"] for q in items} == {"PROPOSED"}
    assert request(f"{base}/api/scenario/99")[0] == 404


def test_approve_and_decline_are_recorded_as_simulated_exercise_decisions(base):
    first, second = queue(base)[:2]
    status, out = request(f"{base}/api/decision", "POST",
                          {"action_id": first["action_id"], "decision": "approve", "decided_by": "synthetic_exercise_director",
                           "reason": "worth doing"}, WRITE)
    assert status == 200 and out["state"] == "APPROVED" and "not a real authorization" in out["note"]
    status, out = request(f"{base}/api/decision", "POST",
                          {"action_id": second["action_id"], "decision": "decline", "decided_by": "synthetic_exercise_director",
                           "reason": "not now"}, WRITE)
    assert status == 200 and out["state"] == "DECLINED"
    states = {q["action_id"]: q["state"] for q in queue(base)}
    assert states[first["action_id"]] == "APPROVED" and states[second["action_id"]] == "DECLINED"
    evidence = request(f"{base}/api/evidence")[1]
    assert evidence["chain_intact"] is True and evidence["readiness_metric"] == 0
    assert all(k.endswith(":simulated") for k in evidence["counts"])
    assert {d["actor"] for d in evidence["decisions"]} == {"exercise:synthetic_exercise_director"}

    # A decided action cannot be decided again.
    status, out = request(f"{base}/api/decision", "POST",
                          {"action_id": first["action_id"], "decision": "decline", "decided_by": "synthetic_exercise_director",
                           "reason": "changed my mind"}, WRITE)
    assert status == 409


def test_writes_need_the_custom_header_valid_input_and_a_known_action(base):
    target = next(q for q in queue(base) if q["state"] == "PROPOSED")["action_id"]
    body = {"action_id": target, "decision": "approve", "decided_by": "synthetic_exercise_director", "reason": "ok ok"}
    assert request(f"{base}/api/decision", "POST", body, {"Content-Type": "application/json"})[0] == 403
    assert request(f"{base}/api/decision", "POST", body, {"X-OpenReadiness": "exercise",
                                                          "Content-Type": "text/plain"})[0] == 403
    assert request(f"{base}/api/decision", "POST", dict(body, decided_by="x y z <script>"), WRITE)[0] == 400
    assert request(f"{base}/api/decision", "POST", dict(body, decision="verify"), WRITE)[0] == 400
    assert request(f"{base}/api/decision", "POST", dict(body, action_id="nope"), WRITE)[0] == 404
    assert next(q for q in queue(base) if q["action_id"] == target)["state"] == "PROPOSED"


def test_non_local_host_headers_are_refused(base):
    assert request(f"{base}/api/scenarios", headers={"Host": "evil.example"})[0] == 403
    body = {"action_id": "x", "decision": "approve", "decided_by": "synthetic_exercise_director", "reason": "ok ok"}
    assert request(f"{base}/api/decision", "POST", body, dict(WRITE, Host="evil.example:80"))[0] == 403


def test_server_binds_to_loopback_only():
    assert dashboard.HOST == "127.0.0.1"


def test_roles_gate_who_may_decide_which_group(base):
    items = [q for q in queue(base) if q["state"] == "PROPOSED"]
    financing = next(q for q in items if q["group"] == "financing_access")
    other = next(q for q in items if q["group"] != "financing_access")
    assert financing["required_role"] == "approver:financing_access"

    def decide(item, who):
        return request(f"{base}/api/decision", "POST", {"action_id": item["action_id"], "decision": "decline",
                                                         "decided_by": who, "reason": "role check"}, WRITE)

    status, out = decide(other, "synthetic_financing_lead")
    assert status == 403 and "needs approver:" in out["error"]
    assert decide(financing, "synthetic_observer")[0] == 403
    assert decide(financing, "synthetic_nobody")[0] == 403
    status, out = decide(financing, "synthetic_financing_lead")
    assert status == 200 and out["state"] == "DECLINED"
    decision = next(d for d in request(f"{base}/api/evidence")[1]["decisions"] if d["proposal_id"] == financing["action_id"])
    assert decision["actor_roles"] == ["approver:financing_access"]


def test_only_auditors_read_the_full_evidence_record(base):
    status, rows = request(f"{base}/api/evidence/rows", headers={"X-OpenReadiness-User": "synthetic_auditor"})
    assert status == 200 and rows and {r["provenance"] for r in rows} == {"simulated"}
    assert request(f"{base}/api/evidence/rows", headers={"X-OpenReadiness-User": "synthetic_observer"})[0] == 403
    assert request(f"{base}/api/evidence/rows")[0] == 403
    users = request(f"{base}/api/users")[1]
    assert {u["id"] for u in users} >= {"synthetic_exercise_director", "synthetic_auditor", "synthetic_observer"}


def test_every_agent_group_has_its_own_approver():
    from simulation.agents.groups import ORDER
    book = dashboard.load_roles()
    for group in ORDER:
        dedicated = [u.id for u in book.users if f"approver:{group}" in u.roles]
        assert dedicated, group
    assert not any(u.may_decide("cmc_quality") for u in book.users if u.id in ("synthetic_observer", "synthetic_auditor"))


def test_graph_view_marks_the_critical_chain_and_single_points_of_failure(base):
    status, g = request(f"{base}/api/graph/7")
    assert status == 200 and g["provenance"] == "simulated" and len(g["activities"]) == 11
    by_id = {a["id"]: a for a in g["activities"]}
    assert g["critical_chain"][0] == "seq_available" and g["critical_chain"][-1] == "gmp_lot_released"
    assert by_id["seq_available"]["layer"] == 0
    assert all(by_id[d]["layer"] < a["layer"] for a in g["activities"] for d in a["depends_on"])
    assert "qc_assays" in g["spofs"] and by_id["analytical_release"]["spof_resources"] == ["qc_assays"]
    assert g["milestones"]["days_to_first_gmp_lot"] == by_id["gmp_lot_released"]["finish_day"]
    assert g["baseline_beyond_window"] is False
    assert request(f"{base}/api/graph/99")[0] == 404


def test_graph_view_says_when_the_baseline_is_already_late():
    board = dashboard.Dashboard(seeds=(23,), replicates=2)
    g = board.graph(23)
    assert g["baseline_beyond_window"] is True and g["spofs"] == []
    assert g["milestones"]["days_to_first_gmp_lot"] > 100
    assert g["state"]["multipliers"]  # the scenario's material shocks are applied


def test_rejected_writes_answer_cleanly_instead_of_resetting_the_connection(base):
    """Regression: the server must read the body before rejecting, or Windows resets the socket."""
    body = {"action_id": "x", "decision": "approve", "decided_by": "synthetic_exercise_director", "reason": "padding " * 40}
    for _ in range(40):
        assert request(f"{base}/api/decision", "POST", body, {"Content-Type": "application/json"})[0] == 403
        assert request(f"{base}/api/nowhere", "POST", body, WRITE)[0] == 404


def test_oversize_body_gets_413():
    import socket
    from urllib.parse import urlparse
    # Use a fresh server: this test closes its connection abruptly.
    ready, holder = threading.Event(), {}

    def run():
        httpd = dashboard.serve(dashboard.Dashboard(seeds=(7,), replicates=2), 0)
        holder["httpd"] = httpd
        ready.set()
        httpd.serve_forever()
        httpd.server_close()

    threading.Thread(target=run, daemon=True).start()
    assert ready.wait(120)
    port = holder["httpd"].server_port
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=30) as s:
            s.sendall(b"POST /api/decision HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n"
                      b"X-OpenReadiness: exercise\r\nContent-Length: 999999\r\n\r\n")
            status_line = s.makefile("rb").readline()
        assert b" 413 " in status_line
    finally:
        holder["httpd"].shutdown()
