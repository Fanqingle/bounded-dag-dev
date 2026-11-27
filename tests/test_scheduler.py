"""Deterministic checks for the bounded DAG executor."""

from __future__ import annotations

import asyncio

import pytest

from conftest import BarrierClock, DeterministicRng, FakeClock, GatedClock, StubRng, settle
from src.models import RunRequest
from src.scheduler import Scheduler


@pytest.mark.parametrize("n", [1, 2])
def test_concurrency_bound(n: int) -> None:
    async def scenario() -> None:
        clock = FakeClock()
        request = RunRequest.model_validate(
            {
                "plan": {
                    "steps": [
                        {"id": f"s{i}", "tool": "search", "args": {"q": f"s{i}"}}
                        for i in range(n * 4)
                    ]
                },
                "n": n,
                "tools": {"search": {"latency_ms": 0}},
            }
        )
        scheduler = Scheduler(clock, StubRng([0.9]))
        snapshot = await scheduler.run(request, "conc")
        assert snapshot["status"] == "SUCCEEDED"
        assert scheduler.last_probe is not None
        assert scheduler.last_probe.peak <= n

        barrier = BarrierClock(parties=n)
        brequest = RunRequest.model_validate(
            {
                "plan": {
                    "steps": [
                        {"id": f"b{i}", "tool": "search", "args": {"q": f"b{i}"}}
                        for i in range(n * 4)
                    ]
                },
                "n": n,
                "tools": {"search": {"latency_ms": 10}},
            }
        )
        bscheduler = Scheduler(barrier, StubRng([0.9]))
        bsnapshot = await bscheduler.run(brequest, "barrier")
        assert bsnapshot["status"] == "SUCCEEDED"
        assert bscheduler.last_probe is not None
        assert bscheduler.last_probe.peak == n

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
        rng = DeterministicRng([0.1, 0.5, 0.9])
        assert rng.randint(0, 100) == 50
        scheduler = Scheduler(clock, rng)
        task = asyncio.create_task(scheduler.run(request, "retry"))
        await settle()
        assert scheduler.last_log is not None
        retries = [event for event in scheduler.last_log.all() if event.type == "step_retry_scheduled"]
        assert len(retries) == 1
        delay = retries[0].payload["delay_ms"]
        assert delay == 50.0
        await clock.advance(delay)
        await settle()
        snapshot = await task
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
        snapshot = await scheduler.run(request, "partial")
        assert snapshot["status"] == "PARTIAL"
        assert snapshot["final_text"] is not None
        states = {step["id"]: step["state"] for step in snapshot["steps"]}
        assert states["optional"] == "FAILED"
        assert states["child"] == "SKIPPED"
        assert states["grandchild"] == "SKIPPED"
        assert states["required"] == "SUCCEEDED"
        assert scheduler.last_log is not None
        by_type = {}
        for event in scheduler.last_log.all():
            by_type.setdefault((event.type, event.step_id), event.seq)
        assert by_type[("step_failed", "optional")] < by_type[("step_skipped", "child")]
        assert by_type[("step_skipped", "child")] < by_type[("step_skipped", "grandchild")]

    asyncio.run(scenario())


def test_cancel_stops_new_starts() -> None:
    async def scenario() -> None:
        clock = GatedClock()
        request = RunRequest.model_validate(
            {
                "plan": {
                    "steps": [
                        {"id": f"s{i}", "tool": "search", "args": {"q": f"s{i}"}}
                        for i in range(4)
                    ]
                },
                "n": 2,
                "tools": {"search": {"latency_ms": 100}},
            }
        )
        scheduler = Scheduler(clock, StubRng([0.9]))
        task = asyncio.create_task(scheduler.run(request, "cancelled"))
        for _ in range(50):
            await settle(1)
            assert scheduler.last_log is not None
            started = [event for event in scheduler.last_log.all() if event.type == "step_started"]
            if len(started) >= 2:
                break
        assert len(started) == 2
        assert scheduler.cancel("cancelled") is True
        clock.release()
        snapshot = await task
        assert snapshot["status"] == "CANCELLED"
        assert all(step["state"] == "CANCELLED" for step in snapshot["steps"])
        cancelled = [event for event in scheduler.last_log.all() if event.type == "step_cancelled"]
        assert len(cancelled) == 4
        remaining = [
            item for item in asyncio.all_tasks() if item is not asyncio.current_task() and not item.done()
        ]
        assert remaining == []

    asyncio.run(scenario())


def test_timeout_retry() -> None:
    async def scenario() -> None:
        clock = FakeClock()
        request = RunRequest.model_validate(
            {
                "plan": {
                    "steps": [
                        {"id": "t", "tool": "search", "timeout_ms": 50, "max_attempts": 2}
                    ]
                },
                "n": 1,
                "tools": {"search": {"latency_ms": 100, "failure_rate": 0.0}},
                "time_scale": 1.0,
            }
        )
        scheduler = Scheduler(clock, StubRng([0.5, 0.5]))
        task = asyncio.create_task(scheduler.run(request, "timeout"))
        await settle()
        assert scheduler.last_log is not None
        retries = [
            event for event in scheduler.last_log.all() if event.type == "step_retry_scheduled"
        ]
        assert len(retries) == 1
        assert retries[0].payload["reason"] == "timeout"
        await clock.advance(50)
        await settle()
        snapshot = await task
        assert snapshot["status"] == "FAILED"
        assert snapshot["final_text"] == "必需步骤失败，tool=search"
        starts = [event for event in scheduler.last_log.all() if event.type == "step_started"]
        assert [event.attempt for event in starts] == [1, 2]
        assert retries[0].payload["next_attempt"] == starts[1].attempt

    asyncio.run(scenario())


