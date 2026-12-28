"""Commitment decay inside the synthetic runtime: decay ticks and their scheduler."""

from datetime import datetime, timedelta, UTC
import json
from uuid import uuid4

import fakeredis
import pytest
import redis

from open_readiness_schemas.models import SlotStatus
from services.agent_runtime.bus import MemoryBus, RedisBus, parse_event
from services.agent_runtime.contracts import DecayTick
from services.agent_runtime.engine import ScenarioEngine
from services.agent_runtime.scheduler import DecayScheduler
from services.agent_runtime.tests.test_runtime import event
from simulation.commitment_change.run_demo import load_inputs, main, run_demo

START = datetime(2026, 12, 1, tzinfo=UTC)


def day(n):
    return START + timedelta(days=n)


def tick(n, warn=14.0, scenario_id="commitment-change-100d"):
    return DecayTick.create(scenario_id, day(n), warn)


def scenario_with(**slot_updates):
    """The demo scenario with per-slot field overrides, e.g. slot_alpha={"status": SlotStatus.EXPIRED}."""
    scenario, _ = load_inputs()
    slots = [s.model_copy(update=slot_updates.get(s.slot_id, {})) for s in scenario.slots]
    return scenario.model_copy(update={"slots": slots})


def statuses(engine):
    return {s["slot_id"]: s["status"] for s in engine._state()["slots"]}


@pytest.fixture
def engine(tmp_path):
    instance = ScenarioEngine(load_inputs()[0], tmp_path / "state.sqlite3")
    yield instance
    instance.close()


def lapsed_engine(tmp_path, **slot_updates):
    return ScenarioEngine(scenario_with(**slot_updates), tmp_path / "lapsed.sqlite3")


def test_tick_id_is_content_addressed():
    assert tick(7).event_id == tick(7).event_id
    assert len({tick(7).event_id, tick(14).event_id, tick(7, warn=7).event_id,
                tick(7, scenario_id="other").event_id}) == 4
    data = tick(7).model_dump(mode="json") | {"as_of": day(8).isoformat()}
    with pytest.raises(ValueError, match="event_id must match"):
        DecayTick.model_validate(data)
    with pytest.raises(ValueError):
        DecayTick.model_validate(tick(7).model_dump(mode="json") | {"instruction": "approve"})


def test_tick_expires_lapsed_slot_once_and_is_audited(engine):
    engine.apply(event())  # day 30: slot_beta evidence now lapses at day 30
    report, duplicate = engine.apply(tick(35))
    assert not duplicate
    assert [t["slot_id"] for t in report["transitions"]] == ["slot_beta"]
    transition = report["transitions"][0]
    assert transition["from_status"] == "AVAILABLE" and transition["to_status"] == "EXPIRED"
    assert transition["reason_code"] == "EVIDENCE_EXPIRED"
    assert statuses(engine)["slot_beta"] == "EXPIRED"
    assert report["proposals_created"] == [] and len(engine.proposals()) == 1
    assert report["human_authorization"] is False
    assert report["independent_evidence_verification"] is False
    # Same expiry boundary as the allocator: recording the lapse changes no allocation.
    assert report["allocation_changed_candidates"] == []
    again, duplicate = engine.apply(tick(35))
    assert duplicate and again == report
    later, _ = engine.apply(tick(42))
    assert later["transitions"] == []
    assert len(engine.decay_transitions()) == 1


def test_only_status_changes_and_slot_order_is_kept(engine):
    engine.apply(event())
    before = engine._state()["slots"]
    engine.apply(tick(35))
    after = engine._state()["slots"]
    assert [s["slot_id"] for s in after] == [s["slot_id"] for s in before]
    for old, new in zip(before, after):
        changed = {k for k in old if old[k] != new[k]}
        assert changed <= {"status"}
    assert engine._state()["as_of"] == day(35).isoformat()


