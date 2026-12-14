"""任务创建/修改的请求模型（Pydantic v2）。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

ResourceClass = Literal["GPU_HEAVY", "CPU_IO", "NETWORK", "UE_MAIN_THREAD", "BLENDER", "NONE"]


class StepSpec(BaseModel):
    """单个可执行步骤定义。"""

    step_type: str = Field(default="workflow", min_length=1, max_length=100)
    depends_on: list[int | str] = Field(default_factory=list)
    input: dict[str, Any] = Field(default_factory=dict)
    resource_class: ResourceClass = "GPU_HEAVY"
    timeout_seconds: float = Field(default=600, gt=0, le=86400)
    max_attempts: int = Field(default=3, ge=1, le=10)
    idempotency_key: str | None = Field(default=None, max_length=200)


class TaskCreateRequest(BaseModel):
    """`POST /api/v1/tasks` 请求。

    兼容 GUI 的 `message/project_id/workflow_hint` 与文档的
    `request_text/workflow_id/parameters/ue_target/approval`。
    """

    request_text: str | None = Field(default=None, max_length=4000)
    message: str | None = Field(default=None, max_length=4000)
    session_id: str | None = Field(default=None, max_length=200)
    project_id: str | None = Field(default=None, max_length=200)
    workflow_id: str | None = Field(default=None, max_length=100)
    workflow_hint: str | None = Field(default=None, max_length=100)
    parameters: dict[str, Any] = Field(default_factory=dict)
    ue_target: dict[str, Any] = Field(default_factory=dict)
    approval: dict[str, Any] = Field(default_factory=dict)
    # 任务级 QA 配置：与 workflow parameters 严格隔离，不参与 ComfyUI token 映射。
    qa_profile: dict[str, Any] = Field(default_factory=dict)
    steps: list[StepSpec] = Field(default_factory=list)
    plan: list[StepSpec] | None = None
    plan_template: str | None = Field(default=None, max_length=100)
    idempotency_key: str | None = Field(default=None, max_length=200)
    auto_approve: bool | None = None

    @model_validator(mode="after")
    def _normalize(self) -> "TaskCreateRequest":
        text = (self.request_text or self.message or "").strip()
        if not text:
            raise ValueError("request_text 或 message 不能为空")
        self.request_text = text
        if not self.workflow_id and self.workflow_hint:
            self.workflow_id = self.workflow_hint.strip() or None
        if self.auto_approve is None:
            raw = self.approval.get("auto_approve")
            self.auto_approve = bool(raw) if isinstance(raw, bool) else False
        return self

    def resolved_steps(self) -> list[StepSpec]:
        steps = self.steps or self.plan or []
        if steps:
            return steps
        step_type = "workflow" if self.workflow_id else "manual"
        return [StepSpec(step_type=step_type, resource_class="GPU_HEAVY")]


class TaskReviseRequest(BaseModel):
    """`POST /api/v1/tasks/{id}/revise-plan` 请求。"""

    steps: list[StepSpec] = Field(default_factory=list)
    plan: list[StepSpec] | None = None

    def resolved_steps(self) -> list[StepSpec]:
        return self.steps or self.plan or []


class CancelRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)
