"""把 UnrealBridgeClient 接到 Scheduler 的 StepExecutor 协议上。

错误映射：
- UnrealUnavailable / UnrealBusy → 可重试的 StepExecutorError（UE_EDITOR_UNAVAILABLE / RESOURCE_BUSY）
- UnrealUnknownOutcome → StepUnknownOutcome（步骤置 UNKNOWN_OUTCOME，任务转人工核对）
- UnrealToolFailed → 不可重试的 StepExecutorError（保留 UE 侧 error_code）
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from adapters.unreal.client import (
    UnrealBridgeClient,
    UnrealBusy,
    UnrealToolFailed,
    UnrealUnavailable,
    UnrealUnknownOutcome,
)
from tasks.idempotency import token_for
from tasks.scheduler import StepExecutorError, StepUnknownOutcome

logger = logging.getLogger("aiuebridge.adapters.unreal.executor")

TOOL_BY_STEP_TYPE = {
    "ue_import_texture": "import_texture",
    "ue_create_material": "create_material_from_texture",
    "ue_save_asset": "save_asset",
    "ue_capture_screenshot": "capture_editor_screenshot",
}

_PASSTHROUGH_KEYS = {"success", "message", "error_code", "operation_id", "duration_ms"}


def _dep_outputs(step: dict[str, Any], task: dict[str, Any]) -> list[dict[str, Any]]:
    """收集依赖步骤的输出（保持依赖声明顺序无关，按步骤顺序返回）。"""
    wanted = set(step.get("depends_on") or [])
    outputs: list[dict[str, Any]] = []
    for item in task.get("steps") or []:
        if item.get("step_id") in wanted and isinstance(item.get("output"), dict):
            outputs.append(item["output"])
    return outputs


def _first_value(outputs: list[dict[str, Any]], *keys: str) -> str | None:
    for output in outputs:
        for key in keys:
            value = output.get(key)
            if isinstance(value, str) and value:
                return value
        result = output.get("result")
        if isinstance(result, dict):
            for key in keys:
                value = result.get(key)
                if isinstance(value, str) and value:
                    return value
    return None


class UnrealExecutor:
    """UE 步骤执行器：从依赖输出推导参数，调用 UE 安全工具。"""

    STEP_TYPES = frozenset({*TOOL_BY_STEP_TYPE, "ue_tool"})

    def __init__(self, client: UnrealBridgeClient, assets: Any | None = None) -> None:
        self.client = client
        self.assets = assets

    # ------------------------------------------------------------------ 参数推导
    def _build_params(
        self,
        tool: str,
        step: dict[str, Any],
        task: dict[str, Any],
    ) -> dict[str, Any]:
        step_input = step.get("input") if isinstance(step.get("input"), dict) else {}
        params = dict(step_input.get("params") or {})
        deps = _dep_outputs(step, task)
        ue_target = task.get("ue_target") if isinstance(task.get("ue_target"), dict) else {}

        if tool == "import_texture":
            source_path = params.get("source_path") or _first_value(deps, "stored_path", "source_path")
            if not source_path:
                raise StepExecutorError(
                    "VALIDATION_ERROR",
                    "缺少待导入的源文件路径（依赖步骤未产出 stored_path）",
                    retryable=False,
                )
            params.setdefault("source_path", source_path)
            params.setdefault(
                "content_path",
                step_input.get("content_path")
                or ue_target.get("content_path")
                or "/Game/Generated/Textures",
            )
            asset_name = params.get("asset_name") or _first_value(deps, "logical_name")
            if not asset_name:
                asset_name = Path(str(source_path)).stem
            params.setdefault("asset_name", asset_name)
        elif tool == "import_model":
            source_path = params.get("source_path") or _first_value(deps, "stored_path", "source_path")
            if not source_path:
                raise StepExecutorError(
                    "VALIDATION_ERROR",
                    "缺少待导入的模型文件路径（依赖步骤未产出 stored_path）",
                    retryable=False,
                )
            params.setdefault("source_path", source_path)
            params.setdefault(
                "content_path",
                step_input.get("content_path")
                or ue_target.get("content_path")
                or "/Game/Generated/Models",
            )
        elif tool == "create_material_from_texture":
            texture_path = params.get("texture_path") or _first_value(
                deps, "ue_object_path", "texture_path", "object_path"
            )
            if not texture_path:
                raise StepExecutorError(
                    "VALIDATION_ERROR",
                    "缺少纹理对象路径（依赖步骤未产出 ue_object_path）",
                    retryable=False,
                )
            params.setdefault("texture_path", texture_path)
            params.setdefault(
                "content_path",
                step_input.get("content_path")
                or ue_target.get("content_path")
                or "/Game/Generated/Materials",
            )
            params.setdefault("material_name", f"M_{Path(str(texture_path)).stem}")
        elif tool == "save_asset":
            asset_path = params.get("asset_path") or _first_value(
                deps, "ue_object_path", "asset_path", "object_path", "path", "mapping_context_path"
            )
            if not asset_path:
                raise StepExecutorError(
                    "VALIDATION_ERROR",
                    "缺少待保存的资产路径（依赖步骤未产出 ue_object_path）",
                    retryable=False,
                )
            params.setdefault("asset_path", asset_path)
        elif tool == "capture_editor_screenshot":
            params.setdefault("name", str(task.get("task_id") or "aiuebridge"))
        else:
            # 通用 ue_tool：蓝图/Widget/Gameplay 类工具均以 asset_path 定位目标资产，
            # 未显式提供时自动继承上游步骤产出的资产路径（create_widget 等工具返回的是 path）。
            if "asset_path" not in params:
                inherited = _first_value(deps, "asset_path", "ue_object_path", "object_path", "path")
                if inherited:
                    params.setdefault("asset_path", inherited)
        return params

    # ------------------------------------------------------------------ 执行
    def execute(self, step: dict[str, Any], task: dict[str, Any]) -> dict[str, Any] | None:
        step_type = str(step.get("step_type") or "")
        if step_type not in self.STEP_TYPES:
            return None
        step_input = step.get("input") if isinstance(step.get("input"), dict) else {}
        if step_type == "ue_tool":
            tool = step_input.get("tool")
            if not isinstance(tool, str) or not tool:
                raise StepExecutorError(
                    "VALIDATION_ERROR", "ue_tool 步骤缺少 input.tool", retryable=False
                )
        else:
            tool = TOOL_BY_STEP_TYPE[step_type]
        params = self._build_params(tool, step, task)

        try:
            body = self.client.execute_tool(tool, params)
        except UnrealUnknownOutcome as exc:
            logger.warning(
                "UE step outcome unknown on task %s step %s: %s",
                task.get("task_id"),
                step.get("step_id"),
                exc.message,
            )
            details = exc.details if isinstance(exc.details, dict) else {}
            token = token_for("operation_id", details.get("operation_id"))
            raise StepUnknownOutcome(exc.message, external_token=token) from exc
        except (UnrealUnavailable, UnrealBusy) as exc:
            raise StepExecutorError(
                "UE_EDITOR_UNAVAILABLE" if isinstance(exc, UnrealUnavailable) else "RESOURCE_BUSY",
                exc.message,
                retryable=True,
            ) from exc
        except UnrealToolFailed as exc:
            raise StepExecutorError(exc.error_code, exc.message, retryable=False) from exc

        raw_result = body.get("data")
        result = (
            dict(raw_result)
            if isinstance(raw_result, dict)
            else {k: v for k, v in body.items() if k not in _PASSTHROUGH_KEYS}
        )
        output: dict[str, Any] = {
            "tool": tool,
            "operation_id": body.get("operation_id"),
            "result": result,
        }
        ue_object_path = result.get("object_path") or result.get("asset_path")
        if isinstance(ue_object_path, str) and ue_object_path:
            output["ue_object_path"] = ue_object_path
        # 导入成功后把 UE 对象路径回写到资产记录（仅 import_texture 对应源资产）。
        if tool == "import_texture" and ue_object_path and self.assets is not None:
            asset_id = _first_value(_dep_outputs(step, task), "asset_id")
            if asset_id:
                try:
                    self.assets.set_ue_object_path(
                        asset_id, ue_object_path, task_id=task.get("task_id")
                    )
                except Exception:
                    logger.warning(
                        "回写资产 %s 的 ue_object_path 失败（步骤不受影响）",
                        asset_id,
                        exc_info=True,
                    )
        return output


__all__ = ["UnrealExecutor"]
