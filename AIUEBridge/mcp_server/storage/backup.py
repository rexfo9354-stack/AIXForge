"""数据目录备份与恢复。

备份内容（相对 data_root）：
- ``database/``（SQLite，使用 backup API 保证 WAL 下的一致性）
- ``assets/``（资产库 + 暂存区）
- ``workflows/``（工作流模板副本）

不备份：``comfyui_output/``（临时输出区，资产登记后已入库）、``logs/``、``backups/``。

产物：``{backup_dir}/aiuebridge_backup_YYYYMMDD_HHMMSS.zip``，内含 manifest.json。
恢复前会自动对当前数据做一次安全备份，防止恢复失败造成数据丢失。

CLI（在 mcp_server 目录下）::

    python -m storage.backup create
    python -m storage.backup list
    python -m storage.backup restore <zip路径>
"""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger("aiuebridge.storage.backup")

BACKUP_PREFIX = "aiuebridge_backup_"
BACKUP_SUFFIX = ".zip"
INCLUDE_DIRS = ("database", "assets", "workflows")
MANIFEST_NAME = "manifest.json"


class BackupError(Exception):
    """备份/恢复过程的可预期错误。"""


def _backup_db_consistent(src_db: Path, dst_db: Path) -> None:
    """用 SQLite 在线 backup API 复制数据库（WAL 安全）。"""
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(str(src_db), timeout=10.0)
    try:
        dst_conn = sqlite3.connect(str(dst_db), timeout=10.0)
        try:
            src_conn.backup(dst_conn)
            dst_conn.commit()
        finally:
            dst_conn.close()
    finally:
        src_conn.close()


def _db_schema_versions(db_path: Path) -> list[int]:
    if not db_path.exists():
        return []
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    try:
        try:
            rows = conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
            return [int(row[0]) for row in rows]
        except sqlite3.Error:
            return []
    finally:
        conn.close()


def create_backup(
    data_root: str | Path,
    db_path: str | Path,
    backup_dir: str | Path,
    *,
    keep: int = 7,
) -> dict[str, Any]:
    """创建数据备份，返回备份信息。失败抛 BackupError。"""
    data_root = Path(data_root)
    db_path = Path(db_path)
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)

    if not db_path.exists():
        raise BackupError(f"数据库不存在: {db_path}")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = backup_dir / f"{BACKUP_PREFIX}{stamp}{BACKUP_SUFFIX}"

    with tempfile.TemporaryDirectory(prefix="aiue_backup_") as tmp:
        staging = Path(tmp) / "payload"
        staging.mkdir(parents=True, exist_ok=True)

        # 1) DB 一致性复制
        _backup_db_consistent(db_path, staging / "database" / db_path.name)

        # 2) 其余目录原样复制
        copied: dict[str, int] = {"database": 1}
        for name in INCLUDE_DIRS:
            if name == "database":
                continue
            src = data_root / name
            if not src.is_dir():
                copied[name] = 0
                continue
            dst = staging / name
            shutil.copytree(src, dst)
            copied[name] = sum(1 for _ in dst.rglob("*") if _.is_file())

        # 3) manifest
        manifest = {
            "app": "aiuebridge",
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "data_root": str(data_root),
            "db_name": db_path.name,
            "schema_versions": _db_schema_versions(db_path),
            "files": copied,
        }
        (staging / MANIFEST_NAME).write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        # 4) 打包
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for item in sorted(staging.rglob("*")):
                if item.is_file():
                    zf.write(item, item.relative_to(staging).as_posix())

    _prune_old_backups(backup_dir, keep=keep)

    size = zip_path.stat().st_size
    logger.info("备份完成: %s (%d bytes, files=%s)", zip_path, size, copied)
    return {
        "backup_path": str(zip_path),
        "size_bytes": size,
        "files": copied,
        "schema_versions": manifest["schema_versions"],
        "created_at": manifest["created_at"],
    }


def _prune_old_backups(backup_dir: Path, *, keep: int) -> None:
    """按文件名时间戳保留最近 keep 份，删除更旧的。"""
    if keep <= 0:
        return
    backups = sorted(
        backup_dir.glob(f"{BACKUP_PREFIX}*{BACKUP_SUFFIX}"),
        key=lambda p: p.name,
        reverse=True,
    )
    for old in backups[keep:]:
        try:
            old.unlink()
            logger.info("清理旧备份: %s", old.name)
        except OSError:
            logger.warning("无法删除旧备份: %s", old, exc_info=True)


