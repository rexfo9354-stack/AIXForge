"""对话 Agent 的 ComfyUI / Blender 工具接入测试。"""

from __future__ import annotations

from agent import ChatSession
from tools_schema import AGENT_TOOL_DEFINITIONS, BACKEND_TOOL_NAMES


def test_backend_tools_registered():
    names = {item["function"]["name"] for item in AGENT_TOOL_DEFINITIONS}
    assert BACKEND_TOOL_NAMES <= names
    for name in (
        "list_comfyui_workflows",
        "run_comfyui_workflow",
        "get_comfyui_progress",
        "get_blender_status",
        "run_blender_job",
        "get_blender_progress",
        "get_task_progress",
    ):
        assert name in names


class _DummyUE:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def execute(self, name: str, params: dict) -> dict:
        self.calls.append((name, params))
        return {"success": True, "backend": "ue"}


def _session() -> ChatSession:
    session = ChatSession.__new__(ChatSession)
    session.ue_client = _DummyUE()
    session.production_hook = None
    session.backend_hook = None
    return session


def test_backend_tool_is_routed_to_backend_hook():
    session = _session()
    calls: list[tuple[str, dict]] = []

    def hook(name: str, params: dict) -> dict:
        calls.append((name, params))
        return {"success": True, "task_id": "T-TEST0001"}

    session.backend_hook = hook
    executions: list = []
    result = session._run_tool("run_blender_job", {"op": "lod"}, executions)

    assert result["task_id"] == "T-TEST0001"
    assert calls == [("run_blender_job", {"op": "lod"})]
    assert session.ue_client.calls == []
    assert executions[0].success is True
    assert executions[0].tool == "run_blender_job"


def test_ue_tool_still_routed_to_ue_bridge():
    session = _session()
    session._run_tool("get_project_info", {}, [])
    assert session.ue_client.calls == [("get_project_info", {})]


def test_backend_hook_missing_returns_error():
    session = _session()
    executions: list = []
    result = session._run_tool("run_comfyui_workflow", {"workflow_id": "text2img_zimage"}, executions)
    assert result["success"] is False
    assert "未启用" in result["error"]
    assert executions[0].success is False


def test_extract_json_tool_call_with_nested_arguments():
    text = (
        "brtc\n"
        '{"name": "run_comfyui_workflow", "arguments": {"workflow_id": "text2img_zimage", '
        '"parameters": {"prompt": "blue sphere", "width": 512, "steps": 4}}}\n'
        "</tool_call>"
    )
    parsed = ChatSession._extract_json_tool_call(text)
    assert parsed is not None
    name, params = parsed
    assert name == "run_comfyui_workflow"
    assert params["workflow_id"] == "text2img_zimage"
    assert params["parameters"]["prompt"] == "blue sphere"
