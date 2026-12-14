"""Plan Validator：在计划落库前做结构性校验。

只做计划层面的检查（步骤类型白名单、依赖前向、幂等键唯一、资源与超时上限），
工作流参数校验仍由 WorkflowService 负责。
"""

from __future__ import annotations

from typing import Any

from plans.models import PLAN_VERSION, PlanDocument

# 编排层允许出现的全部步骤类型（ComfyUI 变体 + 资产登记 + UE 工具）。
ALLOWED_STEP_TYPES = frozenset(
    {
        "workflow",
        "comfyui",
        "comfyui_text2img",
        "comfyui_image2image",
        "asset_register",
        "blender_import",
        "blender_uv",
        "blender_lod",
        "blender_optimize",
        "blender_preview",
        "blender_export",
        "blender_tool",
        "ue_import_texture",
        "ue_create_material",
        "ue_save_asset",
        "ue_capture_screenshot",
        "ue_tool",
        "manual",
    }
)

MAX_PLAN_STEPS = 50
MAX_STEP_TIMEOUT_SECONDS = 3600.0


def _dep_index(raw: Any) -> int | None:
    """把依赖引用解析为 0 基下标；无法解析返回 None。"""
    if isinstance(raw, int):
        return raw
    text = str(raw).strip()
    if text.startswith("s") and text[1:].isdigit():
        return int(text[1:]) - 1
    if text.isdigit():
        return int(text)
    return None


def validate_plan(plan: PlanDocument) -> list[dict[str, Any]]:
    """返回错误列表；空列表表示计划有效。"""
    errors: list[dict[str, Any]] = []

    if plan.plan_version != PLAN_VERSION:
        errors.append(
            {
                "field": "plan_version",
                "message": f"不支持的计划版本: {plan.plan_version}（当前支持 {PLAN_VERSION}）",
            }
        )

    steps = plan.steps
    if len(steps) > MAX_PLAN_STEPS:
        errors.append(
            {"field": "steps", "message": f"步骤数超过上限 {MAX_PLAN_STEPS}"}
        )

    seen_keys: set[str] = set()
    for index, step in enumerate(steps):
        prefix = f"steps[{index}]"
        if step.step_type not in ALLOWED_STEP_TYPES:
            errors.append(
                {
                    "field": f"{prefix}.step_type",
                    "message": f"未注册的步骤类型: {step.step_type}",
                }
            )
        if step.timeout_seconds > MAX_STEP_TIMEOUT_SECONDS:
            errors.append(
                {
                    "field": f"{prefix}.timeout_seconds",
                    "message": f"步骤超时超过上限 {MAX_STEP_TIMEOUT_SECONDS:.0f}s",
                }
            )
        if step.idempotency_key:
            if step.idempotency_key in seen_keys:
                errors.append(
                    {
                        "field": f"{prefix}.idempotency_key",
                        "message": f"幂等键重复: {step.idempotency_key}",
                    }
                )
            seen_keys.add(step.idempotency_key)
        for raw in step.depends_on:
            ref = _dep_index(raw)
            if ref is None or ref < 0 or ref >= len(steps):
                errors.append(
                    {"field": f"{prefix}.depends_on", "message": f"依赖引用无效: {raw!r}"}
                )
            elif ref >= index:
                errors.append(
                    {
                        "field": f"{prefix}.depends_on",
                        "message": "依赖只能指向更早的步骤",
                    }
                )
    return errors
