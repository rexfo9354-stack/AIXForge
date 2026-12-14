"""PHASE 06 扩展：注册元数据、受限批量、资产标签/检索/版本比较、工具任务化模板。"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

from plans.builder import PLAN_TEMPLATES, build_plan

COMFY_DIR = Path(__file__).resolve().parents[1] / "workflows" / "comfyui"


def _register(client, workflow_id: str):
    """登记 comfyui/ 目录下的内置工作流文件。"""
    workflow_bytes = (COMFY_DIR / f"{workflow_id}.json").read_bytes()
    schema_bytes = (COMFY_DIR / f"{workflow_id}.schema.json").read_bytes()
    return client.post(
        "/api/v1/workflows",
        data={"workflow_id": workflow_id},
        files={
            "workflow_file": ("workflow.json", workflow_bytes, "application/json"),
            "schema_file": ("schema.json", schema_bytes, "application/json"),
        },
    )


def _png(rgba=(255, 0, 0, 255)) -> bytes:
    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    raw = b"\x00" + bytes(rgba)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def _upload(client, filename: str, data: bytes, **form):
    return client.post(
        "/api/v1/assets/import",
        files={"file": (filename, data, "application/octet-stream")},
        data=form,
    )


# ---------------------------------------------------------------- 注册元数据
def test_new_workflows_registered_with_registry_metadata(client):
    for workflow_id in ("texture_seamless_v1", "normal_map_v1", "roughness_map_v1", "height_map_v1"):
        registered = _register(client, workflow_id)
        assert registered.status_code == 201, registered.text

    listed = client.get("/api/v1/workflows").json()
    ids = {item["workflow_id"] for item in listed["items"]}
    assert {"texture_seamless_v1", "normal_map_v1"} <= ids

    detail = client.get("/api/v1/workflows/texture_seamless_v1").json()
    assert detail["registry"]["dependencies"]["models"] == [
        "z_image_turbo_bf16.safetensors",
        "qwen_3_4b.safetensors",
        "ae.sft",
    ]
    assert detail["registry"]["test_input"]["prompt"]
    assert detail["registry"]["expected_output"]["node"] == "9"
    assert detail["max_batch"] == 8

    validated = client.post("/api/v1/workflows/validate-all").json()
    assert validated["valid"] is True
    assert isinstance(validated["warnings"], list)


def test_workflow_max_batch_is_bounded(client):
    response = client.post(
        "/api/v1/workflows",
        data={"workflow_id": "bounded_test", "max_batch": "99"},
        files={
            "workflow_file": (
                "wf.json",
                b'{"nodes":[{"class_type":"KSampler","inputs":{}}]}',
                "application/json",
            )
        },
    )
    assert response.status_code == 400
    assert response.json()["error_code"] == "VALIDATION_ERROR"


# ---------------------------------------------------------------- 受限批量
def test_batch_is_limited_and_seeded(client):
    assert _register(client, "texture_seamless_v1").status_code == 201
    payload = {
        "workflow_id": "texture_seamless_v1",
        "parameters": {"prompt": "weathered concrete", "seed": 100},
        "count": 3,
        "auto_approve": True,
    }
    response = client.post("/api/v1/batches", json=payload)
    assert response.status_code == 201, response.text
    batch = response.json()
    assert batch["batch_id"].startswith("B-")
    assert batch["requested_count"] == 3
    assert batch["max_tasks"] == 8
    assert [item["seed"] for item in batch["items"]] == [100, 101, 102]
    assert batch["progress"]["total"] == 3

    detail = client.get(f"/api/v1/batches/{batch['batch_id']}")
    assert detail.status_code == 200
    assert detail.json()["batch_id"] == batch["batch_id"]

    too_many = client.post("/api/v1/batches", json={**payload, "count": 9})
    assert too_many.status_code == 400
    assert too_many.json()["error_code"] == "BATCH_TOO_LARGE"


def test_batch_rejects_unknown_workflow(client):
    response = client.post(
        "/api/v1/batches",
        json={"workflow_id": "not_registered", "parameters": {}, "count": 1},
    )
    assert response.status_code == 404
    assert response.json()["error_code"] == "WORKFLOW_NOT_FOUND"


# ---------------------------------------------------------------- 资产标签
def test_asset_tags_filter_and_compare_versions(client):
    created = _upload(
        client,
        "tile.png",
        _png((10, 20, 30, 255)),
        asset_type="TEXTURE",
        logical_name="tile",
    )
    assert created.status_code == 201
    asset_id = created.json()["asset_id"]

    tagged = client.put(
        f"/api/v1/assets/{asset_id}/tags", json={"tags": ["Floor", "concrete", "floor"]}
    )
    assert tagged.status_code == 200
    assert tagged.json()["tags"] == ["concrete", "floor"]

    invalid = client.put(f"/api/v1/assets/{asset_id}/tags", json={"tags": ["bad tag"]})
    assert invalid.status_code == 400

    by_tag = client.get("/api/v1/assets", params={"tag": "floor"})
    assert by_tag.status_code == 200
    assert any(item["asset_id"] == asset_id for item in by_tag.json()["items"])

    by_query = client.get("/api/v1/assets", params={"query": "til"})
    assert any(item["asset_id"] == asset_id for item in by_query.json()["items"])

    second = _upload(
        client,
        "tile.png",
        _png((40, 50, 60, 255)),
        asset_type="TEXTURE",
        logical_name="tile",
    )
    assert second.status_code == 201
    assert second.json()["version"] == 2

    compare = client.get(
        f"/api/v1/assets/{asset_id}/versions/compare",
        params={"from_version": 1, "to_version": 2},
    )
    assert compare.status_code == 200
    changes = compare.json()["changes"]
    assert compare.json()["same_content"] is False
    assert changes["sha256"] is True

    missing = client.get(
        f"/api/v1/assets/{asset_id}/versions/compare",
        params={"from_version": 1, "to_version": 9},
    )
    assert missing.status_code == 404
    assert missing.json()["error_code"] == "VERSION_NOT_FOUND"


# ---------------------------------------------------------------- 工具任务化
def test_tool_plan_templates_build_deterministic_chains():
    blueprint = build_plan(
        template="blueprint_setup_v1",
        workflow_id=None,
        parameters={
            "name": "BP_Actor",
            "path": "/Game/Test",
            "components": [{"name": "Root", "class": "SceneComponent"}],
            "variables": [{"name": "Health", "type": "float"}],
        },
        ue_target={},
        approval={},
        task_seed="seed-bp",
    )
    assert [step.step_type for step in blueprint.steps] == [
        "ue_tool",
        "ue_tool",
        "ue_tool",
        "ue_tool",
        "ue_save_asset",
    ]
    assert blueprint.steps[0].input["tool"] == "create_blueprint"
    assert blueprint.steps[1].input["tool"] == "add_component"
    assert blueprint.steps[3].input["tool"] == "compile_blueprint"

    widget = build_plan(
        template="widget_setup_v1",
        workflow_id=None,
        parameters={"name": "WBP_HUD", "nodes": [{"name": "Title", "class": "TextBlock"}]},
        ue_target={},
        approval={},
        task_seed="seed-w",
    )
    assert widget.steps[0].input["tool"] == "create_widget"
    assert widget.steps[1].input["tool"] == "add_widget_node"
    assert widget.steps[1].input["params"]["compile"] is True

    multi = build_plan(
        template="widget_setup_v1",
        workflow_id=None,
        parameters={
            "name": "WBP_HUD",
            "nodes": [
                {"name": "Title", "class": "TextBlock"},
                {"name": "Body", "class": "TextBlock"},
            ],
        },
        ue_target={},
        approval={},
        task_seed="seed-w2",
    )
    added = [step for step in multi.steps if step.input.get("tool") == "add_widget_node"]
    assert [step.input["params"]["compile"] for step in added] == [False, True]

    gameplay = build_plan(
        template="gameplay_setup_v1",
        workflow_id=None,
        parameters={
            "tags": [{"name": "State.Idle"}],
            "input_actions": [{"name": "IA_Jump", "value_type": "Boolean"}],
            "input_mappings": [
                {"name": "IMC_Default", "bindings": [{"action": "IA_Jump", "key": "SpaceBar"}]}
            ],
        },
        ue_target={},
        approval={},
        task_seed="seed-g",
    )
    tools = [step.input.get("tool") for step in gameplay.steps]
    assert tools[0] == "create_gameplay_tag"
    # 每个创建的 Gameplay 资产都必须带保存步骤，否则重启编辑器后产物丢失。
    assert any(step.step_type == "ue_save_asset" for step in gameplay.steps)
    mapped = [step for step in gameplay.steps if step.input.get("tool") == "add_input_mapping"]
    assert mapped and mapped[0].input["params"]["action_path"].endswith("IA_Jump")
    assert set(PLAN_TEMPLATES) == {
        "texture_to_ue_material_v1",
        "blueprint_setup_v1",
        "widget_setup_v1",
        "gameplay_setup_v1",
        "blender_optimize_to_ue_v1",
    }


def test_tool_plan_requires_name():
    try:
        build_plan(
            template="blueprint_setup_v1",
            workflow_id=None,
            parameters={},
            ue_target={},
            approval={},
            task_seed="seed-x",
        )
    except Exception as exc:  # noqa: BLE001 - 断言业务错误码
        assert getattr(exc, "error_code", None) == "VALIDATION_ERROR"
    else:  # pragma: no cover - 不应走到这里
        raise AssertionError("缺少 name 时应报错")


def test_task_with_tool_plan_template_is_persisted(client):
    response = client.post(
        "/api/v1/tasks",
        json={
            "request_text": "搭建蓝图",
            "plan_template": "blueprint_setup_v1",
            "parameters": {"name": "BP_Test", "path": "/Game/Test"},
            "auto_approve": True,
        },
    )
    assert response.status_code in {201, 202}, response.text
    task = response.json()
    detail = client.get(f"/api/v1/tasks/{task['task_id']}").json()
    step_types = [step["step_type"] for step in detail["plan"]]
    assert step_types[0] == "ue_tool"
    assert "ue_save_asset" in step_types


def test_tasks_panel_is_served(client):
    page = client.get("/")
    assert page.status_code == 200
    assert 'id="right-panel-tasks"' in page.text
    assert 'id="task-list"' in page.text
    assert "/static/tasks-ui.js" in page.text
    assert client.get("/static/tasks-ui.js").status_code == 200
