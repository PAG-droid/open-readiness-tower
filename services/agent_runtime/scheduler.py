"""Deterministic decay-tick scheduler for the synthetic runtime (no authorization).

Ticks fall on a fixed grid, ``anchor + k * interval`` for k = 1, 2, ..., up to
``until``. ``run_pending`` publishes every grid instant at or before ``clock()``
that it has not published yet, so the ticks published depend only on the grid
and the clock reading, not on how often or when it is polled. A tick missed
while the scheduler was down is published on the next poll. A restarted
scheduler republishes from the start of the grid; the ticks are
content-addressed, so the engine returns its stored result for each one
instead of running decay again.

The clock is injected. The demo and the tests pass a scenario clock; nothing
here reads wall time unless the caller passes such a clock.
"""

from datetime import datetime, timedelta
from typing import Callable, Protocol

from open_readiness_schemas.timestamps import as_utc
from services.commitment_decay.decay import DEFAULT_WARN_WITHIN

from .contracts import DecayTick


MAX_TICKS_PER_RUN = 1000


class Publisher(Protocol):
    def publish(self, payload: str): ...


class DecayScheduler:
    def __init__(self, bus: Publisher, scenario_id: str, *, anchor: datetime, interval: timedelta,
                 clock: Callable[[], datetime], until: datetime | None = None,
                 warn_within: timedelta = DEFAULT_WARN_WITHIN):
        if interval <= timedelta(0):
            raise ValueError("decay interval must be positive")
        if warn_within < timedelta(0):
            raise ValueError("warn_within must not be negative")
        self.bus, self.scenario_id = bus, scenario_id
        self.anchor, self.interval = as_utc(anchor), interval
        self.until = as_utc(until) if until is not None else None
        self.clock = clock
        self.warn_within_days = warn_within.total_seconds() / 86400
        self._next = 1

    def next_due(self) -> datetime | None:
        """Instant of the next unpublished tick, or None once the grid passes ``until``."""
        at = self.anchor + self._next * self.interval
        return None if self.until is not None and at > self.until else at

    def run_pending(self) -> list[DecayTick]:
        """Publish every unpublished tick due at ``clock()``; return them in order."""
        now = as_utc(self.clock())
        horizon = min(now, self.until) if self.until is not None else now
        if horizon >= self.anchor and (horizon - self.anchor) // self.interval - self._next + 1 > MAX_TICKS_PER_RUN:
            raise ValueError("too many decay ticks due at once; check the clock and interval")
        published = []
        while (at := self.next_due()) is not None and at <= now:
            tick = DecayTick.create(self.scenario_id, at, self.warn_within_days)
            self.bus.publish(tick.model_dump_json())
            published.append(tick)
            self._next += 1
        return published
