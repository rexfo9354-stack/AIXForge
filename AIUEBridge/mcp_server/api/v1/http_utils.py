"""v1 路由公共辅助。"""

from __future__ import annotations

from typing import Any

from fastapi import Request, UploadFile
from fastapi.responses import JSONResponse

from observability.errors import AppError


def ok(payload: dict[str, Any], *, status_code: int = 200) -> JSONResponse:
    body: dict[str, Any] = {"success": True}
    body.update(payload)
    return JSONResponse(status_code=status_code, content=body)


async def read_upload(file: UploadFile, *, max_bytes: int, label: str = "file") -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise AppError(
                413,
                "FILE_TOO_LARGE",
                f"{label} 超过上限 {max_bytes} 字节",
                details={"size_bytes": total, "max_bytes": max_bytes},
            )
        chunks.append(chunk)
    return b"".join(chunks)


def require_loopback(request: Request) -> None:
    client = request.client
    if client is None:
        return
    host = (client.host or "").strip()
    if host in {"127.0.0.1", "::1", "localhost"}:
        return
    raise AppError(403, "ADMIN_REQUIRED", "该操作仅允许本机访问")
