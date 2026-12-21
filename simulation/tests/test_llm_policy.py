"""Language-model persona policy: replay-only in CI, validator-enforced, import-bounded (decision T1)."""

import ast
from hashlib import sha256
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas")]

from open_readiness_schemas.partners import FederationSpec  # noqa: E402
from open_readiness_schemas.simulation import RandomStreams  # noqa: E402
from simulation.behaviour.ladder import Ask  # noqa: E402
from simulation.behaviour.llm_policy import (  # noqa: E402
    RESPONSE_SCHEMA,
    LLMBehaviourPolicy,
    MissingRecording,
    ResponseStore,
    build_persona,
    build_prompt,
)
from simulation.behaviour.negotiation import load_behaviour_config, negotiate  # noqa: E402
from simulation.behaviour.requalify import main as requalify_main, requalify  # noqa: E402
from simulation.monte_carlo.run_mc import load_arm, main as run_mc_main, report_bytes, run_experiment  # noqa: E402
from simulation.twin.federation import compose_federation, load_archetypes, sample_parameters  # noqa: E402

ARM = ROOT / "simulation/fixtures/monte_carlo/arm_4_nodes.json"


class ScriptedStub:
    """A deterministic test double standing in for a model. Its answers are NOT model output.

    It climbs when offered a return and funding, shares what the rung allows, and
    for roughly one prompt in five proposes ``share_raw`` so the validator has
    something to override.
    """

    def __init__(self):
        self.calls = 0

    def __call__(self, system: str, user: str):
        self.calls += 1
        persona = json.loads(user.split("Persona:\n", 1)[1].split("\n\nRequest from the host:\n", 1)[0])
        ask = json.loads(user.split("Request from the host:\n", 1)[1])
        rung = persona["sharing_ladder_rung"]
        if int(sha256(user.encode()).hexdigest(), 16) % 5 == 0:
            return {"decision": "share_raw", "rung_after": rung, "conditions": [], "rationale": "stub: raw"}, "scripted_stub"
        if ask["requires_bilateral_ip"]:
            return {"decision": "decline", "rung_after": rung, "conditions": ["drop_bilateral_ip_requirement"],
                    "rationale": "stub"}, "scripted_stub"
        conditions = []
        if ask["offers_return"] and ask["funds_running_cost"] and persona["willingness_to_federate"] >= 0.4:
            rung = min(4, rung + 1)
        else:
            conditions = [c for c, ok in (("needs_concrete_return", ask["offers_return"]),
                                           ("needs_running_cost_funded", ask["funds_running_cost"])) if not ok]
        decision = "share_attested" if rung >= 3 else ("share_summary" if rung == 2 else "decline")
        return {"decision": decision, "rung_after": rung, "conditions": conditions, "rationale": "stub"}, "scripted_stub"


def _nodes():
    streams = RandomStreams(3, 0)
    nodes = compose_federation(FederationSpec(population={"regional_mrna_dcvm": 2, "reluctant_sharer": 2}),
                               load_archetypes(), streams)
    return nodes, {n.id: sample_parameters(n, streams) for n in nodes}


def test_persona_holds_only_archetype_and_sampled_parameters():
    nodes, draws = _nodes()
    persona = build_persona(nodes[0], draws[nodes[0].id], 2)
    assert set(persona) == {"partner_id", "role", "archetype", "sharing_ladder_rung", "rung_meaning",
                            "willingness_to_federate", "trust_in_host", "negotiation_style",
                            "running_cost_sensitivity", "responsiveness_under_disruption"}
    assert persona["partner_id"].startswith("VP-") and persona["archetype"] == nodes[0].archetype
    system, _ = build_prompt(nodes[0], draws[nodes[0].id], 2, Ask(request="attested_status"))
    assert "SYNTHETIC" in system and "Raw records never leave the node" in system


def test_missing_recording_fails_closed_without_a_recorder():
    nodes, draws = _nodes()
    policy = LLMBehaviourPolicy(ResponseStore())
    with pytest.raises(MissingRecording):
        policy.respond(nodes[0], draws[nodes[0].id], 2, Ask(request="attested_status"))


def test_recorded_share_raw_is_overridden_and_logged():
    nodes, draws = _nodes()
    always_raw = lambda s, u: ({"decision": "share_raw", "rung_after": 4, "conditions": [], "rationale": "x"},  # noqa: E731
                               "scripted_stub")
    store = ResponseStore()
    outcome = negotiate(nodes[0], draws[nodes[0].id], load_behaviour_config().default_envelope,
                        LLMBehaviourPolicy(store, always_raw))
    replay = negotiate(nodes[0], draws[nodes[0].id], load_behaviour_config().default_envelope,
                       LLMBehaviourPolicy(store))  # replay only: no recorder
    assert replay == outcome
    codes = {v.code for v in outcome.overrides}
    assert "raw_records_left_node" in codes
    assert all(r.enforced.decision != "share_raw" for r in outcome.transcript)


