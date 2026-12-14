"""把 UVPS Plan 投影回短剧字段并计算差异。只读，不写项目文档。"""

from __future__ import annotations

import copy
from typing import Any

from uvps.schemas.plan import Entity, Shot, UvpsPlan


def build_diff(plan: UvpsPlan, doc: dict[str, Any]) -> dict[str, Any]:
    project = doc.get("project") or {}
    current_version = (doc.get("_meta") or {}).get("version")
    source_version = plan.metadata.source_project_version
    conflict = (
        source_version is not None
        and current_version is not None
        and int(current_version) != int(source_version)
    )
    changes: list[dict[str, Any]] = []
    changes.extend(
        _diff_records(
            "project.characters",
            project.get("characters") or [],
            [_project_character(item) for item in plan.entities.characters],
        )
    )
    changes.extend(
        _diff_records(
            "project.scenes",
            project.get("scenes") or [],
            [_project_scene(item) for item in plan.entities.scenes],
        )
    )
    changes.extend(
        _diff_records(
            "project.props",
            project.get("props") or [],
            [_project_prop(item) for item in plan.entities.props],
        )
    )
    changes.extend(
        _diff_records(
            "project.segments",
            project.get("segments") or [],
            [_project_segment(item) for item in plan.episode_sequence.segments],
            id_key="id",
        )
    )
    changes.extend(
        _diff_records(
            "project.shots",
            project.get("shots") or [],
            [_project_shot(item) for item in plan.episode_sequence.shots],
        )
    )
    return {
        "project_id": plan.metadata.project_id,
        "plan_id": plan.metadata.plan_id,
        "plan_version": plan.metadata.version,
        "source_project_version": source_version,
        "current_project_version": current_version,
        "conflict": conflict,
        "dry_run": True,
        "changes": changes,
    }


def _project_character(entity: Entity) -> dict[str, Any]:
    base = copy.deepcopy(entity.extensions.get("source") or {})
    base["id"] = entity.business_ref.resource_id
    base["name"] = entity.name
    for key, value in entity.attributes.items():
        base[key] = value
    return base


def _project_scene(entity: Entity) -> dict[str, Any]:
    base = copy.deepcopy(entity.extensions.get("source") or {})
    base["id"] = entity.business_ref.resource_id
    base["name"] = entity.name
    if "description" in entity.attributes:
        base["desc"] = entity.attributes["description"]
    if "location" in entity.attributes:
        base["location"] = entity.attributes["location"]
    if "visual_style" in entity.attributes:
        base["style"] = entity.attributes["visual_style"]
    return base


def _project_prop(entity: Entity) -> dict[str, Any]:
    base = copy.deepcopy(entity.extensions.get("source") or {})
    base["id"] = entity.business_ref.resource_id
    base["name"] = entity.name
    if "description" in entity.attributes:
        base["description"] = entity.attributes["description"]
    if "category" in entity.attributes:
        base["type"] = entity.attributes["category"]
    return base


def _project_segment(segment: Any) -> dict[str, Any]:
    base = copy.deepcopy(segment.extensions.get("source") or {})
    base["id"] = segment.segment_id
    base["name"] = segment.name
    if segment.time_range.source_start is not None:
        base["t0"] = segment.time_range.source_start
    if segment.time_range.source_end is not None:
        base["t1"] = segment.time_range.source_end
    return base


def _project_shot(shot: Shot) -> dict[str, Any]:
    base = copy.deepcopy(shot.extensions.get("source") or {})
    base["id"] = shot.business_ref.resource_id
    base["seg"] = shot.segment_ref
    base["no"] = shot.sequence_label
    base["t0"] = shot.time_range.source_start
    base["t1"] = shot.time_range.source_end
    base["size"] = shot.camera.size
    base["camera"] = shot.camera.raw
    base["desc"] = shot.visual_description
    base["action"] = shot.action.get("description")
    base["emotion"] = shot.action.get("emotion")
    base["dialogue"] = _project_dialogue(shot)
    base["speaker"] = shot.speaker
    base["env"] = shot.environment_description
    base["sfx"] = shot.audio.get("sfx")
    base["status"] = shot.extensions.get("business_status")
    base["promptPos"] = shot.generation_settings.get("positive_prompt")
    base["promptNeg"] = shot.generation_settings.get("negative_prompt")
    base["first"] = (shot.image_design.get("first_frame") or {}).get("locator")
    base["last"] = (shot.image_design.get("last_frame") or {}).get("locator")
    return base


def _project_dialogue(shot: Shot) -> Any:
    if shot.dialogue == _normalize(shot.dialogue_value):
        return shot.dialogue_value
    return shot.dialogue


def _normalize(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, str):
        return [{"text": raw}] if raw else []
    if isinstance(raw, list):
        items: list[dict[str, Any]] = []
        for item in raw:
            if isinstance(item, str):
                items.append({"text": item})
            elif isinstance(item, dict):
                items.append(item)
        return items
    return []


def _diff_records(
    path: str,
    current_items: list[Any],
    planned_items: list[Any],
    *,
    id_key: str = "id",
) -> list[dict[str, Any]]:
    current = {_id_of(item, id_key): item for item in current_items if isinstance(item, dict)}
    planned = {_id_of(item, id_key): item for item in planned_items if isinstance(item, dict)}
    changes: list[dict[str, Any]] = []
    for key, after in planned.items():
        before = current.get(key)
        item_path = f"{path}[{id_key}={key}]"
        if before is None:
            changes.append({"op": "add", "path": item_path, "before": None, "after": after})
            continue
        changes.extend(_diff_value(item_path, before, after))
    for key, before in current.items():
        if key not in planned:
            changes.append(
                {
                    "op": "remove",
                    "path": f"{path}[{id_key}={key}]",
                    "before": before,
                    "after": None,
                }
            )
    return changes


def _id_of(item: dict[str, Any], id_key: str) -> str:
    return str(item.get(id_key) or "")


def _diff_value(path: str, before: Any, after: Any) -> list[dict[str, Any]]:
    if _equal(before, after):
        return []
    if isinstance(before, dict) and isinstance(after, dict):
        changes: list[dict[str, Any]] = []
        for key in sorted(set(before) | set(after)):
            if key not in before:
                changes.append(
                    {"op": "add", "path": f"{path}.{key}", "before": None, "after": after[key]}
                )
            elif key not in after:
                changes.append(
                    {"op": "remove", "path": f"{path}.{key}", "before": before[key], "after": None}
                )
            else:
                changes.extend(_diff_value(f"{path}.{key}", before[key], after[key]))
        return changes
    return [{"op": "replace", "path": path, "before": before, "after": after}]


def _equal(before: Any, after: Any) -> bool:
    if isinstance(before, bool) or isinstance(after, bool):
        return before == after
    if isinstance(before, (int, float)) and isinstance(after, (int, float)):
        return float(before) == float(after)
    if isinstance(before, dict) and isinstance(after, dict):
        if set(before) != set(after):
            return False
        return all(_equal(before[key], after[key]) for key in before)
    if isinstance(before, list) and isinstance(after, list):
        if len(before) != len(after):
            return False
        return all(_equal(left, right) for left, right in zip(before, after))
    return before == after
