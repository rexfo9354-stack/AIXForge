"""Unreal 适配器客户端测试（httpx.MockTransport，不依赖真实 UE）。

覆盖：probe 正常/不可达、execute 同步成功、错误码映射
（UE_TOOL_FAILED/RESOURCE_BUSY/UNKNOWN_EXECUTION_OUTCOME/EDITOR_SHUTTING_DOWN）、
HTTP 200 但 success=false 按失败处理、wait_operation 轮询至 SUCCEEDED/FAILED、
轮询超时、get_operation 404。
"""

from __future__ import annotations

import sys
import json
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from adapters.unreal.client import (  # noqa: E402
    UnrealBridgeClient,
    UnrealBusy,
    UnrealToolFailed,
    UnrealUnavailable,
    UnrealUnknownOutcome,
)

BASE_URL = "http://127.0.0.1:8765"


def make_client(handler, **kwargs) -> UnrealBridgeClient:
    return UnrealBridgeClient(BASE_URL, transport=httpx.MockTransport(handler), **kwargs)


# ---------------------------------------------------------------------- 参数翻译


def test_execute_tool_translates_v1_param_names_to_ue_contract():
    """v1 编排器内部参数名必须在 HTTP 边界翻译为 UE 插件契约名。"""
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(200, json={"success": True, "message": "ok", "data": {}})

    client = make_client(handler)
    client.execute_tool(
        "import_texture",
        {"source_path": "D:/x/tex.png", "content_path": "/Game/A/Textures", "asset_name": "T_A"},
    )
    assert captured["params"] == {
        "file_path": "D:/x/tex.png",
        "package_path": "/Game/A/Textures",
        "asset_name": "T_A",
    }

    client.execute_tool(
        "create_material_from_texture",
        {"texture_path": "/Game/A/Textures/T_A", "content_path": "/Game/A/Materials"},
    )
    assert captured["params"] == {
        "texture_path": "/Game/A/Textures/T_A",
        "package_path": "/Game/A/Materials",
    }

    client.execute_tool("capture_editor_screenshot", {"name": "T-ABC"})
    assert captured["params"] == {"filename": "T-ABC"}

    # 原生键不被覆盖；未映射工具原样透传
    client.execute_tool(
        "import_texture",
        {"source_path": "D:/x/tex.png", "file_path": "D:/y/native.png"},
    )
    assert captured["params"] == {"file_path": "D:/y/native.png"}
    client.execute_tool("save_asset", {"asset_path": "/Game/A/Materials/M_A"})
    assert captured["params"] == {"asset_path": "/Game/A/Materials/M_A"}


# ---------------------------------------------------------------------- probe


def test_probe_ok():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/health"
        return httpx.Response(
            200,
            json={
                "status": "ok",
                "service": "AIUEBridge",
                "port": 8765,
                "engine_version": "5.3.2",
                "project_name": "AIUEBridgeTest",
                "queue_accepting": True,
            },
        )

    client = make_client(handler)
    result = client.probe()
    assert result["ok"] is True
    assert result["engine_version"] == "5.3.2"
    assert result["project_name"] == "AIUEBridgeTest"
    assert result["queue_accepting"] is True
    assert client.is_available() is True


def test_probe_unreachable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    client = make_client(handler)
    with pytest.raises(UnrealUnavailable) as exc_info:
        client.probe()
    assert exc_info.value.status_code == 503
    assert exc_info.value.error_code == "DEPENDENCY_UNAVAILABLE"
    assert client.is_available() is False


def test_list_tools_with_metadata():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tools"
        return httpx.Response(
            200,
            json={
                "tools": [
                    {
                        "name": "import_texture",
                        "description": "[Safe] Import a texture",
                        "risk_level": "write",
                        "requires_editor": True,
                        "approval": True,
                        "timeout_seconds": 120,
                    }
                ],
                "count": 1,
            },
        )

    client = make_client(handler)
    data = client.list_tools()
    assert data["count"] == 1
    assert data["tools"][0]["risk_level"] == "write"


# ---------------------------------------------------------------------- execute


def test_execute_tool_sync_success():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tool/execute"
        assert request.method == "POST"
        return httpx.Response(
            200,
            json={
                "success": True,
                "message": "Texture imported",
                "data": {"asset_path": "/Game/Textures/T_Test.T_Tex"},
                "operation_id": "op-1",
                "duration_ms": 12.5,
            },
        )

    client = make_client(handler)
    body = client.execute_tool("import_texture", {"file_path": "D:/tmp/t.png"})
    assert body["success"] is True
    assert body["operation_id"] == "op-1"
    assert body["data"]["asset_path"] == "/Game/Textures/T_Test.T_Tex"


def test_execute_tool_failed_maps_error_code():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "success": False,
                "message": "Asset already exists",
                "error_code": "ASSET_EXISTS",
                "operation_id": "op-2",
                "duration_ms": 1.0,
            },
        )

    client = make_client(handler)
    with pytest.raises(UnrealToolFailed) as exc_info:
        client.execute_tool("import_texture", {"file_path": "D:/tmp/t.png"})
    assert exc_info.value.status_code == 409
    assert exc_info.value.error_code == "ASSET_EXISTS"
    assert exc_info.value.details["operation_id"] == "op-2"


