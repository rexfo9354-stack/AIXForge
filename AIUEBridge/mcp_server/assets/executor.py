"""asset_register 步骤执行器：把上游 staging 产出登记进资产库。"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from assets.service import AssetService
from tasks.scheduler import StepExecutorError

logger = logging.getLogger("aiuebridge.assets.executor")


class AssetRegisterExecutor:
    """读取依赖步骤输出中的 staging 文件，登记为正式资产。"""

    STEP_TYPES = frozenset({"asset_register"})

    def __init__(self, assets: AssetService) -> None:
        self.assets = assets

    def execute(self, step: dict[str, Any], task: dict[str, Any]) -> dict[str, Any] | None:
        if str(step.get("step_type") or "") != "asset_register":
            return None
        step_input = step.get("input") if isinstance(step.get("input"), dict) else {}
        asset_type = str(step_input.get("asset_type") or "TEXTURE")
        source = str(step_input.get("source") or "PIPELINE")

        staging_items: list[dict[str, Any]] = []
        wanted = set(step.get("depends_on") or [])
        for item in task.get("steps") or []:
            if item.get("step_id") not in wanted:
                continue
            output = item.get("output")
            if not isinstance(output, dict):
                continue
            parent = {
                "workflow_id": output.get("workflow_id"),
                "workflow_version": output.get("version"),
                "workflow_checksum": output.get("checksum"),
                "parameters_applied": output.get("parameters_applied"),
            }
            if isinstance(output.get("outputs"), list):
                for child in output["outputs"]:
                    if isinstance(child, dict):
                        staging_items.append(_with_parent(child, parent))
            elif isinstance(output.get("stored_path"), str):
                staging_items.append(_with_parent(output, parent))
        if not staging_items:
            raise StepExecutorError(
                "OUTPUT_VALIDATION_FAILED",
                "依赖步骤没有可登记的 staging 产出",
                retryable=False,
            )

        task_id = str(task.get("task_id") or "") or None
        registered: list[dict[str, Any]] = []
        for index, item in enumerate(staging_items):
            stored = item.get("stored_path")
            if not isinstance(stored, str) or not stored:
                continue
            path = Path(stored)
            if not path.is_file():
                raise StepExecutorError(
                    "OUTPUT_VALIDATION_FAILED",
                    f"staging 文件不存在: {stored}",
                    retryable=False,
                )
            filename = str(item.get("filename") or path.name)
            detail = self.assets.import_bytes(
                filename=filename,
                data=path.read_bytes(),
                asset_type=asset_type,
                logical_name=step_input.get("logical_name") or None,
                task_id=task_id,
                source=source,
                metadata=_provenance_metadata(item, task, task_id),
            )
            current = next(
                (
                    v
                    for v in detail.get("versions", [])
                    if v.get("version_id") == detail.get("current_version_id")
                ),
                None,
            )
            registered.append(
                {
                    "asset_id": detail["asset_id"],
                    "logical_name": detail["logical_name"],
                    "version": detail.get("version"),
                    "sha256": detail.get("sha256"),
                    "stored_path": current["stored_path"] if current else None,
                }
            )
            if index == 0 and step_input.get("logical_name"):
                break  # 指定了逻辑名时只登记首个产出，避免版本膨胀
        if not registered:
            raise StepExecutorError(
                "OUTPUT_VALIDATION_FAILED",
                "依赖步骤产出中没有有效文件路径",
                retryable=False,
            )

        first = registered[0]
        return {
            "assets": registered,
            "asset_id": first["asset_id"],
            "logical_name": first["logical_name"],
            "stored_path": first["stored_path"],
        }


def _with_parent(child: dict[str, Any], parent: dict[str, Any]) -> dict[str, Any]:
    merged = dict(child)
    for key, value in parent.items():
        if merged.get(key) in (None, "") and value not in (None, ""):
            merged[key] = value
    return merged


def _provenance_metadata(item: dict[str, Any], task: dict[str, Any], task_id: str | None) -> dict[str, Any]:
    """把调度器已经拿到的生成参数写进版本 metadata，不新造资产表。"""
    parameters = task.get("parameters") if isinstance(task.get("parameters"), dict) else {}
    applied = item.get("parameters_applied") if isinstance(item.get("parameters_applied"), dict) else {}
    metadata = {
        "prompt": parameters.get("prompt"),
        "seed": parameters.get("seed"),
        "model": parameters.get("model") or parameters.get("ckpt_name"),
        "parameters": parameters or None,
        "parameters_applied": applied or None,
        "prompt_id": item.get("prompt_id"),
        "workflow_id": item.get("workflow_id") or task.get("workflow_id"),
        "workflow_version": item.get("workflow_version"),
        "workflow_checksum": item.get("workflow_checksum"),
        "source_step_id": item.get("step_id"),
        "task_id": task_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    return {key: value for key, value in metadata.items() if value not in (None, "", {})}


__all__ = ["AssetRegisterExecutor"]
