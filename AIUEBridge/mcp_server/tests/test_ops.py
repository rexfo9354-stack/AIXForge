"""运维端点：备份创建/列表/恢复 + 日志 tail（含路径越权防护）。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.v1 import ops_routes
from web_app import create_app


@pytest.fixture
def loopback_ok(monkeypatch):
    """TestClient 的对端地址是 testclient，绕过 loopback 限制（守卫有单独用例覆盖）。"""
    monkeypatch.setattr(ops_routes, "require_loopback", lambda request: None)


def test_backup_create_requires_loopback(client):
    # TestClient 对端为 "testclient"，非 loopback，应被拒绝
    response = client.post("/api/v1/backups")
    assert response.status_code == 403
    assert response.json()["error_code"] == "ADMIN_REQUIRED"


def test_backup_create_and_list(client, loopback_ok):
    response = client.post("/api/v1/backups")
    assert response.status_code == 201
    info = response.json()
    assert info["success"] is True
    assert Path(info["backup_path"]).is_file()
    assert info["size_bytes"] > 0
    assert info["files"]["database"] == 1

    listing = client.get("/api/v1/backups").json()
    names = [item["name"] for item in listing["items"]]
    assert Path(info["backup_path"]).name in names


def test_backup_restore_replaces_data(client, services, loopback_ok):
    created = client.post("/api/v1/backups").json()
    backup_name = Path(created["backup_path"]).name

    data_root = Path(services.config.data_root)
    marker = data_root / "assets" / "marker_should_disappear.txt"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("dirty", encoding="utf-8")

    response = client.post(f"/api/v1/backups/{backup_name}/restore")
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["restart_required"] is True
    assert body["safety_backup"]  # 恢复前自动安全备份
    assert Path(body["safety_backup"]).is_file()
    assert not marker.exists()  # assets 目录已被备份内容整体替换
    assert Path(services.config.db_path).is_file()  # 数据库已恢复


def test_backup_restore_rejects_invalid_name(client, loopback_ok):
    for bad in ("evil.zip", "..\\evil.zip", "aiuebridge_backup_20260101.zip"):
        response = client.post(f"/api/v1/backups/{bad}/restore")
        assert response.status_code == 400, bad
        assert response.json()["error_code"] == "INVALID_BACKUP_NAME"

    # "../evil.zip" 会被 URL 规范化吞掉路径段，路由直接 404 —— 同样无法触达恢复逻辑
    assert client.post("/api/v1/backups/../evil.zip/restore").status_code in {400, 404}


def test_backup_restore_missing_returns_404(client, loopback_ok):
    response = client.post("/api/v1/backups/aiuebridge_backup_20990101_000000.zip/restore")
    assert response.status_code == 404
    assert response.json()["error_code"] == "BACKUP_NOT_FOUND"


def test_backup_delete_requires_loopback(client):
    response = client.delete("/api/v1/backups/aiuebridge_backup_20260101_000000.zip")
    assert response.status_code == 403
    assert response.json()["error_code"] == "ADMIN_REQUIRED"


def test_backup_delete_removes_file(client, loopback_ok):
    created = client.post("/api/v1/backups")
    assert created.status_code == 201
    name = Path(created.json()["backup_path"]).name

    response = client.delete(f"/api/v1/backups/{name}")
    assert response.status_code == 200
    assert response.json()["deleted"] == name

    names = [item["name"] for item in client.get("/api/v1/backups").json()["items"]]
    assert name not in names

    again = client.delete(f"/api/v1/backups/{name}")
    assert again.status_code == 404
    assert again.json()["error_code"] == "BACKUP_NOT_FOUND"


def test_backup_delete_rejects_invalid_name(client, loopback_ok):
    for bad in ("evil.zip", "..\\evil.zip", "aiuebridge_backup_20260101.zip"):
        response = client.delete(f"/api/v1/backups/{bad}")
        assert response.status_code == 400, bad
        assert response.json()["error_code"] == "INVALID_BACKUP_NAME"


def test_logs_tail_returns_last_lines(make_config, tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True)
    # 用轮转文件名，避免应用运行日志干扰断言
    rotated = log_dir / "aiuebridge.log.1"
    rotated.write_text("\n".join(f"line-{i}" for i in range(50)), encoding="utf-8")

    cfg = make_config(log_dir=str(log_dir))
    with TestClient(create_app(cfg)) as test_client:
        response = test_client.get("/api/v1/logs/tail?lines=5&file=aiuebridge.log.1")
        assert response.status_code == 200
        body = response.json()
        assert body["returned"] == 5
        assert body["lines"] == [f"line-{i}" for i in range(45, 50)]

        # 缺省文件不存在时优雅返回空
        missing = test_client.get("/api/v1/logs/tail?file=aiuebridge.log.9")
        assert missing.status_code == 200
        assert missing.json()["lines"] == []


def test_logs_tail_caps_lines(client):
    response = client.get("/api/v1/logs/tail?lines=5000")
    assert response.status_code == 422  # 超过 le=1000 上限，参数校验拒绝


def test_logs_tail_rejects_invalid_file(client):
    for bad in ("evil.txt", "aiuebridge.log.evil", "..\\aiuebridge.log", "logs/aiuebridge.log"):
        response = client.get(f"/api/v1/logs/tail?file={bad}")
        assert response.status_code == 400, bad
        assert response.json()["error_code"] == "INVALID_LOG_FILE"


def test_system_resources_endpoint(client):
    response = client.get("/api/v1/system/resources")
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert 0 <= body["cpu_percent"] <= 100
    assert body["cpu_count"] >= 1
    assert body["memory"]["total_mb"] > 0
    assert 0 <= body["memory"]["used_percent"] <= 100
    assert body["disk"]["path"]
    assert "gpu_available" in body
    if body["gpu_available"]:
        assert body["gpu"]["memory_total_mb"] > 0
    else:
        assert body["gpu"] is None


def test_system_resources_gpu_unavailable_degrades(client, monkeypatch):
    from observability import resources

    monkeypatch.setattr(resources, "collect_gpu", lambda: None)
    body = client.get("/api/v1/system/resources").json()
    assert body["gpu"] is None
    assert body["gpu_available"] is False
    assert body["memory"]["total_mb"] > 0
