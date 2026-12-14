"""Unreal Editor（AIUEBridge 插件）HTTP 客户端。

PHASE 04：与 UE 插件侧主线程命令队列对接。
- `POST /api/tool/execute` 为同步兼容路径：UE 侧投递命令后有界等待 120s；
  HTTP 200 不代表执行成功，以响应体 success/error_code 为准。
- 同步等待超时或记录不可用时 UE 返回 error_code=UNKNOWN_EXECUTION_OUTCOME
  并附 operation_id，调用方应使用 `wait_operation` 轮询
  `GET /api/operation/{id}` 确认终态（不盲目重试）。

错误语义：
- 连接/传输失败、UE 关闭中（503）→ `DEPENDENCY_UNAVAILABLE` (503)
- UE 明确执行失败 → 保留 UE 侧 error_code（默认 `UE_TOOL_FAILED`）(409)
- 结果未知（请求超时、记录丢失、轮询超时）→ `UNKNOWN_EXECUTION_OUTCOME` (409)
- 队列满（429）→ `RESOURCE_BUSY` (429)
"""

from __future__ import annotations

import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import httpx
from dotenv import load_dotenv

from observability.errors import AppError

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

DEFAULT_BASE_URL = os.environ.get("UE_BRIDGE_URL", "http://127.0.0.1:8765")
# 默认超时必须大于 UE 侧同步有界等待（120s）
DEFAULT_TIMEOUT = float(os.environ.get("UE_BRIDGE_TIMEOUT", "150"))


class UnrealUnavailable(AppError):
    """UE 编辑器不可达或正在关闭。"""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(503, "DEPENDENCY_UNAVAILABLE", message, details=details)


class UnrealToolFailed(AppError):
    """UE 明确报告执行失败（error_code 保留 UE 侧原值）。"""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "UE_TOOL_FAILED",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(409, error_code, message, details=details)


class UnrealUnknownOutcome(AppError):
    """超时或记录丢失导致无法确认副作用，需要人工核对。"""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(409, "UNKNOWN_EXECUTION_OUTCOME", message, details=details)


class UnrealBusy(AppError):
    """UE 命令队列已满，稍后重试。"""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(429, "RESOURCE_BUSY", message, details=details)


def _body_text(response: httpx.Response, limit: int = 400) -> str:
    try:
        text = response.text
    except Exception:  # noqa: BLE001 - 仅用于错误详情
        return ""
    return text[:limit]


# v1 编排器内部参数名 → UE 插件（C++）契约参数名
_PARAM_KEY_MAP: dict[str, dict[str, str]] = {
    "import_texture": {"source_path": "file_path", "content_path": "package_path"},
    "import_model": {"source_path": "file_path", "content_path": "package_path"},
    "create_material_from_texture": {"content_path": "package_path"},
    "capture_editor_screenshot": {"name": "filename"},
}


def _to_ue_native_params(tool: str, params: dict[str, Any]) -> dict[str, Any]:
    """将 v1 编排器参数名翻译为 UE 插件契约参数名（目标键已存在时不覆盖）。"""
    translated = dict(params)
    for source, target in _PARAM_KEY_MAP.get(tool, {}).items():
        if source in translated:
            value = translated.pop(source)
            translated.setdefault(target, value)
    return translated


