"""Blender 桥接单元测试：不依赖真实 Blender / GPU / UE。

覆盖三层：
- contract：纯契约逻辑（参数、预算、命名、路径防护、引擎决策）
- client：子进程调用语义（成功/超时/崩溃/无结果/越界产物/串行/清理）
- executor：参数推导与错误到调度器语义的映射
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from adapters.blender import contract  # noqa: E402
from adapters.blender.client import BlenderClient, BlenderError  # noqa: E402
from adapters.blender.executor import BlenderExecutor  # noqa: E402
from tasks.scheduler import StepExecutorError, StepUnknownOutcome  # noqa: E402


# ====================================================================== 替身
class FakeRunner:
    """模拟 blender 子进程：success / crash / timeout / noresult。"""

    def __init__(self, *, mode: str = "success", payload=None, stderr: str = "", sleep: float = 0.0):
        self.mode = mode
        self.payload = payload
        self.stderr = stderr
        self.sleep = sleep
        self.calls: list[dict] = []

    def __call__(self, argv, payload, workdir, timeout):
        self.calls.append({"argv": list(argv), "payload": dict(payload), "timeout": timeout})
        if self.mode == "timeout":
            time.sleep(self.sleep)
            raise TimeoutError("simulated timeout")
        if self.sleep:
            time.sleep(self.sleep)
        if self.mode == "crash":
            return 1, self.stderr, None
        if self.mode == "noresult":
            return 0, "", None
        if self.payload is not None:
            return 0, self.stderr, self.payload

        target = Path(workdir) / "chair_LOD0.fbx"
        target.write_bytes(b"x" * 2048)
        return 0, self.stderr, {
            "op": payload["op"],
            "outputs": [
                {
                    "kind": "MODEL",
                    "filename": target.name,
                    "stored_path": str(target),
                    "format": "FBX",
                    "lod_level": 0,
                    "stats": {"triangles": 7980, "vertices": 4210, "uv_layers": 1,
                              "material_slots": 2, "bbox_m": [0.5, 0.5, 0.9]},
                }
            ],
        }


def make_client(tmp_path: Path, runner: FakeRunner | None = None, **kwargs) -> BlenderClient:
    options = {
        "blender_path": "C:/fake/blender.exe",
        "work_root": tmp_path,
        "runner": runner or FakeRunner(),
        "keep_workdir": True,
    }
    options.update(kwargs)
    return BlenderClient(**options)


# ====================================================================== contract
def test_validate_op_rejects_unknown():
    assert contract.validate_op("LOD") == "lod"
    with pytest.raises(contract.ContractError) as exc:
        contract.validate_op("explode")
    assert exc.value.code == "INVALID_OP"


def test_lod_budget_must_descend():
    assert contract.resolve_tri_budget([8000, 3000, 1200]) == [8000, 3000, 1200]
    assert contract.resolve_tri_budget(None) == [8000, 3000, 1200]
    with pytest.raises(contract.ContractError) as exc:
        contract.resolve_tri_budget([100, 200, 300])
    assert exc.value.code == "VALIDATION_ERROR"


def test_lod_budget_rejects_invalid_items():
    for bad in ([], [True], ["8000"], [10], [300_000]):
        with pytest.raises(contract.ContractError):
            contract.resolve_tri_budget(bad)


def test_ue_fbx_preset_is_fixed():
    kwargs = contract.ue_fbx_kwargs("4.4")
    assert kwargs["axis_forward"] == "-Y"
    assert kwargs["axis_up"] == "Z"
    assert kwargs["apply_scale_options"] == "FBX_SCALE_ALL"
    assert kwargs["global_scale"] == 100.0
    # 未知版本仍返回同一组 UE 预设，由 check_version 负责告警
    assert contract.ue_fbx_kwargs("5.0") == kwargs


def test_parse_and_check_version():
    assert contract.parse_blender_version("Blender 4.4.0\nbuild hash") == (4, 4, 0)
    assert contract.parse_blender_version("garbage") is None
    assert contract.is_supported_version("Blender 4.2.1") is True
    assert contract.is_supported_version("Blender 5.0.0") is False


def test_lod_filename_sanitizes():
    assert contract.lod_filename("chair", 2) == "chair_LOD2.fbx"
    assert contract.lod_filename("a/b c$", 0) == "a_b_c_LOD0.fbx"
    assert contract.lod_filename("chair", 0, "GLB") == "chair_LOD0.glb"
    with pytest.raises(contract.ContractError):
        contract.lod_filename("chair", 0, "exe")


def test_scene_filename_sanitizes():
    assert contract.scene_filename("杯 子") == "杯_子.blend"
    assert contract.scene_filename("a/b c$") == "a_b_c.blend"


def test_ensure_inside_rejects_traversal(tmp_path: Path):
    inner = contract.ensure_inside(tmp_path, tmp_path / "a" / "b.fbx")
    assert inner.is_relative_to(tmp_path.resolve())
    with pytest.raises(contract.ContractError) as exc:
        contract.ensure_inside(tmp_path, tmp_path.parent / "evil.fbx")
    assert exc.value.code == "ASSET_INVALID"


def test_render_engine_degrades_when_vram_low():
    assert contract.pick_render_engine(free_vram_mb=600, enabled=True, min_free_mb=2048) == ("EEVEE_CPU", True)
    assert contract.pick_render_engine(free_vram_mb=8000, enabled=True, min_free_mb=2048) == ("CYCLES_GPU", False)
    assert contract.pick_render_engine(free_vram_mb=None, enabled=True) == ("EEVEE_CPU", True)
    assert contract.pick_render_engine(free_vram_mb=8000, enabled=False) == ("EEVEE_CPU", False)


# ====================================================================== client
def test_client_success_parses_and_keeps_outputs(tmp_path: Path):
    runner = FakeRunner()
    client = make_client(tmp_path, runner)
    result = client.run(op="lod", task_id="T-1", params={"tri_budget": [8000]})

    assert result["outputs"][0]["filename"] == "chair_LOD0.fbx"
    assert Path(result["outputs"][0]["stored_path"]).is_file()
    assert result["task_id"] == "T-1"
    assert runner.calls[0]["payload"]["op"] == "lod"
    assert runner.calls[0]["timeout"] == client.timeout


def test_client_timeout_marks_partial_output_possible(tmp_path: Path):
    client = make_client(tmp_path, FakeRunner(mode="timeout", sleep=0.2))
    with pytest.raises(BlenderError) as exc:
        client.run(op="lod", task_id="T-2", timeout=0.05)
    assert exc.value.code == "BLENDER_TIMEOUT"
    assert exc.value.partial_outputs_possible is True
    assert exc.value.retryable is True


def test_client_crash_truncates_stderr(tmp_path: Path):
    client = make_client(tmp_path, FakeRunner(mode="crash", stderr="E" * 10_000))
    with pytest.raises(BlenderError) as exc:
        client.run(op="lod", task_id="T-3")
    assert exc.value.code == "BLENDER_SCRIPT_ERROR"
    assert len(exc.value.message) <= 4096


def test_client_missing_result_file(tmp_path: Path):
    client = make_client(tmp_path, FakeRunner(mode="noresult"))
    with pytest.raises(BlenderError) as exc:
        client.run(op="lod", task_id="T-4")
    assert exc.value.code == "OUTPUT_VALIDATION_FAILED"


def test_client_rejects_output_outside_work_root(tmp_path: Path):
    evil = tmp_path.parent / "evil.fbx"
    payload = {"outputs": [{"kind": "MODEL", "stored_path": str(evil)}]}
    client = make_client(tmp_path, FakeRunner(payload=payload))
    with pytest.raises(BlenderError) as exc:
        client.run(op="lod", task_id="T-5")
    assert exc.value.code == "OUTPUT_VALIDATION_FAILED"


def test_client_rejects_missing_output_file(tmp_path: Path):
    payload = {"outputs": [{"kind": "MODEL", "stored_path": str(tmp_path / "ghost.fbx")}]}
    client = make_client(tmp_path, FakeRunner(payload=payload))
    with pytest.raises(BlenderError) as exc:
        client.run(op="lod", task_id="T-6")
    assert exc.value.code == "OUTPUT_VALIDATION_FAILED"


def test_client_serializes_concurrent_runs(tmp_path: Path):
    client = make_client(tmp_path, FakeRunner(sleep=0.05))
    started = time.monotonic()
    threads = [
        threading.Thread(
            target=client.run,
            kwargs={"op": "lod", "task_id": f"T-{index}"},
        )
        for index in range(3)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert time.monotonic() - started >= 0.12  # 单槽串行


def test_client_cleans_workdir_on_failure(tmp_path: Path):
    client = make_client(tmp_path, FakeRunner(mode="crash", stderr="boom"), keep_workdir=False)
    with pytest.raises(BlenderError):
        client.run(op="lod", task_id="T-7")
    assert list(tmp_path.glob("T-7/*")) == []


def test_client_reports_missing_binary(tmp_path: Path):
    client = BlenderClient(blender_path="", work_root=tmp_path)
    with pytest.raises(BlenderError) as exc:
        client.run(op="lod", task_id="T-8")
    assert exc.value.code == "BLENDER_NOT_FOUND"
    assert exc.value.retryable is False


def test_client_probe_reports_version(tmp_path: Path):
    client = make_client(tmp_path, FakeRunner(), version_provider=lambda: "Blender 4.4.0\n")
    assert client.probe()["ok"] is True
    assert client.probe()["version"] == "4.4.0"

    broken = make_client(tmp_path, FakeRunner(), version_provider=lambda: "Blender 5.1.0")
    assert broken.probe()["ok"] is False


# ====================================================================== executor
def _step(step_type: str = "blender_lod", **step_input):
    return {
        "step_id": "S1",
        "step_type": step_type,
        "input": step_input,
        "depends_on": [],
    }


def _task(**parameters):
    return {"task_id": "T-9", "workflow_id": "blender_lod", "parameters": parameters, "steps": []}


class StubClient:
    def __init__(self, *, error: BlenderError | None = None, result=None):
        self.error = error
        self.result = result or {"outputs": [{"kind": "MODEL", "stored_path": "/tmp/a.fbx"}]}
        self.kwargs: dict | None = None

    def run(self, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return self.result


def test_executor_step_types_cover_all_ops():
    assert BlenderExecutor.STEP_TYPES == {
        "blender_import",
        "blender_uv",
        "blender_lod",
        "blender_optimize",
        "blender_preview",
        "blender_export",
        "blender_tool",
    }


def test_executor_ignores_foreign_step_type():
    executor = BlenderExecutor(StubClient())
    assert executor.execute(_step(step_type="comfyui"), _task()) is None


def test_executor_maps_busy_to_retryable():
    executor = BlenderExecutor(StubClient(error=BlenderError("BLENDER_BUSY", "slot busy", retryable=True)))
    with pytest.raises(StepExecutorError) as exc:
        executor.execute(_step(), _task())
    assert exc.value.error_code == "BLENDER_BUSY"
    assert exc.value.retryable is True


def test_executor_maps_hard_errors_to_non_retryable():
    for code in ("BLENDER_NOT_FOUND", "BLENDER_SCRIPT_ERROR", "ASSET_INVALID"):
        executor = BlenderExecutor(StubClient(error=BlenderError(code, "boom")))
        with pytest.raises(StepExecutorError) as exc:
            executor.execute(_step(), _task())
        assert exc.value.error_code == code
        assert exc.value.retryable is False


def test_executor_maps_timeout_to_unknown_outcome():
    error = BlenderError("BLENDER_TIMEOUT", "timeout", partial_outputs_possible=True)
    executor = BlenderExecutor(StubClient(error=error))
    with pytest.raises(StepUnknownOutcome):
        executor.execute(_step(), _task())


def test_executor_derives_source_from_dependency():
    client = StubClient()
    executor = BlenderExecutor(client)
    step = _step(step_type="blender_lod")
    step["depends_on"] = ["S0"]
    task = {
        "task_id": "T-10",
        "parameters": {"quality": "high"},
        "steps": [
            {"step_id": "S0", "output": {"outputs": [{"stored_path": "/data/chair.glb"}]}},
        ],
    }
    executor.execute(step, task)
    assert client.kwargs["params"]["source_path"] == "/data/chair.glb"
    assert client.kwargs["params"]["quality"] == "high"


def test_executor_step_input_overrides_timeout_and_params():
    client = StubClient()
    executor = BlenderExecutor(client)
    step = _step(step_type="blender_tool", op="lod", timeout_seconds=30, tri_budget=[8000])
    step["timeout_seconds"] = 900
    executor.execute(step, _task(tri_budget=[100_000]))
    assert client.kwargs["timeout"] == 30.0
    assert client.kwargs["op"] == "lod"
    assert client.kwargs["params"]["tri_budget"] == [8000]


def test_executor_requires_client():
    executor = BlenderExecutor(None)
    with pytest.raises(StepExecutorError) as exc:
        executor.execute(_step(), _task())
    assert exc.value.error_code == "BLENDER_NOT_FOUND"


# ====================================================================== 接入层
def test_blender_resource_class_and_step_types_registered():
    from plans.validator import ALLOWED_STEP_TYPES
    from tasks.models import StepSpec
    from workflows.validator import RESOURCE_CLASSES

    assert "BLENDER" in RESOURCE_CLASSES
    assert {"blender_lod", "blender_tool"} <= ALLOWED_STEP_TYPES
    # Pydantic Literal 校验通过
    StepSpec(step_type="blender_lod", resource_class="BLENDER")


def test_blender_plan_template_builds_valid_plan():
    from plans.builder import build_plan

    plan = build_plan(
        template="blender_optimize_to_ue_v1",
        workflow_id=None,
        parameters={"source_path": "D:/tmp/chair.glb", "tri_budget": [5000, 1500]},
        ue_target={"content_path": "/Game/BlenderTest"},
        approval={},
        task_seed="seed-blender",
    )
    assert [step.step_type for step in plan.steps] == [
        "blender_lod",
        "asset_register",
        "ue_tool",
        "ue_save_asset",
        "ue_capture_screenshot",
    ]
    assert plan.steps[0].resource_class == "BLENDER"
    assert plan.steps[0].input["source_path"] == "D:/tmp/chair.glb"
    assert plan.steps[0].input["tri_budget"] == [5000, 1500]


def test_blender_plan_requires_source_path():
    from observability.errors import AppError
    from plans.builder import build_plan

    with pytest.raises(AppError) as exc:
        build_plan(
            template="blender_optimize_to_ue_v1",
            workflow_id=None,
            parameters={},
            ue_target={},
            approval={},
            task_seed="s",
        )
    assert exc.value.status_code == 400
    assert exc.value.error_code == "VALIDATION_ERROR"


def test_unreal_executor_derives_model_source_path():
    from adapters.unreal.executor import UnrealExecutor

    class StubUE:
        def __init__(self):
            self.calls: list[tuple[str, dict]] = []

        def execute_tool(self, tool, params):
            self.calls.append((tool, params))
            return {"success": True, "asset_path": "/Game/Models/M.M"}

    client = StubUE()
    executor = UnrealExecutor(client)
    task = {
        "task_id": "T-20",
        "ue_target": {},
        "steps": [{"step_id": "S0", "output": {"stored_path": "/data/chair_LOD0.fbx"}}],
    }
    step = {
        "step_id": "S1",
        "step_type": "ue_tool",
        "input": {"tool": "import_model", "params": {}},
        "depends_on": ["S0"],
    }
    executor.execute(step, task)
    tool, params = client.calls[0]
    assert tool == "import_model"
    assert params["source_path"] == "/data/chair_LOD0.fbx"
    assert params["content_path"] == "/Game/Generated/Models"


def test_blender_ops_route(client):
    response = client.get("/api/v1/blender/ops")
    assert response.status_code == 200
    body = response.json()
    assert "lod" in body["ops"]
    assert "blender_lod" in body["step_types"]


def test_health_exposes_blender_component(client):
    response = client.get("/api/v1/health")
    assert response.status_code in {200, 207}
    body = response.json()
    assert "blender" in body["components"]
    assert "configured" in body["components"]["blender"]


# ====================================================================== 资产一键导入
def test_asset_blender_scene_route(client, services, monkeypatch):
    import struct

    from api.v1 import blender_routes

    monkeypatch.setattr(blender_routes, "require_loopback", lambda _: None)
    payload = b"glTF" + struct.pack("<II", 2, 12)
    created = client.post(
        "/api/v1/assets/import",
        files={"file": ("cup.glb", payload, "application/octet-stream")},
        data={"logical_name": "cup", "asset_type": "MODEL"},
    )
    assert created.status_code == 201, created.text
    asset_id = created.json()["asset_id"]

    scene = Path(services.config.data_root) / "blender" / "cup.blend"
    scene.parent.mkdir(parents=True, exist_ok=True)
    scene.write_bytes(b"BLENDER")

    calls: list[dict] = []

    class SceneStub:
        blender_path = "C:/fake/blender.exe"

        def run(self, **kwargs):
            calls.append(kwargs)
            return {
                "outputs": [
                    {
                        "kind": "SCENE",
                        "filename": scene.name,
                        "stored_path": str(scene),
                        "format": "BLEND",
                    }
                ]
            }

    services.blender = SceneStub()
    response = client.post(
        f"/api/v1/blender/assets/{asset_id}/scene",
        json={"open_gui": False, "scene_name": "杯子"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["scene_path"] == str(scene)
    assert body["launched"] is False
    assert calls[0]["op"] == "import"
    assert calls[0]["params"]["save_blend"] is True
    assert calls[0]["params"]["scene_name"] == "杯子"
    assert calls[0]["params"]["source_path"].endswith("cup.glb")


def test_asset_blender_scene_route_rejects_texture(client, monkeypatch):
    import struct

    from api.v1 import blender_routes

    monkeypatch.setattr(blender_routes, "require_loopback", lambda _: None)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
        + struct.pack(">I", 0)
    )
    created = client.post(
        "/api/v1/assets/import",
        files={"file": ("tile.png", png, "application/octet-stream")},
        data={"logical_name": "tile", "asset_type": "TEXTURE"},
    )
    assert created.status_code == 201, created.text
    response = client.post(
        f"/api/v1/blender/assets/{created.json()['asset_id']}/scene", json={}
    )
    assert response.status_code == 415
    assert response.json()["error_code"] == "UNSUPPORTED_ASSET_TYPE"
