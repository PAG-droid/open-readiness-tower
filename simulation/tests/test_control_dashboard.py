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


SAMPLED_FIELDS = ("willingness_to_federate", "trust_in_host", "tech_transfer_speed", "process_yield",
                  "attestation_latency_days", "completeness_fraction", "deviation_rate", "surge_multiplier",
                  "changeover_days", "review_time_days", "platform_fit", "fit_rationale")


def test_supply_chain_view_places_every_node_in_its_stages(base):
    status, sc = request(f"{base}/api/supply-chain/7")
    assert status == 200 and sc["provenance"] == "simulated" and sc["rests_on_synthetic_nodes"] is True
    assert [s["id"] for s in sc["stages"]] == ["drug_substance", "fill_finish", "release"]
    assert sc["stages"][2]["kind"] == "process" and "site_ids" not in sc["stages"][2]
    assert [s["label"] for s in sc["stages"][2]["steps"]][:2] == ["QC release", "Regulatory dossier"]

    session = dashboard.SimulationSession(7)  # same seed, same synthetic federation and public scenario
    scenario = session.scenario
    platforms = {p.value for p in (scenario.platform.candidate_platforms if scenario.platform.forced_platform is None
                                   else [scenario.platform.forced_platform])}
    stages = {s["id"]: s.get("site_ids") for s in sc["stages"]}
    listed = {s["id"] for s in sc["sites"]} | {n["id"] for n in sc["not_in_flow"]}
    assert listed == {n.id for n in session.nodes}
    for node in session.nodes:
        ds = node.capacity.drug_substance_capacity_per_run is not None and \
            bool(platforms & {p.value for p in node.capacity.platforms_installed})
        ff = node.capacity.fill_finish_capacity_per_day is not None
        assert (node.id in stages["drug_substance"]) is ds, node.id
        assert (node.id in stages["fill_finish"]) is ff, node.id
    assert "VP-01" in stages["fill_finish"] and "VP-01" not in stages["drug_substance"]  # the fill-finish CMO


def test_supply_chain_flags_match_the_public_scenario(base):
    sc = request(f"{base}/api/supply-chain/7")[1]
    scenario = dashboard.SimulationSession(7).scenario
    sites = {s["id"]: s for s in sc["sites"]}
    schedule = scenario.network_state.offline_schedule
    for sid, s in sites.items():
        windows = [w for w in schedule if w.node == sid]
        assert s["offline_whole_response"] is any(w.from_day == 0 and w.to_day is None for w in windows)
        assert s["returns_on_day"] == next((w.to_day for w in windows if w.from_day == 0 and w.to_day), None)
        assert s["degraded_connectivity"] is (sid in scenario.network_state.degraded_connectivity)
        maturity = scenario.data_maturity_overlay.get(sid, s["data_maturity"])
        assert s["data_maturity"] == maturity
        assert s["paper_only_or_not_machine_readable"] is (maturity == "paper_only" or s["machine_readable"] == "none")
        if s["paper_only_or_not_machine_readable"]:
            assert s["evidence_age_days"] is None and s["status"] != "AVAILABLE"
        if any(w.from_day == 0 for w in windows):
            assert s["status"] == "UNAVAILABLE"
        elif sid in scenario.network_state.degraded_connectivity:
            assert s["status"] == "UNKNOWN"
    # Seed 7: VP-03 is offline for the whole response and paper-only; VP-01 returns on day 22; VP-02 is degraded.
    assert sites["VP-03"]["offline_whole_response"] and sites["VP-03"]["paper_only_or_not_machine_readable"]
    assert sites["VP-01"]["returns_on_day"] == 22 and sites["VP-02"]["degraded_connectivity"]
    assert [(k["category"], k["where"]) for k in sc["shocks"]] == \
        [(s.material, dashboard.SHOCK_PLACEMENT[s.material]) for s in scenario.material_shocks]
    slots = sc["site_slots"]
    assert slots["slot_count"] == 2 and slots["usable_count"] == len(slots["usable_sites"])
    assert slots["usable_count"] == request(f"{base}/api/graph/7")[1]["state"]["usable_sites"]
    assert "2 site slots" in slots["statement"]
    assert request(f"{base}/api/supply-chain/99")[0] == 404


def test_supply_chain_shocks_sit_on_the_flow():
    board = dashboard.Dashboard(seeds=(23,), replicates=2)
    shocks = {k["category"]: k for k in board.supply_chain(23)["shocks"]}
    assert shocks["excipient"]["where"] == "drug_substance->fill_finish" and shocks["excipient"]["multiplier"] > 1
    assert shocks["fill_finish_capacity"]["where"] == "fill_finish"
    assert all(k["in_reference_graph"] for k in shocks.values())


def test_supply_chain_reveals_no_sampled_parameters_or_truth(base):
    text = json.dumps(request(f"{base}/api/supply-chain/7")[1])
    for field in SAMPLED_FIELDS:
        assert field not in text, field
    session = dashboard.SimulationSession(7)
    for draw in session._draws.values():
        for value in (draw.tech_transfer_speed, draw.trust_in_host, draw.willingness_to_federate, draw.deviation_rate,
                      draw.completeness_fraction, draw.surge_multiplier, draw.review_time_days, draw.changeover_days):
            assert value in (0.0, 1.0) or repr(value) not in text
    truth = json.loads(session._truth.model_dump_json())
    assert truth["platform_fit"]  # ScenarioTruth carries platform_fit, and the field name never appears above
    assert "ScenarioTruth" not in text and "_truth" not in text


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


def test_queue_shows_pending_decisions_per_role_beside_the_envelope(base):
    status, data = request(f"{base}/api/scenario/7")
    load = data["queue_load"]
    assert status == 200 and load["label"].startswith("SYNTHETIC") and load["envelope_per_role_per_day"] == 4
    pending = [q for q in data["decision_queue"] if q["state"] == "PROPOSED"]
    assert sum(r["pending"] for r in load["pending_by_role"]) == len(pending)
    assert {r["role"] for r in load["pending_by_role"]} == {q["required_role"] for q in pending}
    queue = [{"state": "PROPOSED", "required_role": "approver:cmc_quality"}] * 5 + [
        {"state": "APPROVED", "required_role": "approver:cmc_quality"}]
    assert dashboard.queue_load(queue, 4)["pending_by_role"] == [
        {"role": "approver:cmc_quality", "pending": 5, "above_envelope": True}]