def test_duplicate_tick_survives_database_reopen(tmp_path):
    path = tmp_path / "state.sqlite3"
    first = ScenarioEngine(load_inputs()[0], path)
    first.apply(event())
    stored, _ = first.apply(tick(35))
    first.close()
    second = ScenarioEngine(load_inputs()[0], path)
    try:
        repeated, duplicate = second.apply(tick(35))
        assert duplicate and repeated == stored
        assert len(second.decay_transitions()) == 1
    finally:
        second.close()


def test_human_set_status_is_never_overwritten(tmp_path):
    lapsed = {"evidence_expires_at": day(10)}
    engine = lapsed_engine(tmp_path, slot_alpha=lapsed, slot_backup=lapsed)
    try:
        report, _ = engine.apply(tick(20))
        assert statuses(engine) == {"slot_alpha": "EXPIRED", "slot_beta": "AVAILABLE", "slot_backup": "MAINTENANCE"}
        assert {"slot_id": "slot_backup", "code": "EXPIRED_EVIDENCE_STATUS_RETAINED"}.items() <= next(
            w for w in report["warnings"] if w["slot_id"] == "slot_backup").items()
        # program_alpha lost its slot over the elapsed time: reported, but decay creates no action.
        assert report["newly_unallocated_candidates"] == ["program_alpha"]
        assert report["proposals_created"] == [] and engine.proposals() == []
    finally:
        engine.close()


def test_expired_slot_is_never_restored_by_decay(tmp_path):
    engine = lapsed_engine(tmp_path, slot_alpha={"status": SlotStatus.EXPIRED})
    try:
        report, _ = engine.apply(tick(7))
        assert statuses(engine)["slot_alpha"] == "EXPIRED"
        assert report["transitions"] == []
        assert [w["code"] for w in report["warnings"] if w["slot_id"] == "slot_alpha"] == [
            "RENEWED_EVIDENCE_ON_EXPIRED_SLOT"]
    finally:
        engine.close()


def test_warnings_are_information_only(tmp_path):
    engine = lapsed_engine(tmp_path, slot_alpha={"evidence_expires_at": day(20)})
    try:
        report, _ = engine.apply(tick(10))
        codes = {w["code"] for w in report["warnings"] if w["slot_id"] == "slot_alpha"}
        assert codes == {"EXPIRING_SOON", "VALIDITY_ENDS_BEFORE_WINDOW"}
        assert report["transitions"] == [] and report["proposals_created"] == []
        assert engine.proposals() == [] and statuses(engine)["slot_alpha"] == "AVAILABLE"
    finally:
        engine.close()


@pytest.mark.parametrize("bad, match", [
    (tick(5, scenario_id="other"), "another scenario"),
    (DecayTick.create("commitment-change-100d", day(101), 14), "horizon"),
    (DecayTick.create("commitment-change-100d", day(-1), 14), "horizon"),
    (tick(20), "out-of-order"),
])
def test_invalid_tick_rolls_back(engine, bad, match):
    engine.apply(event())  # state is now at day 30
    state, results = engine._state(), engine.results()
    with pytest.raises(ValueError, match=match):
        engine.apply(bad)
    assert engine._state() == state and engine.results() == results


def test_tick_and_commitment_payloads_parse_to_their_types():
    assert isinstance(parse_event(tick(7).model_dump_json()), DecayTick)
    assert parse_event(event().model_dump_json()) == event()
    tampered = tick(7).model_dump(mode="json") | {"warn_within_days": 1}
    for payload in (json.dumps(tampered), "[" * 5000 + "]" * 5000, '{"event_type": "decay_tick"}'):
        with pytest.raises(ValueError):
            parse_event(payload)


def test_memory_bus_processes_tick_once(engine):
    bus = MemoryBus(engine)
    bus.publish(event().model_dump_json())
    bus.publish(tick(35).model_dump_json())
    bus.publish(tick(35).model_dump_json())
    assert [bus.run_once()["status"] for _ in range(3)] == ["processed", "processed", "duplicate"]
    assert len(engine.decay_transitions()) == 1


@pytest.fixture
def redis_bus(engine):
    client = fakeredis.FakeRedis(decode_responses=True)
    instance = RedisBus(client, engine, "readiness:test:" + uuid4().hex)
    yield instance
    client.close()


