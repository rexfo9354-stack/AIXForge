"""Studio 资产浏览接口。复用资产服务，不替换现有 /assets 路由。"""

from __future__ import annotations

from fastapi import APIRouter, Query, Request

from api.v1.http_utils import ok
from api.v1.services import V1Services
from assets.studio_query import StudioAssets, guard_project
from observability.errors import AppError
from security.enterprise import scope_from_request


def _scope_kwargs(request: Request) -> dict:
    scope = scope_from_request(request)
    if scope is None:
        return {}
    return {"project_codes": list(scope.projects), "include_unscoped": scope.include_unscoped}


def build_router(services: V1Services) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["studio-assets"])
    studio = StudioAssets(services.assets, services.db)

    @router.get("/studio/assets")
    async def list_studio_assets(
        request: Request,
        review_status: str | None = Query(default=None),
        asset_type: str | None = Query(default=None),
        tag: str | None = Query(default=None),
        query: str | None = Query(default=None),
        category: str | None = Query(default=None),
        project_code: str | None = Query(default=None),
        limit: int = Query(default=24, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ):
        scope = scope_from_request(request)
        if scope is not None and project_code and project_code.strip() not in scope.projects:
            raise AppError(404, "ASSET_NOT_FOUND", "资产不存在")
        return ok(
            studio.list_assets(
                review_status=review_status,
                asset_type=asset_type,
                tag=tag,
                query=query,
                category=category,
                project_code=project_code,
                limit=limit,
                offset=offset,
                **_scope_kwargs(request),
            )
        )

    @router.get("/studio/assets/{asset_id}")
    async def studio_asset_detail(asset_id: str, request: Request):
        detail = studio.detail(asset_id)
        guard_project(detail["asset"].get("project_code"), scope_from_request(request))
        return ok(detail)

    return router