def list_backups(backup_dir: str | Path) -> list[dict[str, Any]]:
    """列出备份目录内的备份（新→旧）。"""
    backup_dir = Path(backup_dir)
    if not backup_dir.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for path in sorted(
        backup_dir.glob(f"{BACKUP_PREFIX}*{BACKUP_SUFFIX}"),
        key=lambda p: p.name,
        reverse=True,
    ):
        items.append(
            {
                "backup_path": str(path),
                "name": path.name,
                "size_bytes": path.stat().st_size,
            }
        )
    return items


def _read_manifest(zip_path: Path) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = set(zf.namelist())
            if MANIFEST_NAME not in names:
                raise BackupError(f"备份缺少 {MANIFEST_NAME}: {zip_path}")
            manifest = json.loads(zf.read(MANIFEST_NAME).decode("utf-8"))
    except zipfile.BadZipFile as exc:
        raise BackupError(f"备份文件损坏: {zip_path}") from exc
    if manifest.get("app") != "aiuebridge":
        raise BackupError(f"不是 AIUEBridge 备份: {zip_path}")
    return manifest


def restore_backup(
    zip_path: str | Path,
    data_root: str | Path,
    db_path: str | Path,
    backup_dir: str | Path,
) -> dict[str, Any]:
    """从备份恢复数据。恢复前自动创建当前状态的安全备份。"""
    zip_path = Path(zip_path)
    data_root = Path(data_root)
    db_path = Path(db_path)

    if not zip_path.is_file():
        raise BackupError(f"备份文件不存在: {zip_path}")

    manifest = _read_manifest(zip_path)
    db_name = manifest.get("db_name") or db_path.name

    # 1) 解压到临时目录并验证 DB 可打开
    with tempfile.TemporaryDirectory(prefix="aiue_restore_") as tmp:
        extract_root = Path(tmp) / "payload"
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(extract_root)

        new_db = extract_root / "database" / db_name
        if not new_db.is_file():
            raise BackupError(f"备份内缺少数据库文件: database/{db_name}")
        probe = sqlite3.connect(str(new_db), timeout=10.0)
        try:
            probe.execute("SELECT 1").fetchone()
        except sqlite3.Error as exc:
            raise BackupError(f"备份内数据库不可用: {exc}") from exc
        finally:
            probe.close()

        # 2) 当前状态安全备份（当前 DB 存在时）
        safety: str | None = None
        if db_path.exists():
            safety_info = create_backup(data_root, db_path, backup_dir, keep=0)
            safety = safety_info["backup_path"]
            logger.info("恢复前安全备份: %s", safety)

        # 3) 覆盖恢复
        data_root.mkdir(parents=True, exist_ok=True)
        for name in INCLUDE_DIRS:
            src = extract_root / name
            dst = data_root / name if name != "database" else Path(db_path).parent
            if name == "database":
                dst.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src / db_name, db_path)
                continue
            if dst.exists():
                shutil.rmtree(dst)
            if src.is_dir():
                shutil.copytree(src, dst)

    logger.info("恢复完成: %s -> %s", zip_path, data_root)
    return {
        "restored_from": str(zip_path),
        "safety_backup": safety,
        "schema_versions": manifest.get("schema_versions", []),
        "created_at": manifest.get("created_at"),
    }


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from config import get_config  # noqa: E402

    parser = argparse.ArgumentParser(description="AIUEBridge 数据备份/恢复")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("create", help="创建备份")
    sub.add_parser("list", help="列出备份")
    restore_parser = sub.add_parser("restore", help="从备份恢复（先停止服务）")
    restore_parser.add_argument("zip_path", help="备份 zip 路径")
    args = parser.parse_args(argv)

    config = get_config()

    try:
        if args.command == "create":
            info = create_backup(config.data_root, config.db_path, config.backup_dir, keep=config.backup_keep)
            print(f"备份完成: {info['backup_path']} ({info['size_bytes']} bytes)")
        elif args.command == "list":
            items = list_backups(config.backup_dir)
            if not items:
                print("（无备份）")
            for item in items:
                print(f"{item['name']}  {item['size_bytes']} bytes")
        elif args.command == "restore":
            info = restore_backup(args.zip_path, config.data_root, config.db_path, config.backup_dir)
            print(f"恢复完成: {info['restored_from']}")
            if info.get("safety_backup"):
                print(f"恢复前状态已备份到: {info['safety_backup']}")
    except BackupError as exc:
        print(f"失败: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
