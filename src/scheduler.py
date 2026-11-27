"""Bounded-concurrency DAG executor with retries and cancellation."""

from __future__ import annotations

import asyncio
import random
import uuid
from dataclasses import dataclass
from typing import Any

from .events import Clock, EventLog, RealClock
from .models import RunRequest, RunResult, StepResult, StepSpec
from .tools import ConcurrencyProbe, RandomSource, ToolRunner
from .validation import ValidationError, validate, validate_request

PENDING = "PENDING"
RUNNING = "RUNNING"
SUCCEEDED = "SUCCEEDED"
FAILED = "FAILED"
SKIPPED = "SKIPPED"
CANCELLED = "CANCELLED"
PARTIAL = "PARTIAL"

TERMINAL = (SUCCEEDED, FAILED, SKIPPED, CANCELLED)
_BACKOFF_BASE_MS = 100.0


class SpecError(Exception):
    """Carries structured validation errors for a rejected request."""

    def __init__(self, errors: list[ValidationError]) -> None:
        self.errors = errors
        super().__init__("; ".join(error.error for error in errors))


@dataclass
class _Run:
    run_id: str
    cancel_event: asyncio.Event
    log: EventLog
    probe: ConcurrencyProbe
    status: str = ""
    final_text: str | None = None
    result: RunResult | None = None


