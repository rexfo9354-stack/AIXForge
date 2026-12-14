"""健康检查与迁移。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from storage.db import MIGRATIONS_DIR
from web_app import create_app


def test_health_reports_db_and_storage(client, services):
    response = client.get("/api/v1/health")
    assert response.status_code in {200, 207}
    body = response.json()
    assert body["components"]["db"]["ok"] is True
    assert body["components"]["storage"]["ok"] is True
    assert "status" in body
    assert response.headers.get("X-Request-ID")


def test_comfyui_unreachable_explicit_error(make_config):
    cfg = make_config(comfyui_url="http://127.0.0.1:65534")
    with TestClient(create_app(cfg)) as client:
        response = client.get("/api/v1/health/comfyui")
        assert response.status_code == 503
        body = response.json()
        assert body["success"] is False
        assert body["error_code"] == "COMFYUI_UNREACHABLE"


def test_migrations_are_idempotent(services):
    expected = sorted(int(path.name.split("_", 1)[0]) for path in MIGRATIONS_DIR.glob("*.sql"))
    assert expected, "未找到任何迁移脚本"
    assert services.db.applied_versions() == expected
    assert services.db.migrate() == []
