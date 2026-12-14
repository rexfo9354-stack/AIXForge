"""收口项：配置 schema、恢复确认、账号角色、工具清单、健康探测与模板幂等。"""

from __future__ import annotations

import time

import httpx
import pytest
from fastapi.testclient import TestClient

from config import AppConfig, ConfigError, validate_config
from plans.builder import build_plan
from security.access import role_allows
from tools_schema import TOOL_DEFINITIONS, to_mcp_tools
from ue_bridge_client import UEBridgeClient
from web_app import create_app

_PRODUCTION_TOOLS = {
    "get_project_info",
    "import_texture",
    "create_material_from_texture",
    "set_material_texture_parameter",
    "set_actor_material",
    "save_asset",
    "capture_editor_screenshot",
}


def test_current_config_passes_schema():
    assert validate_config(AppConfig.load()) == []


def test_invalid_port_is_rejected(monkeypatch):
    monkeypatch.setenv("WEB_PORT", "70000")
    with pytest.raises(ConfigError) as exc:
        AppConfig.load()
    assert "WEB_PORT" in str(exc.value)
    assert "70000" not in str(exc.value)


def test_non_numeric_port_is_rejected(monkeypatch):
    monkeypatch.setenv("WEB_PORT", "abc")
    with pytest.raises(ConfigError) as exc:
        AppConfig.load()
    assert "类型无法解析" in str(exc.value)


def test_production_tools_are_in_mcp_schema():
    names = [item["function"]["name"] for item in TOOL_DEFINITIONS]
    assert len(names) == 46
    assert _PRODUCTION_TOOLS <= set(names)
    assert _PRODUCTION_TOOLS <= {item["name"] for item in to_mcp_tools()}
    level_mode = next(item for item in TOOL_DEFINITIONS if item["function"]["name"] == "set_level_game_mode")
    level_params = level_mode["function"]["parameters"]
    assert level_params["required"] == ["game_mode_path"]
    assert {"game_mode_path", "overwrite", "save"} <= set(level_params["properties"])
    actor_material = next(item for item in TOOL_DEFINITIONS if item["function"]["name"] == "set_actor_material")
    actor_params = actor_material["function"]["parameters"]
    assert actor_params["required"] == ["actor_label", "material_path"]
    assert {"actor_label", "material_path", "slot_index", "save_level"} <= set(actor_params["properties"])
    assert "add_material_texture_sample" in names
    assert "spawn_level_actor" in names
    restore = next(item for item in TOOL_DEFINITIONS if item["function"]["name"] == "restore_blueprint_graph")
    assert "confirm" in restore["function"]["parameters"]["required"]


def test_restore_without_confirm_does_not_call_ue(monkeypatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("不应访问 UE")

    monkeypatch.setattr(httpx, "Client", boom)
    body = UEBridgeClient("http://127.0.0.1:9", timeout=0.2).execute(
        "restore_blueprint_graph", {"backup_dir": "D:/backup"}
    )
    assert body["success"] is False
    assert body["error_code"] == "OVERWRITE_NOT_CONFIRMED"


def test_role_matrix():
    assert role_allows("viewer", "GET", "/api/v1/tasks") is True
    assert role_allows("viewer", "POST", "/api/v1/tasks") is False
    assert role_allows("viewer", "DELETE", "/api/v1/assets/a") is False
    assert role_allows("operator", "POST", "/api/v1/tasks") is True
    assert role_allows("operator", "DELETE", "/api/v1/assets/a") is False
    assert role_allows("operator", "POST", "/api/shell/run") is False
    assert role_allows("operator", "POST", "/api/v1/cpp/classes") is False
    assert role_allows("admin", "POST", "/api/v1/cpp/build") is True
    assert role_allows("operator", "POST", "/api/v1/backups") is False
    assert role_allows("operator", "GET", "/api/v1/auth/users") is False
    assert role_allows("admin", "DELETE", "/api/v1/assets/a") is True
    assert role_allows("admin", "POST", "/api/shell/run") is True


def _login(client: TestClient, username: str, password: str) -> str:
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "password" not in body
    assert body["role"]
    return body["token"]


def test_accounts_enforce_roles_on_lan(make_config):
    cfg = make_config(
        web_host="0.0.0.0",
        web_auth_token="",
        auth_bootstrap_user="admin",
        auth_bootstrap_password="admin-pass-1",
    )
    with TestClient(create_app(cfg)) as client:
        denied = client.get("/api/config")
        assert denied.status_code == 401

        admin = _login(client, "admin", "admin-pass-1")
        created = client.post(
            "/api/v1/auth/users",
            headers={"Authorization": f"Bearer {admin}"},
            json={"username": "viewer1", "password": "viewer-pass-1", "role": "viewer"},
        )
        assert created.status_code == 201, created.text

        viewer = _login(client, "viewer1", "viewer-pass-1")
        allowed = client.get("/api/config", headers={"Authorization": f"Bearer {viewer}"})
        assert allowed.status_code == 200
        forbidden = client.post(
            "/api/v1/tasks",
            headers={"Authorization": f"Bearer {viewer}"},
            json={"request_text": "不应创建"},
        )
        assert forbidden.status_code == 403
        assert forbidden.json()["error_code"] == "FORBIDDEN"

        bad = client.post("/api/v1/auth/login", json={"username": "admin", "password": "wrong-pass"})
        assert bad.status_code == 401


def test_shared_token_remains_admin(make_config):
    cfg = make_config(web_host="0.0.0.0", web_auth_token="secret-token")
    with TestClient(create_app(cfg)) as client:
        response = client.get("/api/config", headers={"Authorization": "Bearer secret-token"})
        assert response.status_code == 200
        me = client.get("/api/v1/auth/me", headers={"X-Auth-Token": "secret-token"})
        assert me.status_code == 200
        assert me.json()["role"] == "admin"


def test_offline_health_returns_within_probe_budget(make_config):
    cfg = make_config(
        ue_bridge_url="http://127.0.0.1:9",
        ollama_url="http://127.0.0.1:9",
        comfyui_url="http://127.0.0.1:9",
    )
    with TestClient(create_app(cfg)) as client:
        started = time.perf_counter()
        response = client.get("/api/v1/health")
        elapsed = time.perf_counter() - started
    assert response.status_code == 207
    assert elapsed < 1.5
    assert response.json()["components"]["ue"]["ok"] is False


def test_setup_template_idempotency_keys_are_stable():
    specs = [
        ("blueprint_setup_v1", {"name": "BP_A", "components": [{"name": "Mesh", "class": "StaticMeshComponent"}]}),
        ("widget_setup_v1", {"name": "WBP_A", "nodes": [{"name": "Title"}, {"name": "Body"}]}),
        ("gameplay_setup_v1", {"tags": [{"name": "Character.Idle"}]}),
    ]
    for template, parameters in specs:
        kwargs = dict(
            template=template,
            workflow_id=None,
            parameters=parameters,
            ue_target={},
            approval={},
            task_seed="same-seed",
        )
        first = build_plan(**kwargs)
        second = build_plan(**kwargs)
        keys = [step.idempotency_key for step in first.steps]
        assert keys == [step.idempotency_key for step in second.steps]
        assert len(keys) == len(set(keys))