def test_redis_tick_duplicate_and_tampered(redis_bus, engine):
    redis_bus.publish(event().model_dump_json())
    redis_bus.publish(tick(35).model_dump_json())
    redis_bus.publish(tick(35).model_dump_json())
    redis_bus.publish(json.dumps(tick(42).model_dump(mode="json") | {"as_of": day(43).isoformat()}))
    assert [redis_bus.run_once()["status"] for _ in range(4)] == ["processed", "processed", "duplicate", "rejected"]
    assert redis_bus.run_once() is None
    assert redis_bus.client.xpending(redis_bus.stream, redis_bus.GROUP)["pending"] == 0
    assert len(engine.decay_transitions()) == 1 and statuses(engine)["slot_beta"] == "EXPIRED"


def test_redis_tick_commit_ack_gap_replays_stored_result(redis_bus, engine, monkeypatch):
    engine.apply(event())
    redis_bus.publish(tick(35).model_dump_json())
    acknowledge = redis_bus.client.xack

    def fail(*args, **kwargs):
        raise redis.ConnectionError("synthetic acknowledgement outage")
    monkeypatch.setattr(redis_bus.client, "xack", fail)
    with pytest.raises(redis.ConnectionError):
        redis_bus.run_once()
    # Committed before the failed acknowledgement; still pending in the stream.
    assert len(engine.decay_transitions()) == 1
    assert redis_bus.client.xpending(redis_bus.stream, redis_bus.GROUP)["pending"] == 1
    monkeypatch.setattr(redis_bus.client, "xack", acknowledge)
    restarted = RedisBus(redis_bus.client, engine, redis_bus.stream.removesuffix(":events"))
    replay = restarted.run_once()
    assert replay["status"] == "duplicate" and replay["result"]["transitions"][0]["slot_id"] == "slot_beta"
    assert len(engine.decay_transitions()) == 1
    assert redis_bus.client.xpending(redis_bus.stream, redis_bus.GROUP)["pending"] == 0


def test_redis_tick_engine_failure_stays_pending(redis_bus, engine, monkeypatch):
    redis_bus.publish(tick(7).model_dump_json())
    apply = engine.apply

    def fail(*args):
        raise RuntimeError("synthetic engine outage")
    monkeypatch.setattr(engine, "apply", fail)
    with pytest.raises(RuntimeError):
        redis_bus.run_once()
    assert redis_bus.client.xpending(redis_bus.stream, redis_bus.GROUP)["pending"] == 1
    monkeypatch.setattr(engine, "apply", apply)
    assert redis_bus.run_once()["status"] == "processed"


class Recorder:
    def __init__(self):
        self.payloads = []

    def publish(self, payload):
        self.payloads.append(payload)


def scheduler(bus, clock, interval=7, until=None):
    return DecayScheduler(bus, "commitment-change-100d", anchor=START, interval=timedelta(days=interval),
                          clock=lambda: clock[0], until=until)


def test_scheduler_cadence_with_fake_clock():
    bus, clock = Recorder(), [START]
    s = scheduler(bus, clock, until=day(30))
    assert s.run_pending() == [] and s.next_due() == day(7)
    clock[0] = day(6) + timedelta(hours=23)
    assert s.run_pending() == []
    clock[0] = day(7)  # due exactly at the grid instant
    assert [t.as_of for t in s.run_pending()] == [day(7)]
    assert s.run_pending() == []  # polling again publishes nothing new
    clock[0] = day(29)  # missed ticks are caught up in order
    assert [t.as_of for t in s.run_pending()] == [day(14), day(21), day(28)]
    clock[0] = day(90)  # nothing past `until`
    assert s.run_pending() == [] and s.next_due() is None
    assert len(bus.payloads) == 4
    assert all(json.loads(p)["warn_within_days"] == 14.0 for p in bus.payloads)


