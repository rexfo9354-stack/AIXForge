"""统一业务错误对象（由 API 层转换为标准错误包）。"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """带 HTTP 状态码与稳定 error_code 的业务异常。"""

    def __init__(
        self,
        status_code: int,
        error_code: str,
        message: str,
        details: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.message = message
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "success": False,
            "error_code": self.error_code,
            "message": self.message,
        }
        if self.details is not None:
            payload["details"] = self.details
        return payload
