"""自动对账：对 UNKNOWN_OUTCOME 步骤回查外部系统，确认成功/失败或继续等待。

- UE：``GET /api/operation/{operation_id}``
- ComfyUI：``GET /history/{prompt_id}``，可确认时把输出重新落到 staging

对账只收敛状态，不做破坏性操作；无法确认时保留 NEEDS_RECONCILIATION 供人工处理。
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from security.paths import ensure_within, safe_filename, write_bytes_atomic
from tasks.idempotency import split_token

logger = logging.getLogger("aiuebridge.tasks.reconciliation")


@dataclass(frozen=True)
class ReconciliationResult:
    state: Literal["succeeded", "failed", "unknown"]
    message: str
    output: dict[str, Any] | None = None


class Reconciler(Protocol):
    def reconcile(self, step: dict[str, Any], task: dict[str, Any]) -> ReconciliationResult:
        ...


class ReconciliationRegistry:
    def __init__(self) -> None:
        self._by_type: dict[str, list[Reconciler]] = {}

    def register(self, step_type: str, reconciler: Reconciler) -> None:
        self._by_type.setdefault(step_type, []).append(reconciler)

    def reconcilers_for(self, step_type: str) -> list[Reconciler]:
        return list(self._by_type.get(step_type, []))

    def reconcile_task(self, task_id: str, service: Any) -> dict[str, int]:
        """扫描任务中 UNKNOWN_OUTCOME 步骤并尝试对账。"""
        stats = {
            "attempted": 0,
            "succeeded": 0,
            "failed": 0,
            "unknown": 0,
        }
        task = service.get_raw(task_id)
        if task is None:
            return stats
        for step in task.get("steps") or []:
            if step.get("status") != "UNKNOWN_OUTCOME":
                continue
            reconcilers = self.reconcilers_for(str(step.get("step_type") or ""))
            if not reconcilers:
                stats["unknown"] += 1
                continue
            stats["attempted"] += 1
            result: ReconciliationResult | None = None
            for reconciler in reconcilers:
                try:
                    result = reconciler.reconcile(step, task)
                except Exception as exc:  # noqa: BLE001 - 对账边界必须兜底
                    logger.warning("reconciler crashed on %s: %s", step.get("step_id"), exc)
                    result = ReconciliationResult("unknown", f"对账器异常: {exc}")
                if result.state != "unknown":
                    break
            if result is None:
                result = ReconciliationResult("unknown", "没有可用对账器")
            step_id = str(step.get("step_id") or "")
            if result.state == "succeeded":
                service.reconcile_step_success(
                    task_id, step_id, result.output or {"reconciled": True}, result.message
                )
                stats["succeeded"] += 1
            elif result.state == "failed":
                service.reconcile_step_failed(task_id, step_id, result.message)
                stats["failed"] += 1
            else:
                service._append_event_safe(
                    task_id,
                    "RECONCILIATION_INCONCLUSIVE",
                    result.message,
                    level="WARNING",
                    details={"step_id": step_id, "external_token": step.get("external_token")},
                )
                stats["unknown"] += 1
        return stats


def _token_value(step: dict[str, Any], expected_kind: str) -> str | None:
    """优先用持久化 token，其次从错误文本里兜底提取 operation/prompt ID。"""
    parsed = split_token(step.get("external_token"))
    if parsed is not None and parsed[0] == expected_kind:
        return parsed[1]
    text = str(step.get("error_message") or "")
    match = re.search(rf"{re.escape(expected_kind)}[:=]\s*([A-Za-z0-9_.-]+)", text)
    return match.group(1) if match else None


class UnrealOperationReconciler:
    """通过 UE operation 记录判定工具调用是否真正成功。"""

    def __init__(self, client: Any) -> None:
        self.client = client

    def reconcile(self, step: dict[str, Any], task: dict[str, Any]) -> ReconciliationResult:
        operation_id = _token_value(step, "operation_id")
        if not operation_id:
            return ReconciliationResult("unknown", "步骤没有 operation_id，无法对账 UE 结果")
        try:
            operation = self.client.get_operation(operation_id)
        except Exception as exc:  # noqa: BLE001 - 外部依赖异常保留人工状态
            return ReconciliationResult("unknown", f"查询 UE operation 失败: {exc}")
        if not isinstance(operation, dict):
            return ReconciliationResult("unknown", "UE operation 响应格式异常")
        status = str(operation.get("status") or "").upper()
        succeeded = operation.get("success")
        if status == "SUCCEEDED" and succeeded is not False:
            result = operation.get("result")
            output: dict[str, Any] = {
                "tool": step.get("input", {}).get("tool") if isinstance(step.get("input"), dict) else None,
                "operation_id": operation_id,
                "result": result if isinstance(result, dict) else {},
                "reconciled": True,
            }
            for key in ("ue_object_path", "object_path", "asset_path"):
                value = operation.get(key) or (
                    result.get(key) if isinstance(result, dict) else None
                )
                if isinstance(value, str) and value:
                    output["ue_object_path"] = value
                    break
            output = {key: value for key, value in output.items() if value not in (None, "")}
            return ReconciliationResult("succeeded", f"UE operation {operation_id} 已确认成功", output)
        if status == "FAILED" or succeeded is False:
            return ReconciliationResult("failed", f"UE operation {operation_id} 已确认失败")
        return ReconciliationResult("unknown", f"UE operation {operation_id} 尚未结束: {status or 'UNKNOWN'}")


class ComfyUIHistoryReconciler:
    """通过 ComfyUI history 判定 prompt 结果；可确认时把输出重新落到 staging。"""

    def __init__(
        self,
        client: Any,
        *,
        staging_root: str | Path | None = None,
        max_bytes: int = 50 * 1024 * 1024,
    ) -> None:
        self.client = client
        self.staging_root = Path(staging_root) if staging_root else None
        self.max_bytes = int(max_bytes)

    def reconcile(self, step: dict[str, Any], task: dict[str, Any]) -> ReconciliationResult:
        prompt_id = _token_value(step, "prompt_id")
        if not prompt_id:
            return ReconciliationResult("unknown", "步骤没有 prompt_id，无法对账 ComfyUI 结果")
        try:
            entry = self.client.history(prompt_id)
        except Exception as exc:  # noqa: BLE001 - 外部依赖异常保留人工状态
            return ReconciliationResult("unknown", f"查询 ComfyUI history 失败: {exc}")
        if not isinstance(entry, dict):
            return ReconciliationResult("unknown", f"ComfyUI prompt {prompt_id} 尚无历史记录")
        status = entry.get("status") if isinstance(entry.get("status"), dict) else {}
        if str(status.get("status_str") or "").lower() == "error":
            return ReconciliationResult("failed", f"ComfyUI prompt {prompt_id} 已确认失败")
        # 延迟导入，避免 tasks.scheduler 与 adapters.comfyui 之间的启动期循环导入。
        from adapters.comfyui.outputs import extract_output_files

        images = extract_output_files(entry)
        if not images:
            return ReconciliationResult(
                "unknown", f"ComfyUI prompt {prompt_id} 未发现可恢复的输出文件"
            )
        if self.staging_root is None:
            return ReconciliationResult("unknown", "未配置 staging_root，无法恢复 ComfyUI 输出")
        staging_dir = ensure_within(
            self.staging_root,
            self.staging_root
            / safe_filename(str(task.get("task_id") or "manual"), fallback="manual")
            / f"reconciled-{uuid.uuid4().hex[:8]}",
        )
        outputs: list[dict[str, Any]] = []
        for item in images:
            try:
                data = self.client.view(
                    item["filename"],
                    subfolder=item.get("subfolder") or "",
                    folder_type=item.get("type") or "output",
                )
            except Exception as exc:  # noqa: BLE001
                return ReconciliationResult("unknown", f"下载 ComfyUI 输出失败: {exc}")
            if len(data) > self.max_bytes:
                return ReconciliationResult("unknown", "ComfyUI 输出超过大小上限")
            target = ensure_within(
                staging_dir,
                staging_dir / safe_filename(item["filename"], fallback="output.png"),
            )
            write_bytes_atomic(target, data)
            outputs.append(
                {
                    **item,
                    "stored_path": str(target),
                    "prompt_id": prompt_id,
                    "reconciled": True,
                }
            )
        output = {
            "workflow_id": task.get("workflow_id"),
            "prompt_id": prompt_id,
            "staging_dir": str(staging_dir),
            "outputs": outputs,
            "reconciled": True,
        }
        return ReconciliationResult("succeeded", f"ComfyUI prompt {prompt_id} 已确认成功", output)


def register_builtin_reconcilers(
    registry: ReconciliationRegistry,
    *,
    ue_client: Any | None = None,
    comfyui_client: Any | None = None,
    staging_root: str | Path | None = None,
) -> ReconciliationRegistry:
    if ue_client is not None:
        ue_reconciler = UnrealOperationReconciler(ue_client)
        for step_type in (
            "ue_import_texture",
            "ue_import_model",
            "ue_create_material",
            "ue_save_asset",
            "ue_capture_screenshot",
            "ue_tool",
        ):
            registry.register(step_type, ue_reconciler)
    if comfyui_client is not None:
        comfy_reconciler = ComfyUIHistoryReconciler(
            comfyui_client, staging_root=staging_root
        )
        for step_type in ("workflow", "comfyui", "comfyui_text2img", "comfyui_image2image"):
            registry.register(step_type, comfy_reconciler)
    return registry


__all__ = [
    "ReconciliationRegistry",
    "ReconciliationResult",
    "UnrealOperationReconciler",
    "ComfyUIHistoryReconciler",
    "register_builtin_reconcilers",
]
