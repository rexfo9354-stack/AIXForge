"""SQLite 连接与 schema 迁移。

- 每次操作使用独立连接，短事务，WAL 模式。
- 迁移文件位于 storage/migrations/*.sql，按文件名前缀版本号顺序执行。
- 迁移在事务内完成；禁止删除数据库，回滚以备份 + 新迁移修正。
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from config import AppConfig

MIGRATIONS_DIR = Path(__file__).parent / "migrations"

_schema_lock = threading.Lock()


def _split_sql_statements(script: str) -> list[str]:
    """把 SQL 脚本拆成可逐条执行的语句（跳过空语句）。"""
    statements: list[str] = []
    buffer = ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            if statement:
                statements.append(statement)
            buffer = ""
    tail = buffer.strip()
    if tail:
        statements.append(tail)
    return statements


def _migration_files() -> list[tuple[int, str, Path]]:
    items: list[tuple[int, str, Path]] = []
    if not MIGRATIONS_DIR.is_dir():
        return items
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        prefix = path.stem.split("_", 1)[0]
        if not prefix.isdigit():
            continue
        items.append((int(prefix), path.stem, path))
    items.sort(key=lambda item: item[0])
    return items


class Database:
    """SQLite 数据库门面。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    @contextmanager
    def cursor(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
        finally:
            conn.close()

    def migrate(self) -> list[int]:
        """执行未应用的迁移，返回本次应用的版本号列表。"""
        applied_now: list[int] = []
        with _schema_lock:
            conn = self.connect()
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                        version INTEGER PRIMARY KEY,
                        name TEXT NOT NULL,
                        applied_at TEXT NOT NULL
                    )
                    """
                )
                conn.commit()
                rows = conn.execute("SELECT version FROM schema_migrations").fetchall()
                applied = {int(row["version"]) for row in rows}
                from datetime import datetime, timezone

                for version, name, path in _migration_files():
                    if version in applied:
                        continue
                    script = path.read_text(encoding="utf-8")
                    try:
                        for statement in _split_sql_statements(script):
                            conn.execute(statement)
                        conn.execute(
                            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                            (version, name, datetime.now(timezone.utc).isoformat()),
                        )
                        conn.commit()
                    except Exception:
                        conn.rollback()
                        raise
                    applied_now.append(version)
            finally:
                conn.close()
        return applied_now

    def ping(self) -> bool:
        try:
            with self.cursor() as conn:
                conn.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False

    def applied_versions(self) -> list[int]:
        if not self.path.exists():
            return []
        with self.cursor() as conn:
            rows = conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
        return [int(row["version"]) for row in rows]


def init_database(config: AppConfig) -> Database:
    """按配置初始化数据库并执行迁移。"""
    db = Database(config.db_path)
    db.migrate()
    return db
