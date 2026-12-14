"""UVPS HTTP 接口。

写回短剧项目的 apply 不在本阶段开放。diff 固定为 dry_run。
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from api.v1.http_utils import ok
from api.v1.services import V1Services
from observability.token_usage import TokenUsageStore
from uvps.schemas.plan import UvpsPlan
from uvps.service import PlanService


class PlanBody(BaseModel):
    plan: UvpsPlan


class ImportBody(BaseModel):
    project_id: str
    episode_id: str | None = None


class DiffBody(BaseModel):
    version: int | None = None
    dry_run: bool = True
    confirmed: bool = False


class GenerateOptions(BaseModel):
    generate_characters: bool = True
    generate_scenes: bool = True
    generate_storyboard: bool = True
    use_llm: bool = True


class GenerateSource(BaseModel):
    type: str = "text"
    content: str = ""


class GenerateBody(BaseModel):
    project_id: str | None = None
    episode_id: str | None = None
    source: GenerateSource = Field(default_factory=GenerateSource)
    options: GenerateOptions = Field(default_factory=GenerateOptions)


class RepairBody(BaseModel):
    version: int | None = None


class ValidateBody(BaseModel):
    version: int | None = None
    workflow_id: str | None = None
    workflow_version: str | None = None


class CompileBody(BaseModel):
    version: int | None = None
    adapter_id: str = "minimax_h3_ref2vid"
    workflow_id: str | None = None
    workflow_version: str | None = None


def build_router(services: V1Services) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["uvps"])
    token_store = TokenUsageStore(services.config.data_root + "/token_usage.db")
    plans = PlanService(
        services.db,
        services.assets,
        config=services.config,
        token_store=token_store,
        workflows=services.workflows,
    )

    def actor(request: Request) -> str | None:
        name = getattr(request.state, "principal_name", None)
        return str(name) if name else None

    @router.post("/uvps/plans/import")
    async def import_plan(body: ImportBody, request: Request):
        stored = plans.import_project(
            body.project_id,
            episode_id=body.episode_id,
            created_by=actor(request),
        )
        return ok(stored, status_code=201)

    @router.post("/uvps/plans")
    async def create_plan(body: PlanBody, request: Request):
        stored = plans.create(body.plan, created_by=actor(request))
        return ok(stored, status_code=201)

    @router.get("/uvps/plans")
    async def list_plans(project_id: str | None = None):
        items = plans.repo.list_plans(project_id)
        return ok({"items": items, "total": len(items)})

    @router.get("/uvps/plans/{plan_id}")
    async def get_plan(plan_id: str):
        return ok(plans.repo.get_plan(plan_id))

    @router.put("/uvps/plans/{plan_id}")
    async def save_plan(plan_id: str, body: PlanBody, request: Request):
        stored = plans.save_version(plan_id, body.plan, created_by=actor(request))
        return ok(stored)

    @router.get("/uvps/plans/{plan_id}/versions")
    async def list_versions(plan_id: str):
        items = plans.repo.list_versions(plan_id)
        return ok({"items": items, "total": len(items)})

    @router.get("/uvps/plans/{plan_id}/versions/{version}")
    async def get_version(plan_id: str, version: int):
        return ok(plans.repo.get_version(plan_id, version))

    @router.post("/uvps/plans/{plan_id}/archive")
    async def archive_plan(plan_id: str, request: Request):
        return ok(plans.archive(plan_id, created_by=actor(request)))

    @router.post("/uvps/plans/{plan_id}/diff")
    async def diff_plan(plan_id: str, body: DiffBody):
        result = plans.diff(plan_id, body.version, dry_run=body.dry_run)
        return ok(result)

    @router.post("/uvps/plans/{plan_id}/generate")
    async def generate_plan(plan_id: str, body: GenerateBody, request: Request):
        stored = plans.generate(
            plan_id,
            script=body.source.content,
            source_type=body.source.type,
            episode_id=body.episode_id,
            project_id=body.project_id,
            use_llm=body.options.use_llm,
            include_characters=body.options.generate_characters,
            include_scenes=body.options.generate_scenes,
            include_storyboard=body.options.generate_storyboard,
            operation="generate",
            created_by=actor(request),
        )
        return ok(stored)

    @router.post("/uvps/plans/{plan_id}/repair")
    async def repair_plan(plan_id: str, body: RepairBody, request: Request):
        stored = plans.repair(plan_id, version=body.version, created_by=actor(request))
        return ok(stored)

    @router.post("/uvps/plans/{plan_id}/replan")
    async def replan(plan_id: str, body: GenerateBody, request: Request):
        stored = plans.generate(
            plan_id,
            script=body.source.content,
            source_type=body.source.type,
            episode_id=body.episode_id,
            project_id=body.project_id,
            use_llm=body.options.use_llm,
            include_characters=body.options.generate_characters,
            include_scenes=body.options.generate_scenes,
            include_storyboard=body.options.generate_storyboard,
            operation="replan",
            created_by=actor(request),
        )
        return ok(stored)

    @router.get("/uvps/plans/{plan_id}/llm-runs")
    async def list_llm_runs(plan_id: str):
        items = plans.list_runs(plan_id)
        return ok({"items": items, "total": len(items)})

    @router.post("/uvps/plans/{plan_id}/validate")
    async def validate_existing_plan(plan_id: str, body: ValidateBody):
        return ok(
            plans.validate(
                plan_id,
                version=body.version,
                workflow_id=body.workflow_id,
                workflow_version=body.workflow_version,
            )
        )

    @router.get("/uvps/plans/{plan_id}/validations")
    async def list_plan_validations(plan_id: str):
        items = plans.list_validations(plan_id)
        return ok({"items": items, "total": len(items)})

    @router.get("/uvps/validations/{validation_id}")
    async def get_validation(validation_id: str):
        return ok(plans.get_validation(validation_id))

    @router.post("/uvps/plans/{plan_id}/compile")
    async def compile_plan_route(plan_id: str, body: CompileBody):
        return ok(
            plans.compile(
                plan_id,
                version=body.version,
                adapter_id=body.adapter_id,
                workflow_id=body.workflow_id,
                workflow_version=body.workflow_version,
            )
        )

    @router.get("/uvps/plans/{plan_id}/compiles")
    async def list_plan_compiles(plan_id: str):
        items = plans.list_compiles(plan_id)
        return ok({"items": items, "total": len(items)})

    @router.get("/uvps/compiles/{compile_id}")
    async def get_compile(compile_id: str):
        return ok(plans.get_compile(compile_id))

    @router.get("/uvps/adapters")
    async def list_uvps_adapters():
        items = plans.list_adapter_catalog()
        return ok({"items": items, "total": len(items)})

    return router
