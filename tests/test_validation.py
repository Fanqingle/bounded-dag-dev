"""Deterministic checks for structured validation."""

from __future__ import annotations

import pytest
from pydantic import ValidationError as PydanticValidationError

from src.models import Plan, RunRequest
from src.validation import validate, validate_request


def test_validation_error_order_and_codes() -> None:
    plan = Plan.model_validate(
        {
            "steps": [
                {"id": "a", "tool": "search", "depends_on": ["a"]},
                {"id": "a", "tool": "search"},
                {"id": "b", "tool": "nope", "depends_on": ["ghost"], "deps_policy": "quorum:2"},
                {"id": "f", "tool": "search", "deps_policy": "sometimes"},
                {"id": "d", "tool": "search", "depends_on": ["e"]},
                {"id": "e", "tool": "search", "depends_on": ["d"]},
            ]
        }
    )
    errors = [error.to_dict() for error in validate(plan)]
    assert [error["error"] for error in errors] == [
        "duplicate_step_id",
        "self_dependency",
        "missing_dependency",
        "unknown_tool",
        "invalid_quorum",
        "invalid_deps_policy",
        "cycle_detected",
    ]
    assert errors[-1]["path"] == ["d", "e", "d"]
    assert errors[-1]["step_id"] == "d"


def test_cycle_path_is_canonical() -> None:
    plan = Plan.model_validate(
        {
            "steps": [
                {"id": "z", "tool": "search", "depends_on": ["m"]},
                {"id": "m", "tool": "search", "depends_on": ["a"]},
                {"id": "a", "tool": "search", "depends_on": ["z"]},
            ]
        }
    )
    errors = validate(plan)
    assert [error.error for error in errors] == ["cycle_detected"]
    assert errors[0].details["path"] == ["a", "z", "m", "a"]


@pytest.mark.parametrize(
    ("policy", "depends_on"),
    [("quorum:0", ["a"]), ("quorum:1", [])],
)
def test_quorum_bounds_and_empty_dependencies(policy: str, depends_on: list[str]) -> None:
    plan = Plan.model_validate(
        {
            "steps": [
                {"id": "a", "tool": "search"},
                {"id": "b", "tool": "search", "depends_on": depends_on, "deps_policy": policy},
            ]
        }
    )
    errors = [error.to_dict() for error in validate(plan)]
    assert any(error["error"] == "invalid_quorum" and error["step_id"] == "b" for error in errors)


def test_model_rejects_unknown_fields() -> None:
    with pytest.raises(PydanticValidationError):
        RunRequest.model_validate({"plan": {"steps": []}, "unexpected": 1})
    with pytest.raises(PydanticValidationError):
        Plan.model_validate({"steps": [{"id": "a", "tool": "search", "surprise": True}]})
