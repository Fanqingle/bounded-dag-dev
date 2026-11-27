"""HTTP endpoints and server-sent event replay."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import ValidationError as PydanticValidationError

from .events import EventLog
from .models import RunRequest
from .scheduler import Scheduler, SpecError
from .validation import validate, validate_request


def create_app(scheduler: Scheduler | None = None) -> FastAPI:
    """Build the application with an optional injected scheduler."""
    engine = scheduler or Scheduler()
    tasks: dict[str, asyncio.Task[Any]] = {}
    app = FastAPI()

    def find_log(run_id: str) -> EventLog | None:
        context = engine._runs.get(run_id)
        return context.log if context else None

    @app.post("/api/runs", status_code=202)
    async def create_run(body: dict[str, Any]) -> JSONResponse:
        try:
            request = RunRequest.model_validate(body)
        except PydanticValidationError as exc:
            errors = [{"error": "invalid_request", "detail": item["msg"]} for item in exc.errors()]
            return JSONResponse(status_code=422, content={"errors": errors})
        except SpecError as exc:
            errors = [error.to_dict() for error in exc.errors]
            return JSONResponse(status_code=422, content={"errors": errors})
        found = validate(request.plan) + validate_request(request)
        if found:
            return JSONResponse(
                status_code=422, content={"errors": [error.to_dict() for error in found]}
            )
        from uuid import uuid4

        run_id = uuid4().hex
        tasks[run_id] = asyncio.create_task(engine.run(request, run_id))
        return JSONResponse(status_code=202, content={"run_id": run_id})

    @app.get("/api/runs/{run_id}/events")
    async def events(run_id: str, request: Request) -> StreamingResponse:
        log = find_log(run_id)
        if log is None:
            return JSONResponse(status_code=404, content={"detail": "run not found"})
        header = request.headers.get("last-event-id", "0")
        initial = int(header) if header.isdigit() else 0

        async def stream() -> Any:
            cursor = initial
            while True:
                batch = log.subscribe_from(cursor)
                if not batch:
                    result = engine.result(run_id)
                    if result is not None and await request.is_disconnected():
                        return
                    if result is not None:
                        return
                    await asyncio.sleep(0.01)
                    continue
                for event in batch:
                    cursor = event.seq
                    yield f"id: {event.seq}\nevent: {event.type}\ndata: {json.dumps(event.to_dict())}\n\n"
                    if event.type == "run_finished":
                        return

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/runs/{run_id}")
    async def snapshot(run_id: str) -> JSONResponse:
        result = engine.result(run_id)
        if result is None:
            return JSONResponse(status_code=404, content={"detail": "run not found"})
        return JSONResponse(content=result.snapshot())

    @app.post("/api/runs/{run_id}/cancel")
    async def cancel(run_id: str) -> JSONResponse:
        return JSONResponse(content={"cancelled": engine.cancel(run_id)})

    @app.get("/api/example")
    async def example() -> JSONResponse:
        return JSONResponse(
            content={
                "plan": {
                    "steps": [
                        {"id": "s1", "tool": "search", "args": {"q": "A"}},
                        {"id": "s2", "tool": "search", "args": {"q": "B"}},
                        {"id": "s3", "tool": "search", "args": {"q": "C"}, "required": False},
                        {
                            "id": "sum",
                            "tool": "summarize",
                            "depends_on": ["s1", "s2", "s3"],
                            "deps_policy": "any",
                        },
                        {"id": "img", "tool": "generate_image", "depends_on": ["sum"]},
                    ]
                },
                "n": 2,
                "tools": {
                    "search": {"latency_ms": 400, "failure_rate": 0.0},
                    "summarize": {"latency_ms": 300, "failure_rate": 0.0},
                    "generate_image": {"latency_ms": 900, "failure_rate": 0.0},
                },
                "time_scale": 1.0,
            }
        )

    return app


app = create_app()
