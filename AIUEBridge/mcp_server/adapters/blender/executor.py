"""把 BlenderClient 接到 Scheduler 的 StepExecutor 协议上。

错误映射（沿用 Unreal/ComfyUI 执行器的既有语义）：
- BLENDER_TIMEOUT → StepUnknownOutcome（可能已写出部分产物，禁止盲目重试）
- BLENDER_BUSY / 可重试错误 → StepExecutorError(retryable=True)
- 其余 → StepExecutorError(retryable=False)
"""

from __future__ import annotations

import logging
from typing import Any

from adapters.blender.client import BlenderClient, BlenderError
from tasks.scheduler import StepExecutorError, StepUnknownOutcome

logger = logging.getLogger("aiuebridge.adapters.blender.executor")

STEP_OP: dict[str, str] = {
    "blender_import": "import",
    "blender_uv": "uv",
    "blender_lod": "lod",
    "blender_optimize": "optimize",
    "blender_preview": "preview",
    "blender_export": "export",
}

# 允许从 step.input 直接透传到 params 的键
_PARAM_KEYS = (
    "source_path",
    "targets",
    "tri_budget",
    "options",
    "export",
    "resolution",
    "angle_limit",
    "margin",
    "merge_distance",
    "unit_scale",
    "engine",
)


def _dependency_outputs(step: dict[str, Any], task: dict[str, Any]) -> list[dict[str, Any]]:
    wanted = set(step.get("depends_on") or [])
    outputs: list[dict[str, Any]] = []
    for item in task.get("steps") or []:
        if item.get("step_id") in wanted and isinstance(item.get("output"), dict):
            outputs.append(item["output"])
    return outputs


def _first_stored_path(outputs: list[dict[str, Any]]) -> str | None:
    for output in outputs:
        stored = output.get("stored_path")
        if isinstance(stored, str) and stored:
            return stored
        for child in output.get("outputs") or []:
            if isinstance(child, dict):
                stored = child.get("stored_path")
                if isinstance(stored, str) and stored:
                    return stored
    return None


class BlenderExecutor:
    """Blender 步骤执行器：从 step.input / 依赖输出推导参数并调用客户端。"""

    STEP_TYPES = frozenset({*STEP_OP, "blender_tool"})

    def __init__(self, client: BlenderClient | None, *, config: Any | None = None) -> None:
        self.client = client
        self.config = config

    def execute(self, step: dict[str, Any], task: dict[str, Any]) -> dict[str, Any] | None:
        step_type = str(step.get("step_type") or "")
        if step_type not in self.STEP_TYPES:
            return None

        step_input = step.get("input") if isinstance(step.get("input"), dict) else {}
        op = str(step_input.get("op") or STEP_OP.get(step_type) or "").strip()
        if step_type == "blender_tool" and not op:
            raise StepExecutorError(
                "VALIDATION_ERROR", "blender_tool 步骤必须显式指定 op", retryable=False
            )
        if not op:
            raise StepExecutorError(
                "VALIDATION_ERROR", f"无法推导 Blender op: {step_type}", retryable=False
            )

        parameters = dict(task.get("parameters") or {})
        step_params = step_input.get("parameters")
        if isinstance(step_params, dict):
            parameters.update(step_params)
        for key in _PARAM_KEYS:
            if key in step_input:
                parameters[key] = step_input[key]
        if "source_path" not in parameters:
            source = _first_stored_path(_dependency_outputs(step, task))
            if source:
                parameters["source_path"] = source

        timeout = step_input.get("timeout_seconds")
        if timeout is None:
            timeout = step.get("timeout_seconds")

        if self.client is None:
            raise StepExecutorError(
                "BLENDER_NOT_FOUND",
                "Blender 客户端未初始化（检查 BLENDER_PATH 配置）",
                retryable=False,
            )

        try:
            return self.client.run(
                op=op,
                task_id=str(task.get("task_id") or "") or None,
                timeout=float(timeout) if timeout is not None else None,
                params=parameters,
            )
        except BlenderError as exc:
            logger.warning(
                "Blender 步骤失败 task=%s step=%s code=%s retryable=%s message=%s",
                task.get("task_id"),
                step.get("step_id"),
                exc.code,
                exc.retryable,
                exc.message,
            )
            if exc.code == "BLENDER_TIMEOUT":
                raise StepUnknownOutcome(exc.message) from exc
            raise StepExecutorError(
                exc.code, exc.message, retryable=bool(exc.retryable)
            ) from exc


__all__ = ["BlenderExecutor", "STEP_OP"]
