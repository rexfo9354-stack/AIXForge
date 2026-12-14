"""统一生成入口：文生图 / 图生视频 / 文生视频 / 图生3D模型 / 换背景 / 音乐生成。

只做「生成模式 → 版本化工作流模板」解析与计划组装，实际执行仍交给调度器：
`workflow` 步骤调用 ComfyUI，`asset_register` 步骤把产物登记进资产库。
这样控制台、UE 插件与 ComfyUI 侧共用同一套后端契约。
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from api.v1.errors import request_id_of
from api.v1.http_utils import ok
from api.v1.services import V1Services
from observability.errors import AppError
from tasks.models import StepSpec, TaskCreateRequest

# 模式 → 默认模板 / 资产类型。视频模板登记后即可直接复用，无需改接口。
GENERATION_MODES: dict[str, dict[str, str]] = {
    "text2img": {
        "label": "文生图",
        "workflow_id": "text2img_zimage",
        "asset_type": "TEXTURE",
    },
    "img2vid": {
        "label": "图生视频",
        "workflow_id": "img2vid_minimax_h3",
        "asset_type": "VIDEO",
    },
    "text2vid": {
        "label": "文生视频",
        "workflow_id": "text2vid_minimax_h3",
        "asset_type": "VIDEO",
    },
    # 三段串联 24 秒：一次提交自动跑 3×8s 并抽尾帧接缝、拼接成片。
    # chain 任务不绑定单一工作流模板，可用性取决于两个段模板是否登记启用。
    "video_chain24": {
        "label": "三段串联24秒",
        "workflow_id": "",
        "asset_type": "VIDEO",
    },
    "img23d": {
        "label": "图生3D模型",
        "workflow_id": "img23d_trellis2_multi",
        "asset_type": "MODEL",
    },
    # Pixal3D 原生多视图：4 张 front/left/back/right 参考图，独立工作流，不改 v11。
    "img23d_pixal3d": {
        "label": "图生3D · Pixal3D MV",
        "workflow_id": "img23d_pixal3d_mv_v1",
        "asset_type": "MODEL",
    },
    # 图像编辑（换背景）：以原图为条件做局部重绘，产物是图片而非贴图。
    "img2img_bg_replace": {
        "label": "换背景",
        "workflow_id": "img2img_bg_replace",
        "asset_type": "IMAGE",
    },
    # 多参考图换背景：参考图数量不设上限，按实际上传张数串成 IMAGE batch。
    "img2img_bg_replace_multi": {
        "label": "换背景 · 多图",
        "workflow_id": "img2img_bg_replace_multi",
        "asset_type": "IMAGE",
    },
    # 音乐生成：ACE-Step 1.5 AIO Turbo（8 步 cfg=1.0），产物是 FLAC 音频。
    "ace_step15": {
        "label": "音乐生成",
        "workflow_id": "ace_step15",
        "asset_type": "AUDIO",
    },
    # 音乐生成：Stability AI Stable Audio 3 Small-Music（官方模板 50 步 cfg=7，lcm），
    # 产物是 FLAC 音频，最长 120 秒。
    "stable_audio3": {
        "label": "Stable Audio 3 音乐",
        "workflow_id": "stable_audio3",
        "asset_type": "AUDIO",
    },
    # 图像生成：FLUX.1-dev FP8 单文件 checkpoint（含文本编码器），产物为 PNG 图片。
    "flux1_dev": {
        "label": "FLUX.1-dev 文生图",
        "workflow_id": "flux1_dev",
        "asset_type": "IMAGE",
    },
}

# 三段串联依赖的段工作流模板（auto 用单帧 i2v，keyframe 用首尾帧双控）。
CHAIN_REQUIRED_WORKFLOWS = ("img2vid_minimax_h3", "minimax_h3_firstlast")


class GenerateRequest(BaseModel):
    mode: Literal[
        "text2img",
        "img2vid",
        "text2vid",
        "video_chain24",
        "img23d",
        "img23d_pixal3d",
        "img2img_bg_replace",
        "img2img_bg_replace_multi",
        "ace_step15",
        "stable_audio3",
        "flux1_dev",
    ]
    parameters: dict[str, Any] = Field(default_factory=dict)
    workflow_id: str | None = Field(default=None, max_length=100)
    session_id: str | None = Field(default=None, max_length=200)
    idempotency_key: str | None = Field(default=None, max_length=200)
    auto_approve: bool = True


def _enabled_workflow_ids(services: V1Services) -> set[str]:
    items = services.workflows.list_workflows(enabled=True).get("items") or []
    return {str(item.get("workflow_id")) for item in items if item.get("workflow_id")}


def _validate_chain_parameters(parameters: dict[str, Any]) -> None:
    """三段串联参数校验：结构错误直接 400，不进调度队列。"""
    chain_mode = str(parameters.get("chain_mode") or "auto")
    if chain_mode not in {"auto", "keyframe"}:
        raise AppError(
            400, "VALIDATION_ERROR", f"不支持的串联模式: {chain_mode}"
        )
    prompts = parameters.get("prompts")
    if (
        not isinstance(prompts, list)
        or len(prompts) != 3
        or not all(isinstance(p, str) and p.strip() for p in prompts)
    ):
        raise AppError(
            400,
            "VALIDATION_ERROR",
            "三段串联需要正好 3 段非空提示词（用 --- 分隔三段）",
        )
    if chain_mode == "auto":
        if not str(parameters.get("first_image") or "").strip():
            raise AppError(
                400,
                "VALIDATION_ERROR",
                "auto 串联需要 1 张开场首帧图（first_image）",
            )
    else:
        keys = parameters.get("keyframes")
        if (
            not isinstance(keys, list)
            or len(keys) not in (4, 6)
            or not all(isinstance(k, str) and k.strip() for k in keys)
        ):
            raise AppError(
                400,
                "VALIDATION_ERROR",
                "keyframe 串联需要 4 张共享接缝关键帧（K0-K3）或 6 张独立首尾帧"
                "（S1首/S1尾/S2首/S2尾/S3首/S3尾）",
            )


def _build_chain_steps(parameters: dict[str, Any]) -> list[StepSpec]:
    return [
        StepSpec(
            step_type="video_chain",
            resource_class="GPU_HEAVY",
            input={
                # 段参数平铺传递；执行器从 step.input["chain"] 读取，
                # 这里同时保留一份平铺字段便于审计查看。
                "chain": parameters,
                "timeout_seconds": 7200,
            },
            timeout_seconds=7200,
            max_attempts=1,
        ),
        StepSpec(
            step_type="asset_register",
            resource_class="CPU_IO",
            depends_on=[0],
            input={"asset_type": "VIDEO", "source": "COMFYUI"},
            timeout_seconds=300,
            max_attempts=2,
        ),
    ]


def build_router(services: V1Services) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["generate"])

    @router.get("/generate/modes")
    async def list_modes():
        """返回可用生成模式；未注册模板的模式在前端置灰。"""
        enabled = _enabled_workflow_ids(services)
        items = []
        for mode, spec in GENERATION_MODES.items():
            if mode == "video_chain24":
                # 三段串联不绑定单一模板：两个段工作流都启用才算可用
                available = all(wf in enabled for wf in CHAIN_REQUIRED_WORKFLOWS)
                workflow_id = "video_chain24"
            else:
                available = spec["workflow_id"] in enabled
                workflow_id = spec["workflow_id"]
            items.append(
                {
                    "mode": mode,
                    "label": spec["label"],
                    "workflow_id": workflow_id,
                    "asset_type": spec["asset_type"],
                    "available": available,
                }
            )
        return ok({"items": items})

    @router.post("/generate")
    async def create_generation(body: GenerateRequest, request: Request):
        spec = GENERATION_MODES[body.mode]
        parameters = dict(body.parameters)
        prompt = str(parameters.get("prompt") or "").strip()

        if body.mode == "video_chain24":
            # 三段串联：不绑定单一 workflow_id（避免 schema 校验拦掉 chain 参数），
            # 依赖检查改查两个段模板；参数结构在此处手动校验。
            enabled = _enabled_workflow_ids(services)
            missing = [wf for wf in CHAIN_REQUIRED_WORKFLOWS if wf not in enabled]
            if missing:
                raise AppError(
                    409,
                    "WORKFLOW_NOT_REGISTERED",
                    f"三段串联需要的段工作流未注册或已停用: {', '.join(missing)}",
                    details={"mode": body.mode, "missing": missing},
                )
            _validate_chain_parameters(parameters)
            prompts = parameters.get("prompts") or []
            request_text = f"三段串联24秒: {str(prompts[0])[:120]}".strip()
            steps = _build_chain_steps(parameters)
            task_request = TaskCreateRequest(
                request_text=request_text,
                session_id=body.session_id,
                parameters=parameters,
                steps=steps,
                idempotency_key=body.idempotency_key,
                auto_approve=body.auto_approve,
            )
            task, deduplicated = services.tasks.create(
                task_request, request_id=request_id_of(request)
            )
            payload = dict(task)
            payload.update(
                {
                    "mode": body.mode,
                    "workflow_id": "video_chain24",
                    "asset_type": spec["asset_type"],
                    "deduplicated": deduplicated,
                    "status_url": f"/api/v1/tasks/{task['task_id']}",
                }
            )
            return ok(payload, status_code=200 if deduplicated else 201)

        workflow_id = (body.workflow_id or spec["workflow_id"]).strip()
        if workflow_id not in _enabled_workflow_ids(services):
            raise AppError(
                409,
                "WORKFLOW_NOT_REGISTERED",
                f"{spec['label']} 需要的工作流模板未注册或已停用: {workflow_id}",
                details={"mode": body.mode, "workflow_id": workflow_id},
            )

        steps = [
            StepSpec(
                step_type="workflow",
                resource_class="GPU_HEAVY",
                input={
                    "workflow_id": workflow_id,
                    "parameters": parameters,
                    # 执行器从 step input 读取该值；视频生成需要更长跟踪时间。
                    "timeout_seconds": 1800,
                },
                timeout_seconds=1800,
                # 结果未知时不重复提交，避免同一提示词在 ComfyUI 里跑两遍。
                max_attempts=1,
            ),
            StepSpec(
                step_type="asset_register",
                resource_class="CPU_IO",
                depends_on=[0],
                input={"asset_type": spec["asset_type"], "source": "COMFYUI"},
                timeout_seconds=300,
                max_attempts=2,
            ),
        ]
        task_request = TaskCreateRequest(
            request_text=f"{spec['label']}: {prompt[:120]}".strip(),
            session_id=body.session_id,
            workflow_id=workflow_id,
            parameters=parameters,
            steps=steps,
            idempotency_key=body.idempotency_key,
            auto_approve=body.auto_approve,
        )
        task, deduplicated = services.tasks.create(
            task_request, request_id=request_id_of(request)
        )
        payload = dict(task)
        payload.update(
            {
                "mode": body.mode,
                "workflow_id": workflow_id,
                "asset_type": spec["asset_type"],
                "deduplicated": deduplicated,
                "status_url": f"/api/v1/tasks/{task['task_id']}",
            }
        )
        return ok(payload, status_code=200 if deduplicated else 201)

    return router
