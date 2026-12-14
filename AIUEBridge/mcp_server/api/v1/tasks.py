"""v1 任务路由。HTTP handler 只做参数校验与短事务，不执行长任务。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Query, Request

from api.v1.errors import request_id_of
from api.v1.http_utils import ok
from api.v1.services import V1Services
from observability.errors import AppError
from security.enterprise import project_visible, scope_from_request
from tasks.models import CancelRequest, TaskCreateRequest, TaskReviseRequest


def _scope_kwargs(request: Request) -> dict:
    scope = scope_from_request(request)
    if scope is None:
        return {}
    return {"project_codes": list(scope.projects), "include_unscoped": scope.include_unscoped}


def _visible_task(task: dict, request: Request) -> dict:
    scope = scope_from_request(request)
    if scope is not None and not project_visible(task.get("enterprise_project_code"), scope):
        raise AppError(404, "TASK_NOT_FOUND", f"任务不存在: {task.get('task_id')}")
    return task


_COMFY_STEP_TYPES = frozenset({"workflow", "comfyui", "comfyui_text2img", "comfyui_image2image"})
_ZERO_PROGRESS_STATUSES = frozenset({"DRAFT", "VALIDATING", "QUEUED"})


def _parse_ts(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _elapsed_seconds(start: Any, end: Any = None) -> float | None:
    start_dt = _parse_ts(start)
    if start_dt is None:
        return None
    end_dt = _parse_ts(end) if end else datetime.now(timezone.utc)
    if end_dt is None:
        return None
    return round(max(0.0, (end_dt - start_dt).total_seconds()), 1)


def _backend_progress(services: V1Services, task_id: str, step: dict | None) -> tuple[str | None, dict | None]:
    """按当前运行步骤推断后端，并附上该后端的原生进度。"""
    if step is None:
        return None, None
    step_type = str(step.get("step_type") or "")
    if step_type in _COMFY_STEP_TYPES:
        adapter = getattr(services, "comfyui", None)
        if adapter is None:
            return "comfyui", None
        return "comfyui", adapter.progress_for_task(task_id)
    if step_type.startswith("blender"):
        client = getattr(services, "blender", None)
        if client is None:
            return "blender", None
        return "blender", client.job_progress(task_id)
    return None, None


def _progress_payload(task: dict, services: V1Services) -> dict:
    steps = task.get("steps") or []
    total = len(steps)
    completed = sum(1 for item in steps if item.get("status") in {"SUCCEEDED", "SKIPPED"})
    running = next((item for item in steps if item.get("status") == "RUNNING"), None)
    status = str(task.get("status") or "")

    backend, backend_detail = _backend_progress(services, str(task.get("task_id")), running)
    percent = 0.0
    indeterminate = running is not None
    if total:
        fraction = 0.0
        running_percent = (backend_detail or {}).get("percent")
        if isinstance(running_percent, (int, float)):
            fraction = max(0.0, min(1.0, float(running_percent) / 100.0))
            indeterminate = False
        percent = round((completed + fraction) / total * 100.0, 1)
    if status == "SUCCEEDED":
        percent = 100.0
        indeterminate = False
    elif status in _ZERO_PROGRESS_STATUSES:
        percent = 0.0
        indeterminate = False

    current_step = None
    if running is not None:
        current_step = {
            "step_id": running.get("step_id"),
            "step_type": running.get("step_type"),
            "status": running.get("status"),
            "started_at": running.get("started_at"),
            "elapsed_seconds": _elapsed_seconds(running.get("started_at")),
            "timeout_seconds": running.get("timeout_seconds"),
        }

    finished_at = task.get("finished_at")
    if not finished_at and status in {
        "SUCCEEDED",
        "FAILED",
        "CANCELLED",
        "NEEDS_RECONCILIATION",
    }:
        finished_at = task.get("updated_at")

    return {
        "task_id": task.get("task_id"),
        "status": status,
        "percent": percent,
        "indeterminate": indeterminate,
        "steps_total": total,
        "steps_completed": completed,
        "current_step": current_step,
        "backend": backend,
        "backend_progress": backend_detail,
        "created_at": task.get("created_at"),
        "started_at": task.get("started_at"),
        "updated_at": task.get("updated_at"),
        "finished_at": finished_at,
        "elapsed_seconds": _elapsed_seconds(task.get("started_at"), finished_at),
        "status_url": f"/api/v1/tasks/{task.get('task_id')}",
        "progress_url": f"/api/v1/tasks/{task.get('task_id')}/progress",
    }


def build_router(services: V1Services) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["tasks"])

    @router.post("/tasks")
    async def create_task(body: TaskCreateRequest, request: Request):
        task, deduplicated = services.tasks.create(
            body, request_id=request_id_of(request)
        )
        payload = dict(task)
        payload["deduplicated"] = deduplicated
        payload["status_url"] = f"/api/v1/tasks/{payload['task_id']}"
        if payload.get("status") == "QUEUED":
            payload["queue_position"] = "pending"
        return ok(payload, status_code=200 if deduplicated else 201)

    @router.get("/tasks")
    async def list_tasks(
        request: Request,
        status: str | None = Query(default=None),
        workflow_id: str | None = Query(default=None),
        session_id: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ):
        return ok(
            services.tasks.list_tasks(
                status=status,
                workflow_id=workflow_id,
                session_id=session_id,
                limit=limit,
                offset=offset,
                **_scope_kwargs(request),
            )
        )

    @router.get("/tasks/{task_id}")
    async def get_task(task_id: str, request: Request):
        return ok(_visible_task(services.tasks.get(task_id), request))

    @router.get("/tasks/{task_id}/progress")
    def task_progress(task_id: str, request: Request):
        """任务级进度：步骤百分比 + 当前步骤 + ComfyUI/Blender 原生进度。"""
        task = _visible_task(services.tasks.get(task_id), request)
        return ok(_progress_payload(task, services))

    @router.get("/tasks/{task_id}/events")
    async def task_events(
        task_id: str,
        request: Request,
        after_id: int = Query(default=0, ge=0),
        limit: int = Query(default=100, ge=1, le=500),
    ):
        _visible_task(services.tasks.get(task_id), request)
        items = services.tasks.events(task_id, after_id=after_id, limit=limit)
        return ok({"items": items, "total": len(items), "after_id": after_id})

    @router.get("/tasks/{task_id}/report")
    async def task_report(task_id: str, request: Request):
        _visible_task(services.tasks.get(task_id), request)
        report = services.tasks.report(task_id)
        report["assets"] = services.assets.summary_for_task(task_id)
        return ok(report)

    @router.post("/tasks/{task_id}/approve-plan")
    async def approve_plan(task_id: str, request: Request):
        task = services.tasks.approve_plan(task_id, request_id=request_id_of(request))
        return ok(task)

    @router.post("/tasks/{task_id}/revise-plan")
    async def revise_plan(task_id: str, body: TaskReviseRequest, request: Request):
        task = services.tasks.revise_plan(
            task_id, body, request_id=request_id_of(request)
        )
        return ok(task)

    @router.post("/tasks/{task_id}/cancel")
    async def cancel_task(task_id: str, request: Request, body: CancelRequest | None = None):
        reason = body.reason if body else None
        task = services.tasks.cancel(task_id, reason)
        return ok(task)

    @router.post("/tasks/{task_id}/retry")
    async def retry_task(task_id: str, request: Request):
        task = services.tasks.retry_task(task_id, request_id=request_id_of(request))
        return ok(task, status_code=201)

    @router.post("/tasks/{task_id}/steps/{step_id}/retry")
    async def retry_step(task_id: str, step_id: str, request: Request):
        task = services.tasks.retry_step(
            task_id, step_id, request_id=request_id_of(request)
        )
        return ok(task, status_code=202)

    return router
