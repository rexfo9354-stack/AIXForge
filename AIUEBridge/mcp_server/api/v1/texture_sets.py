"""Texture Set 接口。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from api.v1.http_utils import ok
from api.v1.services import V1Services
from assets.studio_query import guard_project
from assets.texture_sets import CHANNELS
from observability.errors import AppError
from security.enterprise import scope_from_request


class TextureSetCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    project_code: str | None = Field(default=None, max_length=64)
    uv_tiling_x: float = 1
    uv_tiling_y: float = 1
    workflow_id: str | None = Field(default=None, max_length=64)
    workflow_version: int | None = Field(default=None, ge=1)
    task_id: str | None = Field(default=None, max_length=64)
    resolution_w: int | None = Field(default=None, ge=1)
    resolution_h: int | None = Field(default=None, ge=1)
    texture_format: str | None = Field(default=None, max_length=16)


class TextureSetUpdateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    project_code: str | None = Field(default=None, max_length=64)
    uv_tiling_x: float | None = None
    uv_tiling_y: float | None = None
    workflow_id: str | None = Field(default=None, max_length=64)
    workflow_version: int | None = Field(default=None, ge=1)
    task_id: str | None = Field(default=None, max_length=64)
    texture_format: str | None = Field(default=None, max_length=16)
    resolution_w: int | None = Field(default=None, ge=1)
    resolution_h: int | None = Field(default=None, ge=1)


class ChannelBindRequest(BaseModel):
    asset_id: str = Field(..., min_length=1, max_length=64)
    asset_version_id: str | None = Field(default=None, max_length=64)


class PreviewConfigRequest(BaseModel):
    model: str = "sphere"
    channel_view: str = "combined"
    uv_tiling_x: float = 1
    uv_tiling_y: float = 1
    normal_strength: float = 1
    roughness: float = 1
    metallic: float = 1
    height_scale: float = 0.05
    rotation_x: float = 0
    rotation_y: float = 0
    light: str = "studio"
    background: str = "dark"
    quality: str = "full"
    paused: bool = False


def _scope_kwargs(request: Request) -> dict[str, Any]:
    scope = scope_from_request(request)
    if scope is None:
        return {}
    return {"project_codes": list(scope.projects), "include_unscoped": scope.include_unscoped}


def build_router(services: V1Services) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["texture-sets"])

    def _visible(detail: dict[str, Any], request: Request) -> dict[str, Any]:
        guard_project(detail.get("project_code"), scope_from_request(request))
        return detail

    @router.get("/texture-sets")
    async def list_texture_sets(
        request: Request,
        project_code: str | None = Query(default=None),
        query: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ):
        scope = scope_from_request(request)
        if scope is not None and project_code and project_code.strip() not in scope.projects:
            raise AppError(404, "TEXTURE_SET_NOT_FOUND", "Texture Set 不存在")
        return ok(
            services.texture_sets.list_sets(
                project_code=project_code,
                query=query,
                limit=limit,
                offset=offset,
                **_scope_kwargs(request),
            )
        )

    @router.post("/texture-sets")
    async def create_texture_set(body: TextureSetCreateRequest, request: Request):
        scope = scope_from_request(request)
        if scope is not None:
            guard_project(body.project_code, scope)
        detail = services.texture_sets.create(**body.model_dump())
        return ok(detail, status_code=201)

    @router.get("/texture-sets/{texture_set_id}")
    async def get_texture_set(texture_set_id: str, request: Request):
        return ok(_visible(services.texture_sets.get(texture_set_id), request))

    @router.patch("/texture-sets/{texture_set_id}")
    async def update_texture_set(texture_set_id: str, body: TextureSetUpdateRequest, request: Request):
        current = _visible(services.texture_sets.get(texture_set_id), request)
        fields = body.model_dump(exclude_unset=True)
        if "project_code" in fields:
            guard_project(fields.get("project_code"), scope_from_request(request))
        if not fields:
            return ok(current)
        return ok(services.texture_sets.update(texture_set_id, fields))

    @router.put("/texture-sets/{texture_set_id}/channels/{channel}")
    async def bind_channel(
        texture_set_id: str,
        channel: str,
        body: ChannelBindRequest,
        request: Request,
    ):
        if channel not in CHANNELS:
            raise AppError(400, "VALIDATION_ERROR", f"未知通道: {channel}")
        _visible(services.texture_sets.get(texture_set_id), request)
        detail = services.texture_sets.bind_channel(
            texture_set_id,
            channel,
            asset_id=body.asset_id,
            asset_version_id=body.asset_version_id,
        )
        return ok(detail)

    @router.post("/texture-sets/{texture_set_id}/check")
    async def check_texture_set(texture_set_id: str, request: Request):
        _visible(services.texture_sets.get(texture_set_id), request)
        return ok(services.texture_sets.check(texture_set_id))

    @router.put("/texture-sets/{texture_set_id}/preview")
    async def save_preview(texture_set_id: str, body: PreviewConfigRequest, request: Request):
        _visible(services.texture_sets.get(texture_set_id), request)
        return ok(services.texture_sets.save_preview(texture_set_id, body.model_dump()))

    return router
