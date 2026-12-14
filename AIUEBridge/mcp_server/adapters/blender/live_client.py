"""Blender 实时会话客户端（TCP / 行分隔 JSON）。

与 `client.py`（headless 子进程）互补：

- `BlenderClient`：一次任务一个 `blender --background`，适合批量出资产
- `LiveBlenderClient`：连接用户已经打开的 Blender GUI，适合「说一句话就改场景」

协议：长度为 1 行的 UTF-8 JSON，请求 `{id, op, params, token}`，
响应 `{id, ok, result}` 或 `{id, ok:false, error:{code,message}}`。
只连 127.0.0.1，不负责启动 Blender。
"""

from __future__ import annotations

import json
import socket
import threading
import time
import uuid
from typing import Any

from adapters.blender import live_contract
from adapters.blender.live_contract import LiveContractError

MAX_RESPONSE_BYTES = 8 * 1024 * 1024

# 与插件侧 _APPLY_TIMEOUTS 保持一致：重型操作不能沿用 30s 默认超时
_APPLY_TIMEOUTS: dict[str, float] = {
    "render_preview": 900.0,
    "export_scene": 900.0,
    "import_file": 900.0,
    "save_blend": 300.0,
    "create_object": 120.0,
    "delete_object": 120.0,
    "duplicate_object": 120.0,
}


# 可直接重试的错误：连接中断/超时/Blender 正忙
_RETRYABLE_CODES = frozenset(
    {
        "BLENDER_LIVE_OFFLINE",
        "BLENDER_LIVE_TIMEOUT",
        "BLENDER_LIVE_BUSY",
        "LIVE_TIMEOUT",
    }
)


class LiveBlenderError(Exception):
    """实时桥可分类错误；字段与 headless 侧的 BlenderError 保持相近语义。"""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = _RETRYABLE_CODES.__contains__(code) if retryable is None else retryable
        self.details = details or {}


