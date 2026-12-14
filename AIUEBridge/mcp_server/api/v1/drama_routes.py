"""短剧项目数据接口。

- GET /api/v1/drama/projects          项目列表（摘要）
- GET /api/v1/drama/projects/{id}     单项目整包数据（project + others）
- PUT /api/v1/drama/projects/{id}/characters/{char_id}/styles
                                      只更新单个角色的风格图列表（就地写回整包 doc）
- PUT /api/v1/drama/projects/{id}/characters/{char_id}
                                      新增 / 更新单个角色档案（空模板新建、档案编辑共用）
- DELETE /api/v1/drama/projects/{id}/characters/{char_id}
                                      删除单个角色
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from api.v1.http_utils import ok
from api.v1.services import V1Services
from drama.repository import DramaProjectRepo
from observability.errors import AppError


class CharacterStylesUpdate(BaseModel):
    """全量替换某角色的 styles 列表（用于删除 / 新增风格图后持久化）。"""

    styles: list[dict] = Field(default_factory=list)


class CharacterUpsert(BaseModel):
    """新增 / 更新单个角色档案（空模板新建、档案编辑共用）。"""

    character: dict = Field(default_factory=dict)


def build_router(services: V1Services) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["drama"])
    repo = DramaProjectRepo(services.db)

    @router.get("/drama/projects")
    async def list_drama_projects():
        items = repo.list_docs()
        return ok({"items": items, "total": len(items)})

    @router.get("/drama/projects/{project_id}")
    async def get_drama_project(project_id: str):
        doc = repo.get_doc(project_id)
        if doc is None:
            raise AppError(404, "DRAMA_PROJECT_NOT_FOUND", "短剧项目不存在")
        # 保持与前端 window.WJ 完全一致的形状：{ project, others, _meta }
        return ok(doc)

    @router.put("/drama/projects/{project_id}/characters/{char_id}/styles")
    async def update_character_styles(project_id: str, char_id: str, body: CharacterStylesUpdate):
        doc = repo.get_doc(project_id)
        if doc is None:
            raise AppError(404, "DRAMA_PROJECT_NOT_FOUND", "短剧项目不存在")
        project = doc.get("project") or {}
        chars = project.get("characters") or []
        target = next((c for c in chars if c.get("id") == char_id), None)
        if target is None:
            raise AppError(404, "DRAMA_CHARACTER_NOT_FOUND", f"角色不存在: {char_id}")
        target["styles"] = body.styles
        doc.pop("_meta", None)  # 版本号由 upsert_doc 重新生成，避免把读取元数据写回
        version = repo.upsert_doc(project_id, doc)
        return ok({"version": version, "styles": body.styles})

    @router.put("/drama/projects/{project_id}/characters/{char_id}")
    async def upsert_character(project_id: str, char_id: str, body: CharacterUpsert):
        """存在则合并更新，不存在则追加到角色列表末尾（空模板新建走这里）。"""
        doc = repo.get_doc(project_id)
        if doc is None:
            raise AppError(404, "DRAMA_PROJECT_NOT_FOUND", "短剧项目不存在")
        project = doc.get("project") or {}
        chars = project.get("characters") or []
        incoming = dict(body.character)
        incoming["id"] = char_id
        target = next((c for c in chars if c.get("id") == char_id), None)
        if target is None:
            chars.append(incoming)
        else:
            target.update(incoming)
        project["characters"] = chars
        stats = project.get("stats") or {}
        stats["chars"] = len(chars)
        project["stats"] = stats
        doc["project"] = project
        doc.pop("_meta", None)
        version = repo.upsert_doc(project_id, doc)
        return ok({"version": version, "character": incoming})

    @router.delete("/drama/projects/{project_id}/characters/{char_id}")
    async def delete_character(project_id: str, char_id: str):
        doc = repo.get_doc(project_id)
        if doc is None:
            raise AppError(404, "DRAMA_PROJECT_NOT_FOUND", "短剧项目不存在")
        project = doc.get("project") or {}
        chars = project.get("characters") or []
        kept = [c for c in chars if c.get("id") != char_id]
        if len(kept) == len(chars):
            raise AppError(404, "DRAMA_CHARACTER_NOT_FOUND", f"角色不存在: {char_id}")
        project["characters"] = kept
        stats = project.get("stats") or {}
        stats["chars"] = len(kept)
        project["stats"] = stats
        doc["project"] = project
        doc.pop("_meta", None)
        version = repo.upsert_doc(project_id, doc)
        return ok({"version": version, "removed": char_id})

    return router
