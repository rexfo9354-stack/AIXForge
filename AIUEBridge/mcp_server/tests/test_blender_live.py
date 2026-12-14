"""Blender 实时桥测试：不依赖真实 Blender / GPU。

覆盖四层：
- live_contract：参数归一、颜色/向量、输出路径防穿越、exec 闸门
- live_client：TCP 行协议（成功/错误/鉴权/离线/超时/协议坏包）
- live_addon：纯工具函数（bpy 缺失时仍可导入）
- web 层：/api/backend/tool/execute 与实时工具分发
"""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from adapters.blender import live_contract  # noqa: E402
from adapters.blender.live_addon import (  # noqa: E402
    _check_token,
    _is_loopback,
    _jsonable,
    _parse_color,
    _safe_join,
)
from adapters.blender.live_client import LiveBlenderClient, LiveBlenderError  # noqa: E402
from adapters.blender.live_contract import LiveContractError  # noqa: E402


# ====================================================================== 假 TCP 服务
class StubLiveServer:
    """最小行协议服务：记录请求，按工厂函数返回响应。"""

    def __init__(self, factory=None, *, delay: float = 0.0, token: str = "", raw: bytes | None = None):
        self.factory = factory
        self.delay = delay
        self.token = token
        self.raw = raw
        self.received: list[dict] = []
        self._stop = threading.Event()
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._socket.bind(("127.0.0.1", 0))
        self._socket.listen(8)
        self.port = int(self._socket.getsockname()[1])
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._socket.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn) -> None:
        with conn:
            data = b""
            while not data.endswith(b"\n"):
                chunk = conn.recv(65536)
                if not chunk:
                    return
                data += chunk
            request = json.loads(data)
            self.received.append(request)
            if self.delay:
                time.sleep(self.delay)
            if self.raw is not None:
                conn.sendall(self.raw)
                return
            if self.token and request.get("token") != self.token:
                response = {
                    "ok": False,
                    "error": {"code": "LIVE_AUTH_FAILED", "message": "令牌不正确"},
                }
            elif self.factory is not None:
                response = self.factory(request)
            else:
                response = {"ok": True, "result": {"blender": "4.5.0", "file": "/tmp/demo.blend"}}
            conn.sendall(json.dumps(response, ensure_ascii=False).encode("utf-8") + b"\n")

    def close(self) -> None:
        self._stop.set()
        try:
            self._socket.close()
        except OSError:
            pass


@pytest.fixture
def stub_server():
    servers: list[StubLiveServer] = []

    def _make(**kwargs) -> StubLiveServer:
        server = StubLiveServer(**kwargs)
        servers.append(server)
        return server

    yield _make
    for server in servers:
        server.close()


def make_client(port: int, **kwargs) -> LiveBlenderClient:
    options = {"host": "127.0.0.1", "port": port, "timeout": 2.0}
    options.update(kwargs)
    return LiveBlenderClient(**options)


# ====================================================================== contract
def test_normalize_create_object_applies_defaults_and_color():
    result = live_contract.normalize_apply(
        "create_object", {"primitive": "Cube", "base_color": "#FF8800", "rotation": [0, 0, 45]}
    )
    assert result["primitive"] == "cube"
    assert result["base_color"] == pytest.approx([1.0, 0.5333333, 0.0])
    assert result["location"] == [0.0, 0.0, 0.0]
    assert result["scale"] == [1.0, 1.0, 1.0]
    assert result["rotation"] == [0.0, 0.0, 45.0]


def test_normalize_rejects_unknown_param_and_op():
    with pytest.raises(LiveContractError) as unknown:
        live_contract.normalize_apply("create_object", {"primitive": "cube", "locaton": [0, 0, 0]})
    assert unknown.value.code == "LIVE_PARAM_UNKNOWN"
    with pytest.raises(LiveContractError) as bad_op:
        live_contract.normalize_apply("bpy_ops_magic", {})
    assert bad_op.value.code == "LIVE_INVALID_OP"


def test_normalize_requires_vectors_for_transform():
    with pytest.raises(LiveContractError) as exc:
        live_contract.normalize_apply("transform_object", {"name": "Cube"})
    assert exc.value.code == "LIVE_PARAM_MISSING"
    assert live_contract.normalize_apply("transform_object", {"name": "Cube", "location": [1, 2, 3]})[
        "location"
    ] == [1.0, 2.0, 3.0]


def test_normalize_rejects_bad_enum_and_range():
    with pytest.raises(LiveContractError):
        live_contract.normalize_apply("add_light", {"type": "laser"})
    with pytest.raises(LiveContractError):
        live_contract.normalize_apply("add_light", {"type": "area", "energy": -1})
    with pytest.raises(LiveContractError):
        live_contract.normalize_apply("render_preview", {"resolution_x": 4})


