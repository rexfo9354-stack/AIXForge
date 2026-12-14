"""Saga 补偿框架：任务失败后按逆序回滚已完成步骤的外部副作用。

默认不自动补偿：只有步骤 ``input.compensable=true``（或 ``compensate=true``）
才参与补偿，避免对既有链路产生破坏性行为。UE 编辑器内的资产不可安全回滚，
内置补偿器只记录“跳过”，不删除 UE 资产。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Protocol

from observability.errors import AppError

logger = logging.getLogger("aiuebridge.tasks.compensation")


@dataclass(frozen=True)
class CompensationResult:
    ok: bool
    message: str
    skipped: bool = False


class Compensator(Protocol):
    """单个步骤类型的反向操作。"""

    def compensate(self, step: dict[str, Any], task: dict[str, Any]) -> CompensationResult:
        ...


class CompensationRegistry:
    def __init__(self) -> None:
        self._by_type: dict[str, list[Compensator]] = {}

    def register(self, step_type: str, compensator: Compensator) -> None:
        self._by_type.setdefault(step_type, []).append(compensator)

    def compensators_for(self, step_type: str) -> list[Compensator]:
        return list(self._by_type.get(step_type, []))

    def compensate_task(
        self,
        task_id: str,
        service: Any,
        *,
        reason: str = "任务失败",
    ) -> dict[str, int]:
        """对已成功且声明 compensable 的步骤逆序执行补偿。

        返回 ``attempted/succeeded/failed/skipped`` 计数。补偿异常不会向外抛出，
        失败会写 COMPENSATION_FAILED 事件供人工处理。
        """
        task = service.get_raw(task_id)
        if task is None:
            return {"attempted": 0, "succeeded": 0, "failed": 0, "skipped": 0}
        candidates = [
            step
            for step in sorted(
                task.get("steps") or [], key=lambda item: int(item.get("step_index") or 0)
            )
            if step.get("status") == "SUCCEEDED"
            and not step.get("compensated")
            and step.get("output") is not None
            and compensation_opted_in(step)
        ]
        stats = {"attempted": 0, "succeeded": 0, "failed": 0, "skipped": 0}
        for step in reversed(candidates):
            compensators = self.compensators_for(str(step.get("step_type") or ""))
            step_id = str(step.get("step_id") or "")
            stats["attempted"] += 1
            if not compensators:
                service._append_event_safe(
                    task_id,
                    "COMPENSATION_SKIPPED",
                    f"步骤 {step.get('step_index')} 未注册补偿器，跳过",
                    level="WARNING",
                    details={"step_id": step_id, "step_type": step.get("step_type")},
                )
                stats["skipped"] += 1
                continue
            for compensator in compensators:
                service._append_event_safe(
                    task_id,
                    "COMPENSATION_STARTED",
                    f"开始补偿步骤 {step.get('step_index')}: {reason}",
                    details={"step_id": step_id, "step_type": step.get("step_type")},
                )
                try:
                    result = compensator.compensate(step, task)
                except Exception as exc:  # noqa: BLE001 - 补偿边界必须兜底
                    message = f"补偿步骤 {step_id} 异常: {exc}"
                    logger.warning(message, exc_info=True)
                    service._append_event_safe(
                        task_id, "COMPENSATION_FAILED", message, level="ERROR"
                    )
                    stats["failed"] += 1
                    continue
                if result.ok:
                    service.mark_step_compensated(
                        task_id, step_id, ok=True, message=result.message
                    )
                    stats["skipped" if result.skipped else "succeeded"] += 1
                else:
                    service.mark_step_compensated(
                        task_id, step_id, ok=False, message=result.message
                    )
                    stats["failed"] += 1
        return stats


def compensation_opted_in(step: dict[str, Any]) -> bool:
    step_input = step.get("input") if isinstance(step.get("input"), dict) else {}
    return step_input.get("compensable") is True or step_input.get("compensate") is True


class AssetRegisterCompensator:
    """撤销 asset_register 步骤：软删除本步骤登记的资产。"""

    STEP_TYPES = frozenset({"asset_register"})

    def __init__(self, assets: Any) -> None:
        self.assets = assets

    def compensate(self, step: dict[str, Any], task: dict[str, Any]) -> CompensationResult:
        output = step.get("output") if isinstance(step.get("output"), dict) else {}
        assets = output.get("assets") if isinstance(output.get("assets"), list) else []
        if not assets and output.get("asset_id"):
            assets = [{"asset_id": output["asset_id"]}]
        if not assets:
            return CompensationResult(True, "资产登记步骤没有可撤销的资产", skipped=True)
        deleted: list[str] = []
        skipped: list[str] = []
        for item in assets:
            asset_id = str(item.get("asset_id") or "") if isinstance(item, dict) else ""
            if not asset_id:
                continue
            try:
                self.assets.delete(asset_id, reason="Saga 补偿：任务失败")
                deleted.append(asset_id)
            except AppError as exc:
                # UE 已引用、资产不存在等：保守跳过，不破坏已有引用。
                skipped.append(f"{asset_id}:{exc.error_code}")
        if skipped and not deleted:
            return CompensationResult(True, f"资产不可安全撤销，已跳过: {', '.join(skipped)}", skipped=True)
        message = f"已软删除资产 {', '.join(deleted)}" + (
            f"；跳过 {', '.join(skipped)}" if skipped else ""
        )
        return CompensationResult(True, message)


class UEImportCompensator:
    """UE 编辑器内副作用不可安全删除；保留资产并显式记录跳过。"""

    def __init__(self, step_types: frozenset[str] | None = None) -> None:
        self.step_types = step_types or frozenset(
            {"ue_import_texture", "ue_import_model", "ue_tool"}
        )

    def compensate(self, step: dict[str, Any], task: dict[str, Any]) -> CompensationResult:
        output = step.get("output") if isinstance(step.get("output"), dict) else {}
        operation_id = output.get("operation_id") or "unknown"
        return CompensationResult(
            True,
            f"UE 操作 {operation_id} 的编辑器副作用不可安全回滚，保留现状",
            skipped=True,
        )


class StagingCompensator:
    """生成/staging 文件保留供审计，不删除磁盘文件。"""

    def __init__(self, step_types: frozenset[str] | None = None) -> None:
        self.step_types = step_types or frozenset(
            {"workflow", "comfyui", "comfyui_text2img", "comfyui_image2image", "blender"}
        )

    def compensate(self, step: dict[str, Any], task: dict[str, Any]) -> CompensationResult:
        return CompensationResult(True, "生成产物保留供审计，不删除 staging 文件", skipped=True)


def register_builtin_compensators(
    registry: CompensationRegistry, *, assets: Any
) -> CompensationRegistry:
    asset_compensator = AssetRegisterCompensator(assets)
    for step_type in asset_compensator.STEP_TYPES:
        registry.register(step_type, asset_compensator)
    ue_compensator = UEImportCompensator()
    for step_type in ue_compensator.step_types:
        registry.register(step_type, ue_compensator)
    staging_compensator = StagingCompensator()
    for step_type in staging_compensator.step_types:
        registry.register(step_type, staging_compensator)
    return registry


__all__ = [
    "CompensationRegistry",
    "CompensationResult",
    "AssetRegisterCompensator",
    "UEImportCompensator",
    "register_builtin_compensators",
]
