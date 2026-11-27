"""Simulated tools, random source and concurrency measurement."""

from __future__ import annotations

import asyncio
from collections import deque
from typing import Any, Protocol

from .events import Clock
from .models import ToolConfig


class ToolFailure(Exception):
    """Raised when a simulated tool call fails."""


class RandomSource(Protocol):
    """Minimal random interface used by the tools."""

    def random(self) -> float: ...


class ConcurrencyProbe:
    """Gate and measure the number of simultaneously running attempts."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._current = 0
        self._peak = 0
        self._waiters: deque[asyncio.Future[None]] = deque()

    async def acquire(self) -> None:
        loop = asyncio.get_running_loop()
        while self._current >= self._limit:
            waiter: asyncio.Future[None] = loop.create_future()
            self._waiters.append(waiter)
            try:
                await waiter
            except asyncio.CancelledError:
                if waiter in self._waiters:
                    self._waiters.remove(waiter)
                raise
        self._current += 1
        if self._current > self._peak:
            self._peak = self._current

    def release(self) -> None:
        self._current -= 1
        if self._waiters and self._current < self._limit:
            waiter = self._waiters.popleft()
            if not waiter.done():
                waiter.set_result(None)

    @property
    def current(self) -> int:
        return self._current

    @property
    def peak(self) -> int:
        return self._peak


class ToolRunner:
    """Execute the three local stand-in operations."""

    def __init__(
        self,
        clock: Clock,
        configs: dict[str, ToolConfig],
        rng: RandomSource,
        time_scale: float,
    ) -> None:
        self._clock = clock
        self._configs = configs
        self._rng = rng
        self._time_scale = time_scale

    def latency_ms(self, tool: str) -> float:
        """Scaled simulated duration used for numeric timeout checks."""
        config = self._configs.get(tool, ToolConfig())
        return float(config.latency_ms) * float(self._time_scale)

    async def execute(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        config = self._configs.get(tool, ToolConfig())
        await self._clock.sleep(float(config.latency_ms) * float(self._time_scale))
        if config.failure_rate > 0.0 and self._rng.random() < config.failure_rate:
            raise ToolFailure("simulated failure")
        if tool == "search":
            return {"query": args.get("q"), "hits": 3}
        if tool == "summarize":
            return {"summary": f"summary of {args.get('n', 0)} items"}
        return {"image": "placeholder"}
