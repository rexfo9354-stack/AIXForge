"""把短剧整包 JSON 映射为 UVPS Plan。

t0/t1 按秒换算成毫秒，并保留原值。图片 URL 和文件名进入 unresolved_references，
只有 A- 加 10 位大写十六进制才视为 asset_id。
"""

from __future__ import annotations

import re
from typing import Any

from uvps.schemas.plan import (
    SPEC_VERSION,
    AssetBinding,
    BusinessRef,
    CameraSpec,
    ContinuityConstraint,
    Entity,
    EntitySets,
    EpisodeSequence,
    PlanMetadata,
    Segment,
    Shot,
    TimeRange,
    UnresolvedReference,
    UvpsPlan,
)

_ASSET_ID = re.compile(r"^A-[0-9A-F]{10}$")
_VERSION_ID = re.compile(r"^V-[0-9A-F]{10}$")
_CAMERA = {
    "固定": "static",
    "缓推": "slow_push",
    "缓慢推进": "slow_push",
    "缓拉": "slow_pull",
    "缓慢拉远": "slow_pull",
    "摇": "pan",
    "横移": "truck",
    "跟": "follow",
}
_CHARACTER_ATTRS = (
    "appearance",
    "face",
    "hair",
    "costume",
    "accessories",
    "body",
    "voice",
)
_PRESERVE_PROJECT_KEYS = {
    "id",
    "name",
    "synopsis",
    "intro",
    "genre",
    "narrative",
    "emotion",
    "segments",
    "shots",
    "characters",
    "scenes",
    "props",
    "constraints",
    "audioDesign",
}


def is_asset_id(value: Any) -> bool:
    return isinstance(value, str) and bool(_ASSET_ID.fullmatch(value.strip()))


def is_version_id(value: Any) -> bool:
    return isinstance(value, str) and bool(_VERSION_ID.fullmatch(value.strip()))


def map_document(doc: dict[str, Any], *, episode_id: str | None = None) -> UvpsPlan:
    project = doc.get("project") or {}
    project_id = str(project.get("id") or "")
    if not project_id:
        raise ValueError("短剧文档缺少 project.id")
    meta_version = (doc.get("_meta") or {}).get("version")
    characters = [_character(item) for item in project.get("characters") or []]
    scenes = [_scene(item) for item in project.get("scenes") or []]
    props = [_prop(item) for item in project.get("props") or []]
    segments = [_segment(item) for item in project.get("segments") or []]
    shots = [
        _shot(item, index + 1) for index, item in enumerate(project.get("shots") or [])
    ]
    preserved = {
        key: project[key]
        for key in project
        if key not in _PRESERVE_PROJECT_KEYS
    }
    genre = project.get("genre")
    return UvpsPlan(
        spec_version=SPEC_VERSION,
        metadata=PlanMetadata(
            project_id=project_id,
            episode_id=episode_id,
            status="draft",
            source_type="import",
            title=project.get("name"),
            source_project_version=int(meta_version) if meta_version is not None else None,
        ),
        creative_intent={
            "story_theme": project.get("synopsis") or project.get("intro") or "",
            "genre": [genre] if isinstance(genre, str) and genre else list(genre or []),
            "narrative_style": project.get("narrative") or "",
            "emotion": project.get("emotion") or "",
            "intro": project.get("intro") or "",
        },
        entities=EntitySets(characters=characters, scenes=scenes, props=props),
        continuity_constraints=_constraints(project),
        episode_sequence=EpisodeSequence(segments=segments, shots=shots),
        audio_design=[{"source": "project.audioDesign", "design": project.get("audioDesign") or {}}],
        extensions={"project_fields": preserved},
    )


def _time_range(start: Any, end: Any) -> TimeRange:
    return TimeRange(
        start_ms=_to_ms(start),
        end_ms=_to_ms(end),
        source_unit="seconds",
        source_start=start,
        source_end=end,
    )


def _to_ms(value: Any) -> int:
    if value is None or value == "":
        return 0
    return int(round(float(value) * 1000))


def _refs(entity_id: str, role: str, record: dict[str, Any]) -> tuple[list[AssetBinding], list[UnresolvedReference]]:
    bindings: list[AssetBinding] = []
    unresolved: list[UnresolvedReference] = []
    order = 1

    def take(field: str, locator: Any, label: str | None = None) -> None:
        nonlocal order
        if not isinstance(locator, str) or not locator.strip():
            return
        text = locator.strip()
        if is_asset_id(text):
            bindings.append(
                AssetBinding(
                    binding_id=f"{entity_id}-{order}",
                    entity_id=entity_id,
                    asset_id=text,
                    asset_role=role,
                    binding_order=order,
                    is_primary=order == 1,
                )
            )
        else:
            unresolved.append(
                UnresolvedReference(
                    source_field=field,
                    label=label,
                    locator=text,
                    reason="not_asset_id",
                )
            )
        order += 1

    take("image", record.get("image"), "image")
    for style in record.get("styles") or []:
        if isinstance(style, dict):
            take("styles", style.get("src"), style.get("label"))
        elif isinstance(style, str):
            take("styles", style, None)
    return bindings, unresolved


