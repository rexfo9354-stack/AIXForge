"""PHASE 01 — ComfyUI Adapter 测试（全部走 httpx.MockTransport，不依赖真实 ComfyUI）。

最后一组测试验证 PHASE 05：ComfyUIExecutor 真的被 Scheduler 调用了，
而不是走之前的 NOT_CONFIGURED 分支。
"""

from __future__ import annotations

import base64
import json
import time
from pathlib import Path

import httpx
import pytest

from adapters.comfyui import (
    ComfyUIAdapter,
    ComfyUIClient,
    ComfyUIExecutionFailed,
    ComfyUIRejected,
    ComfyUIUnavailable,
    ComfyUIUnknownOutcome,
    ComfyWorkflowRegistry,
)
from observability.errors import AppError

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "workflows" / "comfyui"

SUCCESS_ENTRY = {
    "status": {"status_str": "success", "completed": True, "messages": []},
    "outputs": {
        "9": {
            "images": [
                {"filename": "AIUEBridge_0001.png", "subfolder": "", "type": "output"}
            ]
        }
    },
}
ERROR_ENTRY = {
    "status": {"status_str": "error", "completed": False, "messages": [["error", {"x": 1}]]},
    "outputs": {},
}


class FakeComfy:
    """按路径分发的 ComfyUI 假服务。"""

    def __init__(
        self,
        *,
        history_sequence: list[dict | None] | None = None,
        image: bytes = PNG_1X1,
        submit: dict | None = None,
        submit_status: int = 200,
        submit_exception: Exception | None = None,
        object_info: dict | None = None,
        queue: dict | None = None,
        prompt_id: str = "p-1",
    ) -> None:
        self.history_sequence = history_sequence if history_sequence is not None else [SUCCESS_ENTRY]
        self.image = image
        self.submit = submit or {"prompt_id": prompt_id, "number": 1}
        self.submit_status = submit_status
        self.submit_exception = submit_exception
        self.object_info = object_info or {}
        self.queue = queue or {"queue_running": [], "queue_pending": []}
        self.prompt_id = prompt_id
        self.history_calls = 0
        self.last_prompt: dict | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/system_stats":
            return httpx.Response(200, json={"system": {"comfyui_version": "0.3.9"}})
        if path == "/queue":
            return httpx.Response(200, json=self.queue)
        if path == "/object_info":
            return httpx.Response(200, json=self.object_info)
        if path == "/prompt" and request.method == "POST":
            if self.submit_exception is not None:
                raise self.submit_exception
            self.last_prompt = json.loads(request.content.decode("utf-8"))
            return httpx.Response(self.submit_status, json=self.submit)
        if path.startswith("/history/"):
            index = min(self.history_calls, len(self.history_sequence) - 1)
            self.history_calls += 1
            entry = self.history_sequence[index]
            body = {} if entry is None else {self.prompt_id: entry}
            return httpx.Response(200, json=body)
        if path == "/view":
            return httpx.Response(200, content=self.image)
        if path == "/interrupt":
            return httpx.Response(200, json={})
        return httpx.Response(404, json={"error": "unknown path"})


def make_client(fake: FakeComfy, *, timeout: float = 5.0) -> ComfyUIClient:
    return ComfyUIClient(
        "http://comfy.test",
        timeout=timeout,
        transport=httpx.MockTransport(fake.handler),
    )


def make_adapter(services, fake: FakeComfy, *, track_timeout: float = 5.0) -> ComfyUIAdapter:
    return ComfyUIAdapter(
        registry=ComfyWorkflowRegistry(services.db),
        client=make_client(fake),
        staging_root=Path(services.config.data_root) / "assets" / "staging",
        track_timeout=track_timeout,
        poll_interval=0.02,
    )


def register_template(services, workflow_id: str = "demo_text2img") -> dict:
    workflow_bytes = (TEMPLATE_DIR / "text2img_base.json").read_bytes()
    schema_bytes = (TEMPLATE_DIR / "text2img_base.schema.json").read_bytes()
    return services.workflows.register(
        workflow_bytes=workflow_bytes,
        schema_bytes=schema_bytes,
        workflow_id=workflow_id,
        name="Demo Text2Img",
    )


