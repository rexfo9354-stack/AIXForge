"""PHASE 05 端到端编排：plan 模板、依赖链、失败/重试/取消/人工核对。"""

from __future__ import annotations

import binascii
import struct
import time
import zlib
from pathlib import Path

import pytest

from plans import build_plan, validate_plan
from plans.models import PlanDocument
from tasks.models import StepSpec
from tasks.scheduler import StepExecutorError, StepUnknownOutcome


def _make_png(width: int = 2, height: int = 2) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", binascii.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\x7f\x7f\x7f\xff" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


class FakeWorkflowExecutor:
    """模拟 ComfyUI 成功产出一张 staging 纹理。"""

    def __init__(self, staging_dir: Path) -> None:
        self.staging_dir = Path(staging_dir)
        self.calls = 0

    def execute(self, step, task):
        self.calls += 1
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        path = self.staging_dir / f"{task['task_id']}.png"
        path.write_bytes(_make_png())
        return {
            "outputs": [
                {
                    "filename": "tex.png",
                    "stored_path": str(path),
                    "prompt_id": "prompt-1",
                    "workflow_id": (step.get("input") or {}).get("workflow_id"),
                }
            ],
            "staging_dir": str(self.staging_dir),
        }


class FakeUEClient:
    """模拟 UnrealBridgeClient.execute_tool；behavior 可注入异常/回调。"""

    def __init__(self, behavior: dict | None = None) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.behavior = behavior or {}

    def execute_tool(self, tool, params):
        self.calls.append((tool, dict(params)))
        action = self.behavior.get(tool)
        if isinstance(action, Exception):
            raise action
        if callable(action):
            return action(tool, params)
        return {
            "success": True,
            "data": {"object_path": f"/Game/Generated/{tool}_asset"},
            "operation_id": f"op-{len(self.calls)}",
        }


@pytest.fixture
def pipeline(services, tmp_path):
    """注入 fake ComfyUI / UE 执行器，返回句柄；测试结束停止调度器。"""
    from adapters.unreal import UnrealExecutor

    workflow = FakeWorkflowExecutor(tmp_path / "staging")
    ue_client = FakeUEClient()
    ue_executor = UnrealExecutor(ue_client, assets=services.assets)
    scheduler = services.scheduler
    scheduler.register_executor("workflow", workflow)
    for step_type in ue_executor.STEP_TYPES:
        scheduler.register_executor(step_type, ue_executor)
    scheduler.start()
    try:
        yield services, workflow, ue_client, scheduler
    finally:
        scheduler.stop()


