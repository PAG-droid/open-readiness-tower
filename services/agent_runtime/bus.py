"""Redis Streams delivery with durable engine commit before acknowledgement.

The demonstrator runs one ordered consumer per scenario. Restarting the same
consumer replays its pending messages; database idempotency handles commit/ack gaps.
Multi-consumer failover and production retention/security are outside this slice.
"""

from hashlib import sha256
from collections import deque

from pydantic_core import from_json
from redis.exceptions import ResponseError

from .contracts import CommitmentUpdate, DecayTick
from .engine import OutOfOrderEvent, ScenarioEngine, canonical


MAX_EVENT_BYTES = 16384


def parse_event(payload: str) -> CommitmentUpdate | DecayTick:
    """Validate a stream payload as a commitment update or, if it says so, a decay tick."""
    if len(payload.encode()) > MAX_EVENT_BYTES:
        raise ValueError("event exceeds size limit")
    document = from_json(payload)
    if isinstance(document, dict) and document.get("event_type") == "decay_tick":
        return DecayTick.model_validate_json(payload)
    return CommitmentUpdate.model_validate_json(payload)


def process_payload(engine: ScenarioEngine, payload: str):
    return engine.apply(parse_event(payload))


def _rejection_reason(error: ValueError) -> str:
    if isinstance(error, OutOfOrderEvent):
        return "late_decay_tick" if error.is_tick else "out_of_order_event"
    return "invalid_event"


class MemoryBus:
    """Offline walkthrough adapter; does not demonstrate Redis transport."""
    def __init__(self, engine: ScenarioEngine):
        self.engine = engine
        self.queue = deque()
        self.rejections = []

    def publish(self, payload: str):
        self.queue.append(payload)

    def run_once(self):
        if not self.queue:
            return None
        payload = self.queue[0]
        try:
            result, duplicate = process_payload(self.engine, payload)
            outcome = {"status": "duplicate" if duplicate else "processed", "result": result}
        except ValueError as error:
            self.rejections.append({"payload_sha256": sha256(payload.encode()).hexdigest(), "reason": _rejection_reason(error)})
            outcome = {"status": "rejected"}
        self.queue.popleft()
        return outcome


class RedisBus:
    GROUP = "readiness-workers"
    CONSUMER = "scenario-worker"

    def __init__(self, client, engine: ScenarioEngine, namespace: str):
        self.client, self.engine = client, engine
        self.stream, self.rejected = f"{namespace}:events", f"{namespace}:rejected"
        try:
            client.xgroup_create(self.stream, self.GROUP, id="0", mkstream=True)
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    def publish(self, payload: str):
        return self.client.xadd(self.stream, {"payload": payload})

    def run_once(self):
        entries = self.client.xreadgroup(self.GROUP, self.CONSUMER, {self.stream: "0"}, count=1)
        if not entries or not entries[0][1]:
            entries = self.client.xreadgroup(self.GROUP, self.CONSUMER, {self.stream: ">"}, count=1)
        if not entries or not entries[0][1]:
            return None
        message_id, fields = entries[0][1][0]
        payload = fields.get("payload", "")
        try:
            if set(fields) != {"payload"}:
                raise ValueError("unexpected stream envelope")
            result, duplicate = process_payload(self.engine, payload)
        except ValueError as error:
            # Store a digest and fixed reason, never the malformed/raw document.
            with self.client.pipeline(transaction=True) as pipe:
                pipe.xadd(self.rejected, {"message_id": message_id, "payload_sha256": sha256(canonical(fields).encode()).hexdigest(), "reason": _rejection_reason(error)})
                pipe.xack(self.stream, self.GROUP, message_id)
                pipe.execute()
            return {"status": "rejected"}
        # If this acknowledgement fails, replay returns the stored result without
        # creating a second proposal. Unexpected engine failures leave it pending.
        self.client.xack(self.stream, self.GROUP, message_id)
        return {"status": "duplicate" if duplicate else "processed", "result": result}