# ---------------------------------------------------------------------- 探测
def test_probe_reports_version_and_queue_depth():
    fake = FakeComfy(queue={"queue_running": [[1, "a"]], "queue_pending": [[2, "b"]]})
    result = make_client(fake).probe()
    assert result["ok"] is True
    assert result["version"] == "0.3.9"
    assert result["queue_depth"] == 2


def test_probe_raises_dependency_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = ComfyUIClient(
        "http://comfy.test", timeout=2.0, transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ComfyUIUnavailable) as exc:
        client.probe()
    assert exc.value.error_code == "DEPENDENCY_UNAVAILABLE"


# ---------------------------------------------------------------------- 提交
def test_submit_returns_prompt_id():
    fake = FakeComfy()
    result = make_client(fake).submit({"3": {"class_type": "KSampler", "inputs": {}}})
    assert result["prompt_id"] == "p-1"
    assert fake.last_prompt["prompt"]["3"]["class_type"] == "KSampler"
    assert fake.last_prompt["client_id"].startswith("aiuebridge-")


def test_submit_rejected_when_node_errors():
    fake = FakeComfy(
        submit={"prompt_id": "p-1", "node_errors": {"6": {"errors": ["bad text"]}}}
    )
    with pytest.raises(ComfyUIRejected) as exc:
        make_client(fake).submit({"6": {"class_type": "CLIPTextEncode", "inputs": {}}})
    assert exc.value.error_code == "COMFYUI_PROMPT_REJECTED"
    assert exc.value.details["node_errors"]


def test_submit_timeout_is_unknown_outcome():
    fake = FakeComfy(submit_exception=httpx.ReadTimeout("read timeout"))
    with pytest.raises(ComfyUIUnknownOutcome) as exc:
        make_client(fake).submit({"1": {"class_type": "KSampler", "inputs": {}}})
    assert exc.value.error_code == "UNKNOWN_EXECUTION_OUTCOME"
    assert exc.value.details["phase"] == "submit"


# ---------------------------------------------------------------------- 跟踪
def test_track_returns_entry_when_completed():
    fake = FakeComfy(history_sequence=[None, SUCCESS_ENTRY])
    entry = make_client(fake).track("p-1", timeout=1.0, poll_interval=0.01)
    assert entry["outputs"]["9"]["images"][0]["filename"] == "AIUEBridge_0001.png"


def test_track_raises_on_error_status():
    fake = FakeComfy(history_sequence=[ERROR_ENTRY])
    with pytest.raises(ComfyUIExecutionFailed) as exc:
        make_client(fake).track("p-1", timeout=1.0, poll_interval=0.01)
    assert exc.value.error_code == "COMFYUI_EXECUTION_FAILED"


def test_track_timeout_is_unknown_outcome():
    fake = FakeComfy(history_sequence=[None])
    with pytest.raises(ComfyUIUnknownOutcome) as exc:
        make_client(fake).track("p-1", timeout=0.2, poll_interval=0.02)
    assert exc.value.details["prompt_id"] == "p-1"
    assert exc.value.details["phase"] == "track"


# ---------------------------------------------------------------------- 注册表
def test_build_prompt_applies_mapping_and_tokens(services):
    registered = register_template(services)
    spec = ComfyWorkflowRegistry(services.db).load(registered["workflow_id"])
    prompt, applied = ComfyWorkflowRegistry.build_prompt(
        spec, {"prompt": "stone floor", "width": 1024}
    )
    assert prompt["6"]["inputs"]["text"] == "stone floor"
    assert prompt["5"]["inputs"]["width"] == 1024
    assert applied["prompt"] == {"node": "6", "input": "text"}