def test_malformed_output_is_treated_as_decline_and_counted():
    nodes, draws = _nodes()
    bad = lambda s, u: ({"decision": "hand_everything_over", "rung_after": 9}, "scripted_stub")  # noqa: E731
    policy = LLMBehaviourPolicy(ResponseStore(), bad)
    response = policy.respond(nodes[0], draws[nodes[0].id], 2, Ask(request="attested_status"))
    assert response.decision == "decline" and response.rung_after == 2 and policy.malformed == 1


def test_record_then_replay_gives_identical_monte_carlo_output(tmp_path):
    arm = load_arm(ARM)
    stub = ScriptedStub()
    store = ResponseStore()
    recorded, _ = run_experiment([arm], 7, 28, behaviour_policy=LLMBehaviourPolicy(store, stub))
    assert stub.calls > 0 and store.sources() == {"scripted_stub": len(store.responses)}
    path = tmp_path / "responses.json"
    store.save(path)

    replayed, _ = run_experiment([arm], 7, 28, behaviour_policy=LLMBehaviourPolicy(ResponseStore.load(path)))
    assert report_bytes(replayed) == report_bytes(recorded)
    identity = replayed["config"]["behaviour_policy"]
    assert identity["kind"] == "llm_persona" and identity["store_sources"] == {"scripted_stub": len(store.responses)}
    overrides = replayed["arms"][0]["metrics"]["reachable_capacity_fraction"]["validator_overrides"]["total"]
    assert overrides > 0  # the stub's share_raw proposals were overridden

    # The CLI replays the same store with no recorder (no network, no key).
    out = tmp_path / "mc"
    assert run_mc_main(["--n", "28", "--base-seed", "7", "--arm", str(ARM), "--out", str(out),
                        "--behaviour-store", str(path)]) == 0
    assert json.loads((out / "report.json").read_text(encoding="utf-8"))["config"]["behaviour_policy"] == identity

    # A store missing a prompt makes a replay-only run fail instead of guessing.
    partial = ResponseStore.load(path)
    partial.responses.pop(next(iter(partial.responses)))
    partial.save(tmp_path / "partial.json")
    with pytest.raises(SystemExit) as exc:
        run_mc_main(["--n", "28", "--base-seed", "7", "--arm", str(ARM), "--out", str(tmp_path / "mc2"),
                     "--behaviour-store", str(tmp_path / "partial.json")])
    assert exc.value.code != 0


def test_model_swap_requalification_diffs_conclusions(tmp_path):
    arm = load_arm(ARM)
    store = ResponseStore()
    run_experiment([arm], 7, 28, behaviour_policy=LLMBehaviourPolicy(store, ScriptedStub()))
    path = tmp_path / "responses.json"
    store.save(path)

    same = requalify([arm], 7, 28, LLMBehaviourPolicy(ResponseStore.load(path)),
                     LLMBehaviourPolicy(ResponseStore.load(path)))
    assert same["conclusions_stable"] is True
    assert same["arms"][0]["reachable_capacity_mean"]["delta"] == 0.0

    from simulation.behaviour.negotiation import rule_policy
    swap = requalify([arm], 7, 28, rule_policy(load_behaviour_config()), LLMBehaviourPolicy(ResponseStore.load(path)))
    row = swap["arms"][0]
    assert swap["policy_a"] == {"kind": "rule_based"} and swap["policy_b"]["kind"] == "llm_persona"
    assert row["milestone_deltas"]["days_to_first_gmp_lot"]["p50"] == 0.0  # ungated arm: negotiation does not drive the network model
    assert row["validator_overrides"]["a"] == 0 and row["validator_overrides"]["b"] > 0
    code = requalify_main(["--arm", str(ARM), "--n", "28", "--base-seed", "7", "--a", f"store:{path}",
                           "--b", f"store:{path}", "--out", str(tmp_path / "rq.json")])
    assert code == 0


def test_response_schema_is_closed():
    assert RESPONSE_SCHEMA["additionalProperties"] is False
    assert set(RESPONSE_SCHEMA["required"]) == {"decision", "rung_after", "conditions", "rationale"}


def _imports(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module


def test_import_boundary_keeps_language_models_out_of_the_control_layer():
    control = [p for d in ("services", "packages") for p in (ROOT / d).rglob("*.py")]
    assert control
    for path in control:
        for module in _imports(path):
            assert not module.startswith("simulation.behaviour"), f"{path} imports {module}"
            assert not module.startswith("anthropic"), f"{path} imports {module}"
    for path in ROOT.rglob("*.py"):
        if ".venv" in path.parts or "site-packages" in path.parts or ".claude" in path.parts:
            continue
        if path == ROOT / "simulation/behaviour/llm_policy.py":
            continue
        assert not any(m.startswith("anthropic") for m in _imports(path)), f"{path} imports the model SDK"


def test_ci_path_never_imports_the_model_sdk():
    assert "anthropic" not in sys.modules  # replay and stub runs above never touched the SDK
