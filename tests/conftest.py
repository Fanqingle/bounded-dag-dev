"""Deterministic test fixtures: virtual clock and scripted randomness."""

from __future__ import annotations

import asyncio
import heapq
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class FakeClock:
    """Virtual clock that advances only when a test asks it to."""

    def __init__(self) -> None:
        self._now = 0.0
        self._queue: list[tuple[float, int, asyncio.Event]] = []
        self._counter = 0

    def now(self) -> float:
        return self._now / 1000.0

    def now_ms(self) -> float:
        return self._now

    async def sleep(self, ms: float) -> None:
        if ms <= 0:
            return
        entry = (self._now + ms, self._counter, asyncio.Event())
        self._counter += 1
        heapq.heappush(self._queue, entry)
        try:
            await entry[2].wait()
        except asyncio.CancelledError:
            if entry in self._queue:
                self._queue.remove(entry)
            raise

    async def advance(self, ms: float) -> None:
        target = self._now + ms
        while self._queue and self._queue[0][0] <= target:
            moment, _, event = heapq.heappop(self._queue)
            self._now = moment
            event.set()
            await asyncio.sleep(0)
        self._now = target
        await asyncio.sleep(0)


class StubRng:
    """Returns scripted values in order and repeats the last one."""

    def __init__(self, values: list[float]) -> None:
        self._values = values
        self._index = 0

    def random(self) -> float:
        value = self._values[min(self._index, len(self._values) - 1)]
        self._index += 1
        return value


class DeterministicRng:
    """Scripted random source; randint(0, base) returns base // 2."""

    def __init__(self, values: list[float] | None = None) -> None:
        self._values = values or [0.5]
        self._index = 0

    def random(self) -> float:
        value = self._values[min(self._index, len(self._values) - 1)]
        self._index += 1
        return value

    def randint(self, low: int, high: int) -> int:
        return (low + high) // 2


class GatedClock:
    """Clock whose sleeps stay blocked until the test opens the gate."""

    def __init__(self) -> None:
        self._now = 0.0
        self._gate = asyncio.Event()

    def now(self) -> float:
        return self._now / 1000.0

    def now_ms(self) -> float:
        return self._now

    async def sleep(self, ms: float) -> None:
        if ms <= 0:
            return
        await self._gate.wait()

    def release(self) -> None:
        self._gate.set()


class BarrierClock:
    """Releases sleeping attempts only after the configured party count."""

    def __init__(self, parties: int) -> None:
        self._parties = parties
        self._arrived = 0
        self._gate = asyncio.Event()
        self._now = 0.0

    def now(self) -> float:
        return self._now / 1000.0

    def now_ms(self) -> float:
        return self._now

    async def sleep(self, ms: float) -> None:
        if ms <= 0:
            return
        self._arrived += 1
        if self._arrived >= self._parties:
            self._gate.set()
        await self._gate.wait()


async def settle(rounds: int = 20) -> None:
    """Let the event loop drain without consuming wall-clock time."""
    for _ in range(rounds):
        await asyncio.sleep(0)


def payload_of(event: Any) -> dict[str, Any]:
    return dict(event.payload)
