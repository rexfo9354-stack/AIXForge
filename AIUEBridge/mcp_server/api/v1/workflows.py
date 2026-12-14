"""v1 工作流路由。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from pydantic import BaseModel, Field

from api.v1.errors import request_id_of
from api.v1.http_utils import ok, read_upload
from api.v1.services import V1Services
from workflows.service import WorkflowService

MAX_WORKFLOW_BYTES = 20 * 1024 * 1024


class DefaultWorkflowRequest(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)


class BatchCreateRequest(BaseModel):
    """受限批量生成请求：每批任务数受 MAX_BATCH_SIZE 与工作流 max_batch 双重限制。"""

    workflow_id: str = Field(..., min_length=1, max_length=64)
    parameters: dict[str, Any] = Field(default_factory=dict)
    count: int = Field(..., ge=1, le=1000)
    session_id: str | None = Field(default=None, max_length=200)
    ue_target: dict[str, Any] = Field(default_factory=dict)
    approval: dict[str, Any] = Field(default_factory=dict)
    # 任务级 QA 配置，不进入 parameters，也不参与 ComfyUI token 映射。
    qa_profile: dict[str, Any] = Field(default_factory=dict)
    # 仅决定 asset_register 步骤的资产类型；未指定时按 workflow_id 推导。
    asset_type: str | None = Field(default=None, max_length=32)
    auto_approve: bool = True


def build_router(services: V1Services) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["workflows"])
    workflow_service: WorkflowService = services.workflows

    @router.get("/workflows")
    async def list_workflows(enabled: bool | None = None):
        return ok(workflow_service.list_workflows(enabled=enabled))

    @router.post("/workflows/validate-all")
    async def validate_all():
        return ok(workflow_service.validate_all())

    @router.put("/workflows/default")
    async def set_default(body: DefaultWorkflowRequest):
        detail = workflow_service.set_default(body.id)
        return ok({"default_workflow_id": detail["workflow_id"], "workflow": detail})

    @router.post("/workflows")
    async def register_workflow(
        workflow_file: UploadFile = File(...),
        schema_file: UploadFile | None = File(default=None),
        workflow_id: str | None = Form(default=None),
        name: str | None = Form(default=None),
        resource_class: str | None = Form(default=None),
        version: int | None = Form(default=None),
        max_batch: int | None = Form(default=None),
    ):
        workflow_bytes = await read_upload(
            workflow_file, max_bytes=MAX_WORKFLOW_BYTES, label="workflow"
        )
        schema_bytes = None
        if schema_file is not None:
            schema_bytes = await read_upload(
                schema_file, max_bytes=MAX_WORKFLOW_BYTES, label="schema"
            )
        detail = workflow_service.register(
            workflow_bytes=workflow_bytes,
            schema_bytes=schema_bytes,
            workflow_id=workflow_id,
            name=name,
            resource_class=resource_class,
            version=version,
            max_batch=max_batch,
            filename=workflow_file.filename,
        )
        return ok(detail, status_code=201)

    @router.get("/workflows/{workflow_id}")
    async def get_workflow(workflow_id: str):
        return ok(workflow_service.get(workflow_id))

    @router.get("/workflows/{workflow_id}/schema")
    async def get_schema(workflow_id: str):
        return ok(workflow_service.schema(workflow_id))

    @router.get("/workflows/{workflow_id}/validate")
    async def get_validation(workflow_id: str):
        detail = workflow_service.get(workflow_id)
        validation = detail.get("validation") or {"valid": False, "errors": []}
        return ok(
            {
                "workflow_id": workflow_id,
                "version": detail["version"],
                "valid": bool(validation.get("valid")),
                "errors": validation.get("errors", []),
                "checked_at": validation.get("checked_at"),
                "schema_hash": validation.get("schema_hash"),
            }
        )

    @router.post("/workflows/{workflow_id}/validate")
    async def validate_workflow(workflow_id: str):
        return ok(workflow_service.validate(workflow_id))

    @router.get("/workflows/{workflow_id}/examples")
    async def workflow_examples(workflow_id: str):
        return ok(workflow_service.examples(workflow_id))

    # ---------------------------------------------------------------- 受限批量
    @router.post("/batches")
    async def create_batch(body: BatchCreateRequest, request: Request):
        if services.batches is None:
            raise RuntimeError("批量服务未初始化")
        batch = services.batches.create(
            workflow_id=body.workflow_id,
            parameters=body.parameters,
            count=body.count,
            session_id=body.session_id,
            ue_target=body.ue_target,
            approval=body.approval,
            qa_profile=body.qa_profile,
            asset_type=body.asset_type,
            auto_approve=body.auto_approve,
            request_id=request_id_of(request),
        )
        return ok(batch, status_code=201)

    @router.get("/batches")
    async def list_batches(limit: int = Query(default=20, ge=1, le=100)):
        if services.batches is None:
            raise RuntimeError("批量服务未初始化")
        return ok(services.batches.list_batches(limit=limit))

    @router.get("/batches/{batch_id}")
    async def get_batch(batch_id: str):
        if services.batches is None:
            raise RuntimeError("批量服务未初始化")
        return ok(services.batches.get(batch_id))

    return router