def test_queue_event_present() -> None:
    async def scenario() -> None:
        clock = FakeClock()
        request = RunRequest.model_validate(
            {
                "plan": {"steps": [{"id": "a", "tool": "search"}, {"id": "b", "tool": "summarize"}]},
                "n": 1,
                "tools": {"search": {"latency_ms": 0}, "summarize": {"latency_ms": 0}},
            }
        )
        scheduler = Scheduler(clock, StubRng([0.9]))
        await scheduler.run(request, "queue")
        assert scheduler.last_log is not None
        events = scheduler.last_log.all()
        queued = [event for event in events if event.type == "step_queued"]
        assert len(queued) == 2
        assert all(event.payload == {} for event in queued)
        for step_id in ("a", "b"):
            qseq = next(event.seq for event in queued if event.step_id == step_id)
            sseq = next(
                event.seq
                for event in events
                if event.type == "step_started" and event.step_id == step_id
            )
            assert qseq < sseq
        assert [event.seq for event in events] == sorted(event.seq for event in events)

    asyncio.run(scenario())


def test_snapshot_roundtrip() -> None:
    async def scenario() -> None:
        import httpx

        from src.api import create_app

        clock = FakeClock()
        request = RunRequest.model_validate(
            {
                "plan": {"steps": [{"id": "a", "tool": "search", "args": {"q": "x"}}]},
                "n": 1,
                "tools": {"search": {"latency_ms": 0}},
            }
        )
        scheduler = Scheduler(clock, StubRng([0.9]))
        snapshot = await scheduler.run(request, "snap")
        assert set(snapshot) == {"run_id", "status", "n", "steps", "final_text", "last_seq"}
        assert snapshot["final_text"] == "已完成三家竞品对比。"
        assert set(snapshot["steps"][0]) == {"id", "state", "attempts", "next_attempt_at"}
        assert snapshot["steps"][0]["next_attempt_at"] is None

        app = create_app(scheduler)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/runs/snap")
            assert response.json() == snapshot
            replay = await client.get("/api/runs/snap/events", headers={"Last-Event-ID": "0"})
            assert replay.status_code == 200
            assert replay.headers["cache-control"] == "no-cache"
            assert replay.headers["x-accel-buffering"] == "no"
            blocks = [block for block in replay.text.strip().split("\n\n") if block]
            assert blocks
            seqs = [int(line.split(": ", 1)[1]) for line in blocks[0].splitlines() if line.startswith("id: ")]
            assert seqs and seqs[0] >= 1
            assert all(seqs[index] < seqs[index + 1] for index in range(len(seqs) - 1))
            beyond = await client.get(
                "/api/runs/snap/events", headers={"Last-Event-ID": "9999"}
            )
            assert beyond.status_code == 200
            assert beyond.text == ""

    asyncio.run(scenario())


def test_partial_text() -> None:
    async def scenario() -> None:
        clock = FakeClock()
        request = RunRequest.model_validate(
            {
                "plan": {
                    "steps": [
                        {
                            "id": "optional",
                            "tool": "search",
                            "args": {"q": "abc"},
                            "required": False,
                            "max_attempts": 1,
                        },
                        {"id": "required", "tool": "summarize", "args": {"n": 1}},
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
        snapshot = await scheduler.run(request, "partial-text")
        assert snapshot["status"] == "PARTIAL"
        assert snapshot["final_text"] == "部分完成，q=abc"
        assert "，" in snapshot["final_text"]

    asyncio.run(scenario())


def test_run_scoped_cache() -> None:
    async def scenario() -> None:
        clock = FakeClock()
        request = RunRequest.model_validate(
            {
                "plan": {
                    "steps": [
                        {"id": "a", "tool": "search", "args": {"q": "same"}},
                        {"id": "b", "tool": "search", "args": {"q": "same"}},
                    ]
                },
                "n": 2,
                "tools": {"search": {"latency_ms": 0}},
            }
        )
        scheduler = Scheduler(clock, StubRng([0.9]))
        snapshot = await scheduler.run(request, "cache")
        assert snapshot["status"] == "SUCCEEDED"
        assert scheduler.last_tools is not None
        assert scheduler.last_tools.calls["search"] == 1
        assert scheduler.last_log is not None
        succeeded = [
            event for event in scheduler.last_log.all() if event.type == "step_succeeded"
        ]
        assert len(succeeded) == 2
        assert [event.payload.get("cached", False) for event in succeeded].count(True) == 1

        first_runner = scheduler.last_tools
        await scheduler.run(request, "cache-again")
        assert scheduler.last_tools is not first_runner
        assert scheduler.last_tools.calls["search"] == 1

    asyncio.run(scenario())
