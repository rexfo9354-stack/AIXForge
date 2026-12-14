"""P4 校验：时间、实体、资产、连续性、提示词和工作流能力。不提交生成。"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

from uvps.repository import UvpsRepository
from uvps.schemas.plan import (
    AssetBinding,
    BusinessRef,
    ContinuityConstraint,
    Entity,
    EntitySets,
    EpisodeSequence,
    PlanMetadata,
    Shot,
    TimeRange,
    UvpsPlan,
)
from uvps.validators.suite import validate_plan


def _png() -> bytes:
    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    raw = b"\x00" + bytes((255, 0, 0, 255))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def _shot(shot_id: str, start: int, end: int, entities: list[str] | None = None, description: str = "画面") -> Shot:
    return Shot(
        shot_id=shot_id,
        business_ref=BusinessRef(resource_type="shot", resource_id=shot_id),
        sequence=1,
        time_range=TimeRange(start_ms=start, end_ms=end, source_unit="milliseconds"),
        visual_description=description,
        action={"description": "向前走"},
        entities=entities or [],
    )


def _character(entity_id: str = "entity_character_c1", bindings: list[AssetBinding] | None = None) -> Entity:
    return Entity(
        entity_id=entity_id,
        entity_type="character",
        name="妮妮",
        business_ref=BusinessRef(resource_type="character", resource_id="c1"),
        asset_bindings=bindings or [],
    )


def _plan(shots: list[Shot], characters: list[Entity] | None = None, **extra) -> UvpsPlan:
    return UvpsPlan(
        metadata=PlanMetadata(project_id="p1"),
        entities=EntitySets(characters=characters or []),
        episode_sequence=EpisodeSequence(shots=shots),
        continuity_constraints=extra.get("constraints") or [],
        generation_settings=extra.get("generation_settings") or {},
    )


def _codes(report: dict) -> set[str]:
    return {item["code"] for item in report["issues"]}


def test_timeline_entity_prompt_and_continuity_codes():
    overlap = validate_plan(
        _plan([_shot("s1", 0, 4000), _shot("s2", 3000, 8000, entities=["missing_entity"])])
    )
    assert "TIME_OVERLAP" in _codes(overlap)
    assert "ENTITY_NOT_FOUND" in _codes(overlap)

    bare = validate_plan(_plan([_shot("s1", 0, 4000, description="站在窗边 @")]))
    assert "PROMPT_BARE_REFERENCE" in _codes(bare)

    character = _character()
    continuity = validate_plan(
        _plan(
            [
                _shot("s1", 0, 4000, entities=[character.entity_id]),
                _shot("s2", 4000, 8000, entities=[character.entity_id]),
            ],
            [character],
            constraints=[
                ContinuityConstraint(
                    constraint_id="c-face",
                    type="character_identity",
                    scope={"entity_id": character.entity_id, "shot_ids": ["s1", "s2"]},
                    description="黑发",
                    enforcement=["reference_input"],
                ),
                ContinuityConstraint(
                    constraint_id="c-face-2",
                    type="character_identity",
                    scope={"entity_id": character.entity_id, "shot_ids": ["s2"]},
                    description="短发",
                    enforcement=["prompt"],
                ),
                ContinuityConstraint(
                    constraint_id="c-missing",
                    type="costume",
                    scope={"entity_id": "entity_nobody", "shot_ids": ["missing-shot"]},
                    description="白衬衫",
                ),
            ],
        )
    )
    codes = _codes(continuity)
    assert "CONTINUITY_UNBOUND" in codes
    assert "CONTINUITY_CONFLICT" in codes
    assert "CONTINUITY_ENTITY_MISSING" in codes
    assert "CONTINUITY_SHOT_MISSING" in codes
    assert "MISSING_REFERENCE" in codes


def test_asset_and_workflow_checks_use_registered_services(client):
    template = Path(__file__).resolve().parents[1] / "workflows" / "comfyui" / "minimax_h3_ref2vid"
    registered = client.post(
        "/api/v1/workflows",
        data={"workflow_id": "minimax_h3_ref2vid"},
        files={
            "workflow_file": ("workflow.json", (template.with_suffix(".json")).read_bytes(), "application/json"),
            "schema_file": (
                "schema.json",
                Path(str(template) + ".schema.json").read_bytes(),
                "application/json",
            ),
        },
    )
    assert registered.status_code == 201, registered.text

    uploaded = client.post(
        "/api/v1/assets/import",
        files={"file": ("ref.png", _png(), "image/png")},
        data={"asset_type": "IMAGE", "logical_name": "uvps-ref"},
    )
    assert uploaded.status_code == 201
    asset_id = uploaded.json()["asset_id"]
    detail = client.get(f"/api/v1/assets/{asset_id}").json()
    version_id = detail["versions"][0]["version_id"]

    services = client.app.state.v1
    repo = UvpsRepository(services.db)
    bad = AssetBinding(
        binding_id="binding-url",
        entity_id="entity_character_c1",
        asset_id="/static/ref.jpg",
        asset_role="character_reference",
    )
    missing = AssetBinding(
        binding_id="binding-missing",
        entity_id="entity_character_c2",
        asset_id="A-0123456789",
        asset_role="character_reference",
    )
    url_plan = repo.create_plan(
        _plan(
            [_shot("s1", 0, 4000, entities=["entity_character_c1"])],
            [_character(bindings=[bad])],
        ),
        created_by=None,
    )
    missing_plan = repo.create_plan(
        _plan(
            [_shot("s1", 0, 4000, entities=["entity_character_c2"])],
            [_character("entity_character_c2", [missing])],
        ),
        created_by=None,
    )
    many = [
        AssetBinding(
            binding_id=f"binding-{index}",
            entity_id="entity_character_c1",
            asset_id=asset_id,
            asset_version_id=version_id,
            asset_role="character_reference",
            binding_order=index,
            is_primary=index == 1,
        )
        for index in range(1, 10)
    ]
    limit_plan = repo.create_plan(
        _plan(
            [_shot("s1", 0, 4000, entities=["entity_character_c1"])],
            [_character(bindings=many)],
            generation_settings={"workflow_parameters": {"not_a_real_param": 1}},
        ),
        created_by=None,
    )

    url_report = client.post(f"/api/v1/uvps/plans/{url_plan['plan_id']}/validate", json={})
    assert url_report.status_code == 200
    assert "INVALID_ASSET_REF" in _codes(url_report.json())
    assert url_report.json()["status"] == "failed"
    assert client.get(f"/api/v1/uvps/plans/{url_plan['plan_id']}").json()["status"] == "draft"

    missing_report = client.post(f"/api/v1/uvps/plans/{missing_plan['plan_id']}/validate", json={})
    assert "ASSET_NOT_FOUND" in _codes(missing_report.json())

    limited = client.post(
        f"/api/v1/uvps/plans/{limit_plan['plan_id']}/validate",
        json={"workflow_id": "minimax_h3_ref2vid", "workflow_version": "999"},
    )
    assert limited.status_code == 200
    limited_codes = _codes(limited.json())
    assert "REF_IMAGE_LIMIT" in limited_codes
    assert "REF_BINDING_ORDER" in limited_codes
    assert "WORKFLOW_VERSION_UNAVAILABLE" in limited_codes
    assert "WORKFLOW_PARAMETER_UNSUPPORTED" in limited_codes
    assert "ASSET_NOT_APPROVED" in limited_codes

    unknown = client.post(
        f"/api/v1/uvps/plans/{url_plan['plan_id']}/validate",
        json={"workflow_id": "workflow_does_not_exist"},
    )
    assert "WORKFLOW_NOT_FOUND" in _codes(unknown.json())


def test_clean_plan_is_persisted_and_marked_validated(client):
    created = client.post(
        "/api/v1/uvps/plans",
        json={
            "plan": {
                "metadata": {"project_id": "p1"},
                "episode_sequence": {
                    "shots": [
                        {
                            "shot_id": "s1",
                            "business_ref": {"domain": "drama", "resource_type": "shot", "resource_id": "s1"},
                            "sequence": 1,
                            "time_range": {"start_ms": 0, "end_ms": 4000},
                            "visual_description": "大厅全景",
                            "action": {"description": "宾客看向舞台"},
                        }
                    ]
                },
            }
        },
    )
    assert created.status_code == 201
    plan_id = created.json()["plan_id"]
    report = client.post(f"/api/v1/uvps/plans/{plan_id}/validate", json={})
    assert report.status_code == 200
    body = report.json()
    assert body["status"] == "passed"
    assert body["summary"]["errors"] == 0
    assert client.get(f"/api/v1/uvps/plans/{plan_id}").json()["status"] == "validated"
    listed = client.get(f"/api/v1/uvps/plans/{plan_id}/validations")
    assert listed.json()["total"] == 1
    detail = client.get(f"/api/v1/uvps/validations/{body['validation_id']}")
    assert detail.status_code == 200
    assert detail.json()["plan_id"] == plan_id
    assert detail.json()["status"] != "confirmed"
