"""UVPS 生成前校验。只读资产和工作流登记，不提交任务，不改工作流文件。"""

from __future__ import annotations

import re
from typing import Any

from observability.errors import AppError
from uvps.domain.mapper import is_asset_id, is_version_id
from uvps.schemas.plan import SPEC_VERSION, Entity, UvpsPlan
from workflows.validator import validate_parameters

_IDENTITY_TYPES = {
    "character_identity",
    "costume",
    "hairstyle",
    "accessory",
    "object_identity",
    "prop_screen",
    "scene_identity",
    "spatial_continuity",
    "camera_continuity",
    "lighting_continuity",
    "temporal_continuity",
    "audio_continuity",
    "unclassified",
}
_BARE_AT = re.compile(r"(^|\s)@(\s|$)")
_SUBJECT = re.compile(r"<(?:Subject|Picture)\s+(\d+)>|(?:Picture|Subject)\s+(\d+)", re.IGNORECASE)
VALIDATOR_VERSION = "p4"


def validate_plan(
    plan: UvpsPlan,
    *,
    assets: Any | None = None,
    workflows: Any | None = None,
    workflow_id: str | None = None,
    workflow_version: str | None = None,
) -> dict[str, Any]:
    issues: list[dict[str, str]] = []
    issues.extend(_schema(plan))
    issues.extend(_timeline(plan))
    issues.extend(_entities(plan))
    issues.extend(_assets(plan, assets))
    issues.extend(_continuity(plan))
    issues.extend(_prompt(plan))
    issues.extend(
        _workflow(
            plan,
            workflows,
            workflow_id=workflow_id,
            workflow_version=workflow_version,
        )
    )
    errors = sum(1 for item in issues if item["severity"] == "error")
    warnings = sum(1 for item in issues if item["severity"] == "warning")
    return {
        "status": "failed" if errors else "passed",
        "summary": {"errors": errors, "warnings": warnings},
        "issues": issues,
        "validator_version": VALIDATOR_VERSION,
    }


def _issue(code: str, severity: str, path: str, message: str) -> dict[str, str]:
    return {"code": code, "severity": severity, "path": path, "message": message}


def _all_entities(plan: UvpsPlan) -> list[Entity]:
    return plan.entities.characters + plan.entities.scenes + plan.entities.props


def _schema(plan: UvpsPlan) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    if plan.spec_version != SPEC_VERSION:
        issues.append(
            _issue("SCHEMA_INVALID", "error", "spec_version", f"不支持的规范版本: {plan.spec_version}")
        )
    if not plan.metadata.project_id.strip():
        issues.append(_issue("SCHEMA_INVALID", "error", "metadata.project_id", "缺少项目 ID"))
    entity_ids = [item.entity_id for item in _all_entities(plan)]
    if len(entity_ids) != len(set(entity_ids)):
        issues.append(_issue("SCHEMA_INVALID", "error", "entities", "实体 ID 重复"))
    shot_ids = [item.shot_id for item in plan.episode_sequence.shots]
    if len(shot_ids) != len(set(shot_ids)):
        issues.append(_issue("SCHEMA_INVALID", "error", "episode_sequence.shots", "镜头 ID 重复"))
    return issues


def _timeline(plan: UvpsPlan) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    ordered = sorted(
        plan.episode_sequence.shots,
        key=lambda item: (item.time_range.start_ms, item.sequence),
    )
    previous_end: int | None = None
    for shot in ordered:
        path = f"episode_sequence.shots[{shot.shot_id}].time_range"
        start = shot.time_range.start_ms
        end = shot.time_range.end_ms
        if start < 0 or end <= start:
            issues.append(_issue("TIME_INVALID", "error", path, "镜头时间无效"))
        if previous_end is not None and start < previous_end:
            issues.append(_issue("TIME_OVERLAP", "error", path, "镜头时间与上一镜头重叠"))
        previous_end = end
    return issues


def _entities(plan: UvpsPlan) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    known = {item.entity_id for item in _all_entities(plan)}
    for shot in plan.episode_sequence.shots:
        for index, entity_id in enumerate(shot.entities):
            if entity_id not in known:
                issues.append(
                    _issue(
                        "ENTITY_NOT_FOUND",
                        "error",
                        f"episode_sequence.shots[{shot.shot_id}].entities[{index}]",
                        f"镜头引用了不存在的实体: {entity_id}",
                    )
                )
    return issues


