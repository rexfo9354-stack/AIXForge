"""v1 ComfyUI 直连路由。

ComfyUI 自带 origin 校验（Host 与 Origin 不一致即 403），浏览器无法跨源直连，
因此这里同时提供：
- 请求-响应接口：提交 / 队列 / 历史 / 中断 / 取图
- 同源 WebSocket 代理：前端连 8080，由服务端转发到 8188，实时接收执行事件
"""

from __future__ import annotations

import asyncio
import json
import mimetypes
import urllib.parse
from pathlib import PurePosixPath
from typing import Any

import websockets
from fastapi import APIRouter, File, Query, Response, UploadFile, WebSocket
from pydantic import BaseModel, ConfigDict, Field

from adapters.comfyui import ComfyUIClient, ComfyUIUnavailable
from adapters.comfyui.client import WS_PROXY_CLIENT_ID
from api.v1.http_utils import ok, read_upload
from api.v1.services import V1Services
from assets.comfy_ingest import INGEST_MAX_BYTES, _ASSET_TYPES
from observability.errors import AppError


class PromptRequest(BaseModel):
    """API 格式工作流（ComfyUI 导出时选择 Save (API Format)）。"""

    workflow: dict[str, Any]
    client_id: str | None = Field(default=None, max_length=128)


class InterruptRequest(BaseModel):
    prompt_id: str | None = Field(default=None, max_length=128)


class IngestRequest(BaseModel):
    """ComfyUI 侧边栏资产卡片点击"入库"时提交的定位信息。"""

    model_config = ConfigDict(populate_by_name=True)

    filename: str = Field(min_length=1, max_length=512)
    subfolder: str = Field(default="", max_length=512)
    folder_type: str = Field(default="output", alias="type")


def _client(services: V1Services) -> ComfyUIClient:
    client = getattr(services.comfyui, "client", None)
    if client is None:
        raise ComfyUIUnavailable(
            "ComfyUI 客户端未初始化",
            details={"hint": "检查 comfyui_url 配置与启动日志"},
        )
    return client


def _ws_endpoint(base_url: str) -> str:
    parsed = urllib.parse.urlsplit(base_url)
    scheme = "wss" if parsed.scheme == "https" else "ws"
    path = (parsed.path or "").rstrip("/") + "/ws"
    query = urllib.parse.urlencode({"clientId": WS_PROXY_CLIENT_ID})
    return urllib.parse.urlunsplit((scheme, parsed.netloc, path, query, ""))


MAX_IMAGE_BYTES = 20 * 1024 * 1024


