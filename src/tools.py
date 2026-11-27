"""Simulated tools, random source and concurrency measurement."""

from __future__ import annotations

import asyncio
import json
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
    """Execute the three local stand-in operations with a per-run result cache."""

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
        self._cache: dict[str, asyncio.Task[dict[str, Any]]] = {}
        self.calls: dict[str, int] = {}

    def latency_ms(self, tool: str) -> float:
        """Scaled simulated duration used for numeric timeout checks."""
        config = self._configs.get(tool, ToolConfig())
        return float(config.latency_ms) * float(self._time_scale)

    @staticmethod
    def _cache_key(tool: str, args: dict[str, Any]) -> str:
        """Stable key for one tool plus its arguments."""
        return json.dumps(
            [tool, args], sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )

    def cached(self, tool: str, args: dict[str, Any]) -> bool:
        """True when a successful result for this exact call is already cached."""
        task = self._cache.get(self._cache_key(tool, args))
        return (
            task is not None
            and task.done()
            and not task.cancelled()
            and task.exception() is None
        )

    async def execute(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        value, _ = await self.execute_cached(tool, args)
        return value

    async def execute_cached(
        self, tool: str, args: dict[str, Any]
    ) -> tuple[dict[str, Any], bool]:
        """Run at most once per distinct call; report whether it was a cache hit."""
        key = self._cache_key(tool, args)
        task = self._cache.get(key)
        if task is None:
            task = asyncio.create_task(self._invoke(tool, args))
            self._cache[key] = task
            try:
                value = await task
            except BaseException:
                if self._cache.get(key) is task:
                    self._cache.pop(key, None)
                raise
            return value, False
        return await asyncio.shield(task), True

    async def _invoke(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        config = self._configs.get(tool, ToolConfig())
        self.calls[tool] = self.calls.get(tool, 0) + 1
        await self._clock.sleep(float(config.latency_ms) * float(self._time_scale))
        if config.failure_rate > 0.0 and self._rng.random() < config.failure_rate:
            raise ToolFailure("simulated failure")
        if tool == "search":
            return {"query": args.get("q"), "hits": 3}
        if tool == "summarize":
            return {"summary": f"summary of {args.get('n', 0)} items"}
        return {"image": "placeholder"}
