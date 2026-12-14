"""Blender 桥接状态与调试路由。

- GET  /api/v1/blender/status  探测版本与工作目录（健康检查用）
- GET  /api/v1/blender/ops     暴露可用 op 与默认参数（前端/Agent 参考）
- POST /api/v1/blender/run     同步执行一次（仅本机，调试用，不入队列）
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from adapters.blender import contract
from adapters.blender.client import BlenderError
from adapters.blender.live_client import LiveBlenderError
from adapters.blender.live_contract import LiveContractError
from api.v1.http_utils import ok, require_loopback
from api.v1.services import V1Services
from assets.studio_query import StudioAssets, guard_project
from observability.errors import AppError
from security.enterprise import scope_from_request


class BlenderRunRequest(BaseModel):
    op: str = Field(..., max_length=32)
    params: dict[str, Any] = Field(default_factory=dict)
    task_id: str | None = Field(default=None, max_length=100)
    timeout_seconds: float | None = Field(default=None, gt=0, le=3600)


class BlenderSceneRequest(BaseModel):
    open_gui: bool = True
    scene_name: str | None = Field(default=None, max_length=120)


class BlenderLiveApplyRequest(BaseModel):
    op: str = Field(..., max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: float | None = Field(default=None, gt=0, le=3600)


_IMPORT_FORMATS = frozenset({"GLB", "GLTF", "FBX", "OBJ"})


def _launch_blender_gui(blender_path: str, scene_path: Path) -> dict[str, Any]:
    """在交互桌面打开已保存的 `.blend`；服务只启动进程，不等待退出。"""
    if not scene_path.is_file():
        raise AppError(500, "BLENDER_SCENE_MISSING", "Blender 场景文件不存在")
    argv = [blender_path, str(scene_path)]
    if sys.platform == "win32":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
        proc = subprocess.Popen(
            argv,
            creationflags=flags,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        proc = subprocess.Popen(
            argv,
            start_new_session=True,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    return {"launched": True, "pid": proc.pid, "argv": argv}


def _require_client(services: V1Services):
    client = services.blender
    if client is None:
        raise AppError(
            503,
            "BLENDER_NOT_FOUND",
            "Blender 执行器未注册（检查 BLENDER_PATH 配置）",
        )
    return client


def build_router(services: V1Services) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["blender"])
    config = services.config
    work_root = Path(config.data_root) / "blender"

    @router.get("/blender/status")
    async def blender_status():
        live = None
        live_client = getattr(services, "blender_live", None)
        if live_client is not None:
            live = await asyncio.to_thread(live_client.probe)
        if services.blender is None:
            return ok(
                {
                    "configured": False,
                    "ok": False,
                    "path": None,
                    "work_root": str(work_root),
                    "live": live,
                }
            )
        probe = await asyncio.to_thread(services.blender.probe)
        return ok(
            {
                "configured": True,
                "path": services.blender.blender_path,
                "work_root": str(work_root),
                "max_concurrency": services.blender.max_concurrency,
                "gpu_enabled": bool(config.blender_gpu_enabled),
                "live": live,
                **probe,
            }
        )

    @router.get("/blender/ops")
    async def blender_ops():
        from adapters.blender.executor import BlenderExecutor

        return ok(
            {
                "ops": sorted(contract.OPS),
                "step_types": sorted(BlenderExecutor.STEP_TYPES),
                "tri_budget_default": list(contract.DEFAULT_LOD_TRI_BUDGET),
                "tri_budget_max": contract.MAX_TRI_BUDGET,
                "export_formats": dict(contract.EXPORT_FORMATS),
                "fbx_preset": contract.ue_fbx_kwargs(),
                "version_range": [list(item) for item in contract.SUPPORTED_VERSION_RANGE],
            }
        )

    @router.get("/blender/tasks/{task_id}/progress")
    def blender_task_progress(task_id: str):
        client = _require_client(services)
        progress = client.job_progress(task_id)
        if progress is None:
            raise AppError(
                404,
                "BLENDER_JOB_NOT_FOUND",
                f"未找到 Blender 作业: {task_id}",
                details={"hint": "作业记录仅保存在当前进程内，服务重启后不可查询"},
            )
        return ok(progress)

    @router.post("/blender/run")
    async def blender_run(body: BlenderRunRequest, request: Request):
        require_loopback(request)
        client = _require_client(services)
        try:
            result = await asyncio.to_thread(
                client.run,
                op=body.op,
                task_id=body.task_id,
                timeout=body.timeout_seconds,
                params=body.params,
            )
        except contract.ContractError as exc:
            raise AppError(400, exc.code, exc.message) from exc
        except BlenderError as exc:
            status = 503 if exc.code == "BLENDER_NOT_FOUND" else 422
            raise AppError(
                status,
                exc.code,
                exc.message,
                details={
                    "retryable": exc.retryable,
                    "partial_outputs_possible": exc.partial_outputs_possible,
                    **exc.details,
                },
            ) from exc
        return ok({"result": result})

    @router.post("/blender/assets/{asset_id}/scene")
    async def blender_asset_scene(
        asset_id: str, body: BlenderSceneRequest, request: Request
    ):
        """把资产当前版本导入 Blender 场景，保存 `.blend` 并可选打开 GUI。"""
        require_loopback(request)
        client = _require_client(services)
        detail = StudioAssets(services.assets, services.db).detail(asset_id)
        guard_project(detail["asset"].get("project_code"), scope_from_request(request))
        asset = detail["asset"]
        if str(asset.get("asset_type") or "").upper() != "MODEL":
            raise AppError(
                415,
                "UNSUPPORTED_ASSET_TYPE",
                "只有三维模型资产可以导入 Blender 场景",
                details={"asset_id": asset_id},
            )
        source_path, version = services.assets.current_import_file(asset_id)
        fmt = str(version.get("format") or "").upper()
        if fmt not in _IMPORT_FORMATS:
            raise AppError(
                415,
                "UNSUPPORTED_ASSET_FORMAT",
                f"{fmt or '未知格式'} 不能直接导入 Blender 场景",
                details={"asset_id": asset_id, "format": fmt},
            )
        task_id = "T-BLENDER-" + uuid.uuid4().hex[:10].upper()
        scene_name = (body.scene_name or asset.get("logical_name") or source_path.stem).strip()
        try:
            result = await asyncio.to_thread(
                client.run,
                op="import",
                task_id=task_id,
                params={
                    "source_path": str(source_path),
                    "save_blend": True,
                    "scene_name": scene_name,
                },
            )
        except contract.ContractError as exc:
            raise AppError(400, exc.code, exc.message) from exc
        except BlenderError as exc:
            status = 503 if exc.code == "BLENDER_NOT_FOUND" else 422
            raise AppError(
                status,
                exc.code,
                exc.message,
                details={
                    "retryable": exc.retryable,
                    "partial_outputs_possible": exc.partial_outputs_possible,
                    **exc.details,
                },
            ) from exc

        scene_output = next(
            (
                item
                for item in result.get("outputs") or []
                if isinstance(item, dict) and item.get("kind") == "SCENE"
            ),
            None,
        )
        scene_path = Path(str((scene_output or {}).get("stored_path") or ""))
        launch = None
        if body.open_gui:
            try:
                launch = await asyncio.to_thread(
                    _launch_blender_gui, str(client.blender_path), scene_path
                )
            except OSError as exc:
                raise AppError(
                    500,
                    "BLENDER_GUI_LAUNCH_FAILED",
                    f"场景已保存，但无法打开 Blender 界面: {exc}",
                    details={"scene_path": str(scene_path)},
                ) from exc
        return ok(
            {
                "asset_id": asset_id,
                "task_id": task_id,
                "source_path": str(source_path),
                "scene_path": str(scene_path),
                "launched": bool(launch),
                "launch": launch,
                "result": result,
            }
        )

    def _require_live():
        client = getattr(services, "blender_live", None)
        if client is None:
            raise AppError(
                503,
                "LIVE_NOT_CONFIGURED",
                "Blender 实时桥客户端未初始化（检查 BLENDER_LIVE_* 配置）",
            )
        return client

    @router.get("/blender/live/status")
    async def blender_live_status():
        client = _require_live()
        probe = await asyncio.to_thread(client.probe)
        return ok({**probe, "accepts_exec": bool(getattr(client, "allow_exec", False))})

    @router.get("/blender/live/scene")
    async def blender_live_scene(
        object_name: str | None = None,
        name_filter: str = "",
        limit: int = 200,
    ):
        client = _require_live()
        try:
            if object_name:
                data = await asyncio.to_thread(client.object_info, object_name)
            else:
                data = await asyncio.to_thread(
                    client.scene_info,
                    name_filter=name_filter,
                    limit=max(1, min(int(limit), 2000)),
                )
        except LiveBlenderError as exc:
            raise AppError(503, exc.code, exc.message, details=exc.details) from exc
        except LiveContractError as exc:
            raise AppError(400, exc.code, exc.message, details=exc.details) from exc
        return ok({"scene": data})

    @router.post("/blender/live/apply")
    async def blender_live_apply(body: BlenderLiveApplyRequest, request: Request):
        require_loopback(request)
        client = _require_live()
        try:
            result = await asyncio.to_thread(
                lambda: client.apply(body.op, body.params, timeout=body.timeout_seconds)
            )
        except LiveContractError as exc:
            raise AppError(400, exc.code, exc.message, details=exc.details) from exc
        except LiveBlenderError as exc:
            status = 503 if exc.code in {"BLENDER_LIVE_OFFLINE", "BLENDER_LIVE_TIMEOUT"} else 422
            raise AppError(
                status,
                exc.code,
                exc.message,
                details={"retryable": exc.retryable, **exc.details},
            ) from exc
        return ok({"result": result})

    return router