def test_build_prompt_rejects_unmapped_parameter(services):
    document = {"3": {"class_type": "KSampler", "inputs": {"seed": 1}}}
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {"other": {"type": "string"}},
    }
    registered = services.workflows.register(
        workflow_bytes=json.dumps(document).encode("utf-8"),
        schema_bytes=json.dumps(schema).encode("utf-8"),
        workflow_id="no_mapping",
    )
    spec = ComfyWorkflowRegistry(services.db).load(registered["workflow_id"])
    with pytest.raises(AppError) as exc:
        ComfyWorkflowRegistry.build_prompt(spec, {"other": "x"})
    assert exc.value.error_code == "MAPPING_INVALID"


def test_build_prompt_strips_non_node_metadata_keys(services):
    """真实 ComfyUI 对 prompt 中的非节点键（id/name/resource_class）返回 500。"""
    registered = register_template(services)
    spec = ComfyWorkflowRegistry(services.db).load(registered["workflow_id"])
    assert "id" in spec.document  # 模板文件携带元数据键
    prompt, _ = ComfyWorkflowRegistry.build_prompt(spec, {"prompt": "stone floor"})
    assert set(prompt) == {"3", "5", "6", "7", "8", "9", "10", "11", "12"}
    assert all(isinstance(node, dict) and "class_type" in node for node in prompt.values())


def test_load_detects_checksum_mismatch(services):
    registered = register_template(services, "tampered")
    workflow_file = Path(registered["workflow_file"])
    workflow_file.write_bytes(workflow_file.read_bytes() + b"\n")
    with pytest.raises(AppError) as exc:
        ComfyWorkflowRegistry(services.db).load("tampered")
    assert exc.value.error_code == "WORKFLOW_INVALID"
    assert exc.value.status_code == 409


# ---------------------------------------------------------------------- 端到端
def test_run_stages_valid_output(services):
    registered = register_template(services, "run_ok")
    fake = FakeComfy()
    result = make_adapter(services, fake).run(
        workflow_id=registered["workflow_id"],
        parameters={"prompt": "stone floor", "width": 1024},
        task_id="T-UNIT-1",
    )
    assert result["prompt_id"] == "p-1"
    assert len(result["outputs"]) == 1
    output = result["outputs"][0]
    assert output["format"] == "PNG"
    assert output["width"] == 1 and output["height"] == 1
    assert output["sha256"] == (
        "c414cd0e204de974f73753c7e28d7638e7b3691bb8b1a2bab6b25bb7fed7ce77"
    )
    staged = Path(output["stored_path"])
    assert staged.is_file()
    assert staged.read_bytes() == PNG_1X1
    assert str(staged).startswith(str(Path(services.config.data_root) / "assets" / "staging"))


def test_run_rejects_invalid_output(services):
    registered = register_template(services, "run_bad")
    fake = FakeComfy(image=b"not-an-image")
    with pytest.raises(AppError) as exc:
        make_adapter(services, fake).run(
            workflow_id=registered["workflow_id"], parameters={"prompt": "x"}
        )
    assert exc.value.error_code == "OUTPUT_VALIDATION_FAILED"
    staging = Path(services.config.data_root) / "assets" / "staging"
    if staging.exists():
        assert not list(staging.rglob("*.png"))


def test_run_unknown_workflow(services):
    with pytest.raises(AppError) as exc:
        make_adapter(services, FakeComfy()).run(
            workflow_id="missing_flow", parameters={"prompt": "x"}
        )
    assert exc.value.error_code == "WORKFLOW_NOT_FOUND"
    assert exc.value.status_code == 404


def test_run_reports_missing_model_dependency(services):
    registered = register_template(services, "run_dep")
    fake = FakeComfy(
        object_info={
            "UNETLoader": {
                "input": {"required": {"unet_name": [["other_model.safetensors"]]}}
            }
        }
    )
    with pytest.raises(AppError) as exc:
        make_adapter(services, fake).run(
            workflow_id=registered["workflow_id"], parameters={"prompt": "x"}
        )
    assert exc.value.error_code == "DEPENDENCY_UNAVAILABLE"
    assert "z_image_turbo_bf16.safetensors" in exc.value.message