def _assets(plan: UvpsPlan, assets: Any | None) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    referenced = {entity_id for shot in plan.episode_sequence.shots for entity_id in shot.entities}
    for entity in _all_entities(plan):
        path = f"entities.{entity.entity_type}s[{entity.entity_id}]"
        if entity.entity_id in referenced and not entity.asset_bindings:
            issues.append(
                _issue("MISSING_REFERENCE", "warning", f"{path}.asset_bindings", "镜头使用了该实体，但没有参考资产")
            )
        for index, binding in enumerate(entity.asset_bindings):
            binding_path = f"{path}.asset_bindings[{index}]"
            if not is_asset_id(binding.asset_id):
                issues.append(
                    _issue("INVALID_ASSET_REF", "error", binding_path, "引用的不是资产 ID")
                )
                continue
            if assets is None:
                issues.append(_issue("ASSET_NOT_FOUND", "error", binding_path, "无法查询资产服务"))
                continue
            try:
                detail = assets.get(binding.asset_id)
            except AppError:
                issues.append(_issue("ASSET_NOT_FOUND", "error", binding_path, "引用的资产不存在"))
                continue
            if binding.asset_version_id:
                if not is_version_id(binding.asset_version_id):
                    issues.append(
                        _issue("INVALID_ASSET_REF", "error", binding_path, "引用的不是资产版本 ID")
                    )
                elif not any(
                    item.get("version_id") == binding.asset_version_id
                    for item in detail.get("versions") or []
                ):
                    issues.append(
                        _issue("ASSET_NOT_FOUND", "error", binding_path, "引用的资产版本不存在")
                    )
            status = str(detail.get("review_status") or "")
            if status == "REJECTED":
                issues.append(_issue("ASSET_REJECTED", "error", binding_path, "资产已驳回，不能作为参考"))
            elif status != "APPROVED":
                issues.append(
                    _issue("ASSET_NOT_APPROVED", "warning", binding_path, f"资产尚未审核通过: {status}")
                )
    return issues


def _continuity(plan: UvpsPlan) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    entities = {item.entity_id: item for item in _all_entities(plan)}
    shot_ids = {item.shot_id for item in plan.episode_sequence.shots}
    grouped: dict[tuple[str, str], list] = {}
    for constraint in plan.continuity_constraints:
        path = f"continuity_constraints[{constraint.constraint_id}]"
        if constraint.type not in _IDENTITY_TYPES:
            issues.append(_issue("CONTINUITY_TYPE_UNKNOWN", "warning", path, "未知的连续性类型"))
        entity_id = str(constraint.scope.get("entity_id") or "")
        if entity_id and entity_id not in entities:
            issues.append(
                _issue("CONTINUITY_ENTITY_MISSING", "error", f"{path}.scope.entity_id", "连续性约束指向不存在的实体")
            )
        for shot_id in constraint.scope.get("shot_ids") or []:
            if shot_id not in shot_ids:
                issues.append(
                    _issue(
                        "CONTINUITY_SHOT_MISSING",
                        "error",
                        f"{path}.scope.shot_ids",
                        f"连续性约束指向不存在的镜头: {shot_id}",
                    )
                )
        entity = entities.get(entity_id)
        if (
            entity is not None
            and constraint.type in {"character_identity", "costume", "hairstyle"}
            and "reference_input" in constraint.enforcement
            and not entity.asset_bindings
        ):
            issues.append(
                _issue("CONTINUITY_UNBOUND", "error", path, "连续性要求参考图，但实体没有资产绑定")
            )
        if entity_id:
            grouped.setdefault((constraint.type, entity_id), []).append(constraint)
    for items in grouped.values():
        descriptions = {item.description.strip() for item in items if item.description.strip()}
        if len(descriptions) > 1 and _ranges_overlap(items):
            issues.append(
                _issue(
                    "CONTINUITY_CONFLICT",
                    "error",
                    f"continuity_constraints[{items[0].constraint_id}]",
                    "同一实体在重叠镜头上的连续性描述互相冲突",
                )
            )
    return issues


def _ranges_overlap(items: list) -> bool:
    ranges: list[set[str] | None] = []
    for item in items:
        shot_ids = item.scope.get("shot_ids") or []
        ranges.append(set(shot_ids) if shot_ids else None)
    for index, left in enumerate(ranges):
        for right in ranges[index + 1 :]:
            if left is None or right is None or left & right:
                return True
    return False


