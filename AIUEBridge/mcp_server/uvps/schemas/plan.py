"""UVPS Plan 1.2 数据结构。

未知业务字段放在 extensions，避免映射时丢掉短剧文档里的原字段。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

SPEC_VERSION = "1.2.0"
PlanStatus = Literal["draft", "validated", "confirmed", "archived"]
SourceType = Literal["manual", "llm", "import", "project_sync"]
EntityType = Literal["character", "scene", "prop"]


class BusinessRef(BaseModel):
    domain: str = "drama"
    resource_type: str
    resource_id: str


class AssetBinding(BaseModel):
    binding_id: str
    entity_id: str
    asset_id: str
    asset_version_id: str | None = None
    asset_role: str
    binding_order: int = 1
    is_primary: bool = False


class UnresolvedReference(BaseModel):
    """图片 URL、静态路径或文件名。它们不是 Asset Service 的 asset_id。"""

    source_field: str
    label: str | None = None
    locator: str
    reason: str = "not_asset_id"


class Entity(BaseModel):
    entity_id: str
    entity_type: EntityType
    name: str
    business_ref: BusinessRef
    attributes: dict[str, Any] = Field(default_factory=dict)
    asset_bindings: list[AssetBinding] = Field(default_factory=list)
    unresolved_references: list[UnresolvedReference] = Field(default_factory=list)
    extensions: dict[str, Any] = Field(default_factory=dict)


class EntitySets(BaseModel):
    characters: list[Entity] = Field(default_factory=list)
    scenes: list[Entity] = Field(default_factory=list)
    props: list[Entity] = Field(default_factory=list)


class TimeRange(BaseModel):
    start_ms: int = 0
    end_ms: int = 0
    source_unit: str = "seconds"
    source_start: Any = None
    source_end: Any = None


class CameraSpec(BaseModel):
    raw: str | None = None
    size: str | None = None
    movement: str | None = None
    angle: str | None = None


class Shot(BaseModel):
    shot_id: str
    business_ref: BusinessRef
    sequence: int
    sequence_label: str | None = None
    segment_ref: str | None = None
    time_range: TimeRange = Field(default_factory=TimeRange)
    camera: CameraSpec = Field(default_factory=CameraSpec)
    entities: list[str] = Field(default_factory=list)
    action: dict[str, Any] = Field(default_factory=dict)
    visual_description: str = ""
    dialogue: list[dict[str, Any]] = Field(default_factory=list)
    dialogue_value: Any = None
    speaker: str | None = None
    audio: dict[str, Any] = Field(default_factory=dict)
    environment_description: str | None = None
    reference_assets: list[Any] = Field(default_factory=list)
    continuity_constraints: list[str] = Field(default_factory=list)
    image_design: dict[str, Any] = Field(default_factory=dict)
    generation_settings: dict[str, Any] = Field(default_factory=dict)
    extensions: dict[str, Any] = Field(default_factory=dict)


class Segment(BaseModel):
    segment_id: str
    name: str = ""
    time_range: TimeRange = Field(default_factory=TimeRange)
    extensions: dict[str, Any] = Field(default_factory=dict)


class EpisodeSequence(BaseModel):
    segments: list[Segment] = Field(default_factory=list)
    shots: list[Shot] = Field(default_factory=list)


class ContinuityConstraint(BaseModel):
    constraint_id: str
    type: str
    scope: dict[str, Any] = Field(default_factory=dict)
    description: str = ""
    priority: Literal["critical", "high", "medium", "low"] = "medium"
    enforcement: list[str] = Field(default_factory=list)


class PlanMetadata(BaseModel):
    plan_id: str = ""
    project_id: str
    episode_id: str | None = None
    version: int = 1
    status: PlanStatus = "draft"
    source_type: SourceType = "manual"
    title: str | None = None
    source_project_version: int | None = None
    created_at: str | None = None
    updated_at: str | None = None


class UvpsPlan(BaseModel):
    spec_version: str = SPEC_VERSION
    metadata: PlanMetadata
    creative_intent: dict[str, Any] = Field(default_factory=dict)
    reference_assets: list[Any] = Field(default_factory=list)
    entities: EntitySets = Field(default_factory=EntitySets)
    continuity_constraints: list[ContinuityConstraint] = Field(default_factory=list)
    episode_sequence: EpisodeSequence = Field(default_factory=EpisodeSequence)
    image_design: list[Any] = Field(default_factory=list)
    video_design: list[Any] = Field(default_factory=list)
    audio_design: list[Any] = Field(default_factory=list)
    generation_settings: dict[str, Any] = Field(default_factory=dict)
    output_requirements: dict[str, Any] = Field(default_factory=dict)
    validation: dict[str, Any] = Field(default_factory=dict)
    extensions: dict[str, Any] = Field(default_factory=dict)