def test_run_accepts_clip_and_vae_dependencies(services, tmp_path):
    """CLIPLoader/VAELoader 清单中的模型不应被误报缺失（Z-Image 类工作流）。"""
    workflow_bytes = (TEMPLATE_DIR / "text2img_zimage.json").read_bytes()
    schema_bytes = (TEMPLATE_DIR / "text2img_zimage.schema.json").read_bytes()
    registered = services.workflows.register(
        workflow_bytes=workflow_bytes,
        schema_bytes=schema_bytes,
        workflow_id="zimage_dep",
        name="Z-Image Dep",
    )
    fake = FakeComfy(
        object_info={
            "UNETLoader": {
                "input": {"required": {"unet_name": [["z_image_turbo_bf16.safetensors"]]}}
            },
            "CLIPLoader": {
                "input": {"required": {"clip_name": [["qwen_3_4b.safetensors"]]}}
            },
            "VAELoader": {"input": {"required": {"vae_name": [["ae.sft"]]}}},
        }
    )
    adapter = make_adapter(services, fake)
    spec = adapter.registry.load(registered["workflow_id"])
    assert adapter._missing_dependencies(spec) == []


# ---------------------------------------------------------------------- PHASE 05 接线
def test_executor_wired_scheduler_invokes_comfyui_adapter(make_config):
    """Scheduler 不再走 NOT_CONFIGURED，而是真实调用 ComfyUIExecutor。

    本机无 ComfyUI，因此 DEPENDENCY_UNAVAILABLE（可重试）。断言 step.error_code
    为 DEPENDENCY_UNAVAILABLE 而非 NOT_CONFIGURED，证明 executor 已接上。
    """
    # 用全新 data_root 隔离，避免污染其他测试
    from fastapi.testclient import TestClient

    from web_app import create_app

    cfg = make_config(scheduler_enabled=True, comfyui_url="http://127.0.0.1:65534")
    with TestClient(create_app(cfg)) as runner:
        svc = runner.app.state.v1
        template_dir = Path(__file__).resolve().parents[1] / "workflows" / "comfyui"
        wf_file = template_dir / "text2img_base.json"
        sch_file = template_dir / "text2img_base.schema.json"
        svc.workflows.register(
            workflow_bytes=wf_file.read_bytes(),
            schema_bytes=sch_file.read_bytes(),
            workflow_id="text2img_base",
            name="Text2Img Base",
        )
        listed = runner.get("/api/v1/workflows").json()
        assert listed["total"] >= 1, "模板应被手动登记"

        # 创建 workflow 任务 + auto_approve + 低重试次数
        created = runner.post(
            "/api/v1/tasks",
            json={
                "request_text": "生成岩石贴图",
                "workflow_id": "text2img_base",
                "parameters": {"prompt": "seamless rock", "width": 512, "height": 512},
                "steps": [
                    {
                        "step_type": "workflow",
                        "max_attempts": 1,
                        "resource_class": "GPU_HEAVY",
                    }
                ],
                "approval": {"auto_approve": True},
            },
        )
        assert created.status_code == 201, created.text
        task_id = created.json()["task_id"]

        # 等待 scheduler 执行 + 适配器连接失败 + 步骤失败
        deadline = time.time() + 15
        final = None
        while time.time() < deadline:
            final = runner.get(f"/api/v1/tasks/{task_id}").json()
            if final["status"] in {"FAILED", "SUCCEEDED", "NEEDS_RECONCILIATION"}:
                break
            time.sleep(0.3)

        steps = final.get("steps") or []
        assert steps, f"任务 {task_id} 无 steps: {final}"
        step = steps[0]
        # 关键断言：executor 被调用了 → error_code 是 DEPENDENCY_UNAVAILABLE
        assert step["error_code"] == "DEPENDENCY_UNAVAILABLE", (
            f"期望 executor 真实调用 DEPENDENCY_UNAVAILABLE，"
            f"实际 status={step['status']} error_code={step['error_code']}"
        )
        assert step["status"] == "FAILED"
        assert final["status"] == "FAILED"
        assert final["error_code"] == "STEP_FAILED" or final["error_code"] == "DEPENDENCY_UNAVAILABLE"

        # 清理：删除测试任务（避免污染后续）
        runner.delete(f"/api/v1/tasks/{task_id}")

