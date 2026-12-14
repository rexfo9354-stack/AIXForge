"""统一错误包与请求 ID。

仅对 `/api/v1/*` 生效；旧 `/api/*` 的错误响应保持原样。
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import Request
from fastapi.exception_handlers import (
    http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from observability.errors import AppError
from logging_setup import bind_log_context


def request_id_of(request: Request) -> str:
    return getattr(request.state, "request_id", "") or "-"


def request_id_middleware(app: Any) -> None:
    """注册请求 ID 中间件（写入 state + 响应头）。"""

    @app.middleware("http")
    async def _request_id(request: Request, call_next: Any) -> Any:
        incoming = request.headers.get("x-request-id", "").strip()
        rid = getattr(request.state, "request_id", "") or (
            incoming[:128] if incoming else f"R-{uuid.uuid4().hex[:12].upper()}"
        )
        request.state.request_id = rid
        with bind_log_context(request_id=rid):
            response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        return response


def _envelope(request: Request, status_code: int, error_code: str, message: str, details: Any = None) -> JSONResponse:
    body: dict[str, Any] = {
        "success": False,
        "error_code": error_code,
        "message": message,
        "request_id": request_id_of(request),
    }
    if details is not None:
        body["details"] = details
    return JSONResponse(status_code=status_code, content=body)


def _safe_validation_errors(errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """过滤 Pydantic 错误里的不可序列化对象（如 ValueError）。"""
    cleaned: list[dict[str, Any]] = []
    for item in errors:
        entry = {
            key: value
            for key, value in item.items()
            if key not in {"ctx", "url"}
        }
        if "msg" in entry:
            entry["msg"] = str(entry["msg"])
        cleaned.append(entry)
    return cleaned


def install_error_handlers(app: Any) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        body = exc.to_dict()
        body["request_id"] = request_id_of(request)
        return JSONResponse(status_code=exc.status_code, content=body)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> Any:
        if not request.url.path.startswith("/api/v1/"):
            return await request_validation_exception_handler(request, exc)
        return _envelope(
            request,
            422,
            "VALIDATION_ERROR",
            "请求参数校验失败",
            details={"errors": _safe_validation_errors(exc.errors())},
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> Any:
        if not request.url.path.startswith("/api/v1/"):
            return await http_exception_handler(request, exc)
        detail = exc.detail
        message = detail if isinstance(detail, str) else str(detail)
        return _envelope(request, exc.status_code, f"HTTP_{exc.status_code}", message)