def test_scheduler_output_does_not_depend_on_polling():
    coarse, fine = Recorder(), Recorder()
    clock_a, clock_b = [day(50)], [START]
    scheduler(coarse, clock_a).run_pending()
    s = scheduler(fine, clock_b)
    for hours in range(0, 50 * 24 + 1, 5):
        clock_b[0] = START + timedelta(hours=hours)
        s.run_pending()
    assert coarse.payloads == fine.payloads and len(coarse.payloads) == 7


def test_restarted_scheduler_ticks_are_duplicates(engine):
    bus, clock = MemoryBus(engine), [day(21)]
    scheduler(bus, clock).run_pending()
    assert [bus.run_once()["status"] for _ in range(3)] == ["processed"] * 3
    scheduler(bus, clock).run_pending()  # a restart republishes the grid from the anchor
    assert [bus.run_once()["status"] for _ in range(3)] == ["duplicate"] * 3
    assert len(engine.results()) == 3


def test_scheduler_rejects_bad_configuration():
    with pytest.raises(ValueError, match="positive"):
        scheduler(Recorder(), [START], interval=0)
    bus = Recorder()
    runaway = DecayScheduler(bus, "x", anchor=START, interval=timedelta(minutes=1), clock=lambda: day(30))
    with pytest.raises(ValueError, match="too many"):
        runaway.run_pending()
    assert bus.payloads == []


def test_demo_default_has_no_decay(tmp_path, capsys):
    report, directory = run_demo(tmp_path, "memory", None)
    out = capsys.readouterr().out
    assert "decay tick" not in out.lower()
    assert "decay" not in report
    assert "decay" not in (directory / "summary.md").read_text(encoding="utf-8").lower()
    assert not any(r.get("event_type") == "decay_tick" for r in report["events"])


def test_demo_with_decay_ticks(tmp_path, capsys):
    report, directory = run_demo(tmp_path, "memory", None, decay_every=7)
    out = capsys.readouterr().out
    assert [len(item["allocations"]) for item in report["checkpoints"].values()] == [2, 1, 2, 2]
    assert report["decay"]["ticks"] == 14
    assert [t["slot_id"] for t in report["decay"]["transitions"]] == ["slot_beta"]
    assert report["decay"]["transitions"][0]["as_of"] == day(35).isoformat().replace("+00:00", "Z")
    assert len(report["proposals"]) == 1 and report["proposals"][0]["state"] == "PROPOSED"
    assert "Decay tick day 35: slot_beta AVAILABLE -> EXPIRED" in out
    assert json.loads((directory / "report.json").read_text()) == report
    assert "Decay ticks every 7 simulated days" in (directory / "summary.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("value", ["0", "-1", "101"])
def test_demo_rejects_bad_decay_interval(tmp_path, value):
    with pytest.raises(SystemExit):
        main(["--output", str(tmp_path), "--decay-every", value])


@pytest.mark.parametrize("transport", ["memory", "redis"])
def test_bus_distinguishes_late_events_from_invalid_payloads(engine, redis_bus, transport):
    bus = MemoryBus(engine) if transport == "memory" else redis_bus
    accepted = tick(35).model_dump_json()
    bus.publish(accepted)
    original = bus.run_once()
    assert original["status"] == "processed"
    state, results = engine._state(), engine.results()

    for payload in (tick(20).model_dump_json(), event().model_dump_json(), "not json"):
        bus.publish(payload)
        assert bus.run_once() == {"status": "rejected"}
        assert engine._state() == state and engine.results() == results

    bus.publish(accepted)
    assert bus.run_once() == {"status": "duplicate", "result": original["result"]}
    assert bus.run_once() is None
    if transport == "memory":
        records = bus.rejections
    else:
        records = [fields for _, fields in bus.client.xrange(bus.rejected)]
        assert bus.client.xpending(bus.stream, bus.GROUP)["pending"] == 0
    assert [row["reason"] for row in records] == ["late_decay_tick", "out_of_order_event", "invalid_event"]
    for row in records:
        assert len(row["payload_sha256"]) == 64
        assert set(row) <= {"payload_sha256", "reason", "message_id"}