class LiveBlenderClient:
    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 9877,
        *,
        token: str = "",
        timeout: float = 30.0,
        connect_timeout: float = 3.0,
        allow_exec: bool = False,
        transport: Any | None = None,
    ) -> None:
        self.host = str(host or "127.0.0.1")
        self.port = int(port)
        self.token = str(token or "")
        self.timeout = float(timeout)
        self.connect_timeout = float(connect_timeout)
        self.allow_exec = bool(allow_exec)
        self._transport = transport  # 测试注入：(op, params, timeout) -> dict
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ 基础请求
    @property
    def address(self) -> str:
        return f"{self.host}:{self.port}"

    def request(
        self,
        op: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        effective = self.timeout if timeout is None else float(timeout)
        if effective <= 0:
            raise LiveBlenderError("LIVE_PARAM_INVALID", "timeout 必须大于 0")
        payload = {
            "id": uuid.uuid4().hex,
            "protocol": live_contract.PROTOCOL_VERSION,
            "op": op,
            "params": params or {},
            "token": self.token,
        }
        with self._lock:
            if self._transport is not None:
                return self._transport(op, payload["params"], effective)
            return self._roundtrip(payload, effective)

    def _roundtrip(self, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        # 连接阶段同样受单次请求超时约束：状态轮询传 1s 时不能等满 connect_timeout
        connect_timeout = min(float(self.connect_timeout), float(timeout))
        try:
            sock = socket.create_connection(
                (self.host, self.port), timeout=max(connect_timeout, 0.05)
            )
        except OSError as exc:
            raise LiveBlenderError(
                "BLENDER_LIVE_OFFLINE",
                f"Blender 实时桥未连接（{self.address}）：{exc}",
                details={"host": self.host, "port": self.port},
            ) from exc

        try:
            with sock:
                sock.settimeout(timeout)
                line = json.dumps(payload, ensure_ascii=False).encode("utf-8") + b"\n"
                try:
                    sock.sendall(line)
                except (OSError, socket.timeout) as exc:
                    raise LiveBlenderError(
                        "BLENDER_LIVE_OFFLINE", f"发送指令失败：{exc}"
                    ) from exc

                chunks: list[bytes] = []
                total = 0
                try:
                    while True:
                        chunk = sock.recv(65536)
                        if not chunk:
                            break
                        chunks.append(chunk)
                        total += len(chunk)
                        if total > MAX_RESPONSE_BYTES:
                            raise LiveBlenderError(
                                "BLENDER_LIVE_TOO_LARGE", "Blender 返回结果超过 8MB"
                            )
                        if b"\n" in chunk:
                            break
                except socket.timeout as exc:
                    raise LiveBlenderError(
                        "BLENDER_LIVE_TIMEOUT",
                        f"等待 Blender 响应超时（{timeout:g}s），Blender 可能正忙",
                        details={"timeout": timeout},
                    ) from exc
                except OSError as exc:
                    raise LiveBlenderError(
                        "BLENDER_LIVE_OFFLINE", f"读取 Blender 响应失败：{exc}"
                    ) from exc
        except LiveBlenderError:
            raise

        raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
        if not raw:
            raise LiveBlenderError(
                "BLENDER_LIVE_PROTOCOL", "Blender 返回空响应（连接被关闭）"
            )
        try:
            response = json.loads(raw.splitlines()[0])
        except json.JSONDecodeError as exc:
            raise LiveBlenderError(
                "BLENDER_LIVE_PROTOCOL", f"Blender 响应不是合法 JSON：{exc}"
            ) from exc
        if not isinstance(response, dict):
            raise LiveBlenderError("BLENDER_LIVE_PROTOCOL", "Blender 响应格式非法")
        if response.get("ok") is True:
            result = response.get("result")
            return result if isinstance(result, dict) else {"value": result}
        error = response.get("error") if isinstance(response.get("error"), dict) else {}
        code = str(error.get("code") or "BLENDER_LIVE_FAILED")
        message = str(error.get("message") or "Blender 执行失败")
        details = error.get("details") if isinstance(error.get("details"), dict) else {}
        raise LiveBlenderError(code, message, details=details)

    # ------------------------------------------------------------------ 查询
    def ping(self, *, timeout: float | None = None) -> dict[str, Any]:
        return self.request("ping", {}, timeout=timeout)

    def probe(self, *, timeout: float = 3.0) -> dict[str, Any]:
        """连接探测：永不抛异常，供状态接口使用。"""
        started = time.monotonic()
        try:
            data = self.ping(timeout=timeout)
        except LiveBlenderError as exc:
            return {
                "configured": True,
                "ok": False,
                "host": self.host,
                "port": self.port,
                "address": self.address,
                "error_code": exc.code,
                "message": exc.message,
                "latency_ms": round((time.monotonic() - started) * 1000, 1),
            }
        return {
            "configured": True,
            "ok": True,
            "host": self.host,
            "port": self.port,
            "address": self.address,
            "latency_ms": round((time.monotonic() - started) * 1000, 1),
            **data,
        }

    def scene_info(
        self,
        *,
        name_filter: str = "",
        limit: int = 200,
        include_materials: bool = True,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        params = live_contract.normalize_query(
            "scene_info",
            {
                "name_filter": name_filter,
                "limit": limit,
                "include_materials": include_materials,
            },
        )
        return self.request("scene_info", params, timeout=timeout)

    def object_info(self, name: str, *, timeout: float | None = None) -> dict[str, Any]:
        params = live_contract.normalize_query("object_info", {"name": name})
        return self.request("object_info", params, timeout=timeout)

    # ------------------------------------------------------------------ 写操作
    def apply(
        self,
        op: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        name = str(op or "").strip().lower()
        normalized = live_contract.normalize_apply(name, params)
        effective = timeout
        if effective is None:
            effective = max(self.timeout, _APPLY_TIMEOUTS.get(name, 0.0))
        return self.request("apply", {"op": name, "params": normalized}, timeout=effective)

    def exec_python(
        self,
        code: str,
        *,
        confirm: bool = False,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        guarded = live_contract.guard_python(
            code,
            allowed=self.allow_exec,
            confirmed=confirm,
        )
        effective = 300.0 if timeout is None else float(timeout)
        return self.request(
            "exec_python", {"code": guarded, "confirm": True}, timeout=effective
        )


__all__ = ["LiveBlenderClient", "LiveBlenderError", "LiveContractError"]
