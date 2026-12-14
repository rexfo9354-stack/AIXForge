"""聊天历史持久化：独立 SQLite 文件，读写失败不影响聊天主流程。"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


class ChatHistoryStore:
    def __init__(self, db_path: str | Path) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    scope TEXT NOT NULL DEFAULT 'ue',
                    kind TEXT NOT NULL DEFAULT 'text',
                    meta TEXT NOT NULL DEFAULT '',
                    uid TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_chat_messages_session
                    ON chat_messages(session_id, id);
                """
            )
            self._migrate(conn)

    def _migrate(self, conn: sqlite3.Connection) -> None:
        """为历史库补齐 scope / kind / meta / uid 列（旧库升级），失败不影响主流程。"""
        try:
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(chat_messages)").fetchall()}
        except Exception:
            return
        additions = {
            "scope": "ALTER TABLE chat_messages ADD COLUMN scope TEXT NOT NULL DEFAULT 'ue'",
            "kind": "ALTER TABLE chat_messages ADD COLUMN kind TEXT NOT NULL DEFAULT 'text'",
            "meta": "ALTER TABLE chat_messages ADD COLUMN meta TEXT NOT NULL DEFAULT ''",
            "uid": "ALTER TABLE chat_messages ADD COLUMN uid TEXT",
        }
        for name, sql in additions.items():
            if name in cols:
                continue
            try:
                conn.execute(sql)
            except Exception:
                pass
        try:
            conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_messages_scope ON chat_messages(scope, id)")
        except Exception:
            pass
        # uid 用于同一会话内的幂等写入（生成任务进度卡片反复更新同一条消息）
        try:
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_chat_messages_uid "
                "ON chat_messages(session_id, uid) WHERE uid IS NOT NULL"
            )
        except Exception:
            pass

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def append(
        self,
        session_id: str,
        role: str,
        content: str,
        scope: str = "ue",
        *,
        kind: str = "text",
        meta: dict[str, Any] | None = None,
        uid: str | None = None,
    ) -> None:
        """写入一条聊天消息；带 uid 时按 (session_id, uid) 幂等更新。"""
        now = datetime.now(timezone.utc).isoformat()
        meta_text = json.dumps(meta, ensure_ascii=False) if meta else ""
        with self._lock:
            with self._connect() as conn:
                if uid:
                    row = conn.execute(
                        "SELECT id FROM chat_messages WHERE session_id = ? AND uid = ?",
                        (session_id, uid),
                    ).fetchone()
                    if row is not None:
                        conn.execute(
                            "UPDATE chat_messages SET role = ?, content = ?, kind = ?, meta = ?, created_at = ? "
                            "WHERE id = ?",
                            (role, content, kind, meta_text, now, row["id"]),
                        )
                        return
                conn.execute(
                    "INSERT INTO chat_messages "
                    "(session_id, role, content, created_at, scope, kind, meta, uid) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (session_id, role, content, now, scope, kind, meta_text, uid),
                )

    def sessions(self, *, scope: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        where = "WHERE scope = ?" if scope else ""
        params: list[Any] = [scope] if scope else []
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT session_id,
                       COUNT(*) AS message_count,
                       MAX(created_at) AS updated_at,
                       MAX(scope) AS scope,
                       (SELECT content FROM chat_messages m2
                         WHERE m2.session_id = m.session_id
                         ORDER BY m2.id ASC LIMIT 1) AS first_message
                FROM chat_messages m
                {where}
                GROUP BY session_id
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (*params, limit),
            ).fetchall()
        return [
            {
                "session_id": row["session_id"],
                "message_count": row["message_count"],
                "updated_at": row["updated_at"],
                "scope": row["scope"] or "ue",
                "preview": (row["first_message"] or "")[:60],
            }
            for row in rows
        ]

    def history(self, session_id: str, *, scope: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        """按 session_id 读取历史。

        scope 只作弱过滤：带 scope 查不到（例如会话属于别的 scope，或早期数据 scope 为空）
        时自动回退为不过滤，避免界面上会话点开是空白。
        """
        items = self._history_rows(session_id, scope=scope, limit=limit)
        if not items and scope:
            items = self._history_rows(session_id, scope=None, limit=limit)
        return items

    def _history_rows(self, session_id: str, *, scope: str | None, limit: int) -> list[dict[str, Any]]:
        where = "WHERE session_id = ?"
        params: list[Any] = [session_id]
        if scope:
            where += " AND scope = ?"
            params.append(scope)
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT role, content, created_at, kind, meta, uid FROM chat_messages
                {where} ORDER BY id ASC LIMIT ?
                """,
                (*params, limit),
            ).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            raw = item.get("meta") or ""
            parsed: Any = {}
            if raw:
                try:
                    parsed = json.loads(raw)
                except Exception:
                    parsed = {}
            item["meta"] = parsed
            item["kind"] = item.get("kind") or "text"
            items.append(item)
        return items
