"""局域网访问的身份与角色判断。

本机回环请求不经过这里。共享令牌仍视为管理员，已有自动化可以继续用
WEB_AUTH_TOKEN。用户会话按 admin / operator / viewer 限制写操作。
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass

from fastapi import Request
from fastapi.responses import JSONResponse

from config import AppConfig
from security.enterprise import (
    EnterpriseTokenError,
    is_enterprise_token,
    verify_enterprise_token,
)

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", ""})
_ADMIN_PREFIXES = ("/api/shell", "/api/v1/backups", "/api/v1/auth/users", "/api/v1/cpp")


@dataclass(frozen=True)
class Principal:
    name: str
    role: str
    kind: str


def role_allows(role: str, method: str, path: str) -> bool:
    """admin 全放行。viewer 只读。operator 可创建和修改，不能删除、开 Shell、动备份或管账号。"""
    if role == "admin":
        return True
    if role == "enterprise":
        verb = method.upper()
        if verb not in {"GET", "HEAD", "OPTIONS"}:
            return False
        return path.startswith("/api/v1/tasks") or path.startswith("/api/v1/assets")
    if any(path == prefix or path.startswith(prefix + "/") for prefix in _ADMIN_PREFIXES):
        return False
    verb = method.upper()
    if verb in {"GET", "HEAD", "OPTIONS"}:
        return True
    if role != "operator" or verb == "DELETE":
        return False
    return True


def _credential(request: Request) -> str:
    header = request.headers.get("authorization", "").strip()
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.headers.get("x-auth-token", "").strip()


def _reject(request: Request, status_code: int, error_code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "success": False,
            "error_code": error_code,
            "message": message,
            "request_id": getattr(request.state, "request_id", ""),
        },
    )


def lan_guard(request: Request, config: AppConfig, accounts: object | None) -> JSONResponse | None:
    """非本机 /api 请求必须带共享令牌或登录会话。返回 None 表示放行。"""
    path = request.url.path
    if not path.startswith("/api/"):
        return None
    supplied = _credential(request)
    issuer = config.enterprise_jwt_issuer
    if supplied and is_enterprise_token(supplied, issuer):
        try:
            principal = verify_enterprise_token(supplied, config.enterprise_jwt_secret, issuer)
        except EnterpriseTokenError as exc:
            return _reject(request, 401, exc.code, exc.message)
        if not role_allows(principal.role, request.method, path):
            return _reject(request, 403, "FORBIDDEN", "企业身份只能查询本项目的任务和资产")
        request.state.principal_name = principal.username
        request.state.principal_role = principal.role
        request.state.enterprise_projects = principal.projects
        request.state.enterprise_unscoped = principal.include_unscoped
        return None

    client_host = request.client.host if request.client else ""
    if client_host in _LOOPBACK_HOSTS:
        return None
    if path == "/api/v1/auth/login" and request.method.upper() == "POST":
        return None

    principal: Principal | None = None
    token = config.web_auth_token
    if token and supplied and secrets.compare_digest(supplied.encode(), token.encode()):
        principal = Principal("token", "admin", "token")
    elif supplied and accounts is not None:
        resolved = accounts.principal_from_token(supplied)  # type: ignore[attr-defined]
        if isinstance(resolved, Principal):
            principal = resolved

    if principal is None:
        has_users = bool(accounts is not None and accounts.has_users())  # type: ignore[attr-defined]
        if not token and not has_users:
            if config.web_host not in _LOOPBACK_HOSTS:
                return _reject(
                    request,
                    403,
                    "AUTH_NOT_CONFIGURED",
                    "服务已绑定非本机地址，请配置 WEB_AUTH_TOKEN 或创建登录账号",
                )
            return None
        return _reject(request, 401, "UNAUTHORIZED", "缺少或错误的访问令牌")

    if not role_allows(principal.role, request.method, path):
        return _reject(request, 403, "FORBIDDEN", "当前账号无权执行该操作")
    request.state.principal_name = principal.name
    request.state.principal_role = principal.role
    return None
