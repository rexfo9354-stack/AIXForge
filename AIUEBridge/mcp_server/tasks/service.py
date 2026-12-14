"""任务服务：创建、查询、审批、取消、重试、事件、报告与恢复。"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from observability.errors import AppError
from storage.db import Database
from tasks.idempotency import due_at, extract_external_token
from tasks.models import StepSpec, TaskCreateRequest, TaskReviseRequest
from tasks.reports import build_report
from tasks.state_machine import (
    InvalidTransition,
    assert_step_transition,
    assert_task_transition,
    step_is_terminal,
)

MAX_STEPS = 50
logger = logging.getLogger("aiuebridge.tasks.service")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_task_id() -> str:
    return f"T-{uuid.uuid4().hex[:10].upper()}"


def _load_json(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def _dump_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _task_from_row(row: Any) -> dict[str, Any]:
    approval = _load_json(row["approval_json"], {})
    return {
        "task_id": row["id"],
        "id": row["id"],
        "session_id": row["session_id"],
        "request_text": row["request_text"],
        "plan": _load_json(row["plan_json"], []),
        "workflow_id": row["workflow_id"],
        "parameters": _load_json(row["parameters_json"], {}),
        "ue_target": _load_json(row["ue_target_json"], {}),
        "approval": approval,
        "qa_profile": approval.get("qa_profile") if isinstance(approval, dict) else None,
        "status": row["status"],
        "error_code": row["error_code"],
        "error_message": row["error_message"],
        "request_id": row["request_id"],
        "idempotency_key": row["idempotency_key"],
        "parent_task_id": row["parent_task_id"],
        "cancel_requested": bool(row["cancel_requested"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "enterprise_project_code": (
            row["enterprise_project_code"]
            if "enterprise_project_code" in row.keys()
            else None
        ),
        "status_url": f"/api/v1/tasks/{row['id']}",
    }


def _step_from_row(row: Any) -> dict[str, Any]:
    return {
        "step_id": row["id"],
        "id": row["id"],
        "task_id": row["task_id"],
        "step_index": row["step_index"],
        "step_type": row["step_type"],
        "depends_on": _load_json(row["depends_on_json"], []),
        "input": _load_json(row["input_json"], {}),
        "output": _load_json(row["output_json"], None),
        "status": row["status"],
        "attempt_count": row["attempt_count"],
        "max_attempts": row["max_attempts"],
        "idempotency_key": row["idempotency_key"],
        "resource_class": row["resource_class"],
        "timeout_seconds": row["timeout_seconds"],
        "retry_due_at": row["retry_due_at"] if "retry_due_at" in row.keys() else None,
        "external_token": row["external_token"] if "external_token" in row.keys() else None,
        "compensated": bool(row["compensated"]) if "compensated" in row.keys() else False,
        "error_code": row["error_code"],
        "error_message": row["error_message"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
    }


class TaskService:
    """任务域服务。所有写操作使用短事务 + 进程内锁。"""

    def __init__(self, db: Database, data_root: str | Path) -> None:
        self.db = db
        self.data_root = Path(data_root)
        self.scheduler: Any | None = None
        self.workflow_validator: Callable[[str, dict[str, Any]], list[dict[str, Any]]] | None = None
        self.plan_builder: Callable[..., Any] | None = None
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ 事务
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

    # ------------------------------------------------------------------ 事件
    def _append_event(
        self,
        conn: Any,
        task_id: str,
        event_type: str,
        message: str = "",
        *,
        step_id: str | None = None,
        level: str = "INFO",
        details: Any | None = None,
        request_id: str | None = None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO task_events
                (task_id, step_id, event_type, level, message, details_json, request_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                task_id,
                step_id,
                event_type,
                level,
                message,
                _dump_json(details) if details is not None else None,
                request_id,
                utc_now(),
            ),
        )

    def _append_event_safe(
        self,
        task_id: str,
        event_type: str,
        message: str = "",
        *,
        level: str = "INFO",
        details: Any | None = None,
    ) -> None:
        """调度器等非关键路径使用的事件写入，失败不影响主流程。"""
        try:
            with self._tx() as conn:
                self._append_event(
                    conn, task_id, event_type, message, level=level, details=details
                )
        except Exception:
            logger.debug("append event failed: %s %s", task_id, event_type, exc_info=True)

    # ------------------------------------------------------------------ 读取
    def _load_steps(self, conn: Any, task_id: str) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM task_steps WHERE task_id = ? ORDER BY step_index",
            (task_id,),
        ).fetchall()
        return [_step_from_row(row) for row in rows]

    def _get_task_in_conn(self, conn: Any, task_id: str, *, with_steps: bool = True) -> dict[str, Any]:
        row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise AppError(404, "TASK_NOT_FOUND", f"任务不存在: {task_id}")
        task = _task_from_row(row)
        if with_steps:
            task["steps"] = self._load_steps(conn, task_id)
        return task

    def get(self, task_id: str) -> dict[str, Any]:
        with self._read() as conn:
            return self._get_task_in_conn(conn, task_id)

    def get_raw(self, task_id: str) -> dict[str, Any] | None:
        with self._read() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if row is None:
                return None
            task = _task_from_row(row)
            task["steps"] = self._load_steps(conn, task_id)
            return task

    def list_tasks(
        self,
        *,
        status: str | None = None,
        workflow_id: str | None = None,
        session_id: str | None = None,
        project_codes: list[str] | None = None,
        include_unscoped: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        limit = max(1, min(int(limit), 200))
        offset = max(0, int(offset))
        clauses: list[str] = []
        params: list[Any] = []
        if project_codes is not None:
            codes = [code for code in project_codes if code]
            if codes:
                marks = ", ".join("?" for _ in codes)
                clauses.append(
                    "(enterprise_project_code IN ("
                    + marks
                    + ") OR (? = 1 AND (enterprise_project_code IS NULL OR enterprise_project_code = '')))"
                )
                params.extend(codes)
                params.append(1 if include_unscoped else 0)
            elif include_unscoped:
                clauses.append("(enterprise_project_code IS NULL OR enterprise_project_code = '')")
            else:
                clauses.append("1 = 0")
        if status:
            clauses.append("status = ?")
            params.append(status.upper())
        if workflow_id:
            clauses.append("workflow_id = ?")
            params.append(workflow_id)
        if session_id:
            clauses.append("session_id = ?")
            params.append(session_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._read() as conn:
            total = conn.execute(f"SELECT COUNT(*) AS n FROM tasks {where}", params).fetchone()["n"]
            rows = conn.execute(
                f"SELECT * FROM tasks {where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
            items = []
            for row in rows:
                task = _task_from_row(row)
                task["steps"] = self._load_steps(conn, row["id"])
                items.append(task)
        return {"items": items, "total": int(total), "limit": limit, "offset": offset}

    def events(
        self,
        task_id: str,
        *,
        after_id: int = 0,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self._read() as conn:
            self._get_task_in_conn(conn, task_id, with_steps=False)
            rows = conn.execute(
                """
                SELECT * FROM task_events
                WHERE task_id = ? AND id > ?
                ORDER BY id ASC LIMIT ?
                """,
                (task_id, max(0, int(after_id)), limit),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "task_id": row["task_id"],
                "step_id": row["step_id"],
                "event_type": row["event_type"],
                "level": row["level"],
                "message": row["message"],
                "details": _load_json(row["details_json"], None),
                "request_id": row["request_id"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def report(self, task_id: str) -> dict[str, Any]:
        with self._read() as conn:
            task = self._get_task_in_conn(conn, task_id)
            count = conn.execute(
                "SELECT COUNT(*) AS n FROM task_events WHERE task_id = ?",
                (task_id,),
            ).fetchone()["n"]
        return build_report(task, int(count))

    # ------------------------------------------------------------------ 创建
    def _validate_workflow(self, conn: Any, workflow_id: str | None, parameters: dict[str, Any]) -> None:
        if not workflow_id:
            return
        row = conn.execute(
            "SELECT id, enabled FROM workflows WHERE id = ?",
            (workflow_id,),
        ).fetchone()
        if row is None:
            raise AppError(400, "WORKFLOW_NOT_FOUND", f"工作流未登记: {workflow_id}")
        if not int(row["enabled"]):
            raise AppError(400, "WORKFLOW_INVALID", f"工作流已停用: {workflow_id}")
        if self.workflow_validator is not None:
            errors = self.workflow_validator(workflow_id, parameters)
            if errors:
                raise AppError(
                    400,
                    "VALIDATION_ERROR",
                    "工作流参数校验失败",
                    details={"errors": errors},
                )

    def _normalize_steps(self, specs: list[StepSpec], task_id: str) -> list[dict[str, Any]]:
        if len(specs) > MAX_STEPS:
            raise AppError(400, "PLAN_INVALID", f"步骤数超过上限 {MAX_STEPS}")
        step_ids = [f"{task_id}-s{index + 1}" for index in range(len(specs))]
        normalized: list[dict[str, Any]] = []
        for index, spec in enumerate(specs):
            depends_on: list[str] = []
            for raw in spec.depends_on:
                ref_index: int | None = None
                if isinstance(raw, int):
                    ref_index = raw
                else:
                    text = str(raw).strip()
                    if text.startswith("s") and text[1:].isdigit():
                        ref_index = int(text[1:]) - 1
                    elif text.isdigit():
                        ref_index = int(text)
                    elif text in step_ids:
                        ref_index = step_ids.index(text)
                if ref_index is None or ref_index < 0 or ref_index >= len(step_ids):
                    raise AppError(400, "PLAN_INVALID", f"步骤 {index + 1} 的依赖无效: {raw!r}")
                if ref_index == index:
                    raise AppError(400, "PLAN_INVALID", f"步骤 {index + 1} 不能依赖自身")
                if ref_index > index:
                    raise AppError(400, "PLAN_INVALID", "依赖只能指向更早的步骤")
                depends_on.append(step_ids[ref_index])
            normalized.append(
                {
                    "id": step_ids[index],
                    "task_id": task_id,
                    "step_index": index,
                    "step_type": spec.step_type,
                    "depends_on": depends_on,
                    "input": spec.input,
                    "resource_class": spec.resource_class,
                    "timeout_seconds": float(spec.timeout_seconds),
                    "max_attempts": int(spec.max_attempts),
                    "idempotency_key": spec.idempotency_key,
                }
            )
        return normalized

    def _insert_steps(
        self,
        conn: Any,
        normalized: list[dict[str, Any]],
        *,
        status: str,
    ) -> None:
        now = utc_now()
        for item in normalized:
            conn.execute(
                """
                INSERT INTO task_steps
                    (id, task_id, step_index, step_type, depends_on_json, input_json,
                     output_json, status, attempt_count, max_attempts, idempotency_key,
                     resource_class, timeout_seconds, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, NULL, ?, 0, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item["id"],
                    item["task_id"],
                    item["step_index"],
                    item["step_type"],
                    _dump_json(item["depends_on"]),
                    _dump_json(item["input"]),
                    status,
                    item["max_attempts"],
                    item["idempotency_key"],
                    item["resource_class"],
                    item["timeout_seconds"],
                    now,
                    now,
                ),
            )

    def create(
        self,
        req: TaskCreateRequest,
        *,
        request_id: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """创建任务；返回 (task, deduplicated)。"""
        task_id = new_task_id()
        auto_approve = bool(req.auto_approve)
        # 无迁移阶段复用 approval_json 承载任务级非工作流配置；绝不写入 parameters_json。
        approval_payload = dict(req.approval or {})
        if req.qa_profile:
            approval_payload["qa_profile"] = dict(req.qa_profile)
        high_risk = False
        with self._lock:
            with self._tx() as conn:
                if req.idempotency_key:
                    existing = conn.execute(
                        "SELECT * FROM tasks WHERE idempotency_key = ?",
                        (req.idempotency_key,),
                    ).fetchone()
                    if existing is not None:
                        return self._get_task_in_conn(conn, existing["id"]), True
                self._validate_workflow(conn, req.workflow_id, req.parameters)
                if req.plan_template:
                    if self.plan_builder is None:
                        raise AppError(400, "PLAN_TEMPLATE_UNAVAILABLE", "计划模板能力未启用")
                    plan = self.plan_builder(
                        template=req.plan_template,
                        workflow_id=req.workflow_id,
                        parameters=req.parameters,
                        ue_target=req.ue_target,
                        approval=req.approval,
                        task_seed=req.idempotency_key or task_id,
                    )
                    specs = plan.steps
                    high_risk = plan.estimated_risk == "high"
                else:
                    specs = req.resolved_steps()
                normalized = self._normalize_steps(specs, task_id)
                now = utc_now()
                conn.execute(
                    """
                    INSERT INTO tasks
                        (id, session_id, request_text, plan_json, workflow_id, parameters_json,
                         ue_target_json, approval_json, status, request_id, idempotency_key,
                         parent_task_id, cancel_requested, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'DRAFT', ?, ?, NULL, 0, ?, ?)
                    """,
                    (
                        task_id,
                        req.session_id,
                        req.request_text,
                        _dump_json([spec.model_dump() for spec in specs]),
                        req.workflow_id,
                        _dump_json(req.parameters),
                        _dump_json(req.ue_target),
                        _dump_json(approval_payload),
                        request_id,
                        req.idempotency_key,
                        now,
                        now,
                    ),
                )
                self._insert_steps(conn, normalized, status="PENDING")
                self._append_event(
                    conn,
                    task_id,
                    "TASK_CREATED",
                    "任务已创建，等待计划审批",
                    details={"steps": len(normalized), "workflow_id": req.workflow_id},
                    request_id=request_id,
                )
                if high_risk:
                    self._append_event(
                        conn,
                        task_id,
                        "OPERATION_REQUIRES_APPROVAL",
                        "高风险计划需人工审批" + ("（已忽略 auto_approve）" if auto_approve else ""),
                        level="WARNING",
                        details={"estimated_risk": "high", "plan_template": req.plan_template},
                        request_id=request_id,
                    )
                task = self._get_task_in_conn(conn, task_id)
        if auto_approve and not high_risk:
            task = self.approve_plan(task_id, request_id=request_id)
        return task, False

    # ------------------------------------------------------------------ 审批
    def approve_plan(self, task_id: str, *, request_id: str | None = None) -> dict[str, Any]:
        requeue = False
        with self._lock:
            with self._tx() as conn:
                task = self._get_task_in_conn(conn, task_id)
                status = task["status"]
                if status in {"QUEUED", "RUNNING", "SUCCEEDED"}:
                    return task
                if status in {"FAILED", "CANCELLED", "NEEDS_RECONCILIATION"}:
                    raise AppError(409, "INVALID_STATE", f"当前状态不可审批: {status}")
                if status == "DRAFT":
                    assert_task_transition(status, "VALIDATING")
                    conn.execute(
                        "UPDATE tasks SET status = 'VALIDATING', updated_at = ? WHERE id = ?",
                        (utc_now(), task_id),
                    )
                    self._append_event(
                        conn, task_id, "PLAN_VALIDATING", "开始校验执行计划", request_id=request_id
                    )
                    status = "VALIDATING"
                steps = self._load_steps(conn, task_id)
                if not steps:
                    raise AppError(422, "PLAN_INVALID", "执行计划为空")
                step_ids = {step["step_id"] for step in steps}
                for step in steps:
                    for dep in step["depends_on"]:
                        if dep not in step_ids:
                            raise AppError(
                                422,
                                "PLAN_INVALID",
                                f"步骤 {step['step_index'] + 1} 依赖不存在的步骤: {dep}",
                            )
                assert_task_transition("VALIDATING", "QUEUED")
                now = utc_now()
                conn.execute(
                    "UPDATE tasks SET status = 'QUEUED', updated_at = ? WHERE id = ?",
                    (now, task_id),
                )
                for step in steps:
                    if step["status"] == "PENDING" and not step["depends_on"]:
                        conn.execute(
                            "UPDATE task_steps SET status = 'READY', updated_at = ? WHERE id = ?",
                            (now, step["step_id"]),
                        )
                self._append_event(
                    conn,
                    task_id,
                    "PLAN_APPROVED",
                    "计划已批准，任务进入队列",
                    request_id=request_id,
                )
                task = self._get_task_in_conn(conn, task_id)
        requeue = True
        if requeue:
            self._enqueue(task_id)
        return task

    def revise_plan(
        self,
        task_id: str,
        req: TaskReviseRequest,
        *,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        specs = req.resolved_steps()
        with self._lock:
            with self._tx() as conn:
                task = self._get_task_in_conn(conn, task_id)
                if task["status"] != "DRAFT":
                    raise AppError(409, "INVALID_STATE", f"仅 DRAFT 状态可修订计划，当前 {task['status']}")
                if not specs:
                    raise AppError(422, "PLAN_INVALID", "修订计划不能为空")
                normalized = self._normalize_steps(specs, task_id)
                conn.execute("DELETE FROM task_steps WHERE task_id = ?", (task_id,))
                self._insert_steps(conn, normalized, status="PENDING")
                conn.execute(
                    """
                    UPDATE tasks SET plan_json = ?, updated_at = ? WHERE id = ?
                    """,
                    (_dump_json([spec.model_dump() for spec in specs]), utc_now(), task_id),
                )
                self._append_event(
                    conn, task_id, "PLAN_REVISED", "执行计划已修订", details={"steps": len(specs)}
                )
                return self._get_task_in_conn(conn, task_id)

    # ------------------------------------------------------------------ 取消
    def cancel(self, task_id: str, reason: str | None = None) -> dict[str, Any]:
        with self._lock:
            with self._tx() as conn:
                task = self._get_task_in_conn(conn, task_id)
                status = task["status"]
                now = utc_now()
                if status == "CANCELLED":
                    return task
                if status in {"DRAFT", "VALIDATING", "QUEUED"}:
                    assert_task_transition(status, "CANCELLED")
                    conn.execute(
                        "UPDATE tasks SET status = 'CANCELLED', cancel_requested = 1, finished_at = ?, updated_at = ? WHERE id = ?",
                        (now, now, task_id),
                    )
                    for step in task["steps"]:
                        if step["status"] in {"PENDING", "READY", "RETRY_WAIT"}:
                            assert_step_transition(step["status"], "CANCELLED")
                            conn.execute(
                                "UPDATE task_steps SET status = 'CANCELLED', finished_at = ?, updated_at = ? WHERE id = ?",
                                (now, now, step["step_id"]),
                            )
                    self._append_event(
                        conn,
                        task_id,
                        "TASK_CANCELLED",
                        "任务已取消",
                        details={"reason": reason} if reason else None,
                    )
                    return self._get_task_in_conn(conn, task_id)
                if status == "RUNNING":
                    assert_task_transition(status, "CANCELLED")
                    conn.execute(
                        "UPDATE tasks SET status = 'CANCELLED', cancel_requested = 1, finished_at = ?, updated_at = ? WHERE id = ?",
                        (now, now, task_id),
                    )
                    for step in task["steps"]:
                        if step["status"] == "RUNNING":
                            assert_step_transition("RUNNING", "CANCEL_REQUESTED")
                            conn.execute(
                                "UPDATE task_steps SET status = 'CANCEL_REQUESTED', updated_at = ? WHERE id = ?",
                                (now, step["step_id"]),
                            )
                        elif step["status"] in {"PENDING", "READY", "RETRY_WAIT"}:
                            assert_step_transition(step["status"], "CANCELLED")
                            conn.execute(
                                "UPDATE task_steps SET status = 'CANCELLED', finished_at = ?, updated_at = ? WHERE id = ?",
                                (now, now, step["step_id"]),
                            )
                    self._append_event(
                        conn, task_id, "CANCEL_REQUESTED", "已请求取消运行中的任务",
                        details={"reason": reason} if reason else None,
                    )
                    return self._get_task_in_conn(conn, task_id)
                raise AppError(409, "INVALID_STATE", f"当前状态不可取消: {status}")

    # ------------------------------------------------------------------ 重试
    def retry_task(self, task_id: str, *, request_id: str | None = None) -> dict[str, Any]:
        new_id = new_task_id()
        with self._lock:
            with self._tx() as conn:
                source = self._get_task_in_conn(conn, task_id)
                if source["status"] not in {"FAILED", "NEEDS_REVIEW", "CANCELLED"}:
                    raise AppError(
                        409,
                        "INVALID_STATE",
                        f"仅 FAILED/NEEDS_REVIEW/CANCELLED 可重试，当前 {source['status']}",
                    )
                source_steps = source["steps"]
                if not source_steps:
                    raise AppError(422, "PLAN_INVALID", "源任务没有可重试步骤")
                mapping = {step["step_id"]: f"{new_id}-s{index + 1}" for index, step in enumerate(source_steps)}
                now = utc_now()
                conn.execute(
                    """
                    INSERT INTO tasks
                        (id, session_id, request_text, plan_json, workflow_id, parameters_json,
                         ue_target_json, approval_json, status, request_id, idempotency_key,
                         parent_task_id, cancel_requested, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'QUEUED', ?, NULL, ?, 0, ?, ?)
                    """,
                    (
                        new_id,
                        source["session_id"],
                        source["request_text"],
                        _dump_json(source["plan"]),
                        source["workflow_id"],
                        _dump_json(source["parameters"]),
                        _dump_json(source["ue_target"]),
                        _dump_json(source["approval"]),
                        request_id,
                        task_id,
                        now,
                        now,
                    ),
                )
                for index, step in enumerate(source_steps):
                    new_step_id = mapping[step["step_id"]]
                    deps = [mapping[dep] for dep in step["depends_on"] if dep in mapping]
                    status = "READY" if not deps else "PENDING"
                    conn.execute(
                        """
                        INSERT INTO task_steps
                            (id, task_id, step_index, step_type, depends_on_json, input_json,
                             output_json, status, attempt_count, max_attempts, idempotency_key,
                             resource_class, timeout_seconds, external_token,
                             created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, NULL, ?, 0, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            new_step_id,
                            new_id,
                            index,
                            step["step_type"],
                            _dump_json(deps),
                            _dump_json(step["input"]),
                            status,
                            step["max_attempts"],
                            step["idempotency_key"],
                            step["resource_class"],
                            step["timeout_seconds"],
                            # 已补偿的步骤不允许再作为幂等复用来源。
                            None if step.get("compensated") else step.get("external_token"),
                            now,
                            now,
                        ),
                    )
                self._append_event(
                    conn,
                    task_id,
                    "TASK_RETRIED",
                    f"已创建重试任务 {new_id}",
                    details={"new_task_id": new_id},
                    request_id=request_id,
                )
                self._append_event(
                    conn,
                    new_id,
                    "TASK_RETRY_CREATED",
                    f"由任务 {task_id} 重试创建",
                    details={"source_task_id": task_id},
                    request_id=request_id,
                )
                created = self._get_task_in_conn(conn, new_id)
        self._enqueue(new_id)
        return created

    def retry_step(
        self,
        task_id: str,
        step_id: str,
        *,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            with self._tx() as conn:
                task = self._get_task_in_conn(conn, task_id)
                step = next((item for item in task["steps"] if item["step_id"] == step_id), None)
                if step is None:
                    raise AppError(404, "STEP_NOT_FOUND", f"步骤不存在: {step_id}")
                if step["status"] not in {"FAILED", "UNKNOWN_OUTCOME"}:
                    raise AppError(409, "STEP_NOT_RETRYABLE", f"步骤状态不可重试: {step['status']}")
                status = task["status"]
                if status in {"SUCCEEDED", "CANCELLED", "DRAFT", "VALIDATING"}:
                    raise AppError(409, "INVALID_STATE", f"任务状态不可重试步骤: {status}")
                if status != "QUEUED":
                    assert_task_transition(status, "QUEUED")
                    conn.execute(
                        "UPDATE tasks SET status = 'QUEUED', error_code = NULL, error_message = NULL, updated_at = ? WHERE id = ?",
                        (utc_now(), task_id),
                    )
                assert_step_transition(step["status"], "READY")
                conn.execute(
                    """
                    UPDATE task_steps
                    SET status = 'READY', attempt_count = 0, error_code = NULL,
                        error_message = NULL, finished_at = NULL, updated_at = ?
                    WHERE id = ?
                    """,
                    (utc_now(), step_id),
                )
                self._append_event(
                    conn,
                    task_id,
                    "STEP_RETRY_REQUESTED",
                    f"仅重跑步骤 {step_id}",
                    step_id=step_id,
                    request_id=request_id,
                )
                updated = self._get_task_in_conn(conn, task_id)
        self._enqueue(task_id)
        return updated

    # ------------------------------------------------------------------ 调度支持
    def _enqueue(self, task_id: str) -> None:
        if self.scheduler is not None:
            self.scheduler.enqueue(task_id)

    def next_runnable_step(self, task_id: str) -> dict[str, Any] | None:
        """返回下一个依赖满足且可运行的步骤；必要时把 PENDING 提升为 READY。"""
        with self._lock:
            with self._tx() as conn:
                task = self._get_task_in_conn(conn, task_id)
                steps = task["steps"]
                succeeded = {
                    step["step_id"]
                    for step in steps
                    if step["status"] in {"SUCCEEDED", "SKIPPED"}
                }
                for step in steps:
                    if step["status"] in {"READY", "PENDING"} and all(
                        dep in succeeded for dep in step["depends_on"]
                    ):
                        if step["status"] == "PENDING":
                            assert_step_transition("PENDING", "READY")
                            conn.execute(
                                "UPDATE task_steps SET status = 'READY', updated_at = ? WHERE id = ?",
                                (utc_now(), step["step_id"]),
                            )
                            self._append_event(
                                conn,
                                task_id,
                                "STEP_READY",
                                f"步骤 {step['step_index'] + 1} 已就绪",
                                step_id=step["step_id"],
                            )
                            step["status"] = "READY"
                        return step
                return None

    def mark_task_running(self, task_id: str) -> None:
        with self._lock:
            with self._tx() as conn:
                task = self._get_task_in_conn(conn, task_id)
                if task["status"] == "RUNNING":
                    return
                assert_task_transition(task["status"], "RUNNING")
                now = utc_now()
                conn.execute(
                    "UPDATE tasks SET status = 'RUNNING', started_at = COALESCE(started_at, ?), updated_at = ? WHERE id = ?",
                    (now, now, task_id),
                )
                self._append_event(conn, task_id, "TASK_RUNNING", "任务开始执行")

    def mark_step_running(self, task_id: str, step_id: str) -> dict[str, Any]:
        with self._lock:
            with self._tx() as conn:
                step_row = conn.execute("SELECT * FROM task_steps WHERE id = ?", (step_id,)).fetchone()
                if step_row is None:
                    raise AppError(404, "STEP_NOT_FOUND", step_id)
                assert_step_transition(step_row["status"], "RUNNING")
                now = utc_now()
                conn.execute(
                    """
                    UPDATE task_steps
                    SET status = 'RUNNING', attempt_count = attempt_count + 1,
                        started_at = COALESCE(started_at, ?), updated_at = ?
                    WHERE id = ?
                    """,
                    (now, now, step_id),
                )
                self._append_event(
                    conn,
                    task_id,
                    "STEP_STARTED",
                    f"步骤 {step_row['step_index'] + 1} 开始执行",
                    step_id=step_id,
                )
                row = conn.execute("SELECT * FROM task_steps WHERE id = ?", (step_id,)).fetchone()
                return _step_from_row(row)

    def mark_step_succeeded(
        self, task_id: str, step_id: str, output: dict[str, Any] | None
    ) -> None:
        with self._lock:
            with self._tx() as conn:
                step_row = conn.execute("SELECT * FROM task_steps WHERE id = ?", (step_id,)).fetchone()
                if step_row is None:
                    raise AppError(404, "STEP_NOT_FOUND", step_id)
                assert_step_transition(step_row["status"], "SUCCEEDED")
                now = utc_now()
                token = extract_external_token(output)
                conn.execute(
                    """
                    UPDATE task_steps
                    SET status = 'SUCCEEDED', output_json = ?, external_token = ?,
                        error_code = NULL, error_message = NULL, finished_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        _dump_json(output) if output is not None else None,
                        token,
                        now,
                        now,
                        step_id,
                    ),
                )
                self._append_event(
                    conn,
                    task_id,
                    "STEP_SUCCEEDED",
                    f"步骤 {step_row['step_index'] + 1} 执行成功",
                    step_id=step_id,
                    details=output,
                )

    def mark_step_failed(
        self,
        task_id: str,
        step_id: str,
        error_code: str,
        error_message: str,
        *,
        retryable: bool = False,
    ) -> str:
        """标记步骤失败；可重试时进入 RETRY_WAIT。返回新状态。"""
        with self._lock:
            with self._tx() as conn:
                step_row = conn.execute("SELECT * FROM task_steps WHERE id = ?", (step_id,)).fetchone()
                if step_row is None:
                    raise AppError(404, "STEP_NOT_FOUND", step_id)
                attempts = int(step_row["attempt_count"])
                max_attempts = int(step_row["max_attempts"])
                target = "RETRY_WAIT" if retryable and attempts < max_attempts else "FAILED"
                assert_step_transition(step_row["status"], target)
                now = utc_now()
                # 重试到期时间落库：服务重启后由维护扫描继续，不再依赖进程内 Timer。
                retry_due = due_at(attempts) if target == "RETRY_WAIT" else None
                conn.execute(
                    """
                    UPDATE task_steps
                    SET status = ?, error_code = ?, error_message = ?, retry_due_at = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (target, error_code, error_message, retry_due, now, step_id),
                )
                if target == "FAILED":
                    conn.execute(
                        "UPDATE task_steps SET finished_at = ? WHERE id = ?", (now, step_id)
                    )
                self._append_event(
                    conn,
                    task_id,
                    "STEP_RETRY_WAIT" if target == "RETRY_WAIT" else "STEP_FAILED",
                    f"步骤 {step_row['step_index'] + 1}: {error_message}",
                    step_id=step_id,
                    level="WARNING",
                    details={
                        "error_code": error_code,
                        "attempt": attempts,
                        "max_attempts": max_attempts,
                        "retry_due_at": retry_due,
                    },
                )
                return target

    def mark_step_unknown(
        self,
        task_id: str,
        step_id: str,
        message: str,
        *,
        external_token: str | None = None,
    ) -> None:
        with self._lock:
            with self._tx() as conn:
                step_row = conn.execute("SELECT * FROM task_steps WHERE id = ?", (step_id,)).fetchone()
                if step_row is None:
                    raise AppError(404, "STEP_NOT_FOUND", step_id)
                assert_step_transition(step_row["status"], "UNKNOWN_OUTCOME")
                conn.execute(
                    """
                    UPDATE task_steps
                    SET status = 'UNKNOWN_OUTCOME', error_code = 'UNKNOWN_EXECUTION_OUTCOME',
                        error_message = ?, external_token = COALESCE(?, external_token),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (message, external_token, utc_now(), step_id),
                )
                self._append_event(
                    conn,
                    task_id,
                    "STEP_UNKNOWN_OUTCOME",
                    message,
                    step_id=step_id,
                    level="ERROR",
                )

    def mark_task_succeeded(self, task_id: str) -> None:
        with self._lock:
            with self._tx() as conn:
                task = self._get_task_in_conn(conn, task_id)
                if task["status"] == "SUCCEEDED":
                    return
                assert_task_transition(task["status"], "SUCCEEDED")
                now = utc_now()
                conn.execute(
                    "UPDATE tasks SET status = 'SUCCEEDED', error_code = NULL, error_message = NULL, finished_at = ?, updated_at = ? WHERE id = ?",
                    (now, now, task_id),
                )
                self._append_event(conn, task_id, "TASK_SUCCEEDED", "任务执行成功")

    def fail_task(self, task_id: str, error_code: str, error_message: str) -> None:
        with self._lock:
            with self._tx() as conn:
                task = self._get_task_in_conn(conn, task_id)
                if task["status"] in {"FAILED", "CANCELLED", "SUCCEEDED"}:
                    return
                assert_task_transition(task["status"], "FAILED")
                now = utc_now()
                conn.execute(
                    "UPDATE tasks SET status = 'FAILED', error_code = ?, error_message = ?, finished_at = ?, updated_at = ? WHERE id = ?",
                    (error_code, error_message, now, now, task_id),
                )
                self._append_event(
                    conn,
                    task_id,
                    "TASK_FAILED",
                    error_message,
                    level="ERROR",
                    details={"error_code": error_code},
                )

    def mark_needs_reconciliation(self, task_id: str, message: str) -> None:
        with self._lock:
            with self._tx() as conn:
                task = self._get_task_in_conn(conn, task_id)
                if task["status"] == "NEEDS_RECONCILIATION":
                    return
                assert_task_transition(task["status"], "NEEDS_RECONCILIATION")
                now = utc_now()
                conn.execute(
                    "UPDATE tasks SET status = 'NEEDS_RECONCILIATION', error_code = 'UNKNOWN_EXECUTION_OUTCOME', error_message = ?, finished_at = ?, updated_at = ? WHERE id = ?",
                    (message, now, now, task_id),
                )
                self._append_event(
                    conn,
                    task_id,
                    "TASK_NEEDS_RECONCILIATION",
                    message,
                    level="ERROR",
                )

    def promote_retry_wait(self, task_id: str, step_id: str) -> None:
        with self._lock:
            with self._tx() as conn:
                step_row = conn.execute("SELECT * FROM task_steps WHERE id = ?", (step_id,)).fetchone()
                if step_row is None or step_row["status"] != "RETRY_WAIT":
                    return
                assert_step_transition("RETRY_WAIT", "READY")
                conn.execute(
                    "UPDATE task_steps SET status = 'READY', retry_due_at = NULL, updated_at = ? WHERE id = ?",
                    (utc_now(), step_id),
                )
                self._append_event(
                    conn, task_id, "STEP_RETRY_SCHEDULED", "步骤重试已排队", step_id=step_id
                )
        self._enqueue(task_id)

    # ------------------------------------------------------------------ 执行加固
    def due_retry_steps(self, *, limit: int = 100) -> list[dict[str, Any]]:
        """返回到期的 RETRY_WAIT 步骤（含旧库 retry_due_at 为 NULL 的行）。"""
        limit = max(1, min(int(limit), 500))
        with self._read() as conn:
            rows = conn.execute(
                """
                SELECT id, task_id, step_index, retry_due_at
                FROM task_steps
                WHERE status = 'RETRY_WAIT'
                  AND (retry_due_at IS NULL OR retry_due_at <= ?)
                ORDER BY retry_due_at ASC
                LIMIT ?
                """,
                (utc_now(), limit),
            ).fetchall()
        return [
            {
                "step_id": row["id"],
                "task_id": row["task_id"],
                "step_index": row["step_index"],
                "retry_due_at": row["retry_due_at"],
            }
            for row in rows
        ]

    def find_succeeded_by_idempotency(
        self,
        key: str | None,
        step_type: str,
        *,
        exclude_task_id: str | None = None,
    ) -> dict[str, Any] | None:
        """查找同一幂等键的已完成步骤输出，避免重复提交外部副作用。"""
        if not key:
            return None
        clauses = [
            "status = 'SUCCEEDED'",
            "output_json IS NOT NULL",
            "idempotency_key = ?",
            "step_type = ?",
            "compensated = 0",
        ]
        params: list[Any] = [key, step_type]
        if exclude_task_id:
            clauses.append("task_id != ?")
            params.append(exclude_task_id)
        sql = (
            "SELECT id, task_id, output_json, external_token FROM task_steps WHERE "
            + " AND ".join(clauses)
            + " ORDER BY updated_at DESC LIMIT 1"
        )
        with self._read() as conn:
            row = conn.execute(sql, params).fetchone()
        if row is None:
            return None
        return {
            "task_id": row["task_id"],
            "step_id": row["id"],
            "output": _load_json(row["output_json"], None),
            "external_token": row["external_token"],
        }

    def find_succeeded_by_token(
        self,
        token: str | None,
        *,
        step_type: str | None = None,
        exclude_task_id: str | None = None,
    ) -> dict[str, Any] | None:
        """按外部副作用 token 查找已完成步骤（任务级幂等键缺失时的兜底）。"""
        if not token:
            return None
        clauses = [
            "status = 'SUCCEEDED'",
            "output_json IS NOT NULL",
            "external_token = ?",
            "compensated = 0",
        ]
        params: list[Any] = [token]
        if step_type:
            clauses.append("step_type = ?")
            params.append(step_type)
        if exclude_task_id:
            clauses.append("task_id != ?")
            params.append(exclude_task_id)
        sql = (
            "SELECT id, task_id, output_json, external_token FROM task_steps WHERE "
            + " AND ".join(clauses)
            + " ORDER BY updated_at DESC LIMIT 1"
        )
        with self._read() as conn:
            row = conn.execute(sql, params).fetchone()
        if row is None:
            return None
        return {
            "task_id": row["task_id"],
            "step_id": row["id"],
            "output": _load_json(row["output_json"], None),
            "external_token": row["external_token"],
        }

    def mark_step_idempotent_hit(
        self,
        task_id: str,
        step_id: str,
        output: dict[str, Any] | None,
        *,
        source_task_id: str,
        source_step_id: str,
        token: str | None = None,
    ) -> None:
        """不调用外部系统，直接复用已完成步骤的输出。"""
        with self._lock:
            with self._tx() as conn:
                step_row = conn.execute("SELECT * FROM task_steps WHERE id = ?", (step_id,)).fetchone()
                if step_row is None:
                    raise AppError(404, "STEP_NOT_FOUND", step_id)
                assert_step_transition(step_row["status"], "SUCCEEDED")
                now = utc_now()
                resolved_token = extract_external_token(output) or token
                conn.execute(
                    """
                    UPDATE task_steps
                    SET status = 'SUCCEEDED', output_json = ?, external_token = ?,
                        retry_due_at = NULL, error_code = NULL, error_message = NULL,
                        finished_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        _dump_json(output) if output is not None else None,
                        resolved_token,
                        now,
                        now,
                        step_id,
                    ),
                )
                self._append_event(
                    conn,
                    task_id,
                    "STEP_IDEMPOTENT_HIT",
                    f"步骤 {step_row['step_index'] + 1} 复用已有外部执行结果",
                    step_id=step_id,
                    details={
                        "source_task_id": source_task_id,
                        "source_step_id": source_step_id,
                        "external_token": resolved_token,
                    },
                )

    def mark_step_compensated(
        self, task_id: str, step_id: str, *, ok: bool, message: str
    ) -> None:
        """记录补偿结果；不改变步骤状态，只写补偿标记与事件。"""
        with self._lock:
            with self._tx() as conn:
                row = conn.execute(
                    "SELECT step_index, compensated FROM task_steps WHERE id = ?", (step_id,)
                ).fetchone()
                if row is None:
                    raise AppError(404, "STEP_NOT_FOUND", step_id)
                conn.execute(
                    "UPDATE task_steps SET compensated = ?, updated_at = ? WHERE id = ?",
                    (1 if ok else 0, utc_now(), step_id),
                )
                self._append_event(
                    conn,
                    task_id,
                    "COMPENSATION_SUCCEEDED" if ok else "COMPENSATION_FAILED",
                    message,
                    step_id=step_id,
                    level="INFO" if ok else "WARNING",
                )

    def list_reconciliation_tasks(self, *, limit: int = 50) -> list[str]:
        with self._read() as conn:
            rows = conn.execute(
                "SELECT id FROM tasks WHERE status = 'NEEDS_RECONCILIATION' ORDER BY updated_at ASC LIMIT ?",
                (max(1, min(int(limit), 200)),),
            ).fetchall()
        return [row["id"] for row in rows]

    def reconcile_step_success(
        self, task_id: str, step_id: str, output: dict[str, Any], message: str
    ) -> None:
        """对账确认外部副作用成功：补写输出并让任务继续。"""
        with self._lock:
            with self._tx() as conn:
                step_row = conn.execute("SELECT * FROM task_steps WHERE id = ?", (step_id,)).fetchone()
                if step_row is None:
                    raise AppError(404, "STEP_NOT_FOUND", step_id)
                if step_row["status"] != "UNKNOWN_OUTCOME":
                    return
                assert_step_transition("UNKNOWN_OUTCOME", "SUCCEEDED")
                now = utc_now()
                token = extract_external_token(output) or (
                    step_row["external_token"] if "external_token" in step_row.keys() else None
                )
                conn.execute(
                    """
                    UPDATE task_steps
                    SET status = 'SUCCEEDED', output_json = ?, external_token = ?,
                        error_code = NULL, error_message = NULL, finished_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (_dump_json(output), token, now, now, step_id),
                )
                self._append_event(
                    conn, task_id, "STEP_RECONCILED", message, step_id=step_id, details=output
                )
                pending_unknown = conn.execute(
                    "SELECT COUNT(*) AS n FROM task_steps WHERE task_id = ? AND status = 'UNKNOWN_OUTCOME'",
                    (task_id,),
                ).fetchone()["n"]
                task_row = conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
                all_resolved = int(pending_unknown) == 0
                if all_resolved and task_row is not None and task_row["status"] == "NEEDS_RECONCILIATION":
                    assert_task_transition("NEEDS_RECONCILIATION", "QUEUED")
                    conn.execute(
                        """
                        UPDATE tasks
                        SET status = 'QUEUED', error_code = NULL, error_message = NULL,
                            finished_at = NULL, updated_at = ?
                        WHERE id = ?
                        """,
                        (now, task_id),
                    )
                    self._append_event(conn, task_id, "TASK_RECONCILED", message)
        if all_resolved:
            self._enqueue(task_id)

    def reconcile_step_failed(self, task_id: str, step_id: str, message: str) -> None:
        """对账确认外部副作用失败：步骤与任务收敛到 FAILED。"""
        with self._lock:
            with self._tx() as conn:
                step_row = conn.execute("SELECT * FROM task_steps WHERE id = ?", (step_id,)).fetchone()
                if step_row is None:
                    raise AppError(404, "STEP_NOT_FOUND", step_id)
                if step_row["status"] == "UNKNOWN_OUTCOME":
                    assert_step_transition("UNKNOWN_OUTCOME", "FAILED")
                    conn.execute(
                        """
                        UPDATE task_steps
                        SET status = 'FAILED', error_code = 'EXTERNAL_EXECUTION_FAILED',
                            error_message = ?, finished_at = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (message, utc_now(), utc_now(), step_id),
                    )
                self._append_event(
                    conn, task_id, "STEP_RECONCILED_FAILED", message, step_id=step_id, level="ERROR"
                )
                task_row = conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
                if task_row is not None and task_row["status"] == "NEEDS_RECONCILIATION":
                    assert_task_transition("NEEDS_RECONCILIATION", "FAILED")
                    conn.execute(
                        """
                        UPDATE tasks
                        SET status = 'FAILED', error_code = 'EXTERNAL_EXECUTION_FAILED',
                            error_message = ?, finished_at = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (message, utc_now(), utc_now(), task_id),
                    )
                    self._append_event(conn, task_id, "TASK_FAILED", message, level="ERROR")

    def task_progress(self, task_id: str) -> tuple[bool, bool]:
        """返回 (全部完成, 存在失败依赖)。"""
        with self._read() as conn:
            task = self._get_task_in_conn(conn, task_id)
        steps = task["steps"]
        if not steps:
            return True, False
        if any(step["status"] in {"FAILED", "UNKNOWN_OUTCOME"} for step in steps):
            return False, True
        return all(step_is_terminal(step["status"]) for step in steps), False

    def cancel_if_requested(self, task_id: str) -> bool:
        """调度器执行前检查取消标记。"""
        with self._read() as conn:
            row = conn.execute("SELECT cancel_requested, status FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            return True
        return bool(row["cancel_requested"]) or row["status"] == "CANCELLED"

    # ------------------------------------------------------------------ 恢复
    def recover(self) -> dict[str, int]:
        """启动恢复：区分可确认/不可确认状态，禁止 RUNNING 全量重置。"""
        stats = {
            "running": 0,
            "reconciled": 0,
            "validating": 0,
            "queued": 0,
            "retry_due": 0,
        }
        with self._lock:
            with self._read() as conn:
                stats["retry_due"] = len(self.due_retry_steps())
                running = [
                    row["id"]
                    for row in conn.execute("SELECT id FROM tasks WHERE status = 'RUNNING'").fetchall()
                ]
                validating = [
                    row["id"]
                    for row in conn.execute("SELECT id FROM tasks WHERE status = 'VALIDATING'").fetchall()
                ]
                queued = [
                    row["id"]
                    for row in conn.execute("SELECT id FROM tasks WHERE status = 'QUEUED'").fetchall()
                ]
        stats["running"] = len(running)
        stats["validating"] = len(validating)
        stats["queued"] = len(queued)
        for task_id in running:
            with self._tx() as conn:
                steps = conn.execute(
                    "SELECT id FROM task_steps WHERE task_id = ? AND status = 'RUNNING'",
                    (task_id,),
                ).fetchall()
                now = utc_now()
                for step in steps:
                    assert_step_transition("RUNNING", "UNKNOWN_OUTCOME")
                    conn.execute(
                        """
                        UPDATE task_steps
                        SET status = 'UNKNOWN_OUTCOME',
                            error_code = 'UNKNOWN_EXECUTION_OUTCOME',
                            error_message = '服务重启时步骤仍在执行，结果未知',
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (now, step["id"]),
                    )
                    self._append_event(
                        conn,
                        task_id,
                        "STEP_UNKNOWN_OUTCOME",
                        "服务重启：步骤执行结果未知，需人工核对",
                        step_id=step["id"],
                        level="ERROR",
                    )
                task_row = conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
                if task_row and task_row["status"] == "RUNNING":
                    assert_task_transition("RUNNING", "NEEDS_RECONCILIATION")
                    conn.execute(
                        "UPDATE tasks SET status = 'NEEDS_RECONCILIATION', error_code = 'UNKNOWN_EXECUTION_OUTCOME', error_message = '服务重启，执行结果需人工核对', finished_at = ?, updated_at = ? WHERE id = ?",
                        (now, now, task_id),
                    )
                    self._append_event(
                        conn,
                        task_id,
                        "TASK_NEEDS_RECONCILIATION",
                        "服务重启：任务状态需人工核对",
                        level="ERROR",
                    )
                    stats["reconciled"] += 1
        for task_id in validating:
            try:
                self.fail_task(task_id, "INTERRUPTED", "服务重启时任务正在校验，已标记失败")
            except InvalidTransition:
                pass
        for task_id in queued:
            self._enqueue(task_id)
        return stats