class UnrealBridgeClient:
    """无状态 HTTP 客户端；每次调用使用独立连接，避免跨线程共享。"""

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        *,
        timeout: float = DEFAULT_TIMEOUT,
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
        """健康探测：返回引擎版本/项目名/队列状态。"""
        try:
            with self._client() as client:
                response = client.get("/api/health")
                response.raise_for_status()
                data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise UnrealUnavailable(
                "UE 编辑器不可达",
                details={"url": self.base_url, "error": str(exc)},
            ) from exc
        if not isinstance(data, dict) or data.get("status") != "ok":
            raise UnrealUnavailable(
                "UE 编辑器健康检查未通过",
                details={"url": self.base_url, "body": data if isinstance(data, dict) else None},
            )
        return {
            "ok": True,
            "url": self.base_url,
            "engine_version": data.get("engine_version"),
            "project_name": data.get("project_name"),
            "queue_accepting": data.get("queue_accepting"),
            "raw": data,
        }

    def is_available(self) -> bool:
        try:
            self.probe()
            return True
        except UnrealUnavailable:
            return False

    # ------------------------------------------------------------------ 工具清单
    def list_tools(self) -> dict[str, Any]:
        """读取工具清单（含 risk_level/requires_editor/approval/timeout_seconds 元数据）。"""
        try:
            with self._client() as client:
                response = client.get("/api/tools")
                response.raise_for_status()
                data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise UnrealUnavailable(
                "无法读取 UE 工具清单",
                details={"url": self.base_url, "error": str(exc)},
            ) from exc
        return data if isinstance(data, dict) else {}

    # ------------------------------------------------------------------ operation 查询
    def get_operation(self, operation_id: str) -> dict[str, Any]:
        """查询 operation 状态；记录不存在时抛出 OPERATION_NOT_FOUND。"""
        try:
            with self._client() as client:
                response = client.get(f"/api/operation/{operation_id}")
        except httpx.HTTPError as exc:
            raise UnrealUnavailable(
                "查询 operation 失败",
                details={"operation_id": operation_id, "error": str(exc)},
            ) from exc

        if response.status_code == 404:
            raise UnrealToolFailed(
                "operation 不存在或已被清理",
                error_code="OPERATION_NOT_FOUND",
                details={"operation_id": operation_id},
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise UnrealUnavailable(
                "operation 响应不是合法 JSON",
                details={"operation_id": operation_id, "body": _body_text(response)},
            ) from exc
        if response.status_code >= 400 or not isinstance(data, dict):
            raise UnrealUnavailable(
                "查询 operation 返回异常状态",
                details={
                    "operation_id": operation_id,
                    "status_code": response.status_code,
                    "body": _body_text(response),
                },
            )
        return data

    # ------------------------------------------------------------------ 执行
    def execute_tool(self, tool: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """同步执行工具；成功返回完整响应体（含 operation_id/duration_ms）。

        失败映射：429→UnrealBusy，503→UnrealUnavailable，
        error_code=UNKNOWN_EXECUTION_OUTCOME→UnrealUnknownOutcome（details 含 operation_id），
        其余 success=false（含 HTTP 200）→UnrealToolFailed（保留 UE 侧 error_code）。
        """
        from security.approvals import restore_overwrite_message

        message = restore_overwrite_message(tool, params)
        if message is not None:
            raise UnrealToolFailed(message, error_code="OVERWRITE_NOT_CONFIRMED", details={"tool": tool})
        payload = {"tool": tool, "params": _to_ue_native_params(tool, params or {})}
        try:
            with self._client() as client:
                response = client.post("/api/tool/execute", json=payload)
        except httpx.TimeoutException as exc:
            raise UnrealUnknownOutcome(
                "请求超时，无法确认命令是否已入队",
                details={"tool": tool, "phase": "execute"},
            ) from exc
        except httpx.HTTPError as exc:
            raise UnrealUnavailable(
                "执行请求失败",
                details={"tool": tool, "error": str(exc)},
            ) from exc

        try:
            body = response.json()
        except ValueError as exc:
            raise UnrealToolFailed(
                "UE 返回非法 JSON",
                details={
                    "tool": tool,
                    "status_code": response.status_code,
                    "body": _body_text(response),
                },
            ) from exc
        if not isinstance(body, dict):
            raise UnrealToolFailed(
                "UE 返回非法响应体",
                details={"tool": tool, "status_code": response.status_code, "body": _body_text(response)},
            )

        ue_error_code = body.get("error_code") if isinstance(body.get("error_code"), str) else None
        message = body.get("message") if isinstance(body.get("message"), str) else ""
        operation_id = body.get("operation_id") if isinstance(body.get("operation_id"), str) else None

        if response.status_code == 429 or ue_error_code == "RESOURCE_BUSY":
            raise UnrealBusy(
                message or "UE 命令队列已满",
                details={"tool": tool, "ue_error_code": ue_error_code},
            )
        if response.status_code == 503:
            raise UnrealUnavailable(
                message or "UE 编辑器不可用",
                details={"tool": tool, "ue_error_code": ue_error_code},
            )
        if ue_error_code == "UNKNOWN_EXECUTION_OUTCOME":
            raise UnrealUnknownOutcome(
                message or "执行结果未知",
                details={"tool": tool, "operation_id": operation_id},
            )
        # HTTP 200 不代表成功：以 success 字段为准
        if response.status_code >= 400 or body.get("success") is not True:
            raise UnrealToolFailed(
                message or "UE 工具执行失败",
                error_code=ue_error_code or "UE_TOOL_FAILED",
                details={
                    "tool": tool,
                    "operation_id": operation_id,
                    "status_code": response.status_code,
                },
            )
        return body

    # ------------------------------------------------------------------ 轮询
    def wait_operation(
        self,
        operation_id: str,
        *,
        timeout: float = 180.0,
        poll_interval: float = 0.5,
    ) -> dict[str, Any]:
        """轮询 operation 直到终态（SUCCEEDED/FAILED）；超时视为未知结果。"""
        deadline = time.monotonic() + max(0.1, float(timeout))
        while True:
            try:
                operation = self.get_operation(operation_id)
            except UnrealToolFailed as exc:
                if exc.error_code == "OPERATION_NOT_FOUND":
                    raise UnrealUnknownOutcome(
                        "operation 记录丢失，执行结果未知",
                        details={"operation_id": operation_id},
                    ) from exc
                raise
            status = operation.get("status")
            if status == "SUCCEEDED":
                return operation
            if status == "FAILED":
                op_message = operation.get("message")
                op_error_code = operation.get("error_code")
                raise UnrealToolFailed(
                    op_message if isinstance(op_message, str) and op_message else "UE 工具执行失败",
                    error_code=op_error_code if isinstance(op_error_code, str) and op_error_code else "UE_TOOL_FAILED",
                    details={"operation_id": operation_id, "operation": operation},
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise UnrealUnknownOutcome(
                    "轮询超时，执行结果未知",
                    details={"operation_id": operation_id, "last_status": status},
                )
            time.sleep(min(max(0.05, float(poll_interval)), remaining))