def _entity(
    *,
    entity_id: str,
    entity_type: str,
    name: str,
    resource_type: str,
    resource_id: str,
    attributes: dict[str, Any],
    source: dict[str, Any],
    role: str,
) -> Entity:
    bindings, unresolved = _refs(entity_id, role, source)
    return Entity(
        entity_id=entity_id,
        entity_type=entity_type,  # type: ignore[arg-type]
        name=name,
        business_ref=BusinessRef(resource_type=resource_type, resource_id=resource_id),
        attributes=attributes,
        asset_bindings=bindings,
        unresolved_references=unresolved,
        extensions={"source": source},
    )


def _character(record: dict[str, Any]) -> Entity:
    resource_id = str(record.get("id") or "")
    return _entity(
        entity_id=f"entity_character_{resource_id}",
        entity_type="character",
        name=str(record.get("name") or ""),
        resource_type="character",
        resource_id=resource_id,
        attributes={key: record[key] for key in _CHARACTER_ATTRS if key in record},
        source=record,
        role="character_reference",
    )


def _scene(record: dict[str, Any]) -> Entity:
    resource_id = str(record.get("id") or "")
    attributes: dict[str, Any] = {}
    if "desc" in record:
        attributes["description"] = record.get("desc")
    if "location" in record:
        attributes["location"] = record.get("location")
    if "style" in record:
        attributes["visual_style"] = record.get("style")
    return _entity(
        entity_id=f"entity_scene_{resource_id}",
        entity_type="scene",
        name=str(record.get("name") or ""),
        resource_type="scene",
        resource_id=resource_id,
        attributes=attributes,
        source=record,
        role="scene_reference",
    )


def _prop(record: dict[str, Any]) -> Entity:
    resource_id = str(record.get("id") or "")
    attributes: dict[str, Any] = {}
    if "description" in record:
        attributes["description"] = record.get("description")
    if "type" in record:
        attributes["category"] = record.get("type")
    return _entity(
        entity_id=f"entity_prop_{resource_id}",
        entity_type="prop",
        name=str(record.get("name") or ""),
        resource_type="prop",
        resource_id=resource_id,
        attributes=attributes,
        source=record,
        role="object_reference",
    )


def _segment(record: dict[str, Any]) -> Segment:
    return Segment(
        segment_id=str(record.get("id") or ""),
        name=str(record.get("name") or ""),
        time_range=_time_range(record.get("t0"), record.get("t1")),
        extensions={"source": record},
    )


def _normalize_dialogue(raw: Any) -> list[dict[str, Any]]:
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


def _shot(record: dict[str, Any], sequence: int) -> Shot:
    resource_id = str(record.get("id") or "")
    camera_raw = record.get("camera")
    camera_text = camera_raw.strip() if isinstance(camera_raw, str) else None
    movement = _CAMERA.get(camera_text or "")
    first = record.get("first")
    last = record.get("last")
    return Shot(
        shot_id=resource_id,
        business_ref=BusinessRef(resource_type="shot", resource_id=resource_id),
        sequence=sequence,
        sequence_label=None if record.get("no") is None else str(record.get("no")),
        segment_ref=None if record.get("seg") is None else str(record.get("seg")),
        time_range=_time_range(record.get("t0"), record.get("t1")),
        camera=CameraSpec(
            raw=camera_text,
            size=None if record.get("size") is None else str(record.get("size")),
            movement=movement,
        ),
        action={
            "description": record.get("action") or "",
            "emotion": record.get("emotion") or "",
        },
        visual_description=str(record.get("desc") or ""),
        dialogue=_normalize_dialogue(record.get("dialogue")),
        dialogue_value=record.get("dialogue"),
        speaker=None if record.get("speaker") is None else str(record.get("speaker")),
        audio={"sfx": record.get("sfx")},
        environment_description=None if record.get("env") is None else str(record.get("env")),
        image_design={
            "first_frame": {"locator": first, "reason": _locator_reason(first)},
            "last_frame": {"locator": last, "reason": _locator_reason(last)},
        },
        generation_settings={
            "positive_prompt": record.get("promptPos"),
            "negative_prompt": record.get("promptNeg"),
        },
        extensions={
            "source": record,
            "business_status": record.get("status"),
        },
    )


def _locator_reason(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    if is_asset_id(value):
        return None
    return "not_asset_id"


def _constraints(project: dict[str, Any]) -> list[ContinuityConstraint]:
    items: list[ContinuityConstraint] = []
    for index, text in enumerate(project.get("constraints") or [], start=1):
        if not isinstance(text, str) or not text.strip():
            continue
        items.append(
            ContinuityConstraint(
                constraint_id=f"constraint_project_{index}",
                type="unclassified",
                scope={"source": "project.constraints"},
                description=text.strip(),
                priority="high",
                enforcement=["prompt", "post_generation_review"],
            )
        )
    return items
