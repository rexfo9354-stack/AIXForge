"""versioned Plan schema（见 docs/architecture/06_AGENT_ORCHESTRATION.md）。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from tasks.models import StepSpec

PLAN_VERSION = 1

EstimatedRisk = Literal["low", "medium", "high"]


class PlanDocument(BaseModel):
    """一份可校验、可审计的执行计划。"""

    plan_version: int = Field(default=PLAN_VERSION)
    goal: str = Field(min_length=1, max_length=1000)
    workflow_id: str | None = Field(default=None, max_length=100)
    steps: list[StepSpec] = Field(min_length=1)
    expected_outputs: list[str] = Field(default_factory=list)
    approval_requirements: dict[str, Any] = Field(default_factory=dict)
    estimated_risk: EstimatedRisk = "medium"
