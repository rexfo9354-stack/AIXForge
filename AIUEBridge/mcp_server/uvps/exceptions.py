"""UVPS 业务错误。响应包沿用现有 error_code / message。"""

from __future__ import annotations

from observability.errors import AppError


class UvpsError(AppError):
    """带稳定错误码的 UVPS 异常。"""
