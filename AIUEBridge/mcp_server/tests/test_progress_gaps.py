"""需求差距收口回归：对话任务化、日志上下文、LAN 认证、CORS、资产审核与删除审批。"""

from __future__ import annotations

import logging
import struct
import zlib

from fastapi.testclient import TestClient

from logging_setup import _CONTEXT_FILTER, bind_log_context
from web_app import create_app


def _png() -> bytes:
    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    raw = b"\x00" + bytes((10, 20, 30, 255))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


# ---------------------------------------------------------------- 对话任务化


def test_chat_blueprint_message_creates_task(client, services):
    response = client.post(
        "/api/chat",
        json={"message": "帮我创建一个蓝图 BP_ChatDemo，路径 /Game/Test"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "生产任务" in payload["reply"]
    assert payload["tool_executions"] == []

    tasks = services.tasks.list_tasks()
    assert tasks["total"] == 1
    task = services.tasks.get(tasks["items"][0]["task_id"])
    assert task["session_id"] == payload["session_id"]
    assert task["status"] == "QUEUED"
    assert len(task["plan"]) >= 2
    tools = [step["input"].get("tool") for step in task["plan"]]
    assert "create_blueprint" in tools


def test_chat_missing_blueprint_name_asks_follow_up(client, services):
    response = client.post("/api/chat", json={"message": "帮我创建一个蓝图"})
    assert response.status_code == 200
    payload = response.json()
    assert "名称" in payload["reply"]
    assert services.tasks.list_tasks()["total"] == 0


def test_chat_texture_without_prompt_asks_follow_up(client, services):
    response = client.post("/api/chat", json={"message": "生成一张岩石纹理"})
    assert response.status_code == 200
    assert "提示词" in response.json()["reply"]
    assert services.tasks.list_tasks()["total"] == 0


def test_chat_gameplay_message_creates_task(client, services):
    response = client.post("/api/chat", json={"message": "创建 GameplayTag Character.State.Dead"})
    assert response.status_code == 200
    assert "生产任务" in response.json()["reply"]

    tasks = services.tasks.list_tasks()
    assert tasks["total"] == 1
    task = services.tasks.get(tasks["items"][0]["task_id"])
    tools = [step["input"].get("tool") for step in task["plan"]]
    assert "create_gameplay_tag" in tools


# ---------------------------------------------------------------- 日志上下文


def test_log_context_filter_injects_ids():
    record = logging.LogRecord("aiuebridge.test", logging.INFO, __file__, 1, "hello", None, None)
    with bind_log_context(request_id="R-TEST", task_id="T-TEST", step_id="S-TEST"):
        assert _CONTEXT_FILTER.filter(record) is True
        assert (record.request_id, record.task_id, record.step_id) == ("R-TEST", "T-TEST", "S-TEST")

    after = logging.LogRecord("aiuebridge.test", logging.INFO, __file__, 1, "bye", None, None)
    _CONTEXT_FILTER.filter(after)
    assert after.task_id == "-"


def test_ollama_pull_has_read_timeout(make_config):
    assert make_config().ollama_pull_timeout > 0


# ---------------------------------------------------------------- 安全收口


def test_lan_requires_token_when_configured(make_config):
    cfg = make_config(web_host="0.0.0.0", web_auth_token="secret-token")
    with TestClient(create_app(cfg)) as test_client:
        denied = test_client.get("/api/config")
        assert denied.status_code == 401
        assert denied.json()["error_code"] == "UNAUTHORIZED"

        allowed = test_client.get(
            "/api/config", headers={"Authorization": "Bearer secret-token"}
        )
        assert allowed.status_code == 200


def test_lan_without_token_is_refused(make_config):
    cfg = make_config(web_host="0.0.0.0", web_auth_token="")
    with TestClient(create_app(cfg)) as test_client:
        response = test_client.get("/api/config")
        assert response.status_code == 403
        assert response.json()["error_code"] == "AUTH_NOT_CONFIGURED"


def test_cors_origins_follow_config(make_config):
    cfg = make_config(cors_allow_origins="http://example.com")
    with TestClient(create_app(cfg)) as test_client:
        response = test_client.options(
            "/api/config",
            headers={
                "Origin": "http://example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == "http://example.com"


# ---------------------------------------------------------------- 资产审核


def test_asset_can_be_marked_superseded(client):
    created = client.post(
        "/api/v1/assets/import",
        files={"file": ("rock.png", _png(), "application/octet-stream")},
        data={"asset_type": "TEXTURE", "logical_name": "rock"},
    )
    assert created.status_code == 201, created.text
    asset_id = created.json()["asset_id"]

    reviewed = client.post(
        f"/api/v1/assets/{asset_id}/review", json={"decision": "SUPERSEDED"}
    )
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["review_status"] == "SUPERSEDED"


def test_disk_full_returns_insufficient_storage(client, monkeypatch):
    import errno

    import assets.service as assets_service

    def _boom(path, data):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(assets_service, "write_bytes_atomic", _boom)
    response = client.post(
        "/api/v1/assets/import",
        files={"file": ("rock.png", _png(), "application/octet-stream")},
        data={"asset_type": "TEXTURE", "logical_name": "rock_full"},
    )
    assert response.status_code == 507, response.text
    assert response.json()["error_code"] == "INSUFFICIENT_STORAGE"
