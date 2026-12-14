"""把 ComfyUIAdapter 接到 Scheduler 的 StepExecutor 协议上。"""

from __future__ import annotations

import logging
from typing import Any

from adapters.comfyui.adapter import ComfyUIAdapter
from observability.errors import AppError
from tasks.idempotency import token_for
from tasks.scheduler import StepExecutorError

logger = logging.getLogger("aiuebridge.adapters.comfyui.executor")


class ComfyUIExecutor:
    """调度器可调用的 step 执行器。

    期望 step/ task 字段：
    - 工作流 ID：优先 `step.input["workflow_id"]`，退到 `task["workflow_id"]`
    - 调用参数：合并 `task["parameters"]` 与 `step.input.get("parameters")`（step 覆盖 task）
    - 可选 `step.input["timeout_seconds"]` 覆盖默认超时
    """

    STEP_TYPES = frozenset({"workflow", "comfyui", "comfyui_text2img", "comfyui_image2image"})

    # 这些错误是可重试的（网络抖动、依赖暂时不可达），其余直接失败
    RETRYABLE_CODES = frozenset(
        {
            "DEPENDENCY_UNAVAILABLE",
            "COMFYUI_UNREACHABLE",
            "COMFYUI_EXECUTION_FAILED",  # ComfyUI 侧失败可能是临时资源不足
            "UNKNOWN_EXECUTION_OUTCOME",  # 未知结果按 retry=true，第 3 次仍失败会进 NEEDS_RECONCILIATION
        }
    )

    def __init__(self, adapter: ComfyUIAdapter) -> None:
        self.adapter = adapter

    def execute(self, step: dict[str, Any], task: dict[str, Any]) -> dict[str, Any] | None:
        step_type = str(step.get("step_type") or "workflow")
        if step_type not in self.STEP_TYPES:
            # 不是我们负责的类型——让调度器按未注册执行器处理。
            # 但我们已经注册了这个 step_type（因为 build_services 注册时 key 就是 "workflow"），
            # 所以这里只是防御性检查。
            return None

        step_input = step.get("input") if isinstance(step.get("input"), dict) else {}
        workflow_id = step_input.get("workflow_id") or task.get("workflow_id")
        if not workflow_id:
            raise StepExecutorError(
                "VALIDATION_ERROR",
                "任务未指定 workflow_id，无法执行 ComfyUI 步骤",
                retryable=False,
            )

        parameters = dict(task.get("parameters") or {})
        step_params = step_input.get("parameters")
        if isinstance(step_params, dict):
            parameters.update(step_params)

        timeout = step_input.get("timeout_seconds")
        try:
            return self.adapter.run(
                workflow_id=str(workflow_id),
                parameters=parameters or None,
                task_id=str(task.get("task_id") or ""),
                timeout=float(timeout) if timeout is not None else None,
            )
        except AppError as exc:
            retryable = exc.error_code in self.RETRYABLE_CODES
            logger.warning(
                "ComfyUI step failed on task %s step %s: %s (%s, retryable=%s)",
                task.get("task_id"),
                step.get("step_id"),
                exc.error_code,
                exc.message,
                retryable,
            )
            details = exc.details if isinstance(exc.details, dict) else {}
            token = token_for("prompt_id", details.get("prompt_id"))
            raise StepExecutorError(
                exc.error_code,
                exc.message,
                retryable=retryable,
                external_token=token,
            ) from exc
