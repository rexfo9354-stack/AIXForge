"""受限批量生成：把一组参数拆成有限个任务，防止单工作站被批量打爆。

约束：
- 每批任务数 ≤ workflows.validator.MAX_BATCH_SIZE，且 ≤ 工作流自身 max_batch。
- 仅登记批次与任务关联；执行仍由单 worker 调度器串行推进。
"""

from __future__ import annotations

import json
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from observability.errors import AppError
from storage.db import Database
from tasks.models import StepSpec, TaskCreateRequest
from tasks.service import TaskService
from workflows.validator import MAX_BATCH_SIZE

TERMINAL_FAILED = {"FAILED", "CANCELLED"}

# 已知需要资产登记的工作流；显式 asset_type 可覆盖此推导。
WORKFLOW_ASSET_TYPES: dict[str, str] = {
    "img23d_trellis2_multi": "MODEL",
    "img23d_pixal3d_mv_v1": "MODEL",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dump_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _derive_batch_status(statuses: list[str]) -> str:
    if not statuses:
        return "CREATED"
    if any(item in TERMINAL_FAILED for item in statuses):
        return "PARTIAL_FAILED"
    if all(item == "SUCCEEDED" for item in statuses):
        return "SUCCEEDED"
    if any(item in {"NEEDS_REVIEW", "NEEDS_RECONCILIATION", "VALIDATING"} for item in statuses):
        return "NEEDS_REVIEW"
    if any(item == "RUNNING" for item in statuses):
        return "RUNNING"
    if any(item == "QUEUED" for item in statuses):
        return "QUEUED"
    return "CREATED"


class BatchService:
    def __init__(self, db: Database, tasks: TaskService) -> None:
        self.db = db
        self.tasks = tasks
        self._lock = threading.RLock()

    @contextmanager
    def _tx(self) -> Iterator[Any]:
        conn = self.db.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def _read(self) -> Iterator[Any]:
        conn = self.db.connect()
        try:
            yield conn
        finally:
            conn.close()

    # ------------------------------------------------------------------ 上限
    def _workflow_max_batch(self, workflow_id: str) -> int:
        with self._read() as conn:
            row = conn.execute(
                "SELECT max_batch, enabled FROM workflows WHERE id = ?", (workflow_id,)
            ).fetchone()
        if row is None:
            raise AppError(404, "WORKFLOW_NOT_FOUND", f"工作流未登记: {workflow_id}")
        if not int(row["enabled"]):
            raise AppError(409, "WORKFLOW_INVALID", f"工作流已停用: {workflow_id}")
        return max(1, min(int(row["max_batch"]), MAX_BATCH_SIZE))

    # ------------------------------------------------------------------ 创建
    def create(
        self,
        *,
        workflow_id: str,
        parameters: dict[str, Any],
        count: int,
        session_id: str | None = None,
        ue_target: dict[str, Any] | None = None,
        approval: dict[str, Any] | None = None,
        qa_profile: dict[str, Any] | None = None,
        asset_type: str | None = None,
        auto_approve: bool = True,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        workflow_id = (workflow_id or "").strip()
        if not workflow_id:
            raise AppError(400, "VALIDATION_ERROR", "批量生成必须指定 workflow_id")
        try:
            requested = int(count)
        except (TypeError, ValueError) as exc:
            raise AppError(400, "VALIDATION_ERROR", "count 必须是整数") from exc
        if requested < 1:
            raise AppError(400, "VALIDATION_ERROR", "count 必须 ≥ 1")

        limit = self._workflow_max_batch(workflow_id)
        if requested > limit:
            raise AppError(
                400,
                "BATCH_TOO_LARGE",
                f"批量上限为 {limit}（单工作站受限批量，全局上限 {MAX_BATCH_SIZE}）",
                details={"requested": requested, "limit": limit},
            )

        # 仅对已知需要资产的工作流（或调用方显式指定 asset_type）构造生产步骤链，
        # 避免改变其他工作流原有的单步批量语义。
        resolved_asset_type = (
            str(asset_type or "").strip().upper() or WORKFLOW_ASSET_TYPES.get(workflow_id, "")
        )
        batch_id = f"B-{uuid.uuid4().hex[:10].upper()}"
        created: list[dict[str, Any]] = []
        for index in range(requested):
            item_parameters = dict(parameters or {})
            if "seed" in item_parameters and isinstance(item_parameters["seed"], int):
                item_parameters["seed"] = int(item_parameters["seed"]) + index

            steps: list[StepSpec] = []
            if resolved_asset_type:
                task_key = f"{batch_id}:{index}"
                steps = [
                    StepSpec(
                        step_type="workflow",
                        resource_class="GPU_HEAVY",
                        input={
                            "workflow_id": workflow_id,
                            "parameters": dict(item_parameters),
                            "timeout_seconds": 1800,
                        },
                        timeout_seconds=1800,
                        # 3D 生成昂贵：结果未知/执行失败都不自动重复提交。
                        max_attempts=1,
                        idempotency_key=f"{task_key}:workflow",
                    ),
                    StepSpec(
                        step_type="asset_register",
                        resource_class="CPU_IO",
                        depends_on=[0],
                        input={"asset_type": resolved_asset_type, "source": "COMFYUI"},
                        timeout_seconds=300,
                        max_attempts=2,
                        idempotency_key=f"{task_key}:asset_register",
                    ),
                ]

            req = TaskCreateRequest(
                request_text=f"批量生成 {workflow_id} #{index + 1}/{requested}",
                session_id=session_id,
                workflow_id=workflow_id,
                parameters=item_parameters,
                ue_target=ue_target or {},
                approval=approval or {},
                qa_profile=dict(qa_profile or {}),
                steps=steps,
                idempotency_key=f"{batch_id}:{index}",
                auto_approve=auto_approve,
            )
            task, deduplicated = self.tasks.create(req, request_id=request_id)
            created.append(
                {
                    "item_index": index,
                    "task_id": task["task_id"],
                    "status": task["status"],
                    "seed": item_parameters.get("seed"),
                    "deduplicated": deduplicated,
                    "parameters": item_parameters,
                }
            )

        now = utc_now()
        with self._lock:
            with self._tx() as conn:
                conn.execute(
                    """
                    INSERT INTO task_batches
                        (id, workflow_id, plan_template, base_parameters_json, requested_count,
                         max_tasks, status, created_at, updated_at)
                    VALUES (?, ?, NULL, ?, ?, ?, 'CREATED', ?, ?)
                    """,
                    (
                        batch_id,
                        workflow_id,
                        _dump_json(parameters or {}),
                        requested,
                        limit,
                        now,
                        now,
                    ),
                )
                for item in created:
                    conn.execute(
                        """
                        INSERT INTO task_batch_items (batch_id, task_id, item_index, seed, created_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (batch_id, item["task_id"], item["item_index"], item["seed"], now),
                    )
        return self.get(batch_id)

    # ------------------------------------------------------------------ 查询
    def get(self, batch_id: str) -> dict[str, Any]:
        with self._read() as conn:
            row = conn.execute("SELECT * FROM task_batches WHERE id = ?", (batch_id,)).fetchone()
            if row is None:
                raise AppError(404, "BATCH_NOT_FOUND", f"批次不存在: {batch_id}")
            items = conn.execute(
                "SELECT * FROM task_batch_items WHERE batch_id = ? ORDER BY item_index ASC",
                (batch_id,),
            ).fetchall()
            statuses: list[str] = []
            task_details: list[dict[str, Any]] = []
            for item in items:
                task = conn.execute(
                    "SELECT id, status, error_code, error_message FROM tasks WHERE id = ?",
                    (item["task_id"],),
                ).fetchone()
                status = task["status"] if task else "UNKNOWN"
                statuses.append(status)
                task_details.append(
                    {
                        "item_index": item["item_index"],
                        "task_id": item["task_id"],
                        "seed": item["seed"],
                        "status": status,
                        "error_code": task["error_code"] if task else None,
                        "error_message": task["error_message"] if task else None,
                    }
                )
        derived = _derive_batch_status(statuses)
        return {
            "batch_id": row["id"],
            "id": row["id"],
            "workflow_id": row["workflow_id"],
            "plan_template": row["plan_template"],
            "base_parameters": json.loads(row["base_parameters_json"] or "{}"),
            "requested_count": int(row["requested_count"]),
            "max_tasks": int(row["max_tasks"]),
            "status": derived,
            "items": task_details,
            "progress": {
                "total": len(task_details),
                "succeeded": sum(1 for item in statuses if item == "SUCCEEDED"),
                "failed": sum(1 for item in statuses if item in TERMINAL_FAILED),
            },
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_batches(self, *, limit: int = 20) -> dict[str, Any]:
        limit = max(1, min(int(limit), 100))
        with self._read() as conn:
            rows = conn.execute(
                "SELECT id FROM task_batches ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return {"items": [self.get(row["id"]) for row in rows], "total": len(rows)}


__all__ = ["BatchService", "MAX_BATCH_SIZE"]
