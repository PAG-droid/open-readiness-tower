"""A bounded 100-day synthetic commitment-change demonstration."""

import argparse
from datetime import timedelta
import json
import os
from pathlib import Path
import sys
import time
from uuid import uuid4
from redis.exceptions import RedisError

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/schemas"), str(ROOT / "packages/fsm_engine")]

from open_readiness_schemas.models import AgentRuntimeManifest
from services.agent_runtime.bus import MemoryBus, RedisBus
from services.agent_runtime.contracts import Scenario
from services.agent_runtime.engine import ScenarioEngine
from services.agent_runtime.ingestion import ingest_contract
from services.agent_runtime.scheduler import DecayScheduler


FIXTURES = ROOT / "simulation/fixtures/commitment_change"
DOCUMENTS = ["contracts/day30-expiry.txt", "contracts/day45-alternative.txt"]


def load_inputs():
    scenario = Scenario.model_validate_json((FIXTURES / "scenario.json").read_text(encoding="utf-8"))
    manifest = AgentRuntimeManifest.model_validate_json((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    return scenario, manifest


def summarize(snapshot):
    print(f"  Allocated: {len(snapshot['allocations'])}; unallocated: {len(snapshot['unallocated_candidates'])}", flush=True)
    for candidate, slot in sorted(snapshot["allocations"].items()):
        print(f"  {candidate} -> {slot}", flush=True)
    if snapshot["unallocated_candidates"]:
        print(f"  Needs review: {', '.join(snapshot['unallocated_candidates'])}", flush=True)


def run_decay_ticks(scheduler, bus, clock, until, start_at):
    """Advance the scenario clock to ``until`` and process every decay tick now due (opt-in)."""
    clock[0] = until
    ticks = scheduler.run_pending()
    expired = warnings = 0
    for tick in ticks:
        outcome = bus.run_once()
        if not outcome or outcome["status"] != "processed":
            raise RuntimeError("decay tick was not processed")
        result = outcome["result"]
        expired += len(result["transitions"])
        warnings += len(result["warnings"])
        for t in result["transitions"]:
            day = (tick.as_of - start_at) / timedelta(days=1)
            print(f"  Decay tick day {day:g}: {t['slot_id']} {t['from_status']} -> EXPIRED "
                  f"(evidence lapsed {t['evidence_expires_at']})", flush=True)
    if ticks:
        print(f"  {len(ticks)} decay tick(s): {expired} expired, {warnings} warnings "
              "(information only; validity metadata, no verification).", flush=True)
    return len(ticks)


def render_summary(report):
    lines = ["# Synthetic commitment-change demonstration", "",
             f"Transport: **{report['transport']}**. Timeline: **100 simulated days**.", "",
             "| Checkpoint | Allocated | Unallocated |", "| --- | ---: | ---: |"]
    for name, snapshot in report["checkpoints"].items():
        lines.append(f"| {name} | {len(snapshot['allocations'])} | {len(snapshot['unallocated_candidates'])} |")
    if "decay" in report:
        decay = report["decay"]
        lines += ["", f"Decay ticks every {decay['every_days']:g} simulated days: {decay['ticks']} processed, "
                      f"{len(decay['transitions'])} slot(s) moved to `EXPIRED`. Validity metadata only."]
    lines += ["", "## Human review", ""]
    for action in report["proposals"]:
        lines.append(f"- `{action['action_id']}`: **{action['state']}** — {action['title']}; owner `{action['assigned_human_owner']}`.")
    lines += ["", "The recovery observation does not approve, execute, complete, or verify a proposal.",
              "No operational authorization or independent proof verification occurred.", "",
              f"Duplicate deliveries handled: {report['duplicate_deliveries']}. Malformed events rejected: {report['rejected_deliveries']}.", "",
              "## Model boundaries", "",
              "Synthetic local fixtures only. Allocation checks platform, volume, status, and evidence-expiry metadata.",
              "Date-window scheduling, shared-facility constraints, cold-chain/formulation dependencies,",
              "source authentication, distributed failover, and independent proof verification are not modeled.",
              "The 100-day axis is a scenario clock, not evidence of a complete medical-countermeasure response.", ""]
    return "\n".join(lines)


def run_demo(output: Path, transport: str, redis_url: str | None, pause: float = 0,
             decay_every: float | None = None):
    scenario, manifest = load_inputs()
    run_id = uuid4().hex[:12]
    directory = output / run_id
    directory.mkdir(parents=True, exist_ok=False)
    engine = ScenarioEngine(scenario, directory / "state.sqlite3")
    client = None
    checkpoints = {}
    try:
        if transport == "redis":
            import redis
            client = redis.Redis.from_url(redis_url or "redis://localhost:6379/0", decode_responses=True,
                                         socket_connect_timeout=5, socket_timeout=5)
            client.ping()
            bus = RedisBus(client, engine, f"readiness:demo:{run_id}")
        else:
            bus = MemoryBus(engine)
        scheduler, clock, ticks = None, [scenario.start_at], 0
        if decay_every is not None:
            # Opt-in: decay ticks on the scenario clock, published onto the same bus.
            scheduler = DecayScheduler(bus, scenario.scenario_id, anchor=scenario.start_at,
                                       interval=timedelta(days=decay_every), clock=lambda: clock[0],
                                       until=scenario.start_at + timedelta(days=100))
        print("OPENREADINESS | SYNTHETIC COMMITMENT-CHANGE DEMO", flush=True)
        print(f"Transport: {transport}; no real partner data or operational authorizations.", flush=True)
        print("The 100-day axis is a scenario clock, not a validated response schedule.", flush=True)
        print("\n[DAY 0] Two programs have eligible slots in a shared resource pool.", flush=True)
        checkpoints["day_0"] = engine.snapshot(scenario.start_at)
        summarize(checkpoints["day_0"])
        time.sleep(pause)

        event = ingest_contract(FIXTURES, DOCUMENTS[0], manifest)
        print("\n[DAY 30] An allowlisted mock CMO document shortens commitment validity.", flush=True)
        if scheduler:
            ticks += run_decay_ticks(scheduler, bus, clock, event.effective_at, scenario.start_at)
        print(f"  Parsed fields -> validated event {event.event_id[:20]}...", flush=True)
        print("  The document digest identifies bytes; it is not proof of authenticity.", flush=True)
        bus.publish(event.model_dump_json())
        outcome = bus.run_once()
        if not outcome or outcome["status"] != "processed":
            raise RuntimeError("day-30 event was not processed")
        report30 = outcome["result"]
        checkpoints["day_30"] = report30["after"]
        summarize(report30["after"])
        print(f"  Allocation changed for: {', '.join(report30['allocation_changed_candidates'])}", flush=True)
        time.sleep(pause)

        print("\n[HUMAN REVIEW] A corrective action is PROPOSED, with a named synthetic owner.", flush=True)
        for proposal in engine.proposals():
            print(f"  {proposal['title']} | {proposal['state']} | {proposal['assigned_human_owner']}", flush=True)
        print("  Humans must assess evidence and authorize any operational action.", flush=True)
        time.sleep(pause)

        print("\n[DELIVERY CHECK] Redeliver the same event, then submit malformed input.", flush=True)
        bus.publish(event.model_dump_json())
        duplicate = bus.run_once()
        bus.publish('{"unexpected": "malformed synthetic event"}')
        rejected = bus.run_once()
        if duplicate["status"] != "duplicate" or rejected["status"] != "rejected":
            raise RuntimeError("delivery checks failed")
        print("  Duplicate: stored result reused; no second proposal.", flush=True)
        print("  Malformed input: rejected; allocation state unchanged.", flush=True)
        time.sleep(pause)

        print("\n[DAY 45] A second mock document makes a backup slot eligible.", flush=True)
        restored = ingest_contract(FIXTURES, DOCUMENTS[1], manifest)
        if scheduler:
            ticks += run_decay_ticks(scheduler, bus, clock, restored.effective_at, scenario.start_at)
        bus.publish(restored.model_dump_json())
        outcome = bus.run_once()
        if not outcome or outcome["status"] != "processed":
            raise RuntimeError("day-45 event was not processed")
        checkpoints["day_45"] = outcome["result"]["after"]
        summarize(checkpoints["day_45"])
        print("  Feasibility is restored in this model. The proposal remains PROPOSED.", flush=True)
        time.sleep(pause)

        print("\n[DAY 100] Evaluate the modeled horizon with the observed commitment updates.", flush=True)
        if scheduler:
            ticks += run_decay_ticks(scheduler, bus, clock, scenario.start_at + timedelta(days=100), scenario.start_at)
        checkpoints["day_100"] = engine.snapshot(scenario.start_at + timedelta(days=100))
        summarize(checkpoints["day_100"])
        report = {"schema_version": 1, "scenario_id": scenario.scenario_id, "transport": transport,
                  "synthetic_only": True, "horizon_days": 100, "checkpoints": checkpoints,
                  "events": engine.results(), "proposals": engine.proposals(),
                  "duplicate_deliveries": 1, "rejected_deliveries": 1,
                  "human_authorization": False, "independent_evidence_verification": False}
        if scheduler:
            report["decay"] = {"every_days": decay_every, "ticks": ticks, "transitions": engine.decay_transitions()}
        (directory / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        (directory / "summary.md").write_text(render_summary(report), encoding="utf-8")
        print("  Static report and durable synthetic audit records written.", flush=True)
        print("  Remaining gaps: dependency scheduling, authentic evidence, and operational authority.", flush=True)
        print(f"  Artifacts: {directory.as_posix()}", flush=True)
        time.sleep(pause)
        return report, directory
    finally:
        engine.close()
        if client is not None:
            client.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transport", choices=["memory", "redis"], default="memory")
    parser.add_argument("--output", type=Path, default=Path("artifacts/commitment-change"))
    parser.add_argument("--pause", type=float, default=0, help="presentation pause per scene, 0–20 seconds")
    parser.add_argument("--decay-every", type=float, metavar="DAYS",
                        help="publish a commitment-decay tick every DAYS simulated days (0 < DAYS <= 100; default off)")
    args = parser.parse_args(argv)
    if not 0 <= args.pause <= 20:
        parser.error("--pause must be between 0 and 20 seconds")
    if args.decay_every is not None and not 0 < args.decay_every <= 100:
        parser.error("--decay-every must be more than 0 and at most 100 days")
    try:
        run_demo(args.output, args.transport, os.environ.get("REDIS_URL"), args.pause, args.decay_every)
    except RedisError:
        parser.exit(2, "Demo failed: Redis connection or stream operation failed. Check REDIS_URL and service health.\n")
    except (ValueError, OSError) as exc:
        parser.exit(2, f"Demo failed: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
