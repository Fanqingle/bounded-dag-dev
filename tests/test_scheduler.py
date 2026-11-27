"""Deterministic checks for the bounded DAG executor."""

from __future__ import annotations

import asyncio

import pytest

from conftest import FakeClock, StubRng, settle
from src.models import RunRequest
from src.scheduler import Scheduler


@pytest.mark.parametrize("n", [1, 2])
def test_concurrency_bound(n: int) -> None:
    async def scenario() -> None:
        clock = FakeClock()
        request = RunRequest.model_validate(
            {
                "plan": {"steps": [{"id": f"s{i}", "tool": "search"} for i in range(4)]},
                "n": n,
                "tools": {"search": {"latency_ms": 0}},
            }
        )
        scheduler = Scheduler(clock, StubRng([0.9]))
        snapshot = await scheduler.run(request, "conc")
        assert snapshot["status"] == "SUCCEEDED"
        assert scheduler.last_probe is not None
        assert scheduler.last_probe.peak == n

    asyncio.run(scenario())


def test_retry_backoff_releases_slot() -> None:
    async def scenario() -> None:
        clock = FakeClock()
        request = RunRequest.model_validate(
            {
                "plan": {
                    "steps": [
                        {"id": "a", "tool": "search", "timeout_ms": 1000, "max_attempts": 3}
                    ]
                },
                "n": 1,
                "tools": {"search": {"failure_rate": 0.5, "latency_ms": 0}},
                "time_scale": 1.0,
            }
        )
        scheduler = Scheduler(clock, StubRng([0.1, 0.5, 0.9]))
        task = asyncio.create_task(scheduler.run(request, "retry"))
        await settle()
        assert scheduler.last_log is not None
        retries = [event for event in scheduler.last_log.all() if event.type == "step_retry_scheduled"]
        assert len(retries) == 1
        delay = retries[0].payload["delay_ms"]
        assert delay == 50.0
        await clock.advance(delay)
        await settle()
        snapshot = await asyncio.wait_for(task, 1)
        assert snapshot["status"] == "SUCCEEDED"
        starts = [event for event in scheduler.last_log.all() if event.type == "step_started"]
        assert [event.attempt for event in starts] == [1, 2]
        assert retries[0].payload["next_attempt"] == starts[1].attempt
        assert scheduler.last_probe is not None
        assert scheduler.last_probe.peak == 1

    asyncio.run(scenario())


def test_skip_propagation_and_partial() -> None:
    async def scenario() -> None:
        clock = FakeClock()
        request = RunRequest.model_validate(
            {
                "plan": {
                    "steps": [
                        {"id": "optional", "tool": "search", "required": False, "max_attempts": 2},
                        {"id": "child", "tool": "search", "required": False, "depends_on": ["optional"]},
                        {"id": "grandchild", "tool": "search", "required": False, "depends_on": ["child"]},
                        {"id": "required", "tool": "summarize", "args": {"n": 2}},
                    ]
                },
                "n": 2,
                "tools": {
                    "search": {"failure_rate": 1.0, "latency_ms": 0},
                    "summarize": {"latency_ms": 0},
                },
            }
        )
        scheduler = Scheduler(clock, StubRng([0.0]))
        snapshot = await asyncio.wait_for(scheduler.run(request, "partial"), 1)
        assert snapshot["status"] == "PARTIAL"
        assert snapshot["final_text"] is not None
        states = {step["id"]: step["state"] for step in snapshot["steps"]}
        assert states["optional"] == "FAILED"
        assert states["child"] == "SKIPPED"
        assert states["grandchild"] == "SKIPPED"
        assert states["required"] == "SUCCEEDED"

    asyncio.run(scenario())


def test_cancel_stops_new_starts() -> None:
    async def scenario() -> None:
        clock = FakeClock()
        request = RunRequest.model_validate(
            {
                "plan": {"steps": [{"id": f"s{i}", "tool": "search"} for i in range(4)]},
                "n": 1,
                "tools": {"search": {"latency_ms": 100}},
            }
        )
        scheduler = Scheduler(clock, StubRng([0.9]))
        task = asyncio.create_task(scheduler.run(request, "cancelled"))
        await settle()
        assert scheduler.cancel("cancelled") is True
        snapshot = await asyncio.wait_for(task, 1)
        assert snapshot["status"] == "CANCELLED"
        assert all(step["state"] == "CANCELLED" for step in snapshot["steps"])
        remaining = [
            item for item in asyncio.all_tasks() if item is not asyncio.current_task() and not item.done()
        ]
        assert remaining == []

    asyncio.run(scenario())