def test_execute_tool_http200_success_false_is_failure():
    """HTTP 200 不代表成功：success=false 必须按失败处理。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"success": False, "message": "boom"})

    client = make_client(handler)
    with pytest.raises(UnrealToolFailed) as exc_info:
        client.execute_tool("save_asset", {})
    assert exc_info.value.error_code == "UE_TOOL_FAILED"


def test_execute_tool_resource_busy():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            json={"success": False, "message": "queue full", "error_code": "RESOURCE_BUSY"},
        )

    client = make_client(handler)
    with pytest.raises(UnrealBusy) as exc_info:
        client.execute_tool("import_texture", {})
    assert exc_info.value.status_code == 429
    assert exc_info.value.error_code == "RESOURCE_BUSY"


def test_execute_tool_editor_shutting_down():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            json={"success": False, "message": "shutting down", "error_code": "EDITOR_SHUTTING_DOWN"},
        )

    client = make_client(handler)
    with pytest.raises(UnrealUnavailable) as exc_info:
        client.execute_tool("save_asset", {})
    assert exc_info.value.error_code == "DEPENDENCY_UNAVAILABLE"
    assert exc_info.value.details["ue_error_code"] == "EDITOR_SHUTTING_DOWN"


def test_execute_tool_unknown_outcome_carries_operation_id():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "success": False,
                "message": "timed out waiting for completion",
                "error_code": "UNKNOWN_EXECUTION_OUTCOME",
                "operation_id": "op-slow",
            },
        )

    client = make_client(handler)
    with pytest.raises(UnrealUnknownOutcome) as exc_info:
        client.execute_tool("import_texture", {})
    assert exc_info.value.error_code == "UNKNOWN_EXECUTION_OUTCOME"
    assert exc_info.value.details["operation_id"] == "op-slow"


def test_execute_tool_request_timeout_is_unknown_outcome():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=request)

    client = make_client(handler)
    with pytest.raises(UnrealUnknownOutcome):
        client.execute_tool("import_texture", {})


# ---------------------------------------------------------------------- wait


def test_wait_operation_polls_until_succeeded():
    """关键路径：execute 超时拿到 operation_id 后，轮询至 SUCCEEDED。"""
    state = {"calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tool/execute":
            return httpx.Response(
                200,
                json={
                    "success": False,
                    "message": "timed out waiting for completion",
                    "error_code": "UNKNOWN_EXECUTION_OUTCOME",
                    "operation_id": "op-9",
                },
            )
        if request.url.path == "/api/operation/op-9":
            state["calls"] += 1
            if state["calls"] < 3:
                return httpx.Response(
                    200,
                    json={
                        "operation_id": "op-9",
                        "tool": "import_texture",
                        "status": "RUNNING" if state["calls"] == 2 else "QUEUED",
                        "created_at": 1.0,
                        "started_at": 1.1,
                    },
                )
            return httpx.Response(
                200,
                json={
                    "operation_id": "op-9",
                    "tool": "import_texture",
                    "status": "SUCCEEDED",
                    "created_at": 1.0,
                    "started_at": 1.1,
                    "finished_at": 2.0,
                    "duration_ms": 900.0,
                    "success": True,
                    "message": "ok",
                    "data": {"asset_path": "/Game/Textures/T_Test.T_Test"},
                },
            )
        return httpx.Response(404, json={"success": False})

    client = make_client(handler)
    with pytest.raises(UnrealUnknownOutcome) as exc_info:
        client.execute_tool("import_texture", {})
    operation_id = exc_info.value.details["operation_id"]

    operation = client.wait_operation(operation_id, timeout=5.0, poll_interval=0.01)
    assert operation["status"] == "SUCCEEDED"
    assert operation["success"] is True
    assert operation["data"]["asset_path"] == "/Game/Textures/T_Test.T_Test"


def test_wait_operation_failed_raises_tool_failed():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "operation_id": "op-bad",
                "tool": "import_texture",
                "status": "FAILED",
                "success": False,
                "message": "source file not found",
                "error_code": "SOURCE_NOT_FOUND",
            },
        )

    client = make_client(handler)
    with pytest.raises(UnrealToolFailed) as exc_info:
        client.wait_operation("op-bad", timeout=1.0, poll_interval=0.01)
    assert exc_info.value.error_code == "SOURCE_NOT_FOUND"
    assert exc_info.value.details["operation_id"] == "op-bad"


def test_wait_operation_timeout_is_unknown_outcome():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"operation_id": "op-stuck", "tool": "import_texture", "status": "QUEUED"},
        )

    client = make_client(handler)
    with pytest.raises(UnrealUnknownOutcome) as exc_info:
        client.wait_operation("op-stuck", timeout=0.2, poll_interval=0.05)
    assert exc_info.value.details["last_status"] == "QUEUED"


def test_get_operation_not_found():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404,
            json={"success": False, "message": "not found", "error_code": "OPERATION_NOT_FOUND"},
        )

    client = make_client(handler)
    with pytest.raises(UnrealToolFailed) as exc_info:
        client.get_operation("op-missing")
    assert exc_info.value.error_code == "OPERATION_NOT_FOUND"

    with pytest.raises(UnrealUnknownOutcome):
        client.wait_operation("op-missing", timeout=1.0, poll_interval=0.01)
