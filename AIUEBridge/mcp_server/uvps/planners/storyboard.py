"""把解析结果编译成 UVPS Plan。这一步是确定性的，不调用模型。"""

from __future__ import annotations

from typing import Any

from uvps.planners.story_parser import StoryDraft
from uvps.schemas.plan import (
    SPEC_VERSION,
    BusinessRef,
    CameraSpec,
    Entity,
    EntitySets,
    EpisodeSequence,
    PlanMetadata,
    Shot,
    TimeRange,
    UvpsPlan,
)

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
_CHARACTER_KEYS = {"name", "appearance", "face", "hair", "costume"}
_SCENE_KEYS = {"name", "description"}
_PROP_KEYS = {"name", "description"}
_SHOT_KEYS = {
    "sequence_label",
    "segment",
    "start_seconds",
    "end_seconds",
    "size",
    "camera",
    "description",
    "action",
    "emotion",
    "dialogue",
    "speaker",
    "environment",
    "sfx",
}


def draft_from_payload(payload: dict[str, Any]) -> StoryDraft:
    unrecognized: list[dict] = []
    for key in payload:
        if key not in {"characters", "scenes", "props", "shots", "segments", "unrecognized"}:
            unrecognized.append({"path": key, "note": "模型输出了未定义字段"})
    draft = StoryDraft(
        characters=_records(payload.get("characters"), _CHARACTER_KEYS, "characters", unrecognized),
        scenes=_records(payload.get("scenes"), _SCENE_KEYS, "scenes", unrecognized),
        props=_records(payload.get("props"), _PROP_KEYS, "props", unrecognized),
        shots=_records(payload.get("shots"), _SHOT_KEYS, "shots", unrecognized),
        unrecognized=unrecognized,
    )
    extra = payload.get("unrecognized")
    if isinstance(extra, list):
        draft.unrecognized.extend(item for item in extra if isinstance(item, dict))
    return draft


def build_plan(
    draft: StoryDraft,
    *,
    project_id: str,
    episode_id: str | None,
    script: str,
    include_characters: bool = True,
    include_scenes: bool = True,
    include_storyboard: bool = True,
    fallback: dict[str, Any] | None = None,
    mode: str = "deterministic",
) -> UvpsPlan:
    characters = [_character(item, index) for index, item in enumerate(draft.characters)] if include_characters else []
    scenes = [_scene(item, index) for index, item in enumerate(draft.scenes)] if include_scenes else []
    props = [_prop(item, index) for index, item in enumerate(draft.props)] if include_scenes else []
    shots = [_shot(item, index) for index, item in enumerate(draft.shots)] if include_storyboard else []
    theme = next((line.strip() for line in script.splitlines() if line.strip()), "")[:80]
    return UvpsPlan(
        spec_version=SPEC_VERSION,
        metadata=PlanMetadata(
            project_id=project_id,
            episode_id=episode_id,
            status="draft",
            source_type="llm" if mode == "llm" else "manual",
            title=theme or None,
        ),
        creative_intent={"story_theme": theme},
        entities=EntitySets(characters=characters, scenes=scenes, props=props),
        episode_sequence=EpisodeSequence(shots=shots),
        extensions={
            "planner_source": script,
            "planner_mode": mode,
            "unrecognized": draft.unrecognized,
            "deterministic_fallback": fallback or {},
        },
    )


def _records(value: Any, known: set[str], path: str, unrecognized: list[dict]) -> list[dict]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{path} 必须是数组")
    records: list[dict] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ValueError(f"{path}[{index}] 必须是对象")
        extra = sorted(key for key in item if key not in known)
        if extra:
            unrecognized.append({"path": f"{path}[{index}]", "fields": extra})
        records.append(item)
    return records


def _character(item: dict, index: int) -> Entity:
    resource_id = f"gen_c{index + 1}"
    return Entity(
        entity_id=f"entity_character_{resource_id}",
        entity_type="character",
        name=str(item.get("name") or f"角色{index + 1}"),
        business_ref=BusinessRef(resource_type="character", resource_id=resource_id),
        attributes={
            key: item.get(key)
            for key in ("appearance", "face", "hair", "costume")
            if item.get(key) not in (None, "")
        },
        extensions={"source": item},
    )


def _scene(item: dict, index: int) -> Entity:
    resource_id = f"gen_sc{index + 1}"
    return Entity(
        entity_id=f"entity_scene_{resource_id}",
        entity_type="scene",
        name=str(item.get("name") or f"场景{index + 1}"),
        business_ref=BusinessRef(resource_type="scene", resource_id=resource_id),
        attributes={"description": item.get("description") or ""},
        extensions={"source": item},
    )


def _prop(item: dict, index: int) -> Entity:
    resource_id = f"gen_pr{index + 1}"
    return Entity(
        entity_id=f"entity_prop_{resource_id}",
        entity_type="prop",
        name=str(item.get("name") or f"道具{index + 1}"),
        business_ref=BusinessRef(resource_type="prop", resource_id=resource_id),
        attributes={"description": item.get("description") or ""},
        extensions={"source": item},
    )


def _shot(item: dict, index: int) -> Shot:
    label = str(item.get("sequence_label") or f"1-{index + 1}")
    start = _number(item.get("start_seconds"), index * 4)
    end = _number(item.get("end_seconds"), start + 4)
    camera = str(item.get("camera") or "").strip()
    dialogue = item.get("dialogue") or ""
    return Shot(
        shot_id=f"gen_s{index + 1}",
        business_ref=BusinessRef(resource_type="shot", resource_id=f"gen_s{index + 1}"),
        sequence=index + 1,
        sequence_label=label,
        segment_ref=None if not item.get("segment") else str(item.get("segment")),
        time_range=TimeRange(
            start_ms=int(round(start * 1000)),
            end_ms=int(round(end * 1000)),
            source_unit="seconds",
            source_start=start,
            source_end=end,
        ),
        camera=CameraSpec(
            raw=camera or None,
            size=str(item.get("size") or "") or None,
            movement=_CAMERA.get(camera),
        ),
        action={"description": item.get("action") or "", "emotion": item.get("emotion") or ""},
        visual_description=str(item.get("description") or ""),
        dialogue=[{"text": dialogue}] if dialogue else [],
        dialogue_value=dialogue,
        speaker=str(item.get("speaker") or "") or None,
        audio={"sfx": item.get("sfx")},
        environment_description=str(item.get("environment") or "") or None,
        extensions={"source": item, "business_status": "draft"},
    )


def _number(value: Any, default: float) -> float:
    if value is None or value == "":
        return float(default)
    return float(value)