def build_router(services: V1Services) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["comfyui"])

    @router.get("/comfyui/input-images")
    def comfyui_input_images():
        return ok({"items": _client(services).input_images()})

    @router.post("/comfyui/input-images")
    async def comfyui_upload_input_image(file: UploadFile = File(...)):
        """把参考图上传到 ComfyUI input，返回工作流应使用的文件名。"""
        data = await read_upload(file, max_bytes=MAX_IMAGE_BYTES, label="image")
        detail = _client(services).upload_image(file.filename or "image.png", data)
        return ok(detail, status_code=201)

    @router.get("/comfyui/queue")
    def comfyui_queue():
        return ok(_client(services).queue())

    @router.post("/comfyui/prompt")
    def comfyui_submit(body: PromptRequest):
        workflow = body.workflow
        if not workflow:
            raise AppError(400, "INVALID_WORKFLOW", "workflow 不能为空")
        if "nodes" in workflow and "links" in workflow:
            raise AppError(
                400,
                "INVALID_WORKFLOW_FORMAT",
                "需要 API 格式工作流，请在 ComfyUI 中使用 Save (API Format) 导出",
            )
        return ok(_client(services).submit(workflow, client_id=body.client_id), status_code=202)

    @router.get("/comfyui/history/{prompt_id}")
    def comfyui_history(prompt_id: str):
        entry = _client(services).history(prompt_id)
        return ok({"prompt_id": prompt_id, "done": entry is not None, "entry": entry})

    @router.get("/comfyui/prompts/{prompt_id}/progress")
    def comfyui_prompt_progress(prompt_id: str):
        return ok(_client(services).progress(prompt_id))

    @router.get("/comfyui/tasks/{task_id}/progress")
    def comfyui_task_progress(task_id: str):
        adapter = getattr(services, "comfyui", None)
        if adapter is None:
            raise AppError(
                503,
                "COMFYUI_UNAVAILABLE",
                "ComfyUI 适配器未初始化",
                details={"hint": "检查 comfyui_url 配置与启动日志"},
            )
        progress = adapter.progress_for_task(task_id)
        if progress is None:
            raise AppError(
                404,
                "COMFYUI_PROMPT_NOT_FOUND",
                f"未找到任务对应的 ComfyUI prompt: {task_id}",
                details={"hint": "仅能查询当前进程内提交过的任务"},
            )
        return ok(progress)

    @router.post("/comfyui/interrupt")
    def comfyui_interrupt(body: InterruptRequest):
        return ok(_client(services).interrupt(prompt_id=body.prompt_id))

    @router.post("/comfyui/ingest")
    def comfyui_ingest(body: IngestRequest):
        """把 ComfyUI output 目录中的单个文件登记进资产库。"""
        folder_type = (body.folder_type or "output").strip().lower()
        if folder_type != "output":
            raise AppError(
                400,
                "INGEST_TYPE_UNSUPPORTED",
                "只允许入库 output 目录中的产出",
                details={"type": folder_type},
            )
        filename = body.filename.strip()
        subfolder = body.subfolder.strip().strip("/\\")
        parts = [filename, *subfolder.split("/")] if subfolder else [filename]
        for part in parts:
            if not part or part in {".", ".."} or "/" in part or "\\" in part:
                raise AppError(
                    400,
                    "INVALID_FILENAME",
                    "文件名不合法",
                    details={"filename": body.filename, "subfolder": body.subfolder},
                )
        asset_type = _ASSET_TYPES.get(PurePosixPath(filename).suffix.lower())
        if asset_type is None:
            raise AppError(
                400,
                "UNSUPPORTED_ASSET_TYPE",
                f"不支持入库的文件类型: {filename}",
                details={"filename": filename},
            )
        data = _client(services).view(filename, subfolder=subfolder, folder_type=folder_type)
        if len(data) > INGEST_MAX_BYTES:
            raise AppError(
                413,
                "FILE_TOO_LARGE",
                f"文件超过入库上限 {INGEST_MAX_BYTES} 字节",
                details={"size_bytes": len(data), "max_bytes": INGEST_MAX_BYTES},
            )
        detail = services.assets.import_bytes(
            filename=filename,
            data=data,
            asset_type=asset_type,
            logical_name=PurePosixPath(filename).stem.strip() or filename,
            source="COMFYUI",
            max_bytes=INGEST_MAX_BYTES,
            metadata={
                "filename": filename,
                "source_path": "comfyui://" + "/".join(
                    [part for part in [folder_type, subfolder, filename] if part]
                ),
                "comfyui_url": services.config.comfyui_url,
            },
        )
        return ok(
            {
                "asset_id": detail.get("asset_id"),
                "logical_name": detail.get("logical_name"),
                "asset_type": detail.get("asset_type"),
                "duplicate": bool(detail.get("duplicate")),
                "version": detail.get("version"),
                "size_bytes": detail.get("size_bytes"),
                "sha256": detail.get("sha256"),
                "asset_url": f"/studio/assets/{detail.get('asset_id')}",
            },
            status_code=200 if detail.get("duplicate") else 201,
        )

    @router.get("/comfyui/view")
    def comfyui_view(
        filename: str,
        subfolder: str = "",
        folder_type: str = Query(default="output", alias="type"),
    ):
        content = _client(services).view(filename, subfolder=subfolder, folder_type=folder_type)
        media_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        return Response(
            content=content,
            media_type=media_type,
            headers={"Cache-Control": "no-store"},
        )

    @router.websocket("/comfyui/ws")
    async def comfyui_ws(websocket: WebSocket) -> None:
        """同源 WS 代理：转发浏览器的订阅与 ComfyUI 的执行事件。"""
        await websocket.accept()
        try:
            upstream = await websockets.connect(
                _ws_endpoint(services.config.comfyui_url),
                open_timeout=5,
                max_size=None,
            )
        except Exception as exc:  # noqa: BLE001 - 上游不可达时只通知前端
            await websocket.send_text(
                json.dumps({"type": "proxy_error", "data": {"error": str(exc)}})
            )
            await websocket.close(code=1011)
            return

        async def pump_upstream() -> None:
            async for message in upstream:
                if isinstance(message, bytes):
                    await websocket.send_bytes(message)
                else:
                    await websocket.send_text(message)

        async def pump_client() -> None:
            while True:
                message = await websocket.receive()
                if message.get("type") == "websocket.disconnect":
                    return
                text = message.get("text")
                payload = message.get("bytes")
                if text is not None:
                    await upstream.send(text)
                elif payload is not None:
                    await upstream.send(payload)

        tasks = [asyncio.create_task(pump_upstream()), asyncio.create_task(pump_client())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except Exception:  # noqa: BLE001 - 任一端断开即结束转发
            pass
        finally:
            for task in tasks:
                task.cancel()
            await upstream.close()
            try:
                await websocket.close()
            except Exception:  # noqa: BLE001 - 对端可能已关闭
                pass

    return router
