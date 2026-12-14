"""登录与账号管理。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from api.v1.http_utils import ok
from api.v1.services import V1Services
from observability.errors import AppError


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=256)


class CreateUserBody(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=8, max_length=256)
    role: str = "operator"


class UpdateUserBody(BaseModel):
    role: str | None = None
    disabled: bool | None = None


def _credential(request: Request) -> str:
    header = request.headers.get("authorization", "").strip()
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.headers.get("x-auth-token", "").strip()


def build_router(services: V1Services) -> APIRouter:
    router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
    accounts = services.accounts

    @router.post("/login")
    def login(body: LoginBody) -> dict[str, Any]:
        if accounts is None:
            raise AppError(503, "NOT_CONFIGURED", "账号服务未初始化")
        return {"success": True, **accounts.login(body.username, body.password)}

    @router.post("/logout")
    def logout(request: Request) -> dict[str, Any]:
        if accounts is not None:
            accounts.logout(_credential(request))
        return {"success": True}

    @router.get("/me")
    def me(request: Request) -> dict[str, Any]:
        role = getattr(request.state, "principal_role", "")
        name = getattr(request.state, "principal_name", "")
        if not role:
            return {"success": True, "username": "local", "role": "admin", "kind": "loopback"}
        return {"success": True, "username": name, "role": role, "kind": "session"}

    @router.get("/users")
    def list_users() -> dict[str, Any]:
        if accounts is None:
            raise AppError(503, "NOT_CONFIGURED", "账号服务未初始化")
        return {"success": True, "items": accounts.list_users()}

    @router.post("/users", status_code=201)
    def create_user(body: CreateUserBody):
        if accounts is None:
            raise AppError(503, "NOT_CONFIGURED", "账号服务未初始化")
        created = accounts.create_user(body.username, body.password, body.role)
        return ok(created, status_code=201)

    @router.patch("/users/{username}")
    def update_user(username: str, body: UpdateUserBody) -> dict[str, Any]:
        if accounts is None:
            raise AppError(503, "NOT_CONFIGURED", "账号服务未初始化")
        updated = accounts.set_user(username, role=body.role, disabled=body.disabled)
        return {"success": True, **updated}

    return router