def _prompt(plan: UvpsPlan) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    total_bindings = sum(len(item.asset_bindings) for item in _all_entities(plan))
    entities = {item.entity_id: item for item in _all_entities(plan)}
    for shot in plan.episode_sequence.shots:
        texts = [
            shot.visual_description,
            str(shot.action.get("description") or ""),
            str(shot.dialogue_value or ""),
            str(shot.generation_settings.get("positive_prompt") or ""),
        ]
        available = sum(len(entities[item].asset_bindings) for item in shot.entities if item in entities)
        if not shot.entities:
            available = total_bindings
        for text in texts:
            if text and _BARE_AT.search(text):
                issues.append(
                    _issue(
                        "PROMPT_BARE_REFERENCE",
                        "error",
                        f"episode_sequence.shots[{shot.shot_id}]",
                        "提示词含有孤立的 @",
                    )
                )
                break
        for text in texts:
            for match in _SUBJECT.finditer(text or ""):
                number = int(next(group for group in match.groups() if group))
                if number < 1 or number > available:
                    issues.append(
                        _issue(
                            "PROMPT_MISSING_REFERENCE",
                            "error",
                            f"episode_sequence.shots[{shot.shot_id}]",
                            f"提示词引用了不存在的参考编号 {number}",
                        )
                    )
                    break
    return issues


def _workflow(
    plan: UvpsPlan,
    workflows: Any | None,
    *,
    workflow_id: str | None,
    workflow_version: str | None,
) -> list[dict[str, str]]:
    settings = plan.generation_settings or {}
    selected = (workflow_id or settings.get("workflow_id") or "").strip()
    if not selected:
        return []
    requested_version = workflow_version or settings.get("workflow_version")
    if workflows is None:
        return [_issue("WORKFLOW_NOT_FOUND", "error", "generation_settings.workflow_id", "工作流服务不可用")]
    try:
        detail = workflows.get(selected)
        schema_doc = workflows.schema(selected)
    except AppError:
        return [_issue("WORKFLOW_NOT_FOUND", "error", "generation_settings.workflow_id", "工作流不存在")]
    issues: list[dict[str, str]] = []
    if not detail.get("enabled", True):
        issues.append(_issue("WORKFLOW_NOT_FOUND", "error", "generation_settings.workflow_id", "工作流已停用"))
    if requested_version is not None and str(requested_version) != str(detail.get("version")):
        issues.append(
            _issue(
                "WORKFLOW_VERSION_UNAVAILABLE",
                "error",
                "generation_settings.workflow_version",
                f"工作流版本不可用，当前登记版本是 {detail.get('version')}",
            )
        )
    schema = schema_doc.get("schema") if isinstance(schema_doc, dict) else {}
    if not isinstance(schema, dict):
        schema = {}
    parameters = settings.get("workflow_parameters")
    if isinstance(parameters, dict) and parameters:
        for error in validate_parameters(schema, parameters):
            issues.append(
                _issue(
                    "WORKFLOW_PARAMETER_UNSUPPORTED",
                    "error",
                    str(error.get("path") or "workflow_parameters"),
                    str(error.get("message") or "工作流不支持该参数"),
                )
            )
    binding_count = sum(len(item.asset_bindings) for item in _all_entities(plan))
    ref_schema = (schema.get("properties") or {}).get("ref_images") or {}
    maximum = int(ref_schema.get("maxItems") or 8)
    minimum = int(ref_schema.get("minItems") or 0)
    if binding_count > maximum:
        issues.append(
            _issue(
                "REF_IMAGE_LIMIT",
                "error",
                "entities.asset_bindings",
                f"参考图数量 {binding_count} 超过工作流上限 {maximum}",
            )
        )
    if minimum and binding_count < minimum:
        issues.append(
            _issue(
                "MISSING_REFERENCE",
                "error",
                "entities.asset_bindings",
                f"工作流至少需要 {minimum} 张参考图",
            )
        )
    multi = (schema.get("x-comfyui") or {}).get("multi_image") or {}
    if binding_count >= 1 and isinstance(multi, dict) and multi.get("first_node") and not multi.get("mode"):
        issues.append(
            _issue(
                "REF_BINDING_ORDER",
                "error",
                "entities.asset_bindings",
                "当前工作流的默认多图模式不会把第一张参考图写入首节点，绑定顺序不能生效",
            )
        )
    return issues