def _wait_status(client, task_id: str, targets: set[str], timeout: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        body = client.get(f"/api/v1/tasks/{task_id}").json()
        if body["status"] in targets:
            return body
        time.sleep(0.1)
    raise AssertionError(f"任务未在 {timeout}s 内进入 {targets}: {body['status']}")


def _create_pipeline_task(client, **extra):
    payload = {
        "request_text": "生成石质地面纹理并导入 UE 创建材质",
        "plan_template": "texture_to_ue_material_v1",
        "parameters": {"width": 512, "height": 512},
        "ue_target": {"content_path": "/Game/Generated"},
        "auto_approve": True,
    }
    payload.update(extra)
    response = client.post("/api/v1/tasks", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_texture_pipeline_end_to_end(client, services, pipeline):
    services, workflow, ue_client, _ = pipeline
    task = _create_pipeline_task(client)
    assert task["status"] == "QUEUED"
    assert [s["step_type"] for s in task["steps"]] == [
        "workflow",
        "asset_register",
        "ue_import_texture",
        "ue_create_material",
        "ue_save_asset",
        "ue_capture_screenshot",
    ]

    final = _wait_status(client, task["task_id"], {"SUCCEEDED", "FAILED"})
    assert final["status"] == "SUCCEEDED", final.get("error_message")
    assert all(s["status"] == "SUCCEEDED" for s in final["steps"])
    assert workflow.calls == 1

    tools = [name for name, _ in ue_client.calls]
    assert tools == [
        "import_texture",
        "create_material_from_texture",
        "save_asset",
        "capture_editor_screenshot",
    ]
    import_params = ue_client.calls[0][1]
    assert import_params["source_path"].endswith("tex.png")  # 资产库归档路径
    assert import_params["content_path"] == "/Game/Generated/Textures"
    material_params = ue_client.calls[1][1]
    assert material_params["texture_path"] == "/Game/Generated/import_texture_asset"
    assert material_params["content_path"] == "/Game/Generated/Materials"
    save_params = ue_client.calls[2][1]
    assert save_params["asset_path"] == "/Game/Generated/create_material_from_texture_asset"

    report = client.get(f"/api/v1/tasks/{task['task_id']}/report").json()
    assert report["status"] == "SUCCEEDED"
    assert len(report["assets"]) == 1
    asset = client.get(f"/api/v1/assets/{report['assets'][0]['asset_id']}").json()
    assert asset["task_id"] == task["task_id"]
    # 导入成功后 UE 对象路径应回写资产记录，并在任务报告中可见
    assert asset["ue_object_path"] == "/Game/Generated/import_texture_asset"
    assert report["assets"][0]["ue_object_path"] == "/Game/Generated/import_texture_asset"


def test_comfyui_failure_marks_task_failed(client, services, pipeline):
    services, _, _, scheduler = pipeline

    def boom(step, task):
        raise StepExecutorError("COMFYUI_EXECUTION_FAILED", "ComfyUI 崩溃", retryable=False)

    scheduler.register_executor("workflow", boom)
    task = _create_pipeline_task(client)
    final = _wait_status(client, task["task_id"], {"FAILED"})
    assert final["error_code"] == "COMFYUI_EXECUTION_FAILED"
    statuses = [s["status"] for s in final["steps"]]
    assert statuses[0] == "FAILED"
    assert set(statuses[1:]) == {"PENDING"}


def test_retry_step_skips_succeeded_steps(client, services, pipeline):
    services, workflow, ue_client, scheduler = pipeline
    state = {"failed_once": False}

    def fail_first_import(tool, params):
        if not state["failed_once"]:
            state["failed_once"] = True
            from adapters.unreal.client import UnrealToolFailed

            raise UnrealToolFailed("UE_IMPORT_FAILED", "首次导入失败")
        return {"success": True, "data": {"object_path": "/Game/Generated/import_texture_asset"}}

    ue_client.behavior["import_texture"] = fail_first_import
    task = _create_pipeline_task(client)
    failed = _wait_status(client, task["task_id"], {"FAILED"})
    failed_step = next(s for s in failed["steps"] if s["status"] == "FAILED")
    assert failed_step["step_type"] == "ue_import_texture"

    response = client.post(
        f"/api/v1/tasks/{task['task_id']}/steps/{failed_step['step_id']}/retry"
    )
    assert response.status_code in (200, 202), response.text
    final = _wait_status(client, task["task_id"], {"SUCCEEDED", "FAILED"})
    assert final["status"] == "SUCCEEDED", final.get("error_message")

    # 已成功的 ComfyUI 生成与资产登记未被重跑
    assert workflow.calls == 1
    assert len(services.assets.summary_for_task(task["task_id"])) == 1
    import_calls = [c for c in ue_client.calls if c[0] == "import_texture"]
    assert len(import_calls) == 2


def test_ue_unavailable_retries_then_recovers(client, services, pipeline):
    services, _, _, scheduler = pipeline
    attempts = {"count": 0}

    def flaky(step, task):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise StepExecutorError("UE_EDITOR_UNAVAILABLE", "编辑器不可用", retryable=True)
        return {"result": {"object_path": "/Game/Generated/import_texture_asset"},
                "ue_object_path": "/Game/Generated/import_texture_asset"}

    scheduler.register_executor("ue_import_texture", flaky)
    task = _create_pipeline_task(client)
    final = _wait_status(client, task["task_id"], {"SUCCEEDED", "FAILED"}, timeout=30.0)
    assert final["status"] == "SUCCEEDED", final.get("error_message")
    import_step = next(s for s in final["steps"] if s["step_type"] == "ue_import_texture")
    assert import_step["attempt_count"] == 2


def test_ue_unavailable_exhausts_attempts(client, services, pipeline):
    services, _, _, scheduler = pipeline

    def always_down(step, task):
        raise StepExecutorError("UE_EDITOR_UNAVAILABLE", "编辑器持续不可用", retryable=True)

    scheduler.register_executor("ue_import_texture", always_down)
    task = _create_pipeline_task(client)
    final = _wait_status(client, task["task_id"], {"FAILED"}, timeout=30.0)
    assert final["error_code"] == "UE_EDITOR_UNAVAILABLE"
    import_step = next(s for s in final["steps"] if s["step_type"] == "ue_import_texture")
    assert import_step["attempt_count"] == 2  # builder 设定 max_attempts=2


def test_unknown_outcome_requires_reconciliation(client, services, pipeline):
    services, workflow, _, scheduler = pipeline

    def ambiguous(step, task):
        raise StepUnknownOutcome("UE 未确认导入结果")

    scheduler.register_executor("ue_import_texture", ambiguous)
    task = _create_pipeline_task(client)
    final = _wait_status(client, task["task_id"], {"NEEDS_RECONCILIATION"})
    import_step = next(s for s in final["steps"] if s["step_type"] == "ue_import_texture")
    assert import_step["status"] == "UNKNOWN_OUTCOME"
    assert workflow.calls == 1  # 已成功步骤不受影响


def test_cancel_queued_pipeline_task(client, services, pipeline):
    task = _create_pipeline_task(client)
    cancelled = client.post(f"/api/v1/tasks/{task['task_id']}/cancel", json={"reason": "人工取消"})
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "CANCELLED"


def test_unknown_plan_template_rejected(client):
    response = client.post(
        "/api/v1/tasks",
        json={"request_text": "x", "plan_template": "no_such_template"},
    )
    assert response.status_code == 400
    assert response.json()["error_code"] == "PLAN_TEMPLATE_NOT_FOUND"


def test_high_risk_plan_requires_manual_approval(client, services, pipeline):
    task = _create_pipeline_task(client, approval={"allow_overwrite": True})
    assert task["status"] == "DRAFT"  # auto_approve 被高风险策略拦截
    events = client.get(f"/api/v1/tasks/{task['task_id']}/events").json()["items"]
    assert "OPERATION_REQUIRES_APPROVAL" in [e["event_type"] for e in events]

    approved = client.post(f"/api/v1/tasks/{task['task_id']}/approve-plan")
    assert approved.status_code == 200
    assert approved.json()["status"] == "QUEUED"
    final = _wait_status(client, task["task_id"], {"SUCCEEDED", "FAILED"})
    assert final["status"] == "SUCCEEDED", final.get("error_message")


def test_plan_validator_unit():
    plan = PlanDocument(
        goal="bad",
        steps=[
            StepSpec(step_type="shell_exec"),
            StepSpec(step_type="workflow", depends_on=[1], idempotency_key="dup"),
            StepSpec(step_type="workflow", idempotency_key="dup", timeout_seconds=4000),
        ],
    )
    errors = validate_plan(plan)
    messages = " | ".join(f"{e['field']}: {e['message']}" for e in errors)
    assert "steps[0].step_type" in messages
    assert "steps[1].depends_on" in messages
    assert "steps[2].idempotency_key" in messages
    assert "steps[2].timeout_seconds" in messages


def test_plan_builder_idempotency_keys_stable():
    kwargs = dict(
        workflow_id="wf",
        parameters={"width": 512},
        ue_target={"content_path": "/Game/Generated"},
        approval={},
    )
    first = build_plan(template="texture_to_ue_material_v1", task_seed="seed-1", **kwargs)
    second = build_plan(template="texture_to_ue_material_v1", task_seed="seed-1", **kwargs)
    assert [s.idempotency_key for s in first.steps] == [s.idempotency_key for s in second.steps]
    assert validate_plan(first) == []
    assert first.estimated_risk == "medium"
    assert first.plan_version == 1
