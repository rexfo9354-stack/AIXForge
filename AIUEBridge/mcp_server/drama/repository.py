"""短剧项目数据仓储。

第一阶段（读取链路）：每个项目一份整包 JSON 文档，存放于 drama_project_docs。
后续编辑阶段只需在 upsert_doc 上叠加 PUT 接口即可，无需改动读取端。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from storage.db import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class DramaProjectRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    def count(self) -> int:
        with self.db.cursor() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM drama_project_docs").fetchone()
        return int(row["n"]) if row else 0

    def list_docs(self) -> list[dict[str, Any]]:
        """返回项目摘要列表（不含整包 payload）。"""
        with self.db.cursor() as conn:
            rows = conn.execute(
                "SELECT project_id, payload, version, updated_at"
                " FROM drama_project_docs ORDER BY updated_at DESC"
            ).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            try:
                payload = json.loads(row["payload"])
            except (TypeError, json.JSONDecodeError):
                continue
            project = payload.get("project") or {}
            items.append(
                {
                    "id": project.get("id") or row["project_id"],
                    "code": project.get("code"),
                    "name": project.get("name"),
                    "status": project.get("status"),
                    "ratio": project.get("ratio"),
                    "duration": project.get("duration"),
                    "updated": project.get("updated"),
                    "stats": project.get("stats") or {},
                    "version": row["version"],
                    "updated_at": row["updated_at"],
                }
            )
        return items

    def get_doc(self, project_id: str) -> dict[str, Any] | None:
        with self.db.cursor() as conn:
            row = conn.execute(
                "SELECT payload, version, updated_at FROM drama_project_docs WHERE project_id = ?",
                (project_id,),
            ).fetchone()
        if row is None:
            return None
        try:
            payload = json.loads(row["payload"])
        except (TypeError, json.JSONDecodeError):
            return None
        payload["_meta"] = {"version": row["version"], "updated_at": row["updated_at"]}
        return payload

    def upsert_doc(self, project_id: str, payload: dict[str, Any]) -> int:
        """写入/覆盖整包文档，返回新版本号。"""
        text = json.dumps(payload, ensure_ascii=False)
        stamp = _now()
        with self.db.cursor() as conn:
            row = conn.execute(
                "SELECT version FROM drama_project_docs WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO drama_project_docs (project_id, payload, version, created_at, updated_at)"
                    " VALUES (?, ?, 1, ?, ?)",
                    (project_id, text, stamp, stamp),
                )
                version = 1
            else:
                version = int(row["version"]) + 1
                conn.execute(
                    "UPDATE drama_project_docs SET payload = ?, version = ?, updated_at = ?"
                    " WHERE project_id = ?",
                    (text, version, stamp, project_id),
                )
            conn.commit()
        return version