def test_output_name_blocks_traversal_and_absolute_paths():
    assert live_contract.safe_relative_name("renders/a.png") == "renders/a.png"
    for bad in ("../evil.png", "C:/Windows/x.png", "/etc/passwd", "a/../../b.png"):
        with pytest.raises(LiveContractError):
            live_contract.safe_relative_name(bad)


def test_parse_color_variants():
    assert live_contract.parse_color("#000000") == [0.0, 0.0, 0.0]
    assert live_contract.parse_color([0.5, 0.25, 1.0]) == [0.5, 0.25, 1.0]
    with pytest.raises(LiveContractError):
        live_contract.parse_color("red")
    with pytest.raises(LiveContractError):
        live_contract.parse_color([2, 0, 0])


def test_query_normalization():
    assert live_contract.normalize_query("scene_info", {}) == {
        "name_filter": "",
        "limit": 200,
        "include_materials": True,
    }
    with pytest.raises(LiveContractError):
        live_contract.normalize_query("ping", {"x": 1})
    with pytest.raises(LiveContractError):
        live_contract.normalize_query("object_info", {})


def test_guard_python_gates():
    with pytest.raises(LiveContractError) as disabled:
        live_contract.guard_python("print(1)", allowed=False, confirmed=True)
    assert disabled.value.code == "LIVE_EXEC_DISABLED"

    with pytest.raises(LiveContractError) as unconfirmed:
        live_contract.guard_python("print(1)", allowed=True, confirmed=False)
    assert unconfirmed.value.code == "LIVE_EXEC_NOT_CONFIRMED"

    for code in (
        "import bpy\nbpy.ops.wm.quit_blender()",
        "import subprocess\nsubprocess.run(['calc'])",
        "import shutil\nshutil.rmtree('C:/')",
    ):
        with pytest.raises(LiveContractError) as blocked:
            live_contract.guard_python(code, allowed=True, confirmed=True)
        assert blocked.value.code == "LIVE_EXEC_BLOCKED"

    assert live_contract.guard_python("print(bpy.app.version)", allowed=True, confirmed=True).startswith(
        "print"
    )


# ====================================================================== addon 纯函数
def test_addon_safe_join_stays_inside(tmp_path: Path):
    target = _safe_join(tmp_path, "sub/preview.png")
    assert target == (tmp_path / "sub" / "preview.png").resolve()
    for bad in ("../x.png", "C:/x.png", "/abs.png", "a/../../b.png"):
        with pytest.raises(Exception):
            _safe_join(tmp_path, bad)


def test_addon_helpers():
    assert _parse_color("#00FF00") == (0.0, 1.0, 0.0)
    assert _check_token("", "anything") is True
    assert _check_token("abc", "abc") is True
    assert _check_token("abc", "abd") is False
    assert _is_loopback("127.0.0.1") is True
    assert _is_loopback("::1") is True
    assert _is_loopback("192.168.1.10") is False
    payload = _jsonable({"v": (1.0, 2.0), "x": float("inf")})
    assert payload["v"] == [1.0, 2.0]
    assert payload["x"] == "inf"


# ====================================================================== client
def test_client_ping_roundtrip(stub_server):
    server = stub_server()
    client = make_client(server.port)
    data = client.ping()
    assert data["blender"] == "4.5.0"
    assert server.received[0]["op"] == "ping"
    assert server.received[0]["protocol"] == live_contract.PROTOCOL_VERSION


def test_client_apply_sends_normalized_params(stub_server):
    server = stub_server(factory=lambda req: {"ok": True, "result": {"name": "Cube_01"}})
    client = make_client(server.port)
    result = client.apply(
        "create_object",
        {"primitive": "cube", "name": "Cube_01", "base_color": "#ff0000"},
    )
    assert result["name"] == "Cube_01"
    request = server.received[0]
    assert request["op"] == "apply"
    assert request["params"]["op"] == "create_object"
    sent = request["params"]["params"]
    assert sent["primitive"] == "cube"
    assert sent["base_color"] == [1.0, 0.0, 0.0]
    assert sent["location"] == [0.0, 0.0, 0.0]


def test_client_maps_error_response(stub_server):
    server = stub_server(
        factory=lambda req: {
            "ok": False,
            "error": {"code": "LIVE_OBJECT_NOT_FOUND", "message": "找不到对象 Cube"},
        }
    )
    client = make_client(server.port)
    with pytest.raises(LiveBlenderError) as exc:
        client.apply("delete_object", {"names": ["Cube"]})
    assert exc.value.code == "LIVE_OBJECT_NOT_FOUND"
    assert exc.value.retryable is False


