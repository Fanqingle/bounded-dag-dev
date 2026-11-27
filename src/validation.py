"""Structured validation for plans and run requests."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .models import Plan, RunRequest, TOOL_NAMES

_QUORUM = re.compile(r"^quorum:(\d+)$")


@dataclass(frozen=True)
class ValidationError:
    """One structured validation failure."""

    error: str
    step_id: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"error": self.error, "step_id": self.step_id}
        result.update(self.details)
        return result


def _cycle_path(steps: list[Any]) -> list[str] | None:
    """Return a deterministic cycle path along depends_on edges."""
    by_id = {step.id: step for step in steps}
    state: dict[str, int] = {}
    stack: list[str] = []
    found: list[str] | None = None

    def visit(node: str) -> bool:
        nonlocal found
        state[node] = 1
        stack.append(node)
        for dep in sorted(by_id[node].depends_on):
            if dep == node or dep not in by_id:
                continue
            if state.get(dep, 0) == 1:
                found = stack[stack.index(dep) :]
                return True
            if state.get(dep, 0) == 0 and visit(dep):
                return True
        stack.pop()
        state[node] = 2
        return False

    for step_id in sorted(by_id):
        if state.get(step_id, 0) == 0 and visit(step_id):
            break
    if not found:
        return None
    offset = found.index(min(found))
    rotated = found[offset:] + found[:offset]
    return rotated + [rotated[0]]


def validate(plan: Plan) -> list[ValidationError]:
    """Check a plan and return errors in the mandated order."""
    errors: list[ValidationError] = []
    steps = plan.steps
    ids = [step.id for step in steps]
    known = set(ids)

    seen: set[str] = set()
    for step_id in ids:
        if step_id in seen and not any(e.error == "duplicate_step_id" and e.step_id == step_id for e in errors):
            errors.append(ValidationError("duplicate_step_id", step_id))
        seen.add(step_id)

    for step in steps:
        if step.id in step.depends_on:
            errors.append(ValidationError("self_dependency", step.id))

    for step in steps:
        missing = [dep for dep in step.depends_on if dep not in known]
        if missing:
            errors.append(ValidationError("missing_dependency", step.id, {"missing": missing}))

    for step in steps:
        if step.tool not in TOOL_NAMES:
            errors.append(ValidationError("unknown_tool", step.id, {"tool": step.tool}))

    for step in steps:
        match = _QUORUM.match(step.deps_policy)
        if step.deps_policy in ("all", "any"):
            continue
        if match is None:
            errors.append(
                ValidationError("invalid_deps_policy", step.id, {"deps_policy": step.deps_policy})
            )
            continue
        k = int(match.group(1))
        if k < 1 or k > len(step.depends_on):
            errors.append(
                ValidationError(
                    "invalid_quorum",
                    step.id,
                    {"k": k, "dependency_count": len(step.depends_on)},
                )
            )

    path = _cycle_path(steps)
    if path is not None:
        errors.append(ValidationError("cycle_detected", path[0], {"path": path}))
    return errors


def validate_request(request: RunRequest) -> list[ValidationError]:
    """Check request-level bounds not covered by plan validation."""
    errors: list[ValidationError] = []
    if request.n < 1:
        errors.append(ValidationError("invalid_concurrency", None, {"n": request.n}))
    if not (0.0 < request.time_scale <= 10.0):
        errors.append(
            ValidationError("invalid_time_scale", None, {"time_scale": request.time_scale})
        )
    return errors
