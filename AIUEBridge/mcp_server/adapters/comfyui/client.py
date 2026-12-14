"""ComfyUI HTTP 客户端。

接口以本机 ComfyUI 版本为准：`POST /prompt`、`GET /queue`、
`GET /history/{prompt_id}`、`POST /interrupt`、`GET /view`、`GET /system_stats`。

错误语义：
- 连接/超时（探测、队列、历史、下载）→ `DEPENDENCY_UNAVAILABLE`
- 提交失败被拒 → `COMFYUI_PROMPT_REJECTED`
- 执行明确失败 → `COMFYUI_EXECUTION_FAILED`
- 提交或跟踪超时、无法确认结果 → `UNKNOWN_EXECUTION_OUTCOME`
"""

from __future__ import annotations

import time
import uuid
from contextlib import contextmanager
from pathlib import PurePosixPath
from typing import Any, Iterator

import httpx

from observability.errors import AppError


# 8080 的同源 WebSocket 代理也使用这个 clientId 连接 8188，
# 这样 ComfyUI 会把进度/执行事件发给代理，进而能实时同步到浏览器。
WS_PROXY_CLIENT_ID = "aiuebridge-proxy"


class ComfyUIUnavailable(AppError):
    """ComfyUI 不可达。"""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(503, "DEPENDENCY_UNAVAILABLE", message, details=details)


class ComfyUIRejected(AppError):
    """提交被 ComfyUI 拒绝（节点校验失败、非法请求等）。"""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(422, "COMFYUI_PROMPT_REJECTED", message, details=details)


class ComfyUIExecutionFailed(AppError):
    """ComfyUI 明确报告执行失败。"""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(409, "COMFYUI_EXECUTION_FAILED", message, details=details)


class ComfyUIUnknownOutcome(AppError):
    """超时或中断导致无法确认副作用，需要人工核对。"""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(409, "UNKNOWN_EXECUTION_OUTCOME", message, details=details)


def _body_text(response: httpx.Response, limit: int = 400) -> str:
    try:
        text = response.text
    except Exception:  # noqa: BLE001 - 仅用于错误详情
        return ""
    return text[:limit]