def test_client_auth_failure(stub_server):
    server = stub_server(token="secret")
    client = make_client(server.port, token="wrong")
    with pytest.raises(LiveBlenderError) as exc:
        client.ping()
    assert exc.value.code == "LIVE_AUTH_FAILED"


def test_client_offline_and_probe():
    client = make_client(1)  # 1 号端口不会有人监听
    with pytest.raises(LiveBlenderError) as exc:
        client.ping()
    assert exc.value.code == "BLENDER_LIVE_OFFLINE"
    probe = client.probe()
    assert probe["ok"] is False
    assert probe["error_code"] == "BLENDER_LIVE_OFFLINE"


def test_client_timeout(stub_server):
    server = stub_server(delay=0.6)
    client = make_client(server.port, timeout=0.1)
    with pytest.raises(LiveBlenderError) as exc:
        client.ping()
    assert exc.value.code == "BLENDER_LIVE_TIMEOUT"
    assert exc.value.retryable is True


def test_client_protocol_error(stub_server):
    server = stub_server(raw=b"not-json\n")
    client = make_client(server.port)
    with pytest.raises(LiveBlenderError) as exc:
        client.ping()
    assert exc.value.code == "BLENDER_LIVE_PROTOCOL"


def test_client_exec_guard_without_transport():
    calls: list[tuple] = []
    client = LiveBlenderClient(transport=lambda op, params, timeout: calls.append(op) or {})
    with pytest.raises(LiveContractError) as disabled:
        client.exec_python("print(1)", confirm=True)
    assert disabled.value.code == "LIVE_EXEC_DISABLED"
    assert calls == []

    allowed = LiveBlenderClient(
        allow_exec=True, transport=lambda op, params, timeout: calls.append(op) or {}
    )
    with pytest.raises(LiveContractError) as unconfirmed:
        allowed.exec_python("print(1)", confirm=False)
    assert unconfirmed.value.code == "LIVE_EXEC_NOT_CONFIRMED"
    assert calls == []


# ====================================================================== web 分发
class _LiveStub:
    allow_exec = False

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def probe(self) -> dict:
        return {"ok": True, "blender": "4.5.0", "file": "/tmp/demo.blend"}

    def scene_info(self, **kwargs) -> dict:
        self.calls.append(("scene_info", kwargs))
        return {"counts": {"objects": 2, "meshes": 1, "materials": 1}, "objects": []}

    def object_info(self, name: str) -> dict:
        self.calls.append(("object_info", name))
        return {"name": name, "type": "MESH"}

    def apply(self, op: str, params: dict, **kwargs) -> dict:
        self.calls.append((op, params))
        return {"op": op, "name": params.get("name") or "Cube"}

    def exec_python(self, code: str, *, confirm: bool = False, **kwargs) -> dict:
        return {"stdout": "ok"}


def _allow_loopback(monkeypatch) -> None:
    import api.v1.http_utils as http_utils

    monkeypatch.setattr(http_utils, "require_loopback", lambda request: None)


def test_backend_route_live_status(client, services, monkeypatch):
    _allow_loopback(monkeypatch)
    services.blender_live = _LiveStub()
    response = client.post(
        "/api/backend/tool/execute",
        json={"tool": "blender_live_status", "params": {}},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["success"] is True
    assert body["data"]["ok"] is True


def test_backend_route_live_apply_and_scene(client, services, monkeypatch):
    _allow_loopback(monkeypatch)
    stub = _LiveStub()
    services.blender_live = stub

    applied = client.post(
        "/api/backend/tool/execute",
        json={
            "tool": "blender_live_apply",
            "params": {"op": "create_object", "params": {"primitive": "cube", "name": "Cube_01"}},
        },
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["message"].startswith("已在 Blender 中创建")
    assert stub.calls[-1][0] == "create_object"

    scene = client.post(
        "/api/backend/tool/execute",
        json={"tool": "blender_live_scene", "params": {"object_name": "Cube_01"}},
    )
    assert scene.status_code == 200, scene.text
    assert stub.calls[-1] == ("object_info", "Cube_01")


def test_backend_route_rejects_unknown_tool(client, services, monkeypatch):
    _allow_loopback(monkeypatch)
    response = client.post(
        "/api/backend/tool/execute",
        json={"tool": "not_a_real_tool", "params": {}},
    )
    assert response.status_code == 404


def test_backend_route_exec_disabled(client, services, monkeypatch):
    _allow_loopback(monkeypatch)
    from adapters.blender.live_client import LiveBlenderClient

    services.blender_live = LiveBlenderClient(allow_exec=False)
    response = client.post(
        "/api/backend/tool/execute",
        json={"tool": "blender_live_exec", "params": {"code": "print(1)", "confirm": True}},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is False
    assert body["error_code"] == "LIVE_EXEC_DISABLED"
