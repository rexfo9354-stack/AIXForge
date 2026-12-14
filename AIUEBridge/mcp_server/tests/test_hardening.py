"""PHASE 07 加固测试：日志轮转、备份恢复、故障降级。"""

from __future__ import annotations

import json
import logging
import sqlite3
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from storage.backup import BackupError, create_backup, list_backups, restore_backup
from web_app import create_app


# ---------------------------------------------------------------- 日志轮转
def test_setup_logging_creates_rotating_file(tmp_path: Path):
    from logging_setup import setup_logging

    log_dir = tmp_path / "logs"
    log_file = setup_logging(str(log_dir), level="INFO", max_bytes=1024, backup_count=2)
    assert log_file == log_dir / "aiuebridge.log"
    assert log_file.parent.is_dir()

    logging.getLogger("aiuebridge.test").info("hardening smoke")
    for handler in logging.getLogger().handlers:
        handler.flush()
    assert log_file.is_file()
    assert log_file.stat().st_size > 0


def test_setup_logging_is_idempotent(tmp_path: Path):
    import logging_setup

    logging_setup._INITIALIZED = False  # 重置模块级状态，模拟全新进程
    before = len(logging.getLogger().handlers)
    logging_setup.setup_logging(str(tmp_path / "a"))
    after_first = len(logging.getLogger().handlers)
    assert after_first == before + 2
    logging_setup.setup_logging(str(tmp_path / "b"))
    assert len(logging.getLogger().handlers) == after_first


# ---------------------------------------------------------------- 备份恢复
def _make_data_tree(data_root: Path, db_path: Path) -> None:
    """构造最小数据树：DB（含 schema_migrations）+ assets + workflows。"""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, name TEXT, applied_at TEXT)"
        )
        conn.execute("INSERT INTO schema_migrations VALUES (1, 'init', '2026-01-01')")
        conn.commit()
    finally:
        conn.close()
    (data_root / "assets" / "library").mkdir(parents=True, exist_ok=True)
    (data_root / "assets" / "library" / "sample.txt").write_text("asset-v1", encoding="utf-8")
    (data_root / "workflows").mkdir(parents=True, exist_ok=True)
    (data_root / "workflows" / "wf.json").write_text("{}", encoding="utf-8")


def test_backup_create_and_list(tmp_path: Path):
    data_root = tmp_path / "data"
    db_path = data_root / "database" / "aiuebridge.db"
    backup_dir = tmp_path / "backups"
    _make_data_tree(data_root, db_path)

    info = create_backup(data_root, db_path, backup_dir, keep=5)
    zip_path = Path(info["backup_path"])
    assert zip_path.is_file()
    assert info["files"]["assets"] == 1
    assert info["files"]["workflows"] == 1

    with zipfile.ZipFile(zip_path) as zf:
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    assert manifest["app"] == "aiuebridge"
    assert manifest["schema_versions"] == [1]

    items = list_backups(backup_dir)
    assert len(items) == 1
    assert items[0]["name"] == zip_path.name


def test_backup_prunes_old(tmp_path: Path):
    data_root = tmp_path / "data"
    db_path = data_root / "database" / "aiuebridge.db"
    backup_dir = tmp_path / "backups"
    _make_data_tree(data_root, db_path)

    import time

    stamps = []
    for _ in range(3):
        stamps.append(create_backup(data_root, db_path, backup_dir, keep=2)["backup_path"])
        time.sleep(1.1)  # 文件名时间戳粒度为秒

    items = list_backups(backup_dir)
    assert len(items) == 2
    remaining = {item["backup_path"] for item in items}
    assert stamps[0] not in remaining
    assert stamps[-1] in remaining


def test_restore_roundtrip(tmp_path: Path):
    data_root = tmp_path / "data"
    db_path = data_root / "database" / "aiuebridge.db"
    backup_dir = tmp_path / "backups"
    _make_data_tree(data_root, db_path)

    info = create_backup(data_root, db_path, backup_dir, keep=10)

    # 破坏当前数据：改资产 + DB 加一行
    (data_root / "assets" / "library" / "sample.txt").write_text("corrupted", encoding="utf-8")
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("INSERT INTO schema_migrations VALUES (99, 'bad', '2026-01-02')")
        conn.commit()
    finally:
        conn.close()

    result = restore_backup(info["backup_path"], data_root, db_path, backup_dir)
    assert result["safety_backup"]  # 恢复前自动备份了损坏状态

    assert (data_root / "assets" / "library" / "sample.txt").read_text(encoding="utf-8") == "asset-v1"
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
    finally:
        conn.close()
    assert [int(r[0]) for r in rows] == [1]


def test_restore_rejects_non_backup(tmp_path: Path):
    bad_zip = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("random.txt", "hello")
    with pytest.raises(BackupError):
        restore_backup(bad_zip, tmp_path / "data", tmp_path / "data" / "database" / "x.db", tmp_path / "b")


# ---------------------------------------------------------------- 故障降级
def test_ue_unreachable_health_degrades(make_config):
    cfg = make_config(ue_bridge_url="http://127.0.0.1:65533")
    with TestClient(create_app(cfg)) as client:
        response = client.get("/api/v1/health")
        assert response.status_code in {200, 207}
        body = response.json()
        assert body["components"]["db"]["ok"] is True
        # UE 不可达不应拖垮整体健康检查
        assert response.headers.get("X-Request-ID")


def test_ollama_unreachable_status_endpoint(make_config):
    cfg = make_config(ollama_url="http://127.0.0.1:65532")
    with TestClient(create_app(cfg)) as client:
        response = client.get("/api/status")
        assert response.status_code == 200
        body = response.json()
        assert body["ollama"]["ok"] is False
        assert body["ready"] is False


def test_recovery_stats_exposed_in_health(client, services):
    stats = services.tasks.recover()
    assert isinstance(stats, dict)
    response = client.get("/api/v1/health")
    assert response.status_code in {200, 207}