class Scheduler:
    """Execute a validated plan on an injected clock."""

    def __init__(
        self,
        clock: Clock | None = None,
        rng: RandomSource | None = None,
    ) -> None:
        self.clock: Clock = clock or RealClock()
        self.rng: RandomSource = rng or random.Random()
        self._runs: dict[str, _Run] = {}
        self.last_probe: ConcurrencyProbe | None = None
        self.last_log: EventLog | None = None
        self.last_tools: ToolRunner | None = None

    def cancel(self, run_id: str) -> bool:
        """Signal cancellation for an active run."""
        context = self._runs.get(run_id)
        if context is None:
            return False
        context.cancel_event.set()
        return True

    def result(self, run_id: str) -> RunResult | None:
        """Return the stored result for snapshot retrieval."""
        context = self._runs.get(run_id)
        return context.result if context else None

    async def run(
        self,
        request: RunRequest,
        run_id: str | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> dict[str, Any]:
        """Run the plan and return a snapshot of the finished execution."""
        errors = validate(request.plan) + validate_request(request)
        if errors:
            raise SpecError(errors)

        rid = run_id or uuid.uuid4().hex
        cancel = cancel_event or asyncio.Event()
        log = EventLog(self.clock, rid)
        probe = ConcurrencyProbe(request.n)
        context = _Run(rid, cancel, log, probe)
        self._runs[rid] = context
        self.last_probe = probe
        self.last_log = log

        steps = request.plan.steps
        states = {step.id: PENDING for step in steps}
        attempts = {step.id: 0 for step in steps}
        next_attempt_at: dict[str, int | None] = {step.id: None for step in steps}
        enqueued: set[str] = set()
        results: dict[str, Any] = {}
        tasks: list[asyncio.Task[None]] = []
        finished = False
        emit = log.append

        children: dict[str, list[str]] = {step.id: [] for step in steps}
        for step in steps:
            for dependency in step.depends_on:
                children[dependency].append(step.id)

        tools = ToolRunner(self.clock, request.tools, self.rng, request.time_scale)
        self.last_tools = tools

        def quorum_k(policy: str) -> int:
            return int(policy.split(":", 1)[1])

        def deps_ok(step: StepSpec) -> bool:
            observed = [states[dependency] for dependency in step.depends_on]
            if step.deps_policy == "all":
                return all(value == SUCCEEDED for value in observed)
            if step.deps_policy == "any":
                return not observed or any(value == SUCCEEDED for value in observed)
            return sum(1 for value in observed if value == SUCCEEDED) >= quorum_k(step.deps_policy)

        def deps_settled(step: StepSpec) -> bool:
            return all(states[dependency] in TERMINAL for dependency in step.depends_on) and not deps_ok(step)

        def mark_skipped(step_id: str, reason: str) -> None:
            if states[step_id] in TERMINAL:
                return
            states[step_id] = SKIPPED
            emit("step_skipped", step_id, attempts[step_id], {"reason": reason})
            for child in children[step_id]:
                if states[child] == PENDING:
                    mark_skipped(child, "dependency_skipped")

        def mark_cancelled(step_id: str) -> None:
            if states[step_id] in TERMINAL:
                return
            states[step_id] = CANCELLED
            next_attempt_at[step_id] = None
            emit("step_cancelled", step_id, attempts[step_id], {"reason": "run_cancelled"})

        def final_status() -> str:
            if any(value == CANCELLED for value in states.values()):
                return CANCELLED
            if any(
                step.required and states[step.id] in (FAILED, SKIPPED) for step in steps
            ):
                return FAILED
            if any(
                not step.required and states[step.id] in (FAILED, SKIPPED) for step in steps
            ):
                return PARTIAL
            return SUCCEEDED

        def make_final_text(status: str) -> str | None:
            if status == SUCCEEDED:
                return "已完成三家竞品对比。"
            if status == PARTIAL:
                source = next(
                    (
                        step
                        for step in steps
                        if states[step.id] in (FAILED, SKIPPED) and "q" in step.args
                    ),
                    steps[0] if steps else None,
                )
                query = source.args.get("q", "") if source else ""
                return f"部分完成，q={query}"
            if status == FAILED:
                source = next(
                    (
                        step
                        for step in steps
                        if step.required and states[step.id] in (FAILED, SKIPPED)
                    ),
                    None,
                )
                return f"必需步骤失败，tool={source.tool}" if source else "必需步骤失败"
            return None

        def finalize() -> None:
            nonlocal finished
            if finished or not all(value in TERMINAL for value in states.values()):
                return
            finished = True
            context.status = final_status()
            context.final_text = make_final_text(context.status)
            emit(
                "run_finished",
                None,
                0,
                {"status": context.status, "final_text": context.final_text},
            )
            context.result = RunResult(
                run_id=rid,
                status=context.status,
                n=request.n,
                steps=[
                    StepResult(
                        id=step.id,
                        state=states[step.id],
                        attempts=attempts[step.id],
                        next_attempt_at=next_attempt_at[step.id],
                    )
                    for step in steps
                ],
                final_text=context.final_text,
                last_seq=log.last_seq,
            )

        async def sleep_or_cancel(ms: float) -> bool:
            timer = asyncio.create_task(self.clock.sleep(ms))
            watcher = asyncio.create_task(cancel.wait())
            done, pending = await asyncio.wait({timer, watcher}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            return watcher in done

        async def run_attempt(step: StepSpec, attempt: int) -> tuple[str, Any, bool]:
            step_id = step.id
            try:
                states[step_id] = RUNNING
                emit("step_started", step_id, attempt, {"tool": step.tool})
                hit = tools.cached(step.tool, step.args)
                latency = 0.0 if hit else tools.latency_ms(step.tool)
                budget = float(step.timeout_ms) * float(request.time_scale)
                if latency > budget:
                    return "timeout", None, False
                tool_task = asyncio.create_task(tools.execute_cached(step.tool, step.args))
                watcher = asyncio.create_task(cancel.wait())
                tracked = (tool_task, watcher)
                try:
                    done, _ = await asyncio.wait(set(tracked), return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for task in tracked:
                        if not task.done():
                            task.cancel()
                    await asyncio.gather(*tracked, return_exceptions=True)
                if watcher in done:
                    return "cancelled", None, False
                if tool_task.exception() is None:
                    value, cached_hit = tool_task.result()
                    return "success", value, cached_hit
                return "failure", str(tool_task.exception()), False
            finally:
                probe.release()

        async def worker(step: StepSpec) -> None:
            step_id = step.id
            while True:
                if cancel.is_set():
                    mark_cancelled(step_id)
                    pump()
                    finalize()
                    return
                watcher = asyncio.create_task(cancel.wait())
                acquiring = asyncio.create_task(probe.acquire())
                done, pending = await asyncio.wait({watcher, acquiring}, return_when=asyncio.FIRST_COMPLETED)
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
                if watcher in done or cancel.is_set():
                    mark_cancelled(step_id)
                    pump()
                    finalize()
                    return

                attempts[step_id] += 1
                attempt = attempts[step_id]
                outcome, value, cached_hit = await run_attempt(step, attempt)
                if outcome == "cancelled":
                    mark_cancelled(step_id)
                    pump()
                    finalize()
                    return
                if outcome == "success":
                    results[step_id] = value
                    states[step_id] = SUCCEEDED
                    payload: dict[str, Any] = {"result": value}
                    if cached_hit:
                        payload["cached"] = True
                    emit("step_succeeded", step_id, attempt, payload)
                    pump()
                    finalize()
                    return
                if attempt >= step.max_attempts:
                    states[step_id] = FAILED
                    emit("step_failed", step_id, attempt, {"error": outcome})
                    pump()
                    finalize()
                    return

                next_attempt = attempt + 1
                delay = float(_BACKOFF_BASE_MS) * (2 ** (attempt - 1)) * self.rng.random() * float(request.time_scale)
                next_attempt_at[step_id] = int(self.clock.now() + delay / 1000.0)
                emit(
                    "step_retry_scheduled",
                    step_id,
                    attempt,
                    {"next_attempt": next_attempt, "delay_ms": delay, "reason": outcome},
                )
                states[step_id] = PENDING
                if await sleep_or_cancel(delay):
                    mark_cancelled(step_id)
                    pump()
                    finalize()
                    return
                next_attempt_at[step_id] = None

        def pump() -> None:
            for step in steps:
                step_id = step.id
                if states[step_id] != PENDING or step_id in enqueued:
                    continue
                if not deps_ok(step):
                    if deps_settled(step):
                        mark_skipped(step_id, "dependency_not_satisfied")
                    continue
                enqueued.add(step_id)
                emit("step_queued", step_id, 0, {})
                tasks.append(asyncio.create_task(worker(step)))

        emit("run_started", None, 0, {"n": request.n})
        pump()
        finalize()
        while not finished and tasks:
            await asyncio.gather(*list(tasks), return_exceptions=True)
        finalize()
        assert context.result is not None
        return context.result.snapshot()
