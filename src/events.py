"""Append-only event log and clock abstraction."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

EVENT_TYPES: tuple[str, ...] = (
    "run_started",
    "step_queued",
    "step_started",
    "step_retry_scheduled",
    "step_succeeded",
    "step_failed",
    "step_skipped",
    "step_cancelled",
    "run_finished",
)


@runtime_checkable
class Clock(Protocol):
    """Time source supplied to the executor."""

    def now(self) -> float: ...

    def now_ms(self) -> float: ...

    async def sleep(self, ms: float) -> None: ...


class RealClock:
    """Wall-clock implementation used outside tests."""

    def now(self) -> float:
        return time.monotonic()

    def now_ms(self) -> float:
        return self.now() * 1000.0

    async def sleep(self, ms: float) -> None:
        if ms > 0:
            await asyncio.sleep(ms / 1000.0)


@dataclass(frozen=True)
class Event:
    """Immutable event record."""

    seq: int
    ts: float
    type: str
    run_id: str
    step_id: str | None
    attempt: int
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "ts": self.ts,
            "type": self.type,
            "run_id": self.run_id,
            "step_id": self.step_id,
            "attempt": self.attempt,
            "payload": dict(self.payload),
        }


class EventLog:
    """In-memory append-only log; records are never removed."""

    def __init__(self, clock: Clock, run_id: str) -> None:
        self._clock = clock
        self._run_id = run_id
        self._events: list[Event] = []

    def append(
        self,
        event_type: str,
        step_id: str | None = None,
        attempt: int = 0,
        payload: dict[str, Any] | None = None,
    ) -> Event:
        if event_type not in EVENT_TYPES:
            raise ValueError("unknown event type")
        event = Event(
            seq=len(self._events) + 1,
            ts=int(self._clock.now()),
            type=event_type,
            run_id=self._run_id,
            step_id=step_id,
            attempt=attempt,
            payload=dict(payload or {}),
        )
        self._events.append(event)
        return event

    @property
    def last_seq(self) -> int:
        return len(self._events)

    def all(self) -> list[Event]:
        return list(self._events)

    def subscribe_from(self, last_event_id: int) -> list[Event]:
        """Clamp an out-of-range cursor to the current tail and replay."""
        cursor = max(0, min(last_event_id, self.last_seq))
        return self._events[cursor:]
