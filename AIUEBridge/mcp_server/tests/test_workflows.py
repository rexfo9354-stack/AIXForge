"""工作流 API：登记、Schema 校验、默认切换与任务参数校验。"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path


def _workflow_payload() -> bytes:
    return json.dumps(
        {"id": "wf-rock", "nodes": [{"class_type": "KSampler", "inputs": {}}]},
        ensure_ascii=False,
    ).encode("utf-8")


def _schema_payload() -> bytes:
    return json.dumps(
        {
            "type": "object",
            "properties": {
                "width": {"type": "integer", "minimum": 16, "default": 512},
                "height": {"type": "integer", "default": 512},
            },
            "required": ["width"],
            "additionalProperties": False,
            "examples": [{"width": 512, "height": 512}],
        },
        ensure_ascii=False,
    ).encode("utf-8")


def _register(client, *, workflow_id="wf-rock", version=None, workflow=None):
    form = {"workflow_id": workflow_id, "name": "岩石材质"}
    if version is not None:
        form["version"] = str(version)
    return client.post(
        "/api/v1/workflows",
        files={
            "workflow_file": ("workflow.json", workflow or _workflow_payload(), "application/json"),
            "schema_file": ("schema.json", _schema_payload(), "application/json"),
        },
        data=form,
    )


def test_workflow_register_validate_and_default(client):
    response = _register(client)
    assert response.status_code == 201, response.text
    detail = response.json()
    assert detail["workflow_id"] == "wf-rock"
    assert detail["version"] == 1
    assert detail["is_default"] is True
    assert detail["validation"]["valid"] is True

    validated = client.post("/api/v1/workflows/wf-rock/validate")
    assert validated.status_code == 200
    assert validated.json()["valid"] is True

    stored = client.get("/api/v1/workflows/wf-rock/validate")
    assert stored.status_code == 200
    assert stored.json()["valid"] is True

    schema = client.get("/api/v1/workflows/wf-rock/schema")
    assert schema.status_code == 200
    assert schema.json()["schema"]["properties"]["width"]["minimum"] == 16

    examples = client.get("/api/v1/workflows/wf-rock/examples")
    assert examples.status_code == 200
    assert examples.json()["examples"][0]["width"] == 512

    listed = client.get("/api/v1/workflows")
    assert listed.json()["total"] == 1

    validate_all = client.post("/api/v1/workflows/validate-all")
    assert validate_all.status_code == 200
    assert validate_all.json()["valid"] is True

    default = client.put("/api/v1/workflows/default", json={"id": "wf-rock"})
    assert default.status_code == 200
    assert default.json()["default_workflow_id"] == "wf-rock"


def test_workflow_duplicate_version_and_new_version(client):
    assert _register(client).status_code == 201
    duplicate = _register(client, version=1)
    assert duplicate.status_code == 409
    assert duplicate.json()["error_code"] == "DUPLICATE_ID"

    newer = _register(client, version=2)
    assert newer.status_code == 201
    assert newer.json()["version"] == 2


def test_workflow_invalid_payloads(client):
    invalid_workflow = client.post(
        "/api/v1/workflows",
        files={
            "workflow_file": ("bad.json", b"{bad json", "application/json"),
        },
        data={"workflow_id": "wf-bad"},
    )
    assert invalid_workflow.status_code == 422
    assert invalid_workflow.json()["error_code"] == "SCHEMA_INVALID"

    bad_schema = client.post(
        "/api/v1/workflows",
        files={
            "workflow_file": ("wf.json", _workflow_payload(), "application/json"),
            "schema_file": (
                "schema.json",
                json.dumps({"required": "width"}).encode("utf-8"),
                "application/json",
            ),
        },
        data={"workflow_id": "wf-schema-bad"},
    )
    assert bad_schema.status_code == 422


def test_task_parameters_use_workflow_schema(client):
    assert _register(client).status_code == 201

    ok = client.post(
        "/api/v1/tasks",
        json={
            "request_text": "用工作流生成",
            "workflow_id": "wf-rock",
            "parameters": {"width": 512},
        },
    )
    assert ok.status_code == 201, ok.text

    unknown = client.post(
        "/api/v1/tasks",
        json={
            "request_text": "非法参数",
            "workflow_id": "wf-rock",
            "parameters": {"width": 512, "seed": 1},
        },
    )
    assert unknown.status_code == 400
    assert unknown.json()["error_code"] == "VALIDATION_ERROR"
    assert unknown.json()["details"]["errors"][0]["path"] == "parameters.seed"

    missing = client.post(
        "/api/v1/tasks",
        json={
            "request_text": "缺参数",
            "workflow_id": "wf-rock",
            "parameters": {},
        },
    )
    assert missing.status_code == 400

    not_found = client.post(
        "/api/v1/tasks",
        json={"request_text": "不存在", "workflow_id": "wf-missing"},
    )
    assert not_found.status_code == 400
    assert not_found.json()["error_code"] == "WORKFLOW_NOT_FOUND"


# ---------------------------------------------------------------- Phase 14 P0 冻结
REPO_ROOT = Path(__file__).resolve().parents[1]
BASELINE_DIR = REPO_ROOT / "workflows" / "comfyui"
LOCK_PATH = REPO_ROOT / "workflows" / "img23d_trellis2_multi.lock.json"

WORKFLOW_SHA256 = "475b0933f47e0f2bf3d5ccbde7ce224b66b82ff3802b4e330080a0bfd7cfced7"
SCHEMA_SHA256 = "62999ec8269a7a72a11ddc471dd58450759ab7a8cddbefca98a40d5f5484ae6a"


def _load_json(path: Path) -> dict:
    return json.loads(path.read_bytes().decode("utf-8-sig"))


def _node_map(document: dict) -> dict[str, dict]:
    return {
        key: value
        for key, value in document.items()
        if isinstance(value, dict) and "class_type" in value
    }


def test_img23d_trellis2_multi_baseline_hashes_frozen():
    workflow_path = BASELINE_DIR / "img23d_trellis2_multi.json"
    schema_path = BASELINE_DIR / "img23d_trellis2_multi.schema.json"
    assert hashlib.sha256(workflow_path.read_bytes()).hexdigest() == WORKFLOW_SHA256
    assert hashlib.sha256(schema_path.read_bytes()).hexdigest() == SCHEMA_SHA256

    lock = _load_json(LOCK_PATH)
    assert lock["locked_version"] == 11
    assert lock["status"] == "FROZEN"
    assert lock["hashes"]["workflow_json_sha256"] == WORKFLOW_SHA256
    assert lock["hashes"]["schema_json_sha256"] == SCHEMA_SHA256
    assert lock["hashes"]["db_checksum"] == WORKFLOW_SHA256
    assert lock["hashes"]["db_schema_hash"] == SCHEMA_SHA256


def test_img23d_trellis2_multi_graph_shape_frozen():
    document = _load_json(BASELINE_DIR / "img23d_trellis2_multi.json")
    schema = _load_json(BASELINE_DIR / "img23d_trellis2_multi.schema.json")
    nodes = _node_map(document)

    assert len(nodes) == 59
    assert len(schema.get("properties") or {}) == 14
    assert schema.get("additionalProperties") is False

    tokens = set(
        re.findall(
            r"\{\{([A-Za-z0-9_]+)\}\}",
            json.dumps(document, ensure_ascii=False),
        )
    )
    assert len(tokens) == 13

    meta = schema.get("x-comfyui") or {}
    assert meta.get("outputs") == {"node": "322"}
    assert (meta.get("multi_image") or {}).get("batch_node") == "326"


def test_img23d_trellis2_multi_all_links_resolve():
    document = _load_json(BASELINE_DIR / "img23d_trellis2_multi.json")
    nodes = _node_map(document)
    links = 0
    dangling: list[tuple[str, object]] = []
    for node_id, node in nodes.items():
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        for value in inputs.values():
            if (
                isinstance(value, list)
                and len(value) == 2
                and isinstance(value[0], str)
                and value[0].isdigit()
            ):
                links += 1
                if value[0] not in nodes:
                    dangling.append((node_id, value))
    assert links == 91
    assert dangling == []
