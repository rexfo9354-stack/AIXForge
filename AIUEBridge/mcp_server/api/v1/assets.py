"""v1 资产路由。"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse

from assets.models import (
    AssetBatchDeleteRequest,
    AssetBatchReviewRequest,
    AssetReviewRequest,
    AssetTagsRequest,
    UeImportRequest,
)
from assets.service import AssetService
from api.v1.http_utils import ok, read_upload
from api.v1.services import V1Services
from observability.errors import AppError
from security.enterprise import project_visible, scope_from_request

# UE 侧可导入的格式：模型走 import_model，图片走 import_texture，音视频不支持。
_UE_MODEL_FORMATS = {"GLB", "GLTF", "FBX", "OBJ"}
_UE_MEDIA_FORMATS = {"MP4", "WEBM", "MOV", "MKV", "MP3", "WAV", "FLAC", "OGG", "M4A", "AAC"}


def _guard_asset(services: V1Services, request: Request, asset_id: str) -> dict:
    asset = services.assets.get(asset_id)
    scope = scope_from_request(request)
    if scope is None:
        return asset
    task_id = asset.get("task_id") or ""
    project_code = None
    if task_id:
        project_code = services.tasks.get(task_id).get("enterprise_project_code")
    elif not scope.include_unscoped:
        raise AppError(404, "ASSET_NOT_FOUND", f"资产不存在: {asset_id}")
    if task_id and not project_visible(project_code, scope):
        raise AppError(404, "ASSET_NOT_FOUND", f"资产不存在: {asset_id}")
    return asset


def build_router(services: V1Services) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["assets"])
    asset_service: AssetService = services.assets

    @router.get("/assets")
    async def list_assets(
        request: Request,
        review_status: str | None = Query(default=None),
        task_id: str | None = Query(default=None),
        asset_type: str | None = Query(default=None),
        tag: str | None = Query(default=None),
        query: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ):
        scope = scope_from_request(request)
        extra = {}
        if scope is not None:
            extra = {
                "project_codes": list(scope.projects),
                "include_unscoped": scope.include_unscoped,
            }
        return ok(
            asset_service.list_assets(
                review_status=review_status,
                task_id=task_id,
                asset_type=asset_type,
                tag=tag,
                query=query,
                limit=limit,
                offset=offset,
                **extra,
            )
        )

    @router.post("/assets/import")
    async def import_asset(
        file: UploadFile = File(...),
        asset_type: str | None = Form(default=None),
        logical_name: str | None = Form(default=None),
        task_id: str | None = Form(default=None),
        source: str = Form(default="UPLOAD"),
    ):
        data = await read_upload(
            file, max_bytes=services.config.asset_max_bytes, label="asset"
        )
        detail = asset_service.import_bytes(
            filename=file.filename or "asset",
            data=data,
            asset_type=asset_type,
            logical_name=logical_name,
            task_id=task_id,
            source=source,
        )
        return ok(detail, status_code=201)

    @router.get("/assets/{asset_id}")
    async def get_asset(asset_id: str, request: Request):
        return ok(_guard_asset(services, request, asset_id))

    @router.get("/assets/{asset_id}/preview")
    async def preview_asset(asset_id: str, request: Request):
        _guard_asset(services, request, asset_id)
        path, media_type = asset_service.preview_file(asset_id)
        return FileResponse(path, media_type=media_type)

    @router.get("/assets/{asset_id}/thumbnail")
    async def thumbnail_asset(asset_id: str, request: Request):
        """模型卡片的静态截图：缓存命中直接返回，未命中才调用 Blender 渲染。"""
        _guard_asset(services, request, asset_id)
        from assets.model_thumbnails import ensure_model_thumbnail

        try:
            path = await asyncio.to_thread(
                ensure_model_thumbnail,
                asset_service=services.assets,
                blender_client=getattr(services, "blender", None),
                data_root=services.config.data_root,
                asset_id=asset_id,
            )
        except AppError:
            raise
        except Exception as exc:  # noqa: BLE001 - 单个截图失败不影响其它资产
            raise AppError(500, "THUMBNAIL_FAILED", f"模型截图生成失败: {exc}") from exc
        return FileResponse(
            path,
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @router.get("/assets/{asset_id}/versions")
    async def asset_versions(asset_id: str, request: Request):
        _guard_asset(services, request, asset_id)
        return ok(asset_service.versions(asset_id))

    @router.get("/assets/{asset_id}/versions/compare")
    async def compare_versions(
        asset_id: str,
        request: Request,
        from_version: int = Query(..., ge=1),
        to_version: int = Query(..., ge=1),
    ):
        _guard_asset(services, request, asset_id)
        return ok(
            asset_service.compare_versions(asset_id, from_version, to_version)
        )

    @router.put("/assets/{asset_id}/tags")
    async def set_tags(asset_id: str, body: AssetTagsRequest):
        return ok(asset_service.set_tags(asset_id, body.tags))

    @router.post("/assets/{asset_id}/versions")
    async def add_version(
        asset_id: str,
        file: UploadFile = File(...),
        task_id: str | None = Form(default=None),
        source: str = Form(default="UPLOAD"),
    ):
        data = await read_upload(
            file, max_bytes=services.config.asset_max_bytes, label="asset"
        )
        detail = asset_service.add_version(
            asset_id,
            filename=file.filename or "asset",
            data=data,
            task_id=task_id,
            source=source,
        )
        return ok(detail, status_code=201)

    @router.post("/assets/{asset_id}/review")
    async def review_asset(asset_id: str, body: AssetReviewRequest):
        detail = asset_service.review(
            asset_id,
            decision=body.decision,
            reason=body.reason,
            reviewer=body.reviewer,
        )
        return ok(detail)

    @router.post("/assets/review/batch")
    async def review_assets_batch(body: AssetBatchReviewRequest, request: Request):
        # 复用单条审核逻辑；逐项执行以便部分失败也能返回明确结果。
        reviewed: list[dict] = []
        failed: list[dict] = []
        seen: set[str] = set()
        for asset_id in body.asset_ids:
            if asset_id in seen:
                continue
            seen.add(asset_id)
            try:
                _guard_asset(services, request, asset_id)
                detail = asset_service.review(
                    asset_id,
                    decision=body.decision,
                    reason=body.reason,
                    reviewer=body.reviewer,
                )
                reviewed.append(detail)
            except AppError as exc:
                failed.append(
                    {
                        "asset_id": asset_id,
                        "error_code": exc.error_code,
                        "message": exc.message,
                    }
                )
        return ok(
            {
                "reviewed": reviewed,
                "failed": failed,
                "succeeded": len(reviewed),
                "failed_count": len(failed),
            }
        )

    @router.delete("/assets/{asset_id}")
    async def delete_asset(
        asset_id: str,
        request: Request,
        confirm: bool = Query(default=False),
        reason: str | None = Query(default=None),
    ):
        if not confirm:
            raise AppError(
                409,
                "OPERATION_REQUIRES_APPROVAL",
                "删除资产属于破坏性操作，需显式确认（confirm=true）",
                details={"asset_id": asset_id},
            )
        _guard_asset(services, request, asset_id)
        return ok(asset_service.delete(asset_id, reason=reason))

    @router.post("/assets/delete/batch")
    async def delete_assets_batch(body: AssetBatchDeleteRequest, request: Request):
        # 与批量审核一致：逐项执行，部分失败也返回明确结果。
        if not body.confirm:
            raise AppError(
                409,
                "OPERATION_REQUIRES_APPROVAL",
                "批量删除资产属于破坏性操作，需显式确认（confirm=true）",
            )
        deleted: list[dict] = []
        failed: list[dict] = []
        seen: set[str] = set()
        for asset_id in body.asset_ids:
            if asset_id in seen:
                continue
            seen.add(asset_id)
            try:
                _guard_asset(services, request, asset_id)
                deleted.append(asset_service.delete(asset_id, reason=body.reason))
            except AppError as exc:
                failed.append(
                    {
                        "asset_id": asset_id,
                        "error_code": exc.error_code,
                        "message": exc.message,
                    }
                )
        return ok(
            {
                "deleted": deleted,
                "failed": failed,
                "succeeded": len(deleted),
                "failed_count": len(failed),
            }
        )

    @router.post("/assets/{asset_id}/ue-import")
    async def import_asset_to_ue(asset_id: str, body: UeImportRequest):
        detail = asset_service.get(asset_id)
        if detail["review_status"] != "APPROVED":
            raise AppError(409, "ASSET_NOT_APPROVED", "资产未通过审核，不能导入 UE")
        if services.ue is None:
            raise AppError(
                503,
                "NOT_CONFIGURED",
                "UE 适配器未初始化，无法导入",
                details={"asset_id": asset_id},
            )
        # stored_path 可能是历史遗留的旧目录前缀，统一解析到当前资产库的规范路径。
        source_path, current_version = asset_service.current_import_file(asset_id)
        asset_format = str(current_version.get("format") or "").upper()
        if asset_format in _UE_MODEL_FORMATS:
            tool, default_target = "import_model", "/Game/Generated/Models"
        elif asset_format in _UE_MEDIA_FORMATS:
            raise AppError(
                400,
                "UNSUPPORTED_ASSET_TYPE",
                f"{asset_format} 资产不能直接导入 UE，请先转成图片或模型",
                details={"asset_id": asset_id, "format": asset_format},
            )
        else:
            tool, default_target = "import_texture", "/Game/Generated/Textures"
        params: dict[str, object] = {
            "source_path": str(source_path),
            "content_path": body.target or default_target,
            "asset_name": detail["logical_name"],
        }
        if body.overwrite:
            params["overwrite"] = True
        # Unreal* 异常均为 AppError 子类，直接交由全局错误处理返回。
        response_body = services.ue.execute_tool(tool, params)
        result = response_body.get("data")
        if not isinstance(result, dict):
            result = {}
        ue_object_path = result.get("object_path") or result.get("asset_path")
        if not ue_object_path:
            raise AppError(
                409,
                "UNKNOWN_EXECUTION_OUTCOME",
                "UE 未返回导入后的对象路径，请到编辑器内人工核对",
                details={
                    "asset_id": asset_id,
                    "operation_id": response_body.get("operation_id"),
                },
            )
        updated = asset_service.set_ue_object_path(asset_id, str(ue_object_path))
        return ok(updated)

    return router
