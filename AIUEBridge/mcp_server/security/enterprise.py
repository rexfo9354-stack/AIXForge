"""校验 RuoYi 签发的企业 JWT。

只验签名和声明，不读取 RuoYi 的用户表或 Redis。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass


class EnterpriseTokenError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class EnterprisePrincipal:
    username: str
    role: str
    projects: tuple[str, ...]
    include_unscoped: bool


def _b64decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _payload(token: str) -> dict:
    parts = token.split(".")
    if len(parts) != 3 or not all(parts):
        raise EnterpriseTokenError("UNAUTHORIZED", "企业令牌格式不正确")
    try:
        data = json.loads(_b64decode(parts[1]))
    except (json.JSONDecodeError, ValueError) as exc:
        raise EnterpriseTokenError("UNAUTHORIZED", "企业令牌无法解析") from exc
    if not isinstance(data, dict):
        raise EnterpriseTokenError("UNAUTHORIZED", "企业令牌无法解析")
    return data


def is_enterprise_token(token: str, issuer: str) -> bool:
    if token.count(".") != 2:
        return False
    try:
        return _payload(token).get("iss") == issuer
    except EnterpriseTokenError:
        return False


def verify_enterprise_token(token: str, secret: str, issuer: str) -> EnterprisePrincipal:
    if not secret:
        raise EnterpriseTokenError("AUTH_NOT_CONFIGURED", "企业身份密钥未配置")
    parts = token.split(".")
    payload = _payload(token)
    if payload.get("iss") != issuer:
        raise EnterpriseTokenError("UNAUTHORIZED", "企业令牌签发方不匹配")
    expected = hmac.new(
        secret.encode("utf-8"),
        f"{parts[0]}.{parts[1]}".encode("ascii"),
        hashlib.sha256,
    ).digest()
    try:
        actual = _b64decode(parts[2])
    except (ValueError, TypeError) as exc:
        raise EnterpriseTokenError("UNAUTHORIZED", "企业令牌签名无效") from exc
    if not hmac.compare_digest(expected, actual):
        raise EnterpriseTokenError("UNAUTHORIZED", "企业令牌签名无效")
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or exp < time.time():
        raise EnterpriseTokenError("UNAUTHORIZED", "企业令牌已过期")
    username = str(payload.get("username") or "").strip()
    projects_raw = payload.get("projects") or []
    if not username or not isinstance(projects_raw, list):
        raise EnterpriseTokenError("UNAUTHORIZED", "企业令牌缺少用户或项目")
    projects = tuple(str(item).strip() for item in projects_raw if str(item).strip())
    if not projects:
        raise EnterpriseTokenError("UNAUTHORIZED", "企业令牌没有可访问的项目")
    return EnterprisePrincipal(
        username=username[:64],
        role="enterprise",
        projects=projects,
        include_unscoped=bool(payload.get("unscoped")),
    )


def scope_from_request(request: object) -> EnterprisePrincipal | None:
    state = getattr(request, "state", None)
    projects = getattr(state, "enterprise_projects", None)
    if not projects:
        return None
    return EnterprisePrincipal(
        username=str(getattr(state, "principal_name", "") or ""),
        role="enterprise",
        projects=tuple(projects),
        include_unscoped=bool(getattr(state, "enterprise_unscoped", False)),
    )


def project_visible(project_code: str | None, principal: EnterprisePrincipal) -> bool:
    code = (project_code or "").strip()
    if code and code in principal.projects:
        return True
    return not code and principal.include_unscoped
