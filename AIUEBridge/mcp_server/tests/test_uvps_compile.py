"""P5 编译：六段提示词收成 v4 参数。不提交生成，不改工作流注册。"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

from observability.errors import AppError
from uvps.compilers.engine import compile_plan
from uvps.repository import UvpsRepository
from uvps.schemas.plan import (
    AssetBinding,
    BusinessRef,
    Entity,
    EntitySets,
    EpisodeSequence,
    PlanMetadata,
    Shot,
    TimeRange,
    UvpsPlan,
)
from workflows.validator import validate_parameters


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


def _asset_id(index: int) -> str:
    return f"A-{index:010X}"


def _version_id(index: int) -> str:
    return f"V-{index:010X}"


class _Assets:
    def __init__(self, names: dict[str, str]):
        self.names = names

    def get(self, asset_id: str):
        name = self.names.get(asset_id)
        if name is None:
            raise AppError(404, "ASSET_NOT_FOUND", "missing")
        return {
            "asset_id": asset_id,
            "review_status": "APPROVED",
            "current_version_id": _version_id(int(asset_id[2:], 16)),
            "versions": [
                {
                    "version_id": _version_id(int(asset_id[2:], 16)),
                    "stored_path": f"library/{name}",
                }
            ],
        }


class _Workflows:
    def __init__(self, schema: dict, version: str = "4"):
        self.schema_doc = schema
        self.version = version

    def get(self, workflow_id: str):
        if workflow_id != "minimax_h3_ref2vid":
            raise AppError(404, "WORKFLOW_NOT_FOUND", "missing")
        return {"workflow_id": workflow_id, "version": self.version, "enabled": True}

    def schema(self, workflow_id: str):
        self.get(workflow_id)
        return {"workflow_id": workflow_id, "version": self.version, "schema": self.schema_doc}


def _schema(*, mode: str | None) -> dict:
    multi = {"param": "ref_images", "first_node": "114"}
    if mode:
        multi["mode"] = mode
    return {
        "type": "object",
        "required": ["prompt", "ref_images"],
        "additionalProperties": False,
        "properties": {
            "prompt": {"type": "string", "minLength": 1},
            "ref_images": {
                "type": "array",
                "items": {"type": "string", "minLength": 1},
                "minItems": 1,
                "maxItems": 8,
            },
            "width": {"type": "integer", "default": 480},
        },
        "x-comfyui": {"multi_image": multi},
    }


def _binding(index: int, *, order: int = 1, primary: bool = False, entity_id: str = "entity_character_c1") -> AssetBinding:
    return AssetBinding(
        binding_id=f"binding-{index}",
        entity_id=entity_id,
        asset_id=_asset_id(index),
        asset_version_id=_version_id(index),
        asset_role="character_reference",
        binding_order=order,
        is_primary=primary,
    )


def _plan(bindings: list[AssetBinding], description: str = "大厅全景", audio: dict | None = None) -> UvpsPlan:
    return UvpsPlan(
        metadata=PlanMetadata(project_id="p1", title="婚礼"),
        creative_intent={"summary": "新娘在婚礼前拨通电话"},
        entities=EntitySets(
            characters=[
                Entity(
                    entity_id="entity_character_c1",
                    entity_type="character",
                    name="妮妮",
                    business_ref=BusinessRef(resource_type="character", resource_id="c1"),
                    attributes={"appearance": "红金婚服"},
                    asset_bindings=bindings,
                )
            ]
        ),
        episode_sequence=EpisodeSequence(
            shots=[
                Shot(
                    shot_id="s1",
                    business_ref=BusinessRef(resource_type="shot", resource_id="s1"),
                    sequence=1,
                    sequence_label="1-1",
                    time_range=TimeRange(start_ms=0, end_ms=4000, source_unit="milliseconds"),
                    visual_description=description,
                    action={"description": "看向手机"},
                    entities=["entity_character_c1"],
                    audio=audio or {},
                )
            ]
        ),
        audio_design=[{"music": "极轻钢琴"}] if audio and audio.get("music") else [],
    )


def _codes(report: dict) -> set[str]:
    return {item["code"] for item in report["issues"]}


def test_named_mode_compiles_ordered_prompt_without_submission():
    primary = _binding(2, order=2, primary=True)
    secondary = _binding(1, order=1, primary=False)
    assets = _Assets({_asset_id(1): "second.png", _asset_id(2): "primary.png"})
    report = compile_plan(
        _plan([secondary, primary], audio={"sfx": "手机提示音", "music": True}),
        assets=assets,
        workflows=_Workflows(_schema(mode="named"), version="4"),
    )
    assert report["status"] == "compiled"
    assert report["submittable"] is True
    assert report["ref_images"] == ["primary.png", "second.png"]
    assert report["parameters"]["ref_images"] == ["primary.png", "second.png"]
    assert report["parameters"]["width"] == 480
    prompt = report["prompt"]
    assert "红金婚服" in prompt["subject_definitions"]
    assert "<Picture 1>" in prompt["subject_definitions"]
    assert "<Subject 1>" in prompt["subject_definitions"]
    assert prompt["summary"] == "新娘在婚礼前拨通电话"
    assert "[1-1] 0-4秒" in prompt["detailed_description"]
    assert "手机提示音" in prompt["overall_soundscape"]
    assert prompt["non_diegetic_music"] == "极轻钢琴"
    assert report["parameters"]["prompt"].startswith("subject_definitions:")
    assert "AUDIO_UNSUPPORTED" in _codes(report)
    assert validate_parameters(_schema(mode="named"), report["parameters"]) == []


def test_too_many_refs_and_bare_at_are_blocked():
    bindings = [_binding(index) for index in range(1, 10)]
    assets = _Assets({_asset_id(index): f"ref-{index}.png" for index in range(1, 10)})
    limited = compile_plan(
        _plan(bindings),
        assets=assets,
        workflows=_Workflows(_schema(mode="named"), version="4"),
    )
    assert limited["status"] == "failed"
    assert limited["submittable"] is False
    assert "REF_IMAGE_LIMIT" in _codes(limited)

    bare = compile_plan(
        _plan([_binding(1)], description="站在窗边 @"),
        assets=_Assets({_asset_id(1): "ref.png"}),
        workflows=_Workflows(_schema(mode="named"), version="4"),
    )
    assert bare["status"] == "failed"
    assert "PROMPT_BARE_REFERENCE" in _codes(bare)


def test_registered_v4_template_is_not_submittable_and_creates_no_task(client):
    template = Path(__file__).resolve().parents[1] / "workflows" / "comfyui" / "minimax_h3_ref2vid"
    registered = client.post(
        "/api/v1/workflows",
        data={"workflow_id": "minimax_h3_ref2vid"},
        files={
            "workflow_file": ("workflow.json", template.with_suffix(".json").read_bytes(), "application/json"),
            "schema_file": ("schema.json", Path(str(template) + ".schema.json").read_bytes(), "application/json"),
        },
    )
    assert registered.status_code == 201, registered.text
    before = client.get("/api/v1/workflows/minimax_h3_ref2vid").json()
    assert before["version"] == 1

    uploaded = client.post(
        "/api/v1/assets/import",
        files={"file": ("ref.png", _png(), "image/png")},
        data={"asset_type": "IMAGE", "logical_name": "uvps-compile-ref"},
    )
    assert uploaded.status_code == 201, uploaded.text
    asset_id = uploaded.json()["asset_id"]
    detail = client.get(f"/api/v1/assets/{asset_id}").json()
    version_id = detail["versions"][0]["version_id"]
    filename = Path(detail["versions"][0]["stored_path"]).name

    services = client.app.state.v1
    repo = UvpsRepository(services.db)
    plan = UvpsPlan(
        metadata=PlanMetadata(project_id="p1"),
        creative_intent={"summary": "婚礼前的一通电话"},
        entities=EntitySets(
            characters=[
                Entity(
                    entity_id="entity_character_c1",
                    entity_type="character",
                    name="妮妮",
                    business_ref=BusinessRef(resource_type="character", resource_id="c1"),
                    asset_bindings=[
                        AssetBinding(
                            binding_id="binding-1",
                            entity_id="entity_character_c1",
                            asset_id=asset_id,
                            asset_version_id=version_id,
                            asset_role="character_reference",
                            is_primary=True,
                        )
                    ],
                )
            ]
        ),
        episode_sequence=EpisodeSequence(
            shots=[
                Shot(
                    shot_id="s1",
                    business_ref=BusinessRef(resource_type="shot", resource_id="s1"),
                    sequence=1,
                    sequence_label="1-1",
                    time_range=TimeRange(start_ms=0, end_ms=4000),
                    visual_description="化妆镜前的新娘",
                    action={"description": "举起手机"},
                    entities=["entity_character_c1"],
                )
            ]
        ),
    )
    stored = repo.create_plan(plan, created_by=None)
    with services.db.cursor() as conn:
        tasks_before = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        links_before = conn.execute("SELECT COUNT(*) FROM uvps_task_links").fetchone()[0]

    compiled = client.post(f"/api/v1/uvps/plans/{stored['plan_id']}/compile", json={})
    assert compiled.status_code == 200, compiled.text
    body = compiled.json()
    assert body["status"] == "blocked"
    assert body["submittable"] is False
    assert "REF_BINDING_ORDER" in _codes(body)
    assert "REGISTERED_VERSION_DIFFERS" in _codes(body)
    assert body["ref_images"] == [filename]
    assert body["parameters"]["ref_images"] == [filename]
    assert "<Picture 1>" in body["prompt"]["subject_definitions"]
    assert "subject_definitions:" in body["parameters"]["prompt"]
    schema = client.get("/api/v1/workflows/minimax_h3_ref2vid/schema").json()["schema"]
    assert validate_parameters(schema, body["parameters"]) == []

    again = client.post(f"/api/v1/uvps/plans/{stored['plan_id']}/compile", json={})
    assert again.json()["output_hash"] == body["output_hash"]
    assert again.json()["compile_id"] != body["compile_id"]

    listed = client.get(f"/api/v1/uvps/plans/{stored['plan_id']}/compiles")
    assert listed.json()["total"] == 2
    detail_row = client.get(f"/api/v1/uvps/compiles/{body['compile_id']}")
    assert detail_row.status_code == 200
    assert detail_row.json()["output_hash"] == body["output_hash"]
    assert client.get(f"/api/v1/uvps/plans/{stored['plan_id']}").json()["status"] == "draft"

    mismatched = client.post(
        f"/api/v1/uvps/plans/{stored['plan_id']}/compile",
        json={"workflow_version": "4"},
    )
    assert mismatched.status_code == 200
    assert mismatched.json()["status"] == "failed"
    assert "WORKFLOW_VERSION_UNAVAILABLE" in _codes(mismatched.json())
    after = client.get("/api/v1/workflows/minimax_h3_ref2vid").json()
    assert after["version"] == before["version"]
    assert after["checksum"] == before["checksum"]
    assert after["validation"] == before["validation"]

    unsupported = client.post(
        f"/api/v1/uvps/plans/{stored['plan_id']}/compile",
        json={"adapter_id": "not_an_adapter"},
    )
    assert unsupported.status_code == 409
    assert unsupported.json()["error_code"] == "ADAPTER_UNSUPPORTED"
    catalog = client.get("/api/v1/uvps/adapters").json()
    assert catalog["items"][0]["adapter_id"] == "minimax_h3_ref2vid"
    assert catalog["items"][0]["audio"] == "degraded"

    with services.db.cursor() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == tasks_before
        assert conn.execute("SELECT COUNT(*) FROM uvps_task_links").fetchone()[0] == links_before
