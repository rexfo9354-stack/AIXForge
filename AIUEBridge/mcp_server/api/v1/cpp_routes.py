"""受确认保护的 C++ 写入与 UBT 编译。"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from api.v1.http_utils import ok
from api.v1.services import V1Services
from cpp_build import build_editor_target, write_actor_class


class WriteClassBody(BaseModel):
    class_name: str = Field(min_length=2, max_length=41)
    confirm: bool = False
    overwrite: bool = False


class BuildBody(BaseModel):
    confirm: bool = False


def build_router(services: V1Services) -> APIRouter:
    del services
    router = APIRouter(prefix="/api/v1/cpp", tags=["cpp"])

    @router.post("/classes")
    async def write_class(body: WriteClassBody):
        written = write_actor_class(
            body.class_name,
            confirm=body.confirm,
            overwrite=body.overwrite,
        )
        return ok(written, status_code=201)

    @router.post("/build")
    async def build_editor(body: BuildBody):
        return ok(build_editor_target(confirm=body.confirm))

    return router
