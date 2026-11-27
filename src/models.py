"""Data models for plan, tools and run requests."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

TOOL_NAMES: tuple[str, ...] = ("search", "summarize", "generate_image")


class StepSpec(BaseModel):
    """One node of the execution graph."""

    model_config = ConfigDict(extra="forbid")

    id: str
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)
    deps_policy: str = "all"
    required: bool = True
    max_attempts: int = 3
    timeout_ms: int = 2000


class Plan(BaseModel):
    """A collection of steps."""

    model_config = ConfigDict(extra="forbid")

    steps: list[StepSpec]


class ToolConfig(BaseModel):
    """Behaviour of one simulated tool."""

    model_config = ConfigDict(extra="forbid")

    latency_ms: int = 400
    failure_rate: float = 0.0


class RunRequest(BaseModel):
    """Request payload accepted by the executor."""

    model_config = ConfigDict(extra="forbid")

    plan: Plan
    n: int = 2
    tools: dict[str, ToolConfig] = Field(default_factory=dict)
    time_scale: float = 1.0
