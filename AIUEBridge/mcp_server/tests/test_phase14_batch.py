"""Phase 14 P1 — 图生3D 批量生产与参数注入回归（不依赖真实 ComfyUI / Blender）。"""

from __future__ import annotations

import json
import re
import struct
import time
from pathlib import Path

from fastapi.testclient import TestClient

from adapters.comfyui import ComfyWorkflowRegistry
from observability.errors import AppError
from tasks.scheduler import StepExecutorError
from web_app import create_app

REPO_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_DIR = REPO_ROOT / "workflows" / "comfyui"
WORKFLOW_PATH = TEMPLATE_DIR / "img23d_trellis2_multi.json"
SCHEMA_PATH = TEMPLATE_DIR / "img23d_trellis2_multi.schema.json"

BASE_PARAMETERS = {
    "image": "image (8).png",
    "images": ["image (8).png", "left.png", "back.png"],
    "seed": 42,
}


def _register_img23d(services, *, workflow_id="img23d_trellis2_multi", max_batch=8):
    return services.workflows.register(
        workflow_bytes=WORKFLOW_PATH.read_bytes(),
        schema_bytes=SCHEMA_PATH.read_bytes(),
        workflow_id=workflow_id,
        name="图生3D Trellis2 多视图",
        max_batch=max_batch,
    )


def _wait_terminal(client, task_id: str, timeout: float = 6.0) -> dict:
    deadline = time.time() + timeout
    body: dict = {}
    while time.time() < deadline:
        body = client.get(f"/api/v1/tasks/{task_id}").json()
        if body.get("status") in {"SUCCEEDED", "FAILED", "CANCELLED", "NEEDS_RECONCILIATION"}:
            return body
        time.sleep(0.05)
    return body