class ComfyUIClient:
    """无状态 HTTP 客户端；每次调用使用独立连接，避免跨线程共享。"""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = float(timeout)
        self._transport = transport

    @contextmanager
    def _client(self) -> Iterator[httpx.Client]:
        kwargs: dict[str, Any] = {
            "base_url": self.base_url,
            "timeout": self.timeout,
            "trust_env": False,
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        with httpx.Client(**kwargs) as client:
            yield client

    # ------------------------------------------------------------------ 探测
    def probe(self) -> dict[str, Any]:
        """健康与版本探测。"""
        try:
            with self._client() as client:
                stats = client.get("/system_stats")
                stats.raise_for_status()
                data = stats.json()
                queue_depth = None
                try:
                    queue_resp = client.get("/queue")
                    if queue_resp.status_code == 200:
                        queue_data = queue_resp.json() or {}
                        queue_depth = len(queue_data.get("queue_running") or []) + len(
                            queue_data.get("queue_pending") or []
                        )
                except (httpx.HTTPError, ValueError):
                    queue_depth = None
        except (httpx.HTTPError, ValueError) as exc:
            raise ComfyUIUnavailable(
                "ComfyUI 不可达",
                details={"url": self.base_url, "error": str(exc)},
            ) from exc
        system = data.get("system") if isinstance(data, dict) else None
        system = system if isinstance(system, dict) else {}
        version = system.get("comfyui_version") or system.get("version")
        return {
            "ok": True,
            "url": self.base_url,
            "version": version,
            "queue_depth": queue_depth,
        }

    # ------------------------------------------------------------------ 队列
    def queue(self) -> dict[str, Any]:
        try:
            with self._client() as client:
                response = client.get("/queue")
                response.raise_for_status()
                data = response.json() or {}
        except (httpx.HTTPError, ValueError) as exc:
            raise ComfyUIUnavailable(
                "无法读取 ComfyUI 队列",
                details={"url": self.base_url, "error": str(exc)},
            ) from exc
        pending = data.get("queue_pending") or []
        running = data.get("queue_running") or []
        return {
            "pending": len(pending),
            "running": len(running),
            "queue_pending": pending,
            "queue_running": running,
        }

    def queue_position(self, prompt_id: str) -> int | None:
        """返回队列位置：0 表示运行中，1+ 表示待执行序号，None 表示不在队列。"""
        state = self.queue()
        for index, item in enumerate(state.get("queue_pending") or []):
            if isinstance(item, (list, tuple)) and len(item) > 1 and item[1] == prompt_id:
                return index + 1
        for item in state.get("queue_running") or []:
            if isinstance(item, (list, tuple)) and len(item) > 1 and item[1] == prompt_id:
                return 0
        return None

    # ------------------------------------------------------------------ 能力
    def object_info(self) -> dict[str, Any]:
        """读取节点/模型清单，用于依赖核对。"""
        try:
            with self._client() as client:
                response = client.get("/object_info")
                response.raise_for_status()
                data = response.json() or {}
        except (httpx.HTTPError, ValueError) as exc:
            raise ComfyUIUnavailable(
                "无法读取 ComfyUI 节点清单",
                details={"url": self.base_url, "error": str(exc)},
            ) from exc
        return data if isinstance(data, dict) else {}

    # ------------------------------------------------------------------ 上传
    def input_images(self) -> list[str]:
        """读取 ComfyUI input 目录中的图片文件名（来自 LoadImage 节点清单）。"""
        try:
            info = self.object_info()
        except ComfyUIUnavailable:
            return []
        loader = info.get("LoadImage") or {}
        required = ((loader.get("input") or {}).get("required") or {}).get("image")
        if isinstance(required, list) and len(required) > 1 and isinstance(required[0], list):
            return [str(name) for name in required[0]]
        if isinstance(required, list) and required and isinstance(required[0], str):
            return [str(name) for name in required]
        return []

    def upload_image(self, filename: str, data: bytes) -> dict[str, Any]:
        """把图片上传到 ComfyUI input 目录；同名文件由 ComfyUI 自行改名。"""
        safe_name = PurePosixPath((filename or "").replace("\\", "/")).name
        if not safe_name or safe_name in {".", ".."}:
            raise AppError(400, "INVALID_FILENAME", "图片文件名不合法")
        try:
            with self._client() as client:
                response = client.post(
                    "/upload/image",
                    files={"image": (safe_name, data)},
                    data={"type": "input", "subfolder": ""},
                )
                response.raise_for_status()
                body = response.json() or {}
        except (httpx.HTTPError, ValueError) as exc:
            raise ComfyUIUnavailable(
                "上传图片到 ComfyUI 失败",
                details={"url": self.base_url, "error": str(exc)},
            ) from exc
        return {
            "name": str(body.get("name") or safe_name),
            "subfolder": str(body.get("subfolder") or ""),
            "type": str(body.get("type") or "input"),
        }

    # ------------------------------------------------------------------ 提交
    def submit(self, workflow: dict[str, Any], *, client_id: str | None = None) -> dict[str, Any]:
        """提交 prompt；超时视为未知结果（可能已入队）。"""
        resolved_client_id = client_id or f"aiuebridge-{uuid.uuid4().hex[:12]}"
        payload = {"prompt": workflow, "client_id": resolved_client_id}
        try:
            with self._client() as client:
                response = client.post("/prompt", json=payload)
        except httpx.TimeoutException as exc:
            raise ComfyUIUnknownOutcome(
                "提交超时，无法确认是否入队",
                details={"phase": "submit", "url": self.base_url, "client_id": resolved_client_id},
            ) from exc
        except httpx.HTTPError as exc:
            raise ComfyUIUnavailable(
                "提交请求失败",
                details={"phase": "submit", "url": self.base_url, "error": str(exc)},
            ) from exc

        if response.status_code >= 400:
            raise ComfyUIRejected(
                f"ComfyUI 拒绝提交（HTTP {response.status_code}）",
                details={
                    "status_code": response.status_code,
                    "body": _body_text(response),
                    "client_id": resolved_client_id,
                },
            )
        try:
            data = response.json() or {}
        except ValueError as exc:
            raise ComfyUIRejected(
                "ComfyUI 返回非法 JSON",
                details={"body": _body_text(response)},
            ) from exc

        node_errors = data.get("node_errors")
        if node_errors:
            raise ComfyUIRejected(
                "ComfyUI 节点校验失败",
                details={"node_errors": node_errors, "number": data.get("number")},
            )
        prompt_id = data.get("prompt_id")
        if not prompt_id:
            raise ComfyUIRejected("ComfyUI 未返回 prompt_id", details={"body": data})
        return {
            "prompt_id": str(prompt_id),
            "number": data.get("number"),
            "client_id": resolved_client_id,
        }

    # ------------------------------------------------------------------ 历史
    def history(self, prompt_id: str) -> dict[str, Any] | None:
        """读取单个 prompt 的历史；尚未完成时返回 None。"""
        try:
            with self._client() as client:
                response = client.get(f"/history/{prompt_id}")
                response.raise_for_status()
                data = response.json() or {}
        except httpx.HTTPError as exc:
            raise ComfyUIUnavailable(
                "无法读取 ComfyUI 历史",
                details={"prompt_id": prompt_id, "error": str(exc)},
            ) from exc
        except ValueError as exc:
            raise ComfyUIUnavailable(
                "ComfyUI 历史响应不是合法 JSON",
                details={"prompt_id": prompt_id, "error": str(exc)},
            ) from exc
        entry = data.get(prompt_id)
        return entry if isinstance(entry, dict) else None

    def progress(self, prompt_id: str) -> dict[str, Any]:
        """只读进度快照：未完成时看队列位置，完成后看历史结果。"""
        # 延迟导入避免环路：tasks.scheduler -> reconciliation -> adapters.comfyui -> executor。
        from adapters.comfyui.outputs import extract_output_files

        entry = self.history(prompt_id)
        if entry is not None:
            status = entry.get("status") if isinstance(entry.get("status"), dict) else {}
            files = extract_output_files(entry)
            return {
                "prompt_id": prompt_id,
                "state": "failed" if status.get("status_str") == "error" else "completed",
                "queue_position": None,
                "completed": bool(status.get("completed", True)),
                "files": files,
                "images": [item for item in files if item["kind"] == "images"],
            }

        try:
            position = self.queue_position(prompt_id)
        except ComfyUIUnavailable:
            position = None
        if position == 0:
            state = "running"
        elif position is not None:
            state = "queued"
        else:
            state = "unknown"
        return {
            "prompt_id": prompt_id,
            "state": state,
            "queue_position": position,
            "completed": False,
            "images": [],
        }

    def track(
        self,
        prompt_id: str,
        *,
        timeout: float = 120.0,
        poll_interval: float = 1.0,
    ) -> dict[str, Any]:
        """轮询 history 直到完成；超时视为未知结果（不盲目重试）。"""
        deadline = time.monotonic() + max(0.1, float(timeout))
        last_queue_position: int | None = None
        while True:
            entry = self.history(prompt_id)
            if entry is not None:
                status = entry.get("status") if isinstance(entry.get("status"), dict) else {}
                completed = status.get("completed")
                if status.get("status_str") == "error":
                    raise ComfyUIExecutionFailed(
                        "ComfyUI 报告执行失败",
                        details={"prompt_id": prompt_id, "status": status},
                    )
                if completed is True or completed is None:
                    return entry
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ComfyUIUnknownOutcome(
                    "跟踪超时，执行结果未知",
                    details={
                        "prompt_id": prompt_id,
                        "phase": "track",
                        "queue_position": last_queue_position,
                    },
                )
            try:
                last_queue_position = self.queue_position(prompt_id)
            except ComfyUIUnavailable:
                last_queue_position = None
            time.sleep(min(max(0.05, float(poll_interval)), remaining))

    # ------------------------------------------------------------------ 中断
    def interrupt(self, *, prompt_id: str | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"prompt_id": prompt_id} if prompt_id else {}
        try:
            with self._client() as client:
                response = client.post("/interrupt", json=body)
                response.raise_for_status()
        except httpx.HTTPError as exc:
            raise ComfyUIUnavailable(
                "中断请求失败",
                details={"prompt_id": prompt_id, "error": str(exc)},
            ) from exc
        return {"ok": True, "prompt_id": prompt_id}

    # ------------------------------------------------------------------ 下载
    def view(self, filename: str, *, subfolder: str = "", folder_type: str = "output") -> bytes:
        params = {"filename": filename, "subfolder": subfolder, "type": folder_type}
        try:
            with self._client() as client:
                response = client.get("/view", params=params)
                response.raise_for_status()
                content = response.content
        except httpx.HTTPError as exc:
            raise ComfyUIUnavailable(
                "下载输出文件失败",
                details={"filename": filename, "subfolder": subfolder, "error": str(exc)},
            ) from exc
        if not content:
            raise ComfyUIUnavailable(
                "下载输出文件为空",
                details={"filename": filename, "subfolder": subfolder},
            )
        return content
