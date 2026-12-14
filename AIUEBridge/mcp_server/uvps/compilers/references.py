"""按镜头顺序解析参考图。文件名来自资产版本的存储路径，不是 URL。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from observability.errors import AppError
from uvps.domain.mapper import is_asset_id, is_version_id
from uvps.schemas.plan import Entity, UvpsPlan


@dataclass(frozen=True)
class ResolvedReference:
    index: int
    entity_id: str
    entity_name: str
    entity_type: str
    asset_id: str
    asset_version_id: str | None
    filename: str | None
    is_primary: bool
    binding_order: int

    def public(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "picture": f"Picture {self.index}",
            "subject": f"Subject {self.index}",
            "entity_id": self.entity_id,
            "entity_name": self.entity_name,
            "entity_type": self.entity_type,
            "asset_id": self.asset_id,
            "asset_version_id": self.asset_version_id,
            "filename": self.filename,
            "is_primary": self.is_primary,
            "binding_order": self.binding_order,
        }


def resolve_references(
    plan: UvpsPlan, assets: Any | None
) -> tuple[list[ResolvedReference], list[dict[str, str]]]:
    entities = {
        item.entity_id: item
        for item in plan.entities.characters + plan.entities.scenes + plan.entities.props
    }
    ordered = sorted(plan.episode_sequence.shots, key=lambda item: (item.sequence, item.time_range.start_ms))
    seen: set[tuple[str, str]] = set()
    picked: list[tuple[Entity, Any]] = []
    for shot in ordered:
        for entity_id in shot.entities:
            entity = entities.get(entity_id)
            if entity is None:
                continue
            bindings = sorted(
                entity.asset_bindings,
                key=lambda item: (not item.is_primary, item.binding_order, item.binding_id),
            )
            for binding in bindings:
                key = (binding.asset_id, binding.asset_version_id or "")
                if key in seen:
                    continue
                seen.add(key)
                picked.append((entity, binding))
    issues: list[dict[str, str]] = []
    resolved: list[ResolvedReference] = []
    for index, (entity, binding) in enumerate(picked, start=1):
        filename, binding_issues = _filename(entity, binding, assets, index)
        issues.extend(binding_issues)
        resolved.append(
            ResolvedReference(
                index=index,
                entity_id=entity.entity_id,
                entity_name=entity.name,
                entity_type=entity.entity_type,
                asset_id=binding.asset_id,
                asset_version_id=binding.asset_version_id,
                filename=filename,
                is_primary=binding.is_primary,
                binding_order=binding.binding_order,
            )
        )
    return resolved, issues


def _filename(entity: Entity, binding: Any, assets: Any | None, index: int) -> tuple[str | None, list[dict[str, str]]]:
    path = f"entities.{entity.entity_type}s[{entity.entity_id}].asset_bindings[{index - 1}]"
    if not is_asset_id(binding.asset_id):
        return None, [_issue("INVALID_ASSET_REF", path, "引用的不是资产 ID")]
    if assets is None:
        return None, [_issue("ASSET_NOT_FOUND", path, "无法查询资产服务")]
    try:
        detail = assets.get(binding.asset_id)
    except AppError:
        return None, [_issue("ASSET_NOT_FOUND", path, "引用的资产不存在")]
    versions = detail.get("versions") or []
    version = None
    if binding.asset_version_id:
        if not is_version_id(binding.asset_version_id):
            return None, [_issue("INVALID_ASSET_REF", path, "引用的不是资产版本 ID")]
        version = next((item for item in versions if item.get("version_id") == binding.asset_version_id), None)
        if version is None:
            return None, [_issue("ASSET_NOT_FOUND", path, "引用的资产版本不存在")]
    elif versions:
        current = detail.get("current_version_id")
        version = next((item for item in versions if item.get("version_id") == current), None) or versions[-1]
    stored = str((version or {}).get("stored_path") or "")
    name = Path(stored).name
    if not name:
        return None, [_issue("ASSET_FILE_UNRESOLVED", path, "资产版本没有可引用的文件名")]
    return name, []


def _issue(code: str, path: str, message: str) -> dict[str, str]:
    return {"code": code, "severity": "error", "path": path, "message": message}