# ---------------------------------------------------------------- 单任务生成链路
def test_generate_img23d_still_builds_workflow_and_asset_register(client, services):
    registered = _register_img23d(services)
    assert registered["version"] >= 1

    response = client.post(
        "/api/v1/generate",
        json={
            "mode": "img23d",
            "parameters": dict(BASE_PARAMETERS),
            "auto_approve": False,
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["mode"] == "img23d"
    assert body["workflow_id"] == "img23d_trellis2_multi"
    assert body["asset_type"] == "MODEL"

    steps = body["steps"]
    assert [step["step_type"] for step in steps] == ["workflow", "asset_register"]
    assert steps[0]["timeout_seconds"] == 1800
    assert steps[0]["max_attempts"] == 1
    assert steps[1]["depends_on"] == [steps[0]["step_id"]]
    assert steps[1]["input"]["asset_type"] == "MODEL"
    assert steps[1]["input"]["source"] == "COMFYUI"


# ---------------------------------------------------------------- 批量生产链路
def test_batch_img23d_builds_two_steps_per_item_and_preserves_rules(client, services):
    _register_img23d(services)
    qa_profile = {"strict": True, "max_stretch": 2.0}

    response = client.post(
        "/api/v1/batches",
        json={
            "workflow_id": "img23d_trellis2_multi",
            "parameters": dict(BASE_PARAMETERS),
            "count": 2,
            "session_id": "batch-001",
            "qa_profile": qa_profile,
            "auto_approve": False,
        },
    )
    assert response.status_code == 201, response.text
    batch = response.json()
    assert batch["requested_count"] == 2
    assert batch["max_tasks"] == 8
    assert len(batch["items"]) == 2

    batch_id = batch["batch_id"]
    for index, item in enumerate(batch["items"]):
        assert item["seed"] == 42 + index

        task = client.get(f"/api/v1/tasks/{item['task_id']}").json()
        assert task["idempotency_key"] == f"{batch_id}:{index}"
        assert task["parameters"]["seed"] == 42 + index
        assert "qa_profile" not in task["parameters"]
        assert task["qa_profile"] == qa_profile
        assert task["approval"]["qa_profile"] == qa_profile

        steps = task["steps"]
        assert [step["step_type"] for step in steps] == ["workflow", "asset_register"]
        assert steps[0]["timeout_seconds"] == 1800
        assert steps[0]["max_attempts"] == 1
        assert steps[0]["idempotency_key"] == f"{batch_id}:{index}:workflow"
        assert steps[1]["depends_on"] == [steps[0]["step_id"]]
        assert steps[1]["idempotency_key"] == f"{batch_id}:{index}:asset_register"
        assert steps[1]["input"]["asset_type"] == "MODEL"
        assert steps[1]["input"]["source"] == "COMFYUI"


def test_batch_rejects_count_over_workflow_max_batch(client, services):
    _register_img23d(services, max_batch=2)
    response = client.post(
        "/api/v1/batches",
        json={
            "workflow_id": "img23d_trellis2_multi",
            "parameters": dict(BASE_PARAMETERS),
            "count": 3,
        },
    )
    assert response.status_code == 400
    assert response.json()["error_code"] == "BATCH_TOO_LARGE"


def test_batch_rejects_missing_required_and_too_many_images(client, services):
    _register_img23d(services)

    missing = client.post(
        "/api/v1/batches",
        json={
            "workflow_id": "img23d_trellis2_multi",
            "parameters": {"images": ["a.png"]},
            "count": 1,
        },
    )
    assert missing.status_code == 400
    assert missing.json()["error_code"] == "VALIDATION_ERROR"
    assert any(
        error["path"] == "parameters.image" for error in missing.json()["details"]["errors"]
    )

    too_many = client.post(
        "/api/v1/batches",
        json={
            "workflow_id": "img23d_trellis2_multi",
            "parameters": {
                "image": "a.png",
                "images": [f"image-{index}.png" for index in range(7)],
            },
            "count": 1,
        },
    )
    assert too_many.status_code == 400
    assert too_many.json()["error_code"] == "VALIDATION_ERROR"
    assert any(
        error["path"] == "parameters.images" for error in too_many.json()["details"]["errors"]
    )


# ---------------------------------------------------------------- 参数注入
def test_defaults_are_injected_and_no_unresolved_token_reaches_prompt(services):
    registered = _register_img23d(services)
    spec = ComfyWorkflowRegistry(services.db).load(registered["workflow_id"])
    prompt, applied = ComfyWorkflowRegistry.build_prompt(spec, {"image": "image (8).png"})

    assert prompt["3"]["inputs"]["seed"] == 42
    assert prompt["3"]["inputs"]["steps"] == 12
    assert prompt["241"]["inputs"]["resolution"] == 1332
    assert prompt["186"]["inputs"]["target_face_count"] == 1537900
    assert prompt["288"]["inputs"]["value"] == 4096
    assert prompt["322"]["inputs"]["filename_prefix"] == "3d/ComfyUI"
    # 模板 token 替换不写入 applied（applied 只记录 schema.mapping 命中）。
    assert applied == {}
    assert not re.search(r"\{\{[A-Za-z0-9_]+\}\}", json.dumps(prompt, ensure_ascii=False))


def test_unresolved_template_token_is_rejected(services):
    registered = services.workflows.register(
        workflow_bytes=json.dumps(
            {"3": {"class_type": "KSampler", "inputs": {"seed": "{{missing}}"}}}
        ).encode("utf-8"),
        schema_bytes=json.dumps(
            {"type": "object", "properties": {}, "additionalProperties": False}
        ).encode("utf-8"),
        workflow_id="unresolved_token",
    )
    spec = ComfyWorkflowRegistry(services.db).load(registered["workflow_id"])
    with pytest_raises(AppError, code="UNRESOLVED_TEMPLATE"):
        ComfyWorkflowRegistry.build_prompt(spec, {})


class pytest_raises:
    """轻量断言上下文，避免为本文件引入 pytest 依赖。"""

    def __init__(self, exc_type, *, code: str | None = None) -> None:
        self.exc_type = exc_type
        self.code = code

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        assert exc_type is self.exc_type, f"期望 {self.exc_type}, 实际 {exc_type}: {exc}"
        if self.code is not None:
            assert getattr(exc, "error_code", None) == self.code, exc
        return True


# ---------------------------------------------------------------- 失败与幂等
def test_asset_register_failure_does_not_mark_task_succeeded(make_config):
    cfg = make_config(scheduler_enabled=True)
    with TestClient(create_app(cfg)) as runner:
        missing = Path(cfg.data_root) / "missing-model.glb"
        runner.app.state.v1.scheduler.register_executor(
            "workflow",
            lambda step, task: {
                "outputs": [{"stored_path": str(missing), "filename": "missing-model.glb"}]
            },
        )
        created = runner.post(
            "/api/v1/tasks",
            json={
                "request_text": "资产登记失败测试",
                "steps": [
                    {"step_type": "workflow", "max_attempts": 1},
                    {"step_type": "asset_register", "depends_on": [0], "input": {"asset_type": "MODEL"}},
                ],
                "approval": {"auto_approve": True},
            },
        )
        assert created.status_code == 201, created.text
        task = _wait_terminal(runner, created.json()["task_id"])
        assert task["status"] == "FAILED"
        assert task["error_code"] in {"STEP_FAILED", "OUTPUT_VALIDATION_FAILED"}
        asset_step = task["steps"][1]
        assert asset_step["status"] == "FAILED"
        assert asset_step["error_code"] == "OUTPUT_VALIDATION_FAILED"


def test_retryable_generation_failure_is_not_auto_retried_when_max_attempts_is_one(make_config):
    cfg = make_config(scheduler_enabled=True)
    calls: list[str] = []

    def boom(step, task):
        calls.append(step["step_id"])
        raise StepExecutorError("COMFYUI_EXECUTION_FAILED", "模拟生成失败", retryable=True)

    with TestClient(create_app(cfg)) as runner:
        runner.app.state.v1.scheduler.register_executor("workflow", boom)
        created = runner.post(
            "/api/v1/tasks",
            json={
                "request_text": "生成失败不重复提交",
                "steps": [{"step_type": "workflow", "max_attempts": 1}],
                "approval": {"auto_approve": True},
            },
        )
        assert created.status_code == 201, created.text
        task = _wait_terminal(runner, created.json()["task_id"])
        assert task["status"] == "FAILED"
        assert len(calls) == 1, f"max_attempts=1 应只提交一次，实际 {len(calls)} 次"


def test_asset_import_is_idempotent_by_sha256(services):
    body = b'{"asset":{"version":"2.0"}}'
    glb = b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body

    first = services.assets.import_bytes(
        filename="model.glb", data=glb, asset_type="MODEL", source="PHASE14_TEST"
    )
    second = services.assets.import_bytes(
        filename="model.glb", data=glb, asset_type="MODEL", source="PHASE14_TEST"
    )
    assert second["asset_id"] == first["asset_id"]
    assert second["version"] == first["version"]
    assert second["sha256"] == first["sha256"]
